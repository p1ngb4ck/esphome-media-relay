"""A remote desktop on the panel: the session's desktop goes to it as whole baseline JPEG pictures of
its size, over its stream port like any udisp sender (relay_core/link.py), whenever the desktop changed.

The panel asked for it (panel_api.py, POST /desktop) and holds the panel meanwhile. A SPICE desktop
is shown as it is, from its top left and unturned (as the panel's own SPICE client did). A VNC server
is asked for a desktop of the panel's upright size, which is turned onto the panel as the dashboard is
(its touches, pointer and cursor with it). A SPICE session's inputs, cursor, sound and USB go between
the panel and the server directly; a VNC session's keys, mouse and touches come here and go to the
server, and its cursor goes to the panel, which draws it over the picture (udisp types below).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import io
import logging
import socket
from typing import TYPE_CHECKING

from ..relay_core.link import PanelLink, Picture
from ..relay_core.page import HOLD_KEY, HOLD_TOUCH, UDISP_TYPE_INPUT
from ..relay_core.udisp import HEARTBEAT, HEARTBEAT_S, JPEG_QUALITIES, UDISP_HEADER, UDISP_TYPE_JPG
from .browser_host import BrowserHost
from .keys import keysym
from .rfb import RfbSession
from .rfb_files import FileTransfer
from .session import Cursor, DesktopError, Session
from .spice import SpiceDisplay

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

    from ..dashboard import DashboardSettings
    from ..relay import Panel

_LOGGER = logging.getLogger(__name__)

KIND_VNC, KIND_SPICE = "vnc", "spice"
KIND_BROWSER = "browser"  # VNC too: the panel's Browser (browser_host.py), its server started here
# The panel draws the pointer over the picture: its shape (x, y: hot spot; width x height ARGB pixels
# as B, G, R, A bytes; width 0: hidden), and where it is (x, y).
UDISP_TYPE_CURSOR = 0x23
UDISP_TYPE_POINTER = 0x24
# rfbproto PointerEvent button-mask bits.
RFB_LEFT, RFB_MIDDLE, RFB_RIGHT, RFB_WHEEL_UP, RFB_WHEEL_DOWN = 1, 2, 4, 8, 16
# Unsent bytes the kernel holds at most before the socket counts as writable again (TCP_NOTSENT_LOWAT):
# the next picture is made once the last one is all but out, from the desktop as it is then.
UNSENT_MAX = 16384


# Pillow's ROTATE_* turn counter-clockwise; the panel's quarter turns are clockwise.
_TURNS = {1: "ROTATE_270", 2: "ROTATE_180", 3: "ROTATE_90"}


def desktop_jpeg(
    image, size: tuple[int, int], limit: int, max_quality: int, first_quality: int, turns: int = 0
) -> tuple[bytes, int] | None:
    """The desktop on a picture of `size` (from its top left, black where it is smaller), turned onto
    the panel by `turns`, as a baseline JPEG of at most `limit` bytes and `max_quality`, tried from
    `first_quality` down; with the quality it has."""
    from PIL import Image  # noqa: PLC0415

    if image.size != size:
        page = Image.new("RGB", size)
        page.paste(image.crop((0, 0, min(size[0], image.width), min(size[1], image.height))), (0, 0))
    else:
        page = image
    if turns in _TURNS:
        page = page.transpose(getattr(Image.Transpose, _TURNS[turns]))
    qualities = (max_quality, *(q for q in JPEG_QUALITIES if q < max_quality))
    for quality in (q for q in qualities if q <= first_quality):
        out = io.BytesIO()
        # 4:2:2: half the colour resolution only across, sharper coloured text than Pillow's 4:2:0.
        page.save(out, "JPEG", quality=quality, subsampling=1)
        if out.tell() <= limit:
            return out.getvalue(), quality
    return None


def _turned_cursor(cursor: Cursor, turns: int) -> Cursor:
    """The pointer's shape turned onto the panel, its hot spot with it."""
    from PIL import Image  # noqa: PLC0415

    shape = Image.frombytes("RGBA", (cursor.w, cursor.h), cursor.argb)  # B, G, R, A kept in place
    shape = shape.transpose(getattr(Image.Transpose, _TURNS[turns]))
    x, y = cursor.hot_x, cursor.hot_y
    hot = {1: (cursor.h - 1 - y, x), 2: (cursor.w - 1 - x, cursor.h - 1 - y), 3: (y, cursor.w - 1 - x)}[turns]
    return Cursor(shape.width, shape.height, *hot, shape.tobytes())


