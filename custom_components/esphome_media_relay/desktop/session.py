"""What the VNC and SPICE sessions share: their socket read on a thread of their own, and the desktop
they draw into, which the caster sends on (caster.py)."""

from __future__ import annotations

from collections.abc import Callable
import logging
import socket
import threading
from typing import Any

_LOGGER = logging.getLogger(__name__)

CONNECT_TIMEOUT_S = 5
HANDSHAKE_TIMEOUT_S = 15
# The largest desktop taken (8K), and the most a server may send in one piece.
PIXELS_MAX = 7680 * 4320
READ_MAX = PIXELS_MAX * 5


class DesktopError(Exception):
    """The server could not be reached, or refused the session."""


class Cursor:
    """The pointer's shape: w x h ARGB pixels (B, G, R, A bytes), its hot spot; w 0: hidden."""

    def __init__(self, w: int = 0, h: int = 0, hot_x: int = 0, hot_y: int = 0, argb: bytes = b"") -> None:
        self.w, self.h, self.hot_x, self.hot_y, self.argb = w, h, hot_x, hot_y, argb


class Session:
    """A connection to the server, read on its own thread once started; what it draws goes into
    `image` (a Pillow RGB image of the desktop's size) under `lock`, then on_change() runs (on that
    thread). on_end(reason) runs once when it ends (reason None: stopped here)."""

    def __init__(self, host: str, port: int, password: str) -> None:
        self.host = host
        self.port = port
        self.password = password
        self.lock = threading.Lock()
        self.image: Any = None
        self.on_change: Callable[[], None] = lambda: None
        self.on_cursor: Callable[[Cursor], None] = lambda _cursor: None
        self.on_end: Callable[[str | None], None] = lambda _reason: None
        self._sock: socket.socket | None = None
        self._file: Any = None
        self._send_lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._stopping = False
        self._warned: set[str] = set()

    # --- the socket ------------------------------------------------------------------------

    def _open(self) -> None:
        try:
            self._sock = socket.create_connection((self.host, self.port), CONNECT_TIMEOUT_S)
        except OSError as err:
            raise DesktopError(f"{self.host}:{self.port} not reached: {err}") from err
        self._sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self._sock.settimeout(HANDSHAKE_TIMEOUT_S)
        self._file = self._sock.makefile("rb")

    def check_size(self, width: int, height: int) -> None:
        if width * height > PIXELS_MAX:
            raise DesktopError(f"a picture of {width}x{height} is larger than is taken here")

    def read(self, n: int) -> bytes:
        if n > READ_MAX:
            raise DesktopError(f"the server sends {n} bytes in one piece, more than is taken here")
        data = self._file.read(n) if n else b""
        if len(data) != n:
            raise ConnectionError("the server closed the connection")
        return data

    def send(self, data: bytes) -> None:
        sock = self._sock
        if sock is None:
            return
        with self._send_lock:
            sock.sendall(data)

    def send_quietly(self, data: bytes) -> None:
        """From the event loop (inputs): a gone connection ends the session on its own thread."""
        try:
            self.send(data)
        except OSError:
            pass

    def warn_once(self, key: str, message: str, *args: object) -> None:
        if key not in self._warned:
            self._warned.add(key)
            _LOGGER.warning(message, *args)

    # --- the session -----------------------------------------------------------------------

    def connect(self) -> None:
        """Blocking: connected and logged in, the desktop's size known (DesktopError if not)."""
        raise NotImplementedError

    def loop(self) -> None:
        """Blocking: the server's messages until the connection ends."""
        raise NotImplementedError

    def start(self) -> None:
        self._sock.settimeout(None)
        self._thread = threading.Thread(target=self._run, name=f"esphome_media_relay desktop {self.host}", daemon=True)
        self._thread.start()

    def _run(self) -> None:
        reason: str | None = None
        try:
            self.loop()
        except Exception as err:  # noqa: BLE001 -- whatever a server sent: the session ends
            reason = str(err) or type(err).__name__
        finally:
            self.close()
        self.on_end(None if self._stopping else reason)

    def stop(self) -> None:
        self._stopping = True
        self.close()

    def close(self) -> None:
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            sock.close()

    # --- inputs from the panel (VNC; a SPICE session's go from the panel to the server) --------

    def key(self, keysym: int, down: bool) -> None:
        """A key, as an X keysym."""

    def pointer(self, x: int, y: int, buttons: int) -> None:
        """The pointer at x, y on the desktop, its buttons (bit 0 left, 1 middle, 2 right, 3/4 wheel)."""

    def resize_to(self, w: int, h: int) -> None:
        """Ask the server for a desktop of this size, where it can."""
