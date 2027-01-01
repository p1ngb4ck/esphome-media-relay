"""The panel's Browser: a browser of this host as the only program of a VNC server of its own.

Xvnc (TigerVNC's, or one the system has) at the panel's upright size, reached on 127.0.0.1 only, with the
browser in it as a normal window over all of it (its tabs, address bar and menus); the relay's own VNC
client (rfb.py) shows it on the panel as any VNC desktop (caster.py). The browser's profile folder is
the panel's option, else <config>/esphome_media_relay/browser/<panel entry id>/<browser>, made when missing
(docs/browser-profile.md); the relay never empties or deletes it. It runs while the panel shows it and the panel's "browser_keep" minutes after (its tabs kept); its window closed, it
ends, and the panel's session with it.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import contextlib
import logging
import os
import secrets
import shutil
import signal
import socket
import stat
import tempfile
from typing import TYPE_CHECKING

from ..relay_core.browser import (
    ALPINE_RELEASE,
    Account,
    alpine_tree,
    async_alpine_add,
    browser_account,
    needs_no_sandbox,
    program_env,
    run_as,
    write_policies,
)
from ..relay_core.link import RelayError
from ..relay_core.urls import BLANK_PAGE, start_page
from .des import vnc_password_file
from .session import DesktopError

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from ..relay import Panel

_LOGGER = logging.getLogger(__name__)

# The browsers offered: name -> (glibc binaries, Alpine package, its binary in the relay's tree, kind).
CHROMIUM, FIREFOX = "chromium", "firefox"
BROWSERS: dict[str, tuple[tuple[str, ...], str | None, str | None, str]] = {
    "chromium": (("chromium", "chromium-browser"), "chromium", "usr/lib/chromium/chrome", CHROMIUM),
    "google-chrome": (("google-chrome", "google-chrome-stable"), None, None, CHROMIUM),
    "firefox": (("firefox", "firefox-esr"), "firefox", "usr/lib/firefox/firefox", FIREFOX),
}
# The VNC server: glibc binaries (TigerVNC's first), Alpine package, its binary in the tree.
XVNC = (("Xtigervnc", "Xvnc"), "tigervnc", "usr/bin/Xvnc")
START_TIMEOUT_S = 30
STOP_WAIT_S = 5
MOBILE_UA_FIREFOX = "Mozilla/5.0 (Android 14; Mobile; rv:142.0) Gecko/142.0 Firefox/142.0"
MOBILE_UA_CHROMIUM = (
    "Mozilla/5.0 (Linux; Android 14; K) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/152.0.0.0 Mobile Safari/537.36"
)
UA_PREF = "general.useragent.override"
# What a used profile folder holds: Chromium's and Chrome's, Firefox's.
PROFILE_MARKS = ("Local State", "Default", "prefs.js", "compatibility.ini", "times.json")
WORK_PREFIX = "esphome_media_relay_vnc_"
PASSWORD_FILE = "passwd"
X_SOCKETS = "/tmp/.X11-unix"


def _firefox_user_agent(profile: str, agent: str | None, account: Account | None) -> None:
    path = os.path.join(profile, "user.js")
    # The browser owns the folder: a link it put there is not followed.
    try:
        with open(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), encoding="utf-8") as file:
            before = file.read().splitlines()
    except OSError:
        before = []
    lines = [line for line in before if UA_PREF not in line]
    if agent is not None:
        lines.append(f'user_pref("{UA_PREF}", "{agent}");')
    if lines == before:
        return
    with contextlib.suppress(FileNotFoundError):
        os.remove(path)
    if lines:
        with open(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
            file.write("\n".join(lines) + "\n")
            if account is not None:
                os.fchown(file.fileno(), *account)


def _own_profile(profile: str, account: Account | None) -> None:
    """Executor: the profile folder for its browser alone, with what was copied into it."""
    if account is not None:
        names = os.listdir(profile)
        if (
            os.stat(profile).st_uid != account.uid
            and names
            and not any(mark in names for mark in PROFILE_MARKS)
        ):
            raise DesktopError(f"{profile} is no browser profile: choose an empty folder")
        for folder, folders, files in os.walk(profile):
            for path in (os.path.join(folder, name) for name in (*folders, *files)):
                found = os.lstat(path)
                # A file with a second name may be one from outside the folder.
                if found.st_uid != account.uid and (stat.S_ISDIR(found.st_mode) or found.st_nlink == 1):
                    os.lchown(path, *account)
        os.chown(profile, *account)
    with contextlib.suppress(PermissionError):
        os.chmod(profile, 0o700)


def _make_work_folder(password: str, account: Account | None) -> str:
    """Executor: the VNC server's folder with its password file, and the X sockets' folder."""
    work = tempfile.mkdtemp("", WORK_PREFIX)
    path = os.path.join(work, PASSWORD_FILE)
    with open(path, "wb") as file:
        file.write(vnc_password_file(password))
    os.chmod(path, 0o600)
    if account is not None:
        os.chown(path, *account)
        os.chown(work, *account)
        # Only root may make it; the VNC server is not root here.
        with contextlib.suppress(FileExistsError):
            os.mkdir(X_SOCKETS)
            os.chmod(X_SOCKETS, 0o1777)
    return work


def _alpine() -> bool:
    return os.path.exists(ALPINE_RELEASE)


def available_browsers() -> list[str]:
    """Executor: the browsers this host offers (Alpine: the ones the relay installs into its tree)."""
    if _alpine():
        return [name for name, (_, package, _, _) in BROWSERS.items() if package]
    return [name for name, (binaries, _, _, _) in BROWSERS.items() if any(shutil.which(b) for b in binaries)]


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def _signal_group(pid: int, sig: int) -> None:
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(pid, sig)


async def _end(proc: asyncio.subprocess.Process | None) -> None:
    if proc is None:
        return
    if proc.returncode is None:
        _signal_group(proc.pid, signal.SIGTERM)
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(proc.wait(), STOP_WAIT_S)
    _signal_group(proc.pid, signal.SIGKILL)
    if proc.returncode is None:
        await proc.wait()


class BrowserHost:
    """One panel's browser and its VNC server."""

    def __init__(self, hass: HomeAssistant, panel: Panel, in_use: Callable[[str], str | None]) -> None:
        """in_use(profile): the name of another panel whose browser runs with this profile, else None."""
        self._hass = hass
        self.panel = panel
        self._in_use = in_use
        self._xvnc: asyncio.subprocess.Process | None = None
        self._browser: asyncio.subprocess.Process | None = None
        self._watch: asyncio.Task | None = None
        self._keep: asyncio.TimerHandle | None = None
        self._lock = asyncio.Lock()
        self.size: tuple[int, int] | None = None
        self.port = 0
        self.password = ""
        self._work = ""
        self.profile = ""
        self.url = ""
        self.mobile = False
        self._started_mobile = False
        self.on_exit: Callable[[], None] | None = None  # the browser ended by itself (its window closed)

    @property
    def running(self) -> bool:
        return self._browser is not None and self._browser.returncode is None

    async def _name(self) -> str:
        """The panel's browser; not set (or unknown): the first one this host offers."""
        if self.panel.browser_app in BROWSERS:
            return self.panel.browser_app
        offered = await self._hass.async_add_executor_job(available_browsers)
        if not offered:
            raise DesktopError("No browser found here (Chromium, Google Chrome or Firefox)")
        return offered[0]

    async def _binaries(self, name: str) -> tuple[str, str, dict[str, str]]:
        """The VNC server's and the browser's paths and the environment they need."""
        binaries, package, tree_binary, _ = BROWSERS[name]
        if _alpine():
            if package is None or tree_binary is None:
                raise DesktopError(f"{name} cannot be installed here; pick another browser")
            data_dir = self._hass.config.path(".esphome_media_relay")
            try:
                chromium = await async_alpine_add(
                    self._hass.async_add_executor_job, data_dir, (XVNC[1], package), (XVNC[2], tree_binary)
                )
            except RelayError as err:
                raise DesktopError(str(err)) from err
            root = alpine_tree(data_dir)
            return os.path.join(root, XVNC[2]), os.path.join(root, tree_binary), chromium.env
        xvnc = next((path for b in XVNC[0] if (path := shutil.which(b))), None)
        if xvnc is None:
            raise DesktopError("No VNC server here: install TigerVNC (tigervnc-standalone-server)")
        browser = next((path for b in binaries if (path := shutil.which(b))), None)
        if browser is None:
            raise DesktopError(f"{name} is not installed here")
        return xvnc, browser, {}

    def _profile(self, name: str) -> str:
        """Executor: the profile folder (the panel's option, else one per panel and browser), made when missing."""
        profile = self.panel.browser_profile.strip() or self._hass.config.path(
            "esphome_media_relay", "browser", self.panel.id, name
        )
        try:
            os.makedirs(profile, exist_ok=True)
        except OSError as err:
            raise DesktopError(f"Browser profile folder {profile} cannot be made: {err}") from err
        if not os.access(profile, os.W_OK):
            raise DesktopError(f"Browser profile folder {profile} is not writable")
        return os.path.realpath(profile)

    def _start_page(self) -> str:
        page = start_page(self.panel.browser_home)
        if page is None:
            _LOGGER.warning("%s: the Browser's start page is no http(s) address: an empty page instead", self.panel.name)
        return page or BLANK_PAGE

    async def ensure(self, size: tuple[int, int]) -> tuple[str, int, str]:
        """Running at this size (started, or started again at another one): where its VNC server
        listens, and its password."""
        async with self._lock:
            self._cancel_keep()
            url = self._start_page()
            if self.running and self.size == size and self.url == url and self._started_mobile == self.mobile:
                return "127.0.0.1", self.port, self.password
            await self._stop()
            await self._start(size, url)
            return "127.0.0.1", self.port, self.password

    async def _start(self, size: tuple[int, int], url: str) -> None:
        name = await self._name()
        profile = await self._hass.async_add_executor_job(self._profile, name)
        if (other := self._in_use(profile)) is not None:
            raise DesktopError(f"Browser profile folder {profile} is in use by {other}")
        xvnc, browser, extra = await self._binaries(name)
        run = self._hass.async_add_executor_job
        try:
            account = await run(browser_account, xvnc, browser, profile)
        except RelayError as err:
            raise DesktopError(str(err)) from err
        try:
            await run(_own_profile, profile, account)
            self.password = secrets.token_urlsafe(6)
            self._work = await run(_make_work_folder, self.password, account)
        except OSError as err:
            raise DesktopError(f"The Browser's folders cannot be prepared: {err}") from err
        await run(write_policies, self._hass.config.path(".esphome_media_relay"))
        env = program_env(extra, profile if account is not None else None)
        port = await run(_free_port)
        width, height = size
        read_fd, write_fd = os.pipe()
        try:
            self._xvnc = await asyncio.create_subprocess_exec(
                xvnc,
                "-geometry",
                f"{width}x{height}",
                "-depth",
                "24",
                "-localhost",
                "-rfbport",
                str(port),
                "-SecurityTypes",
                "VncAuth",
                "-PasswordFile",
                os.path.join(self._work, PASSWORD_FILE),
                "-displayfd",
                str(write_fd),
                env=env,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                pass_fds=(write_fd,),
                start_new_session=True,
                **run_as(account),
            )
        except OSError as err:
            os.close(read_fd)
            os.close(write_fd)
            await self._stop()
            raise DesktopError(f"The VNC server did not start: {err}") from err
        os.close(write_fd)
        # Xvnc writes its display number once it takes connections (-displayfd).
        reader = asyncio.StreamReader()
        transport, _ = await asyncio.get_running_loop().connect_read_pipe(
            lambda: asyncio.StreamReaderProtocol(reader), os.fdopen(read_fd, "rb", 0)
        )
        try:
            display = (await asyncio.wait_for(reader.readline(), START_TIMEOUT_S)).decode("ascii", "replace").strip()
        except TimeoutError:
            display = ""
        finally:
            transport.close()
        if not display.isdigit():
            await self._stop()
            raise DesktopError("The VNC server did not start")
        mobile = self.mobile
        if BROWSERS[name][3] == FIREFOX:
            await run(_firefox_user_agent, profile, MOBILE_UA_FIREFOX if mobile else None, account)
            args = [browser, "--profile", profile, "--no-remote", "--new-instance", "-width", str(width), "-height", str(height), url]
        else:
            args = [
                browser,
                f"--user-data-dir={profile}",
                "--no-first-run",
                "--no-default-browser-check",
                "--password-store=basic",
                "--window-position=0,0",
                f"--window-size={width},{height}",
                "--",
                url,
            ]
            if needs_no_sandbox():
                args.insert(1, "--no-sandbox")
            if mobile:
                args.insert(1, f"--user-agent={MOBILE_UA_CHROMIUM}")
        try:
            self._browser = await asyncio.create_subprocess_exec(
                *args,
                env={**env, "DISPLAY": f":{display}"},
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
                start_new_session=True,
                **run_as(account),
            )
        except OSError as err:
            await self._stop()
            raise DesktopError(f"{name} did not start: {err}") from err
        self.size, self.port, self.profile, self.url = size, port, profile, url
        self._started_mobile = mobile
        self._watch = asyncio.get_running_loop().create_task(self._watch_browser(self._browser))
        _LOGGER.info("%s: Browser %s on display :%s (%dx%d)", self.panel.name, name, display, width, height)

    async def _watch_browser(self, proc: asyncio.subprocess.Process) -> None:
        await proc.wait()
        if proc is not self._browser:
            return
        _LOGGER.info("%s: the Browser ended", self.panel.name)
        async with self._lock:
            if proc is self._browser:
                await self._stop()
        if self.on_exit is not None:
            self.on_exit()

    def release(self) -> None:
        """The panel left it: it keeps running browser_keep minutes, then ends."""
        self._cancel_keep()
        if not self.running:
            return
        delay = max(0, self.panel.browser_keep) * 60
        self._keep = asyncio.get_running_loop().call_later(delay, lambda: self._hass.async_create_task(self.close()))

    def _cancel_keep(self) -> None:
        if self._keep is not None:
            self._keep.cancel()
            self._keep = None

    async def close(self) -> None:
        async with self._lock:
            self._cancel_keep()
            await self._stop()

    async def _stop(self) -> None:
        browser, self._browser = self._browser, None
        xvnc, self._xvnc = self._xvnc, None
        watch, self._watch = self._watch, None
        if watch is not None and watch is not asyncio.current_task():
            watch.cancel()
        await _end(browser)
        await _end(xvnc)
        work, self._work = self._work, ""
        if work:
            await self._hass.async_add_executor_job(shutil.rmtree, work, True)
        self.size, self.port, self.password, self.profile, self.url = None, 0, "", "", ""

