"""Chromium for the relay's (and its worker's) pages, driven over the DevTools protocol with aiohttp (no Playwright).

Which Chromium: on Home Assistant OS and Container (Alpine, musl) Alpine's own, installed once with
apk into its own tree under <config>/.esphome_media_relay/chromium (its own package database, so it survives
updates of Home Assistant; installed anew when the container's Alpine release changes) and run with
the container's musl and that tree's libraries. Elsewhere (glibc) a Chromium of the system, or one
Playwright downloaded. It runs headless (new headless mode) without any sound output of its own.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
import contextlib
import glob
import itertools
import json
import logging
import os
import pwd
import shutil
import signal
import stat
import tempfile
from typing import Any, NamedTuple

import aiohttp

from .link import RelayError
from .urls import without_login

# Runs a blocking function off the event loop: Home Assistant's executor, or the worker's.
Run = Callable[..., Awaitable[Any]]

_LOGGER = logging.getLogger(__name__)

ALPINE_RELEASE = "/etc/alpine-release"
ALPINE_PACKAGES = ("chromium", "font-dejavu")
INSTALL_TIMEOUT_S = 1800
START_TIMEOUT_S = 30
CALL_TIMEOUT_S = 30
GLIBC_NAMES = ("chromium", "chromium-browser", "google-chrome", "google-chrome-stable")
FLAGS = (
    "--headless=new",
    "--disable-audio-output",
    "--auto-accept-this-tab-capture",
    "--autoplay-policy=no-user-gesture-required",
    "--no-first-run",
    "--no-default-browser-check",
    "--disable-gpu",
    "--hide-scrollbars",
    "--force-device-scale-factor=1",
    "--remote-debugging-port=0",
)
FIT_TRIES = 3
RESIZE_WAIT_MS = 500
PROFILE_PREFIX = "esphome_media_relay_chromium_"
BROWSER_USER = "nobody"
ENV_KEPT = (
    "PATH",
    "HOME",
    "LANG",
    "LANGUAGE",
    "LC_ALL",
    "LC_CTYPE",
    "TZ",
    "TMPDIR",
    "XDG_CACHE_HOME",
    "XDG_CONFIG_HOME",
    "XDG_DATA_HOME",
    "XDG_RUNTIME_DIR",
    "http_proxy",
    "https_proxy",
    "no_proxy",
    "HTTP_PROXY",
    "HTTPS_PROXY",
    "NO_PROXY",
)
CHROMIUM_POLICIES = "/etc/chromium/policies/managed"
# The file dialogs too: they would open any file for an upload.
CHROMIUM_POLICY = (
    "esphome_media_relay.json",
    {"URLBlocklist": ["file://*"], "AllowFileSelectionDialogs": False},
)
FIREFOX_POLICY = (
    "policies.json",
    {"policies": {"WebsiteFilter": {"Block": ["file:///*"]}, "AllowFileSelectionDialogs": False}},
)

_install_lock = asyncio.Lock()


class Account(NamedTuple):
    """The user without rights of its own the browsers run as where the relay is root."""

    uid: int
    gid: int


def _reachable(path: str) -> bool:
    """Whether any user gets through the folders above path."""
    path = os.path.realpath(path)
    while (parent := os.path.dirname(path)) != path:
        if not os.stat(parent).st_mode & stat.S_IXOTH:
            return False
        path = parent
    return True


def browser_account(*paths: str) -> Account | None:
    """Executor: the account for programs that need these paths; None: they run as the relay itself."""
    if os.geteuid() != 0:
        return None
    try:
        user = pwd.getpwnam(BROWSER_USER)
        closed = next((path for path in paths if not _reachable(path)), None)
    except (KeyError, OSError) as err:
        _LOGGER.warning("The browser runs as root: no user %s to run it as (%s)", BROWSER_USER, err)
        return None
    if closed is not None:
        _LOGGER.warning(
            "The browser runs as root: other users cannot get to %s. Allow it on the folders above (chmod o+x)", closed
        )
        return None
    return Account(user.pw_uid, user.pw_gid)


def run_as(account: Account | None) -> dict[str, Any]:
    """How create_subprocess_exec() starts a program as the account."""
    return {} if account is None else {"user": account.uid, "group": account.gid, "extra_groups": []}


def program_env(extra: dict[str, str], home: str | None) -> dict[str, str]:
    """What a browser gets of the relay's environment; home: its home folder, None: the relay's."""
    env = {name: os.environ[name] for name in ENV_KEPT if name in os.environ}
    if home is not None:
        env = {name: value for name, value in env.items() if not name.startswith("XDG_")}
        env["HOME"] = home
    return {**env, **extra}


def needs_no_sandbox() -> bool:
    """Chromium's sandbox works neither from root nor in a container without the rights for it."""
    return os.geteuid() == 0 or os.environ.get("MEDIA_RELAY_NO_SANDBOX") == "1"