def _quality_above(quality: int, max_quality: int) -> int:
    """The quality step above (max_quality at most)."""
    qualities = (max_quality, *(q for q in JPEG_QUALITIES if q < max_quality))
    at = qualities.index(quality) if quality in qualities else 0
    return qualities[max(0, at - 1)]


class DesktopCaster:
    """One desktop session on one panel."""

    def __init__(
        self,
        hass: HomeAssistant,
        panel: Panel,
        settings: DashboardSettings,
        on_end: Callable[[DesktopCaster, str | None], None],
        browser: BrowserHost | None = None,
    ) -> None:
        """settings: the panel's close keys and holds (as its dashboard's). on_end(caster, reason): the
        session ended (reason None: on the panel or stopped). browser: the Browser's VNC server (kind
        KIND_BROWSER), started at the panel's size."""
        self._hass = hass
        self.panel = panel
        self._settings = settings
        self._on_end = on_end
        self._browser = browser
        self.kind = ""
        self.max_quality = panel.desktop_quality
        self.max_fps = panel.desktop_fps
        self._session: Session | None = None
        self._link: PanelLink | None = None
        self._picture: Picture | None = None
        self._cursor: Cursor | None = None  # the VNC pointer's shape, upright
        self._frame = asyncio.Event()
        self._tasks: list[asyncio.Task] = []
        self._ended = False
        # VNC inputs.
        self._pointer = (0, 0)
        self._buttons = 0  # the mouse's (rfb mask)
        self._touch_down = False
        self._down: dict[tuple[int, int], int] = {}  # keys down: their keysym
        self._key_held: tuple[int, int, int, int, bool] | None = None  # the close key down: as _key() had it
        self._key_hold: asyncio.TimerHandle | None = None
        self._finger_hold: asyncio.TimerHandle | None = None

    async def start(self, kind: str, host: str, port: int, password: str, connection_id: int) -> None:
        """Connected to the panel and the server, the first picture on its way (DesktopError if not)."""
        self.kind = kind
        vnc = kind != KIND_SPICE
        link = PanelLink(
            self.panel,
            self._link_ended,
            self._shown,
            on_touch=self._touch if vnc else self._ignore_touch,
            on_picture=self._picture_changed,
            on_key=self._key if vnc else None,
            on_pointer=self._mouse if vnc else None,
        )
        try:
            await link.open()
        except (OSError, TimeoutError) as err:
            raise DesktopError(f"{self.panel.name} not reached: {err}") from err
        if not link.still:
            link.close()
            raise DesktopError(f"{self.panel.name} takes no pictures from a sender")
        # No pictures wait anywhere: drain() returns once all is with the kernel, and the kernel takes
        # more only while little of it is unsent.
        link.writer.transport.set_write_buffer_limits(high=0)
        sock = link.writer.get_extra_info("socket")
        if sock is not None and hasattr(socket, "TCP_NOTSENT_LOWAT"):
            sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NOTSENT_LOWAT, UNSENT_MAX)
        picture = link.picture
        size = picture.upright if vnc else (picture.width, picture.height)
        if kind == KIND_BROWSER and self._browser is not None:
            try:
                host, port, password = await self._browser.ensure(size)
            except BaseException:
                link.close()
                raise
        session: Session = (
            RfbSession(host, port, password, size)
            if vnc
            else SpiceDisplay(host, port, password, connection_id)
        )
        try:
            await self._hass.async_add_executor_job(session.connect)
        except BaseException:
            link.close()
            raise
        loop = asyncio.get_running_loop()
        session.on_change = lambda: loop.call_soon_threadsafe(self._frame.set)
        session.on_cursor = lambda cursor: loop.call_soon_threadsafe(self._send_cursor, cursor)
        session.on_end = lambda reason: loop.call_soon_threadsafe(self._session_ended, reason)
        self._session, self._link, self._picture = session, link, picture
        width, height = session.image.size
        if (width, height) != size and not vnc:
            _LOGGER.warning(
                "%s: the desktop is %dx%d, the panel %dx%d: its top left shows", self.panel.name, width, height, *size
            )
        self._pointer = (min(width, size[0]) // 2, min(height, size[1]) // 2)
        if vnc:
            link.writer.write(UDISP_HEADER.pack(0, UDISP_TYPE_INPUT, 0, 1, 0, 0, 0, 0))
            self._send_pointer()
        session.start()
        self._tasks = [asyncio.create_task(self._send_loop()), asyncio.create_task(self._heartbeat())]
        self._frame.set()
        _LOGGER.info("%s: %s desktop of %s:%d", self.panel.name, kind.upper(), host, port)

    async def stop(self) -> None:
        self._end(None)

    @property
    def files(self) -> FileTransfer | None:
        """A VNC session's file transfer, if its server offers one (its calls block: run them off the loop)."""
        session = self._session
        if isinstance(session, RfbSession) and not self._ended and session.files.available:
            return session.files
        return None

    def _end(self, reason: str | None) -> None:
        if self._ended:
            return
        self._ended = True
        for handle in (self._key_hold, self._finger_hold):
            if handle is not None:
                handle.cancel()
        for task in self._tasks:
            if task is not asyncio.current_task():
                task.cancel()
        if self._session is not None:
            self._session.stop()
        if self._link is not None:
            self._link.close()
        self._on_end(self, reason)

    def _session_ended(self, reason: str | None) -> None:
        if reason:
            _LOGGER.warning("%s: the desktop ended: %s", self.panel.name, reason)
        self._end(reason)

    def _link_ended(self, _tapped: bool) -> None:
        self._end(None)

    def _shown(self) -> None:
        self._frame.set()

    def _picture_changed(self) -> None:
        if self._link is None:
            return
        self._picture = self._link.picture
        if self._session is not None:
            self._session.resize_to(*self._desktop_size(self._picture))
        if self._cursor is not None:
            self._send_cursor(self._cursor)
        self._send_pointer()
        self._frame.set()

    def _turns(self, picture: Picture) -> int:
        """The quarter turns onto the panel: a VNC desktop's (upright); a SPICE desktop is not turned."""
        return picture.turns if self.kind != KIND_SPICE else 0

    def _desktop_size(self, picture: Picture) -> tuple[int, int]:
        return picture.upright if self._turns(picture) else (picture.width, picture.height)

    def _to_panel(self, x: int, y: int) -> tuple[int, int]:
        """From the desktop (upright) onto the panel's picture: the turn of desktop_jpeg."""
        picture = self._picture
        if picture is None:
            return x, y
        upright_w, upright_h = picture.upright
        turns = self._turns(picture)
        if turns == 1:
            return upright_h - 1 - y, x
        if turns == 2:
            return upright_w - 1 - x, upright_h - 1 - y
        if turns == 3:
            return y, upright_w - 1 - x
        return x, y

    def _to_desktop(self, x: int, y: int) -> tuple[int, int]:
        """From the panel's picture back onto the desktop: the inverse of _to_panel."""
        picture = self._picture
        if picture is None:
            return x, y
        upright_w, upright_h = picture.upright
        turns = self._turns(picture)
        if turns == 1:
            return y, upright_h - 1 - x
        if turns == 2:
            return upright_w - 1 - x, upright_h - 1 - y
        if turns == 3:
            return upright_w - 1 - y, x
        return x, y

    # --- pictures --------------------------------------------------------------------------

    async def _send_loop(self) -> None:
        loop = asyncio.get_running_loop()
        last = 0.0
        quality = self.max_quality  # tried first
        try:
            while True:
                await self._frame.wait()
                self._frame.clear()
                if self.max_fps > 0 and (wait := last + 1 / self.max_fps - loop.time()) > 0:
                    await asyncio.sleep(wait)  # the desktop as it is by then goes out
                    self._frame.clear()
                link, picture, session = self._link, self._picture, self._session
                if link is None or not link.shown or session is None:
                    continue
                with session.lock:
                    image = session.image.copy()
                made = await self._hass.async_add_executor_job(
                    desktop_jpeg,
                    image,
                    self._desktop_size(picture),
                    link.still,
                    self.max_quality,
                    quality,
                    self._turns(picture),
                )
                size = (picture.width, picture.height)
                last = loop.time()
                if made is None:
                    quality = self.max_quality
                    continue
                still, fitted = made
                # Fitted at once: a step up next time; else from where it fitted.
                quality = _quality_above(fitted, self.max_quality) if fitted == quality else fitted
                link.writer.write(
                    UDISP_HEADER.pack(0, UDISP_TYPE_JPG, 0, 0, 0, size[0], size[1], len(still) << 10) + still
                )
                await link.writer.drain()
        except (ConnectionError, OSError):
            self._end(None)

    async def _heartbeat(self) -> None:
        try:
            while True:
                await asyncio.sleep(HEARTBEAT_S)
                if self._link is not None:
                    self._link.writer.write(HEARTBEAT)
                    await self._link.writer.drain()
        except (ConnectionError, OSError):
            self._end(None)

    # --- VNC: the cursor to the panel, its inputs to the server --------------------------------

    def _send_cursor(self, cursor: Cursor) -> None:
        self._cursor = cursor
        link = self._link
        if link is None or link.writer is None or self._ended:
            return
        turns = self._turns(self._picture) if self._picture is not None else 0
        if turns and cursor.w:
            cursor = _turned_cursor(cursor, turns)
        link.writer.write(
            UDISP_HEADER.pack(
                0, UDISP_TYPE_CURSOR, 0, cursor.hot_x, cursor.hot_y, cursor.w, cursor.h, len(cursor.argb) << 10
            )
            + cursor.argb
        )

    def _send_pointer(self) -> None:
        link = self._link
        if link is not None and link.writer is not None and not self._ended:
            link.writer.write(UDISP_HEADER.pack(0, UDISP_TYPE_POINTER, 0, *self._to_panel(*self._pointer), 0, 0, 0))

    def _ignore_touch(self, _contacts: list[tuple[int, int, int]]) -> None:
        """SPICE: the panel's touches go to the server from the panel itself."""

    def _move_to(self, x: int, y: int) -> None:
        session = self._session
        if session is None:
            return
        width, height = session.image.size
        self._pointer = (min(max(x, 0), width - 1), min(max(y, 0), height - 1))
        self._send_pointer()

    def _mask(self) -> int:
        return self._buttons | (RFB_LEFT if self._touch_down else 0)

    def _mouse(self, dx: int, dy: int, wheel: int, buttons: int) -> None:
        session = self._session
        if session is None:
            return
        x, y = self._pointer
        if dx or dy:
            self._move_to(x + dx, y + dy)
        self._buttons = (
            (RFB_LEFT if buttons & 1 else 0) | (RFB_RIGHT if buttons & 2 else 0) | (RFB_MIDDLE if buttons & 4 else 0)
        )
        session.pointer(*self._pointer, self._mask())
        bit = RFB_WHEEL_UP if wheel > 0 else RFB_WHEEL_DOWN
        for _ in range(abs(wheel)):
            session.pointer(*self._pointer, self._mask() | bit)
            session.pointer(*self._pointer, self._mask())

    def _touch(self, contacts: list[tuple[int, int, int]]) -> None:
        session = self._session
        if session is None:
            return
        if len(contacts) >= 2:
            # The panel's own gesture: held long it ends the desktop.
            if self._finger_hold is None:
                self._finger_hold = asyncio.get_running_loop().call_later(
                    self._settings.hold_s(HOLD_TOUCH), lambda: self._end(None)
                )
            if self._touch_down:
                self._touch_down = False
                session.pointer(*self._pointer, self._mask())
            return
        if self._finger_hold is not None:
            self._finger_hold.cancel()
            self._finger_hold = None
        if not contacts:
            if self._touch_down:
                self._touch_down = False
                session.pointer(*self._pointer, self._mask())
            return
        self._move_to(*self._to_desktop(contacts[0][1], contacts[0][2]))
        self._touch_down = True
        session.pointer(*self._pointer, self._mask())

    def _key(
        self, action: int, page: int, usage: int, mods: int, pressed: bool, codepoint: int = 0, level3: bool = False
    ) -> None:
        session = self._session
        if session is None:
            return
        held = self._key_held
        if pressed and held is None and action in self._settings.close_actions():
            # Held long it ends the desktop; let go before, it is the desktop's.
            self._key_held = (page, usage, mods, codepoint, level3)
            self._key_hold = asyncio.get_running_loop().call_later(self._settings.hold_s(HOLD_KEY), self._key_long)
            return
        if not pressed and held is not None and held[:2] == (page, usage):
            self._key_held = None
            if self._key_hold is not None:
                self._key_hold.cancel()
                self._key_hold = None
                if (sym := keysym(page, usage, *held[2:])) is not None:
                    session.key(sym, True)
                    session.key(sym, False)
            return
        if pressed:
            if (sym := keysym(page, usage, mods, codepoint, level3)) is not None:
                self._down[(page, usage)] = sym
                session.key(sym, True)
            return
        sym = self._down.pop((page, usage), None)
        if sym is not None:
            session.key(sym, False)

    def _key_long(self) -> None:
        self._key_hold = None  # its release is swallowed: _key_held stays until then
        self._end(None)
