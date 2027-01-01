"""A page (a Home Assistant dashboard, a test's page) on the panel: the relay's and the worker's.

Headless Chromium (browser.py, over the DevTools protocol) renders the page at the panel's picture
size; Chromium's own screencast hands over a JPEG whenever the page changed, which goes to the panel
as a udisp still (cover.py), turned onto it. Touches come back from the panel and are replayed as
mouse presses. The page's sound -- its own and that of every frame in it -- is captured inside
Chromium (getDisplayMedia of its own tab, no sound system needed) at the panel's rate and channel
count and goes to the panel as udisp PCM; silence is not sent.
Its page (a window of the relay's one Chromium, browser.py's BrowserPool) stays while the dashboard is
shown and for the panel's "dashboard_keep" minutes after; only the connection to the panel comes and
goes meanwhile, because the panel takes one sender at a time and videos and cover art take it over.
Adapted from Portall's sender (youkorr/esphome_esp-video, MIT): token login, screencast, touch.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Awaitable, Callable
import json
import logging
import time
from typing import Any

from .browser import BrowserPool, Page
from .link import PanelLink, Picture, RelayError
from .udisp import HEARTBEAT, HEARTBEAT_S, UDISP_HEADER, UDISP_TYPE_JPG, still_jpeg
from .urls import web_origin

_LOGGER = logging.getLogger(__name__)

SCREENCAST_QUALITY = 80
TOKEN_LIFETIME_S = 315360000  # ten years: a long-lived token cannot be refreshed
DEFAULT_HOLD_S = 1.0
HOLD_KEY, HOLD_TOUCH = "key", "touch"  # PageCaster.hold_s()
UDISP_TYPE_STATS = 0x20  # x 1: the panel sends its figures once a second ('M')
UDISP_TYPE_INPUT = 0x21  # x 1: the panel sends its keys, typed characters and mouse ('K', 'X', 'P')
POINTER_INTERVAL_S = 0.016  # mouse motion goes to the page at most this often
CURSOR_HIDE_MS = 3000
WHEEL_STEP = 120

# The panel's built-in key actions (lvgl key_bindings.h), in order; ACTION_OWN: one of its own (run
# there), ACTION_NONE: a key bound to none.
(
    ACT_UP,
    ACT_DOWN,
    ACT_LEFT,
    ACT_RIGHT,
    ACT_NEXT,
    ACT_PREV,
    ACT_ENTER,
    ACT_BACK,
    ACT_HOME,
    ACT_END,
    ACT_PAGE_UP,
    ACT_PAGE_DOWN,
    ACT_BACKSPACE,
    ACT_DELETE,
) = range(14)
ACTION_OWN, ACTION_NONE = 0xFE, 0xFF
SHIFT = 8  # CDP's modifier bit

# (key, code, Windows virtual key code) of each action, and of the keyboard page's keys (HID 0x07).
ACTION_KEYS = {
    ACT_UP: ("ArrowUp", "ArrowUp", 38),
    ACT_DOWN: ("ArrowDown", "ArrowDown", 40),
    ACT_LEFT: ("ArrowLeft", "ArrowLeft", 37),
    ACT_RIGHT: ("ArrowRight", "ArrowRight", 39),
    ACT_NEXT: ("Tab", "Tab", 9),
    ACT_PREV: ("Tab", "Tab", 9),
    ACT_ENTER: ("Enter", "Enter", 13),
    ACT_HOME: ("Home", "Home", 36),
    ACT_END: ("End", "End", 35),
    ACT_PAGE_UP: ("PageUp", "PageUp", 33),
    ACT_PAGE_DOWN: ("PageDown", "PageDown", 34),
    ACT_BACKSPACE: ("Backspace", "Backspace", 8),
    ACT_DELETE: ("Delete", "Delete", 46),
}
HID_KEYBOARD = 0x07
HID_KEYS = {
    **{0x04 + i: (chr(0x61 + i), f"Key{chr(0x41 + i)}", 0x41 + i) for i in range(26)},
    **{0x1E + i: (d, f"Digit{d}", ord(d)) for i, d in enumerate("1234567890")},
    **{0x3A + i: (f"F{i + 1}", f"F{i + 1}", 112 + i) for i in range(12)},
    0x28: ("Enter", "Enter", 13),
    0x29: ("Escape", "Escape", 27),
    0x2A: ("Backspace", "Backspace", 8),
    0x2B: ("Tab", "Tab", 9),
    0x2C: (" ", "Space", 32),
    0x2D: ("-", "Minus", 189),
    0x2E: ("=", "Equal", 187),
    0x2F: ("[", "BracketLeft", 219),
    0x30: ("]", "BracketRight", 221),
    0x31: ("\\", "Backslash", 220),
    0x33: (";", "Semicolon", 186),
    0x34: ("'", "Quote", 222),
    0x35: ("`", "Backquote", 192),
    0x36: (",", "Comma", 188),
    0x37: (".", "Period", 190),
    0x38: ("/", "Slash", 191),
    0x49: ("Insert", "Insert", 45),
    0x4A: ("Home", "Home", 36),
    0x4B: ("PageUp", "PageUp", 33),
    0x4C: ("Delete", "Delete", 46),
    0x4D: ("End", "End", 35),
    0x4E: ("PageDown", "PageDown", 34),
    0x4F: ("ArrowRight", "ArrowRight", 39),
    0x50: ("ArrowLeft", "ArrowLeft", 37),
    0x51: ("ArrowDown", "ArrowDown", 40),
    0x52: ("ArrowUp", "ArrowUp", 38),
}
MOUSE_BUTTONS = ((1, "left"), (2, "right"), (4, "middle"))

# The mouse's cursor: the screencast shows none of its own.
CURSOR_JS = (
    "window.__relayCursor = (x, y) => {"
    " let c = document.getElementById('__relay_cursor');"
    " if (!c) { c = document.createElement('div'); c.id = '__relay_cursor';"
    " c.style.cssText = 'position:fixed;left:0;top:0;width:14px;height:14px;margin:-7px 0 0 -7px;"
    "border-radius:50%;background:#fff;border:2px solid #000;box-sizing:border-box;pointer-events:none;"
    "z-index:2147483647';"
    " document.documentElement.appendChild(c); }"
    " c.style.transform = `translate(${x}px, ${y}px)`; c.style.display = 'block';"
    " clearTimeout(window.__relayCursorHide);"
    f" window.__relayCursorHide = setTimeout(() => {{ c.style.display = 'none'; }}, {CURSOR_HIDE_MS}); }};"
)


def _cdp_modifiers(mods: int) -> int:
    """The panel's modifiers (1 shift, 2 ctrl, 4 alt, 8 gui) as CDP's (1 alt, 2 ctrl, 4 meta, 8 shift)."""
    return (1 if mods & 4 else 0) | (2 if mods & 2 else 0) | (4 if mods & 8 else 0) | (SHIFT if mods & 1 else 0)


UDISP_TYPE_PCM = 0x10  # width: channel count, height: rate; 16-bit little-endian, interleaved
SOUND_BINDING = "relaySound"
SOUND_BACKLOG_MAX = 256 * 1024  # bytes not yet sent to the panel; sound beyond that is dropped

# Started with a user gesture (Runtime.evaluate): the page captures its own tab's sound and hands it
# over in 16-bit blocks, base64, through the binding. Run again it replaces the running capture.
SOUND_JS = """
(async (rate, channels) => {
  if (window.__relaySound) window.__relaySound();
  const stream = await navigator.mediaDevices.getDisplayMedia({
    video: true, audio: {suppressLocalAudioPlayback: true}, preferCurrentTab: true, selfBrowserSurface: 'include'});
  stream.getVideoTracks().forEach((track) => track.stop());
  const tracks = stream.getAudioTracks();
  if (!tracks.length) return 'no audio track';
  const ctx = new AudioContext({sampleRate: rate});
  const source = ctx.createMediaStreamSource(new MediaStream(tracks));
  const node = ctx.createScriptProcessor(2048, channels, channels);
  node.onaudioprocess = (event) => {
    const input = event.inputBuffer;
    const data = [];
    for (let c = 0; c < channels; c++) data.push(input.getChannelData(c));
    const out = new Int16Array(input.length * channels);
    let loud = false;
    for (let i = 0, o = 0; i < input.length; i++) {
      for (let c = 0; c < channels; c++, o++) {
        const v = Math.max(-1, Math.min(1, data[c][i]));
        out[o] = v < 0 ? v * 32768 : v * 32767;
        if (out[o] !== 0) loud = true;
      }
    }
    if (!loud) return;
    const bytes = new Uint8Array(out.buffer);
    let text = '';
    for (let i = 0; i < bytes.length; i += 0x8000) text += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    window.__RELAY_BINDING__(btoa(text));
  };
  const sink = ctx.createGain();
  sink.gain.value = 0;
  source.connect(node);
  node.connect(sink);
  sink.connect(ctx.destination);
  window.__relaySound = () => {
    window.__relaySound = null;
    node.onaudioprocess = null;
    tracks.forEach((track) => track.stop());
    ctx.close();
  };
  return 'ok';
})(__RELAY_RATE__, __RELAY_CHANNELS__)
""".replace("__RELAY_BINDING__", SOUND_BINDING)


class PageCaster:
    """A page, its window of the pool's Chromium, and -- while attached -- its connection to the panel.
    What comes from elsewhere (the page's address and login, its color scheme, which keys close it,
    how long to hold them, how long the page stays when detached) comes from the methods below that
    the relay's Dashboard and the worker's own override."""

    def __init__(
        self,
        pool: BrowserPool,
        panel: Any,
        on_close: Callable[[], None],
        url: str | None = None,
        observer: Callable[[str, Any], None] | None = None,
        stats: Callable[[list[int]], None] | None = None,
        bindings: dict[str, Callable[[str], None]] | None = None,
        sound: bool = True,
    ) -> None:
        """on_close: two fingers held on the panel -- the dashboard is to close.
        url: another page than the panel's dashboard (the tests' pages). observer(kind, data): every
        input from the panel ("touch", "key", "text", "mouse") before the page gets it. stats: the
        panel's figures ('M'), asked for while attached. bindings: the page's calls by name."""
        self._pool = pool
        self.panel = panel
        self._on_close = on_close
        self._url_override = url
        self._observer = observer
        self._stats = stats
        self._bindings = bindings or {}
        self._capture_sound = sound
        self.max_quality = 90
        self.max_fps = 0
        self.back_navigates = True  # Back goes back in the page's history
        self.counters = {"frames": 0, "stills": 0, "encode_s": 0.0, "bytes": 0}
        self._hold: asyncio.TimerHandle | None = None  # two fingers down
        self._key_hold: asyncio.TimerHandle | None = None  # the close key down
        self._key_held: tuple[int, int, int, int] | None = None  # (action, page, usage, mods) of it
        self._inputs: asyncio.Queue[Callable[[], Awaitable[None]]] = asyncio.Queue()
        self._pointer = (0, 0)
        self._buttons = 0
        self._moved = False  # mouse motion waiting for the page
        self._page: Page | None = None
        self._keep: asyncio.TimerHandle | None = None  # the page closes then (detached meanwhile)
        self._size: tuple[int, int] | None = None
        self._link: PanelLink | None = None
        self._picture: Picture | None = None
        self._tasks: list[asyncio.Task] = []
        self._latest: bytes | None = None
        self._frame = asyncio.Event()
        self._pressed = False
        self._casting = False
        self._cast_quality = SCREENCAST_QUALITY
        self._attached = False
        self._lock = asyncio.Lock()  # one attach or detach at a time
        self._spawned: set[asyncio.Task] = set()
        self._sound_format: tuple[int, int] | None = None  # (rate, channels) being captured
        self._sound_restart: asyncio.Task | None = None
        self._refit: asyncio.Task | None = None
        self._sound_failed = False

    # --- what the owner says ---------------------------------------------------------------

    def url(self) -> str:
        return self._url_override or ""

    def token(self, url: str) -> str:
        """The Home Assistant access token for the page at url, "" unless it is Home Assistant's own."""
        return ""

    def scheme(self) -> str:
        """light, dark, or "" (the browser's own)."""
        return ""

    def close_actions(self) -> tuple[int, ...]:
        """The keys whose long press closes the page."""
        return (ACT_BACK,)

    def hold_s(self, kind: str) -> float:
        """How long the close key (HOLD_KEY) or two fingers (HOLD_TOUCH) are held to close it."""
        return DEFAULT_HOLD_S

    def keep_s(self) -> float:
        """How long the page stays once detached."""
        return 0.0

    def follow(self) -> None:
        """The page is open: follow what its scheme comes from."""

    def unfollow(self) -> None:
        """The page closed."""

    def spawn(self, coro: Awaitable[Any]) -> None:
        task = asyncio.get_running_loop().create_task(coro)
        self._spawned.add(task)
        task.add_done_callback(self._spawned.discard)

    async def run(self, func: Callable[..., Any], *args: Any) -> Any:
        """A blocking call off the event loop."""
        return await asyncio.get_running_loop().run_in_executor(None, func, *args)

    async def _ensure_browser(self, size: tuple[int, int]) -> None:
        if self._page is not None and self._size == size:
            return
        await self._close_page()
        url = self.url()
        page = await self._pool.new_page(*size, on_gone=self._browser_gone)
        try:
            await self._open(page, url)
        except BaseException:
            await self._pool.release(page)
            raise
        self._page = page
        self._size = size

    async def _open(self, page: Page, url: str) -> None:
        self.follow()  # first: the scheme may come from what it follows
        await self._apply_scheme(page)
        if token := self.token(url):
            # Where the frontend keeps its session (src/common/auth/token_storage.ts, "hassTokens"),
            # on Home Assistant's own origin only.
            origin = web_origin(url)
            tokens = {
                "access_token": token,
                "token_type": "Bearer",
                "expires_in": TOKEN_LIFETIME_S,
                "hassUrl": origin,
                "clientId": None,
                "expires": int(time.time() * 1000) + TOKEN_LIFETIME_S * 1000,
                "refresh_token": "",
            }
            await page.add_init_script(
                f"if (window.location.origin === {json.dumps(origin)}) "
                f"window.localStorage.setItem('hassTokens', {json.dumps(json.dumps(tokens))});"
            )
        page.on("Page.screencastFrame", self._on_frame)
        for name in (SOUND_BINDING, *self._bindings):
            await page.send("Runtime.addBinding", {"name": name})
        page.on("Runtime.bindingCalled", self._on_binding)
        await page.add_init_script(CURSOR_JS)
        try:
            await page.goto(url)
        except TimeoutError:
            # Still loading (a slow host): it goes on, and the screencast shows it once it is there.
            _LOGGER.debug("%s: the dashboard loads slowly", self.panel.name)
        await self._fit(page)
        # A new document (a link followed) ends the capture with the old one.
        page.on("Page.loadEventFired", self._on_load)

    async def _apply_scheme(self, page: Page) -> None:
        await page.send(
            "Emulation.setEmulatedMedia",
            {"features": [{"name": "prefers-color-scheme", "value": self.scheme()}]},
        )

    def scheme_changed(self) -> None:
        if self._page is not None:
            self.spawn(self._apply_scheme(self._page))

    def _browser_gone(self) -> None:
        # Chromium ended: the next attach starts it again.
        self.unfollow()
        self._page = None
        self._size = None
        self._casting = False
        self._sound_format = None
        if self._attached:
            _LOGGER.warning("%s: Chromium ended while it showed the dashboard", self.panel.name)
            self._ended(False)

    async def _close_page(self) -> None:
        self._cancel_keep()
        self.unfollow()
        page, self._page = self._page, None
        self._size = None
        self._casting = False
        self._sound_format = None
        if page is not None:
            await self._pool.release(page)

    def _cancel_keep(self) -> None:
        if self._keep is not None:
            self._keep.cancel()
            self._keep = None

    def _keep_page(self) -> None:
        """Detached: the page stays keep_s(), then closes."""
        self._cancel_keep()
        if self._page is None:
            return
        self._keep = asyncio.get_running_loop().call_later(max(0.0, self.keep_s()), lambda: self.spawn(self._expire()))

    async def _expire(self) -> None:
        async with self._lock:
            self._keep = None
            if not self._attached:
                await self._close_page()

    async def _fit(self, page: Page) -> None:
        if not await page.fit():
            _LOGGER.warning(
                "%s: Chromium does not show the page at %dx%d",
                self.panel.name,
                *page.size,
            )

    def _on_frame(self, params: dict) -> None:
        self.spawn(self._ack(params["sessionId"]))
        meta = params.get("metadata", {})
        if self._size is not None and (meta.get("deviceWidth"), meta.get("deviceHeight")) != self._size:
            # Not the panel's picture (the window around the page changed): fitted again, not scaled.
            if self._page is not None and (self._refit is None or self._refit.done()):
                self._refit = asyncio.get_running_loop().create_task(self._fit(self._page))
            return
        self._latest = base64.b64decode(params["data"])
        self.counters["frames"] += 1
        self._frame.set()

    async def _ack(self, session_id: int) -> None:
        if self._page is not None:
            try:
                await self._page.send("Page.screencastFrameAck", {"sessionId": session_id})
            except Exception:  # noqa: BLE001 -- the page went away
                pass

    def _wanted_quality(self) -> int:
        """Chromium's own JPEG goes to a panel that needs no turn: then it has the quality asked for."""
        return self.max_quality if self._picture is None or not self._picture.turns else SCREENCAST_QUALITY

    async def _cast(self, on: bool) -> None:
        if self._page is None or on == self._casting:
            return
        self._casting = on
        if on:
            width, height = self._size
            self._cast_quality = self._wanted_quality()
            await self._page.send(
                "Page.startScreencast",
                {
                    "format": "jpeg",
                    "quality": self._cast_quality,
                    "maxWidth": width,
                    "maxHeight": height,
                },
            )
        else:
            await self._page.send("Page.stopScreencast")

    async def _sound(self, on: bool) -> None:
        """Start (again, at the panel's present format) or stop capturing the page's sound."""
        page, link = self._page, self._link
        if page is None:
            return
        if not on or link is None:
            self._sound_format = None
            await page.send(
                "Runtime.evaluate",
                {"expression": "window.__relaySound && window.__relaySound()"},
            )
            return
        fmt = (link.stream_rate(), link.channels)
        if fmt[0] > 0xFFFF:  # the rate goes in a 16-bit header field
            self._sound_format = None
            return
        self._sound_format = fmt
        expression = SOUND_JS.replace("__RELAY_RATE__", str(fmt[0])).replace("__RELAY_CHANNELS__", str(fmt[1]))
        result = await page.send(
            "Runtime.evaluate",
            {
                "expression": expression,
                "awaitPromise": True,
                "userGesture": True,
                "returnByValue": True,
            },
        )
        if self._sound_format != fmt:
            return
        details = result.get("exceptionDetails")
        outcome = (details.get("exception") or {}).get("description", details.get("text")) if details else None
        outcome = outcome or result.get("result", {}).get("value")
        if outcome != "ok":
            self._sound_format = None
            if not self._sound_failed:
                self._sound_failed = True
                _LOGGER.warning(
                    "%s: the dashboard's sound is not captured: %s",
                    self.panel.name,
                    outcome,
                )

    def _on_load(self, _params: dict) -> None:
        if self._attached and self._sound_format is not None:
            self._restart_sound()

    def _restart_sound(self) -> None:
        if self._sound_restart is None or self._sound_restart.done():
            self._sound_restart = asyncio.get_running_loop().create_task(self._sound(True))

    def _on_binding(self, params: dict) -> None:
        if (handler := self._bindings.get(params.get("name"))) is not None:
            handler(params.get("payload", ""))
            return
        self._on_sound(params)

    async def evaluate(self, expression: str) -> None:
        """Run a script in the page (the tests' pages show what they are told)."""
        if self._page is not None:
            await self._page.send("Runtime.evaluate", {"expression": expression})

    def _on_sound(self, params: dict) -> None:
        link = self._link
        if params.get("name") != SOUND_BINDING or not self._attached or link is None or not link.shown:
            return
        if self._sound_format != (link.stream_rate(), link.channels):
            # The panel's speaker changed its rate (another output of its audio router).
            if self._sound_format is not None:
                self._restart_sound()
            return
        writer = link.writer
        if writer is None or writer.transport.get_write_buffer_size() > SOUND_BACKLOG_MAX:
            return
        pcm = base64.b64decode(params["payload"])
        writer.write(
            UDISP_HEADER.pack(0, UDISP_TYPE_PCM, 0, 0, 0, link.channels, self._sound_format[0], len(pcm) << 10) + pcm
        )

    async def attach(self) -> bool:
        """Connect to the panel and show the page. False: the panel takes no stills."""
        async with self._lock:
            return await self._attach()

    async def _attach(self) -> bool:
        if self._attached:
            return True
        self._cancel_keep()
        link = PanelLink(
            self.panel,
            self._ended,
            self._shown,
            self._touch,
            self._hidden,
            self._picture_changed,
            on_key=self._key,
            on_text=self._text,
            on_pointer=self._mouse,
            on_stats=self._stats,
        )
        await link.open()
        if not link.still:
            link.close()
            return False
        try:
            await self._ensure_browser(link.picture.upright)
        except BaseException:
            link.close()
            raise
        self._link = link
        self._picture = link.picture
        self._attached = True
        self._inputs = asyncio.Queue()
        self._pointer = (link.picture.upright[0] // 2, link.picture.upright[1] // 2)
        self._buttons = 0
        self._moved = False
        link.writer.write(UDISP_HEADER.pack(0, UDISP_TYPE_INPUT, 0, 1, 0, 0, 0, 0))
        if self._stats is not None:
            link.writer.write(UDISP_HEADER.pack(0, UDISP_TYPE_STATS, 0, 1, 0, 0, 0, 0))
        self._tasks = [
            asyncio.create_task(self._send_loop()),
            asyncio.create_task(self._heartbeat()),
            asyncio.create_task(self._input_loop()),
        ]
        await self._cast(True)
        if self._capture_sound:
            await self._sound(True)
        return True

    async def detach(self) -> None:
        async with self._lock:
            await self._detach()
            self._keep_page()

    async def _detach(self) -> None:
        self._attached = False
        self._end_hold()
        if self._key_hold is not None:
            self._key_hold.cancel()
        self._key_hold = None
        self._key_held = None
        for task in self._tasks:
            task.cancel()
        self._tasks = []
        try:
            await self._cast(False)
            await self._sound(False)
        except Exception:  # noqa: BLE001 -- the page went away
            self._casting = False
            self._sound_format = None
        if self._link is not None:
            self._link.close()
            self._link = None

    async def close(self) -> None:
        async with self._lock:
            await self._detach()
            await self._close_page()

    async def _send_loop(self) -> None:
        loop = asyncio.get_running_loop()
        last = 0.0
        try:
            while True:
                await self._frame.wait()
                self._frame.clear()
                if self._cast_quality != self._wanted_quality():
                    await self._restart_cast()
                    continue
                if self.max_fps > 0 and (wait := last + 1 / self.max_fps - loop.time()) > 0:
                    await asyncio.sleep(wait)  # the newest frame by then goes out
                frame, self._latest = self._latest, None
                if frame is None:
                    continue
                started = loop.time()
                still = await self.run(still_jpeg, frame, self._picture, self._link.still, self.max_quality, True)
                if still is None:
                    continue
                last = loop.time()
                self.counters["stills"] += 1
                self.counters["encode_s"] += last - started
                self.counters["bytes"] += len(still)
                header = UDISP_HEADER.pack(
                    0,
                    UDISP_TYPE_JPG,
                    0,
                    0,
                    0,
                    self._picture.width,
                    self._picture.height,
                    len(still) << 10,
                )
                self._link.writer.write(header + still)
                await self._link.writer.drain()
        except (ConnectionError, OSError, RelayError) as err:
            _LOGGER.debug("%s: the dashboard ended: %s", self.panel.name, err)
            self._ended(False)

    async def _heartbeat(self) -> None:
        try:
            while True:
                await asyncio.sleep(HEARTBEAT_S)
                self._link.writer.write(HEARTBEAT)
                await self._link.writer.drain()
        except (ConnectionError, OSError):
            self._ended(False)

    def _ended(self, tapped: bool) -> None:
        if self._attached:
            self.spawn(self.detach())

    def _shown(self) -> None:
        # Shown again (a file played, or the panel woke): a fresh screencast sends the whole page.
        self.spawn(self._restart_cast())

    async def _restart_cast(self) -> None:
        await self._cast(False)
        await self._cast(True)

    def _picture_changed(self) -> None:
        self.spawn(self._new_picture())

    async def _new_picture(self) -> None:
        """The panel wants another size: the page is opened again in it."""
        async with self._lock:
            if not self._attached or self._link is None:
                return
            try:
                await self._cast(False)
                self._picture = self._link.picture
                await self._ensure_browser(self._picture.upright)
                await self._cast(True)
                if self._capture_sound:
                    await self._sound(True)
            except (ConnectionError, OSError, RelayError) as err:
                _LOGGER.warning("%s: the dashboard in another size: %s", self.panel.name, err)
                self._ended(False)

    def _hidden(self) -> None:
        self.spawn(self._cast(False))

    def _touch(self, contacts: list[tuple[int, int, int]]) -> None:
        if self._observer is not None and self._picture is not None:
            self._observer("touch", [(i, *self._to_page(x, y)) for i, x, y in contacts])
        if len(contacts) >= 2:
            # The panel's own gesture, not the page's.
            if self._hold is None:
                self._hold = asyncio.get_running_loop().call_later(self.hold_s(HOLD_TOUCH), self._held)
            return
        self._end_hold()
        if self._page is None or self._picture is None:
            return
        self.spawn(self._replay(contacts))

    def _end_hold(self) -> None:
        if self._hold is not None:
            self._hold.cancel()
            self._hold = None

    def _held(self) -> None:
        self._hold = None
        if self._attached:
            self._on_close()

    # --- keys, characters and the mouse: in order, one at a time, through _input_loop ---

    def _key(
        self, action: int, page: int, usage: int, mods: int, pressed: bool, _codepoint: int = 0, _level3: bool = False
    ) -> None:
        if self._observer is not None:
            self._observer("key", (action, page, usage, mods, pressed))
        held = self._key_held
        if pressed:
            if held is None and action in self.close_actions():
                # Held long it closes the dashboard; let go before, it is the page's.
                self._key_held = (action, page, usage, mods)
                self._key_hold = asyncio.get_running_loop().call_later(self.hold_s(HOLD_KEY), self._key_long)
                return
            self._inputs.put_nowait(lambda: self._send_key(action, page, usage, mods, True))
            return
        if held is not None and held[1:3] == (page, usage):
            self._key_held = None
            if self._key_hold is not None:
                self._key_hold.cancel()
                self._key_hold = None
                self._inputs.put_nowait(lambda: self._send_key(held[0], page, usage, held[3], True))
                self._inputs.put_nowait(lambda: self._send_key(held[0], page, usage, held[3], False))
            return
        self._inputs.put_nowait(lambda: self._send_key(action, page, usage, mods, False))

    def _key_long(self) -> None:
        self._key_hold = None  # its release is swallowed: _key_held stays until then
        if self._attached:
            self._on_close()

    def _text(self, text: str) -> None:
        if self._observer is not None:
            self._observer("text", text)
        self._inputs.put_nowait(lambda: self._send_text(text))

    def _mouse(self, dx: int, dy: int, wheel: int, buttons: int) -> None:
        if self._observer is not None:
            self._observer("mouse", (dx, dy, wheel, buttons))
        if self._size is None:
            return
        width, height = self._size
        x, y = self._pointer
        self._pointer = (min(max(x + dx, 0), width - 1), min(max(y + dy, 0), height - 1))
        if (dx or dy) and not self._moved:
            self._moved = True
            self._inputs.put_nowait(self._send_move)
        if wheel:
            self._inputs.put_nowait(lambda: self._send_wheel(wheel))
        for bit, name in MOUSE_BUTTONS:
            if (buttons ^ self._buttons) & bit:
                down = bool(buttons & bit)
                mask = (self._buttons & ~bit) | (bit if down else 0)
                self._buttons = mask
                self._inputs.put_nowait(lambda name=name, down=down, mask=mask: self._send_button(name, down, mask))

    async def _input_loop(self) -> None:
        while True:
            send = await self._inputs.get()
            if self._page is None:
                continue
            try:
                await send()
            except Exception as err:  # noqa: BLE001 -- the page went away meanwhile
                _LOGGER.debug("Input to the dashboard of %s: %s", self.panel.name, err)

    async def _send_key(self, action: int, page: int, usage: int, mods: int, pressed: bool) -> None:
        if action == ACTION_OWN:
            return  # the panel ran it
        if action == ACT_BACK:
            if pressed and self.back_navigates:
                await self._page.send("Runtime.evaluate", {"expression": "history.back()"})
            return
        modifiers = _cdp_modifiers(mods)
        if action in ACTION_KEYS:
            key, code, vk = ACTION_KEYS[action]
            if action == ACT_PREV:
                modifiers |= SHIFT
        elif page == HID_KEYBOARD and usage in HID_KEYS:
            key, code, vk = HID_KEYS[usage]
        else:
            return
        event = {
            "type": "keyUp",
            "key": key,
            "code": code,
            "windowsVirtualKeyCode": vk,
            "nativeVirtualKeyCode": vk,
            "modifiers": modifiers,
        }
        if pressed:
            # Characters come as 'X'; only Enter's is part of its key (it activates what has focus).
            event["type"] = "keyDown" if key == "Enter" else "rawKeyDown"
            if key == "Enter":
                event["text"] = "\r"
        await self._page.send("Input.dispatchKeyEvent", event)

    async def _send_text(self, text: str) -> None:
        await self._page.send("Input.insertText", {"text": text})

    def _mouse_event(self, kind: str, button: str, mask: int, **extra: int) -> dict:
        x, y = self._pointer
        return {"type": kind, "x": x, "y": y, "button": button, "buttons": mask, **extra}

    async def _send_move(self) -> None:
        self._moved = False
        x, y = self._pointer
        button = next((name for bit, name in MOUSE_BUTTONS if self._buttons & bit), "none")
        await self._page.send("Input.dispatchMouseEvent", self._mouse_event("mouseMoved", button, self._buttons))
        await self._page.send("Runtime.evaluate", {"expression": f"window.__relayCursor && __relayCursor({x}, {y})"})
        await asyncio.sleep(POINTER_INTERVAL_S)

    async def _send_button(self, name: str, down: bool, mask: int) -> None:
        kind = "mousePressed" if down else "mouseReleased"
        await self._page.send("Input.dispatchMouseEvent", self._mouse_event(kind, name, mask, clickCount=1))

    async def _send_wheel(self, wheel: int) -> None:
        await self._page.send(
            "Input.dispatchMouseEvent",
            self._mouse_event("mouseWheel", "none", self._buttons, deltaX=0, deltaY=-wheel * WHEEL_STEP),
        )

    async def _replay(self, contacts: list[tuple[int, int, int]]) -> None:
        page = self._page
        if page is None:
            return
        if not contacts:
            if self._pressed:
                self._pressed = False
                await page.mouse_up()
            return
        x, y = self._to_page(contacts[0][1], contacts[0][2])
        await page.mouse_move(x, y)
        if not self._pressed:
            self._pressed = True
            await page.mouse_down()

    def _to_page(self, x: int, y: int) -> tuple[int, int]:
        """From the panel's picture (turned) back to the page (upright): the inverse of still_jpeg's turn."""
        upright_w, upright_h = self._picture.upright
        turns = self._picture.turns
        if turns == 1:
            return y, upright_h - 1 - x
        if turns == 2:
            return upright_w - 1 - x, upright_h - 1 - y
        if turns == 3:
            return upright_w - 1 - y, x
        return x, y