def write_policies(data_dir: str) -> None:
    """Executor: no local files in the browsers of the relay's own Alpine tree."""
    root = alpine_tree(data_dir)
    if root is None or os.geteuid() != 0:
        return
    files = [(CHROMIUM_POLICIES, CHROMIUM_POLICY)]
    firefox = os.path.join(root, "usr/lib/firefox")
    if os.path.isdir(firefox):
        files.append((os.path.join(firefox, "distribution"), FIREFOX_POLICY))
    for folder, (name, policy) in files:
        try:
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, name), "w", encoding="utf-8") as file:
                json.dump(policy, file)
            os.chmod(folder, 0o755)
            os.chmod(os.path.join(folder, name), 0o644)
        except OSError as err:
            _LOGGER.warning("Local files are not blocked in the browser: %s", err)


class Chromium:
    """Where the binary is and what it needs in its environment."""

    def __init__(self, path: str, env: dict[str, str]) -> None:
        self.path = path
        self.env = env


def _alpine_tree(data_dir: str) -> str:
    return os.path.join(data_dir, "chromium")


def _alpine_ready(root: str) -> Chromium | None:
    binary = os.path.join(root, "usr/lib/chromium/chrome")
    marker = os.path.join(root, ".alpine-release")
    try:
        with (
            open(marker, encoding="ascii") as mine,
            open(ALPINE_RELEASE, encoding="ascii") as system,
        ):
            if mine.read() != system.read():
                return None
    except OSError:
        return None
    if not os.access(binary, os.X_OK):
        return None
    libs = [os.path.join(root, part) for part in ("usr/lib", "lib", "usr/lib/pulseaudio", "usr/lib/chromium")]
    env = {
        "LD_LIBRARY_PATH": ":".join(libs),
        "FONTCONFIG_FILE": os.path.join(root, "relay-fonts.conf"),
    }
    return Chromium(binary, env)


def _alpine_prepare(root: str) -> None:
    """Executor: an empty tree to install into (a stale or broken one goes)."""
    shutil.rmtree(root, ignore_errors=True)
    os.makedirs(root)


def _alpine_finish(root: str) -> None:
    """Executor: the fonts of the tree for its Chromium, then the marker that it is complete."""
    with open(os.path.join(root, "relay-fonts.conf"), "w", encoding="utf-8") as conf:
        conf.write(
            '<?xml version="1.0"?><!DOCTYPE fontconfig SYSTEM "fonts.dtd"><fontconfig>'
            f"<dir>{root}/usr/share/fonts</dir><cachedir>{root}/var/cache/fontconfig</cachedir>"
            "</fontconfig>\n"
        )
    shutil.copyfile(ALPINE_RELEASE, os.path.join(root, ".alpine-release"))


async def _alpine_install(run: Run, root: str) -> Chromium:
    apk = shutil.which("apk")
    if apk is None or os.geteuid() != 0:
        raise RelayError("Chromium cannot be installed here: apk as root is needed")
    _LOGGER.info("Installing Alpine's Chromium into %s, once (some 800 MB)", root)
    await run(_alpine_prepare, root)
    proc = await asyncio.create_subprocess_exec(
        apk,
        "--root",
        root,
        "--initdb",
        "--keys-dir",
        "/etc/apk/keys",
        "--repositories-file",
        "/etc/apk/repositories",
        "--no-scripts",
        "--no-progress",
        "--quiet",
        "add",
        *ALPINE_PACKAGES,
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, err = await asyncio.wait_for(proc.communicate(), INSTALL_TIMEOUT_S)
    except TimeoutError as exc:
        proc.kill()
        raise RelayError("Installing Chromium took too long") from exc
    if proc.returncode != 0:
        raise RelayError(f"Installing Chromium failed: {err.decode(errors='replace').strip()[-500:]}")
    await run(_alpine_finish, root)
    chromium = _alpine_ready(root)
    if chromium is None:
        raise RelayError("Chromium was installed but is not where it should be")
    _LOGGER.info("Chromium installed")
    return chromium


def alpine_tree(data_dir: str) -> str | None:
    """The relay's own Alpine tree (Home Assistant OS and Container), None on other systems."""
    return _alpine_tree(data_dir) if os.path.exists(ALPINE_RELEASE) else None


async def async_alpine_add(run: Run, data_dir: str, packages: tuple[str, ...], binaries: tuple[str, ...]) -> Chromium:
    """Alpine: the relay's tree with these packages too (installed once, as Chromium), its environment;
    `binaries` (paths in the tree) tell whether they are there already."""
    chromium = await async_chromium(run, data_dir)
    root = _alpine_tree(data_dir)
    if all(os.access(os.path.join(root, path), os.X_OK) for path in binaries):
        return chromium
    async with _install_lock:
        if all(os.access(os.path.join(root, path), os.X_OK) for path in binaries):
            return chromium
        _LOGGER.info("Installing %s into %s, once", ", ".join(packages), root)
        proc = await asyncio.create_subprocess_exec(
            "apk",
            "--root",
            root,
            "--keys-dir",
            "/etc/apk/keys",
            "--repositories-file",
            "/etc/apk/repositories",
            "--no-scripts",
            "--no-progress",
            "--quiet",
            "add",
            *packages,
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _, err = await asyncio.wait_for(proc.communicate(), INSTALL_TIMEOUT_S)
        except TimeoutError as exc:
            proc.kill()
            raise RelayError(f"Installing {', '.join(packages)} took too long") from exc
        if proc.returncode != 0:
            raise RelayError(f"Installing {', '.join(packages)} failed: {err.decode(errors='replace').strip()[-500:]}")
    return chromium


def _glibc_chromium() -> Chromium | None:
    for name in GLIBC_NAMES:
        if path := shutil.which(name):
            return Chromium(path, {})
    playwright = os.environ.get("PLAYWRIGHT_BROWSERS_PATH") or os.path.expanduser("~/.cache/ms-playwright")
    found = sorted(glob.glob(os.path.join(playwright, "chromium-*/chrome-linux*/chrome")))
    return Chromium(found[-1], {}) if found else None


async def async_chromium(run: Run, data_dir: str) -> Chromium:
    """The Chromium to run, installed first where that is the relay's job (Alpine)."""
    if not os.path.exists(ALPINE_RELEASE):
        chromium = await run(_glibc_chromium)
        if chromium is None:
            raise RelayError(
                "No Chromium found: install your distribution's chromium package (or run "
                "'python -m playwright install chromium')"
            )
        return chromium
    root = _alpine_tree(data_dir)
    async with _install_lock:
        chromium = await run(_alpine_ready, root)
        return chromium or await _alpine_install(run, root)


class Browser:
    """One Chromium process and its DevTools connection; pages are its targets (flattened sessions)."""

    def __init__(self) -> None:
        self._proc: asyncio.subprocess.Process | None = None
        self._profile: str | None = None
        self._http: aiohttp.ClientSession | None = None
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._reader: asyncio.Task | None = None
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}
        self._handlers: dict[tuple[str | None, str], Callable[[dict], None]] = {}
        self.on_closed: Callable[[], None] | None = None

    @classmethod
    async def async_launch(cls, run: Run, data_dir: str, extra_args: tuple[str, ...] = ()) -> Browser:
        chromium = await async_chromium(run, data_dir)
        browser = cls()
        try:
            await run(write_policies, data_dir)
            await browser._start(run, chromium, extra_args)
        except BaseException:
            await browser.close()
            raise
        return browser

    async def _start(self, run: Run, chromium: Chromium, extra_args: tuple[str, ...]) -> None:
        self._profile = await run(tempfile.mkdtemp, "", PROFILE_PREFIX)
        account = await run(browser_account, chromium.path, self._profile)
        if account is not None:
            await run(os.chown, self._profile, *account)
        args = [chromium.path, *FLAGS, *extra_args, f"--user-data-dir={self._profile}"]
        if needs_no_sandbox():
            args.insert(1, "--no-sandbox")
        self._proc = await asyncio.create_subprocess_exec(
            *args,
            "about:blank",
            env=program_env(chromium.env, self._profile if account is not None else None),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
            start_new_session=True,  # its own process group: all of its processes end with it
            **run_as(account),
        )
        port_file = os.path.join(self._profile, "DevToolsActivePort")
        lines: list[str] = []
        loop = asyncio.get_running_loop()
        deadline = loop.time() + START_TIMEOUT_S
        while len(lines) < 2:
            if self._proc.returncode is not None:
                raise RelayError(f"Chromium ended right away (exit {self._proc.returncode})")
            if loop.time() > deadline:
                raise RelayError("Chromium did not start")
            await asyncio.sleep(0.2)
            lines = await run(_read_lines, port_file)
        self._http = aiohttp.ClientSession()
        self._ws = await self._http.ws_connect(f"ws://127.0.0.1:{lines[0]}{lines[1]}", max_msg_size=0)
        self._reader = asyncio.create_task(self._read())

    async def _read(self) -> None:
        try:
            async for msg in self._ws:
                if msg.type != aiohttp.WSMsgType.TEXT:
                    continue
                data = json.loads(msg.data)
                if (msg_id := data.get("id")) is not None:
                    if (future := self._pending.pop(msg_id, None)) is not None and not future.done():
                        if "error" in data:
                            future.set_exception(RelayError(f"Chromium: {data['error'].get('message')}"))
                        else:
                            future.set_result(data.get("result", {}))
                elif (handler := self._handlers.get((data.get("sessionId"), data.get("method")))) is not None:
                    handler(data.get("params", {}))
        finally:
            for future in self._pending.values():
                if not future.done():
                    future.set_exception(ConnectionError("Chromium went away"))
            self._pending.clear()
            if self.on_closed is not None:
                self.on_closed()

    async def send(
        self,
        method: str,
        params: dict[str, Any] | None = None,
        session: str | None = None,
    ) -> dict:
        if self._ws is None or self._ws.closed:
            raise ConnectionError("Chromium went away")
        msg_id = next(self._ids)
        message: dict[str, Any] = {
            "id": msg_id,
            "method": method,
            "params": params or {},
        }
        if session is not None:
            message["sessionId"] = session
        future = asyncio.get_running_loop().create_future()
        self._pending[msg_id] = future
        await self._ws.send_str(json.dumps(message))
        return await asyncio.wait_for(future, CALL_TIMEOUT_S)

    def on(self, session: str | None, method: str, handler: Callable[[dict], None]) -> None:
        self._handlers[(session, method)] = handler

    def forget(self, session: str) -> None:
        """A page closed: its handlers go."""
        for key in [key for key in self._handlers if key[0] == session]:
            del self._handlers[key]

    async def new_page(self, width: int, height: int) -> Page:
        """A page in a window of its own that shows exactly width x height (Page.fit())."""
        target = await self.send(
            "Target.createTarget", {"url": "about:blank", "newWindow": True, "width": width, "height": height}
        )
        attached = await self.send("Target.attachToTarget", {"targetId": target["targetId"], "flatten": True})
        page = Page(self, attached["sessionId"], target["targetId"], width, height)
        await page.send("Page.enable")
        await page.send("Runtime.enable")
        await page.fit()
        return page

    async def close(self) -> None:
        if self._ws is not None and not self._ws.closed:
            with contextlib.suppress(Exception):
                await asyncio.wait_for(self.send("Browser.close"), 5)
            await self._ws.close()
        if self._reader is not None:
            self._reader.cancel()
        if self._http is not None:
            await self._http.close()
        if self._proc is not None:
            # The whole group: its renderer, GPU and utility processes too.
            if self._proc.returncode is None:
                _signal_group(self._proc.pid, signal.SIGTERM)
                try:
                    await asyncio.wait_for(self._proc.wait(), 5)
                except TimeoutError:
                    pass
            _signal_group(self._proc.pid, signal.SIGKILL)
            if self._proc.returncode is None:
                await self._proc.wait()
        if self._profile is not None:
            await asyncio.get_running_loop().run_in_executor(None, shutil.rmtree, self._profile, True)
        self._ws = self._http = self._proc = self._profile = self._reader = None


def _signal_group(pid: int, sig: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, sig)


def _end_leftovers() -> None:
    """Executor: Chromium processes and profiles of the relay's that outlived it (a reload, a crash)."""
    profiles = os.path.join(tempfile.gettempdir(), PROFILE_PREFIX)
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as file:
                cmdline = file.read()
        except OSError:
            continue
        if f"--user-data-dir={profiles}".encode() in cmdline:
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.kill(int(pid), signal.SIGKILL)
    for profile in glob.glob(profiles + "*"):
        shutil.rmtree(profile, ignore_errors=True)


class BrowserPool:
    """The relay's one Chromium: every page (a panel's dashboard, a test's page) is a window of it.
    It starts with the first page and ends with the last; a crash ends every page (on_gone)."""

    def __init__(self, run: Run, data_dir: str) -> None:
        self._run = run
        self._data_dir = data_dir
        self._browser: Browser | None = None
        self._pages: set[Page] = set()
        self._lock = asyncio.Lock()
        self._swept = False
        self._closing: set[asyncio.Task] = set()

    async def new_page(self, width: int, height: int, on_gone: Callable[[], None] | None = None) -> Page:
        async with self._lock:
            if self._browser is None:
                if not self._swept:
                    await self._run(_end_leftovers)
                    self._swept = True
                self._browser = await Browser.async_launch(self._run, self._data_dir)
                self._browser.on_closed = self._gone
                _LOGGER.debug("Chromium started")
            try:
                page = await self._browser.new_page(width, height)
            except BaseException:
                if not self._pages and self._browser is not None:
                    browser, self._browser = self._browser, None
                    browser.on_closed = None
                    await browser.close()
                raise
            page.on_gone = on_gone
            self._pages.add(page)
            return page

    async def release(self, page: Page) -> None:
        """The page closes; with the last one Chromium ends too."""
        async with self._lock:
            if page not in self._pages:
                return
            self._pages.discard(page)
            await page.close()
            if not self._pages and self._browser is not None:
                browser, self._browser = self._browser, None
                browser.on_closed = None
                await browser.close()
                _LOGGER.debug("Chromium ended: no page left")

    def _gone(self) -> None:
        browser, self._browser = self._browser, None
        pages, self._pages = self._pages, set()
        for page in pages:
            if page.on_gone is not None:
                page.on_gone()
        if browser is not None:
            browser.on_closed = None
            task = asyncio.get_running_loop().create_task(browser.close())  # what is left of its processes
            self._closing.add(task)
            task.add_done_callback(self._closing.discard)

    async def async_shutdown(self) -> None:
        async with self._lock:
            self._pages.clear()
            if self._browser is not None:
                browser, self._browser = self._browser, None
                browser.on_closed = None
                await browser.close()


def _read_lines(path: str) -> list[str]:
    try:
        with open(path, encoding="ascii") as file:
            return [line.strip() for line in file.read().splitlines() if line.strip()]
    except OSError:
        return []


class Page:
    """A page target: navigation, scripts, events and the mouse."""

    def __init__(self, browser: Browser, session: str, target: str, width: int, height: int) -> None:
        self._browser = browser
        self.session = session
        self._target = target
        self.size = (width, height)
        self._x = 0
        self._y = 0
        self._pressed = False
        self.on_gone: Callable[[], None] | None = None  # Chromium went away (BrowserPool)

    async def close(self) -> None:
        self._browser.forget(self.session)
        with contextlib.suppress(Exception):
            await self._browser.send("Target.closeTarget", {"targetId": self._target})

    async def send(self, method: str, params: dict[str, Any] | None = None) -> dict:
        return await self._browser.send(method, params, self.session)

    def on(self, method: str, handler: Callable[[dict], None]) -> None:
        self._browser.on(self.session, method, handler)

    async def fit(self) -> bool:
        """Size the window so the page itself shows exactly self.size -- what the screencast hands
        over -- whatever the window around it takes (its frame, or the bar Chromium shows while the
        tab's sound is captured)."""
        window = (await self._browser.send("Browser.getWindowForTarget", {"targetId": self._target}))["windowId"]
        for _ in range(FIT_TRIES):
            inner = await self._inner()
            if inner == self.size:
                return True
            bounds = (await self._browser.send("Browser.getWindowBounds", {"windowId": window}))["bounds"]
            await self._browser.send(
                "Browser.setWindowBounds",
                {
                    "windowId": window,
                    "bounds": {
                        "width": bounds["width"] + self.size[0] - inner[0],
                        "height": bounds["height"] + self.size[1] - inner[1],
                    },
                },
            )
            await self.send(
                "Runtime.evaluate",
                {
                    "expression": "new Promise((done) => { addEventListener('resize', () => done(), {once: true}); "
                    f"setTimeout(done, {RESIZE_WAIT_MS}); }})",
                    "awaitPromise": True,
                },
            )
        return await self._inner() == self.size

    async def _inner(self) -> tuple[int, int]:
        result = await self.send(
            "Runtime.evaluate",
            {"expression": "[innerWidth, innerHeight]", "returnByValue": True},
        )
        width, height = result["result"]["value"]
        return int(width), int(height)

    async def add_init_script(self, source: str) -> None:
        await self.send("Page.addScriptToEvaluateOnNewDocument", {"source": source})

    async def goto(self, url: str, timeout: float = 30) -> None:
        loaded = asyncio.Event()
        self.on("Page.loadEventFired", lambda _params: loaded.set())
        result = await self.send("Page.navigate", {"url": url})
        if error := result.get("errorText"):
            raise RelayError(f"Opening {without_login(url)} failed: {error}")
        await asyncio.wait_for(loaded.wait(), timeout)

    async def _mouse(self, kind: str) -> None:
        await self.send(
            "Input.dispatchMouseEvent",
            {
                "type": kind,
                "x": self._x,
                "y": self._y,
                "button": "left" if kind != "mouseMoved" or self._pressed else "none",
                "buttons": 1 if self._pressed else 0,
                "clickCount": 1 if kind != "mouseMoved" else 0,
            },
        )

    async def mouse_move(self, x: int, y: int) -> None:
        self._x, self._y = x, y
        await self._mouse("mouseMoved")

    async def mouse_down(self) -> None:
        self._pressed = True
        await self._mouse("mousePressed")

    async def mouse_up(self) -> None:
        self._pressed = False
        await self._mouse("mouseReleased")
