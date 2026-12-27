"""A VNC (RFB) client: the server's framebuffer into the desktop, the panel's keys and pointer to it.

As rfbproto.rst (github.com/rfbproto/rfbproto) has it: versions 3.3, 3.7 and 3.8, security None and
VNC Authentication, pixels as 32-bit little-endian true colour (B, G, R, X in memory), the encodings
Tight (zlib streams kept over the session; JPEG, fill, copy / palette / gradient filters), CopyRect and
Raw, and the pseudo-encodings Cursor, DesktopSize, ExtendedDesktopSize (SetDesktopSize to the panel's
size, once) and LastRect.
"""

from __future__ import annotations

import io
import logging
import struct
import zlib

from .des import vnc_response
from .rfb_files import TIGHT, TIGHT_CLIENT_CAPS, ULTRA, FileTransfer
from .session import Cursor, DesktopError, Session

_LOGGER = logging.getLogger(__name__)

SEC_NONE, SEC_VNC, SEC_TIGHT = 1, 2, 16
TIGHT_VENDOR = b"TGHT"
ENC_RAW, ENC_COPYRECT, ENC_TIGHT = 0, 1, 7
ENC_JPEG_QUALITY_HIGH = -23  # -32 lowest ... -23 highest: the relay encodes the panel's picture anew
ENC_COMPRESS_LOW = -255  # -256 ... -247: little zlib work on the server
ENC_CURSOR = -239
ENC_DESKTOP_SIZE = -223
ENC_LAST_RECT = -224
ENC_EXTENDED_DESKTOP_SIZE = -308
ENCODINGS = (
    ENC_TIGHT,
    ENC_COPYRECT,
    ENC_RAW,
    ENC_JPEG_QUALITY_HIGH,
    ENC_COMPRESS_LOW,
    ENC_CURSOR,
    ENC_EXTENDED_DESKTOP_SIZE,
    ENC_DESKTOP_SIZE,
    ENC_LAST_RECT,
)
MSG_UPDATE, MSG_COLOUR_MAP, MSG_BELL, MSG_CUT_TEXT = 0, 1, 2, 3
# 32 bpp, depth 24, little-endian, true colour, 255 each, red 16 green 8 blue 0.
PIXEL_FORMAT = struct.pack(">BBBBHHHBBBxxx", 32, 24, 0, 1, 255, 255, 255, 16, 8, 0)
TIGHT_FILL, TIGHT_JPEG = 0x08, 0x09
TIGHT_EXPLICIT_FILTER = 0x04
FILTER_COPY, FILTER_PALETTE, FILTER_GRADIENT = 0, 1, 2
TIGHT_MIN_TO_COMPRESS = 12
RESIZE_STATUS = {1: "prohibited", 2: "out of resources", 3: "invalid screen layout", 4: "forwarded"}
CURSOR_MAX = 64  # the panel draws cursors up to 64x64


class RfbSession(Session):
    """One VNC connection."""

    def __init__(self, host: str, port: int, password: str, wanted: tuple[int, int]) -> None:
        super().__init__(host, port, password)
        self.wanted = wanted
        self.files = FileTransfer(self)
        self._tight_security = False
        self.name = ""
        self._zlib: list = [None, None, None, None]
        self._screens: bytes | None = None  # the server's screen layout (ExtendedDesktopSize)
        self._resize_asked = False
        self._full_next = False

    # --- connecting ------------------------------------------------------------------------

    def connect(self) -> None:
        self._open()
        try:
            self._handshake()
        except (OSError, ConnectionError) as err:
            self.close()
            raise DesktopError(str(err) or "the server closed the connection") from err
        except DesktopError:
            self.close()
            raise

    def _reason(self) -> str:
        (length,) = struct.unpack(">I", self.read(4))
        return self.read(min(length, 4096)).decode("latin-1", "replace")

    def _handshake(self) -> None:
        greeting = self.read(12)
        if not greeting.startswith(b"RFB ") or greeting[7:8] != b".":
            raise DesktopError("not a VNC server")
        try:
            major, minor = int(greeting[4:7]), int(greeting[8:11])
        except ValueError as err:
            raise DesktopError("not a VNC server") from err
        version = 8 if (major, minor) >= (3, 8) else 7 if (major, minor) == (3, 7) else 3
        if (major, minor) == (3, 6):
            self.files.mode = ULTRA  # x11vnc -ultrafilexfer
        self.send(b"RFB 003.%03d\n" % version)
        if version >= 7:
            (count,) = self.read(1)
            if count == 0:
                raise DesktopError(f"refused: {self._reason()}")
            types = self.read(count)
            if SEC_TIGHT in types:
                security = SEC_TIGHT  # its capabilities tell whether it offers file transfer
            elif SEC_VNC in types and (self.password or SEC_NONE not in types):
                security = SEC_VNC
            elif SEC_NONE in types:
                security = SEC_NONE
            else:
                raise DesktopError(f"no security type supported here (the server offers {list(types)})")
            self.send(bytes([security]))
        else:
            (security,) = struct.unpack(">I", self.read(4))
            if security == 0:
                raise DesktopError(f"refused: {self._reason()}")
            if security not in (SEC_NONE, SEC_VNC):
                raise DesktopError(f"security type {security} is not supported here")
        if security == SEC_TIGHT:
            security = self._tight_security_type()
        if security == SEC_VNC:
            self.send(vnc_response(self.password, self.read(16)))
        if security == SEC_VNC or version == 8:
            (result,) = struct.unpack(">I", self.read(4))
            if result != 0:
                why = self._reason() if version == 8 else ""
                raise DesktopError(f"login refused{': ' + why if why else ''}")
        self.send(b"\x01")  # shared: other viewers stay
        width, height = struct.unpack(">HH", self.read(4))
        self.read(16)  # the server's pixel format: ours is set next
        (length,) = struct.unpack(">I", self.read(4))
        self.name = self.read(length).decode("utf-8", "replace")
        if self._tight_security:
            self._tight_interaction_caps()
        self._new_image(width, height)
        self.send(b"\x00\x00\x00\x00" + PIXEL_FORMAT)
        self.send(struct.pack(">BxH", 2, len(ENCODINGS)) + b"".join(struct.pack(">i", e) for e in ENCODINGS))
        self._request(incremental=False)
        _LOGGER.debug("VNC %s:%d: %s, %dx%d", self.host, self.port, self.name, width, height)

    def _tight_security_type(self) -> int:
        """The Tight security type's tunneling and authentication capabilities (libvncserver's
        rfbtightserver.c): no tunnel, VNC authentication or none; the authentication chosen."""
        self._tight_security = True
        (tunnels,) = struct.unpack(">I", self.read(4))
        if tunnels:
            self.read(16 * tunnels)
            self.send(struct.pack(">I", 0))  # NOTUNNEL
        (auths,) = struct.unpack(">I", self.read(4))
        codes = [struct.unpack(">I", self.read(16)[:4])[0] for _ in range(auths)]
        if not codes:
            return SEC_NONE
        if SEC_VNC in codes:
            self.send(struct.pack(">I", SEC_VNC))
            return SEC_VNC
        if SEC_NONE in codes:
            self.send(struct.pack(">I", SEC_NONE))
            return SEC_NONE
        raise DesktopError(f"no Tight authentication supported here (the server offers {codes})")

    def _tight_interaction_caps(self) -> None:
        """After ServerInit: the server's and client's message types and encodings; the file transfer's
        client messages among them mean it is offered."""
        server_types, client_types, encodings = struct.unpack(">HHHxx", self.read(8))
        self.read(16 * server_types)
        offered = set()
        for _ in range(client_types):
            cap = self.read(16)
            if cap[4:8] == TIGHT_VENDOR:
                offered.add(struct.unpack(">I", cap[:4])[0])
        self.read(16 * encodings)
        if all(code in offered for code in TIGHT_CLIENT_CAPS):
            self.files.mode = TIGHT

    def _new_image(self, width: int, height: int) -> None:
        from PIL import Image  # noqa: PLC0415

        self.check_size(width, height)
        with self.lock:
            self.image = Image.new("RGB", (max(1, width), max(1, height)))

    def _request(self, incremental: bool) -> None:
        width, height = self.image.size
        self.send(struct.pack(">BBHHHH", 3, 1 if incremental else 0, 0, 0, width, height))

    # --- the server's messages -------------------------------------------------------------

    def loop(self) -> None:
        while True:
            (kind,) = self.read(1)
            if kind == MSG_UPDATE:
                self._update()
            elif kind == MSG_COLOUR_MAP:
                _first, count = struct.unpack(">xHH", self.read(5))
                self.read(6 * count)
            elif kind == MSG_BELL:
                pass
            elif kind == MSG_CUT_TEXT:
                (length,) = struct.unpack(">xxxI", self.read(7))
                self.read(length)
            elif self.files.handles(kind):
                self.files.message(kind)
            else:
                raise DesktopError(f"unknown server message {kind}")

    def _update(self) -> None:
        (count,) = struct.unpack(">xH", self.read(3))
        drawn = False
        for _ in range(count):
            x, y, w, h, encoding = struct.unpack(">HHHHi", self.read(12))
            if encoding == ENC_LAST_RECT:
                break
            drawn |= self._rect(x, y, w, h, encoding)
        if drawn:
            self.on_change()
        full, self._full_next = self._full_next, False
        self._request(incremental=not full)

    def _rect(self, x: int, y: int, w: int, h: int, encoding: int) -> bool:
        """One rectangle; whether it drew."""
        self.check_size(w, h)
        if encoding == ENC_RAW:
            data = self.read(w * h * 4)
            self._paste_raw(data, x, y, w, h, "BGRX")
            return True
        if encoding == ENC_COPYRECT:
            src_x, src_y = struct.unpack(">HH", self.read(4))
            with self.lock:
                part = self.image.crop((src_x, src_y, src_x + w, src_y + h))
                self.image.paste(part, (x, y))
            return True
        if encoding == ENC_TIGHT:
            return self._tight(x, y, w, h)
        if encoding == ENC_CURSOR:
            self._cursor(x, y, w, h)
            return False
        if encoding == ENC_DESKTOP_SIZE:
            self._new_image(w, h)
            self._full_next = True
            return True
        if encoding == ENC_EXTENDED_DESKTOP_SIZE:
            (screens,) = struct.unpack(">Bxxx", self.read(4))
            self._screens = self.read(16 * screens)
            if x == 1 and y != 0:
                _LOGGER.warning(
                    "VNC %s: the desktop was not made %dx%d (%s): the panel shows its top left",
                    self.host,
                    *self.wanted,
                    RESIZE_STATUS.get(y, y),
                )
            if (w, h) != self.image.size:
                self._new_image(w, h)
            self._ask_resize()
            return True
        raise DesktopError(f"rectangle in encoding {encoding}, which was not asked for")

    def _paste_raw(self, data: bytes, x: int, y: int, w: int, h: int, mode: str) -> None:
        from PIL import Image  # noqa: PLC0415

        part = Image.frombytes("RGB", (w, h), data, "raw", mode)
        with self.lock:
            self.image.paste(part, (x, y))

    def _ask_resize(self) -> None:
        """SetDesktopSize to the panel's picture, once (the server takes ExtendedDesktopSize)."""
        if self._resize_asked or self.image.size == self.wanted:
            return
        self._resize_asked = True
        width, height = self.wanted
        screen_id, flags = (struct.unpack(">I", self._screens[:4])[0], struct.unpack(">I", self._screens[12:16])[0]) if (
            self._screens and len(self._screens) >= 16
        ) else (0, 0)
        self.send(
            struct.pack(">BxHHBx", 251, width, height, 1) + struct.pack(">IHHHHI", screen_id, 0, 0, width, height, flags)
        )

    def resize_to(self, w: int, h: int) -> None:
        self.wanted = (w, h)
        self._resize_asked = False
        if self._screens is not None:
            self._ask_resize()

    # --- Tight -----------------------------------------------------------------------------

    def _compact_length(self) -> int:
        length, shift = 0, 0
        for i in range(3):
            (byte,) = self.read(1)
            length |= (byte & (0x7F if i < 2 else 0xFF)) << shift
            shift += 7
            if i == 2 or not byte & 0x80:
                break
        return length

    def _tight(self, x: int, y: int, w: int, h: int) -> bool:
        from PIL import Image  # noqa: PLC0415

        (control,) = self.read(1)
        for stream in range(4):
            if control & (1 << stream):
                self._zlib[stream] = None
        control >>= 4
        if control == TIGHT_FILL:
            red, green, blue = self.read(3)
            with self.lock:
                self.image.paste((red, green, blue), (x, y, x + w, y + h))
            return True
        if control == TIGHT_JPEG:
            data = self.read(self._compact_length())
            try:
                with Image.open(io.BytesIO(data)) as picture:
                    part = picture.convert("RGB")
            except OSError:
                self.warn_once("jpeg", "VNC %s: a JPEG rectangle could not be read", self.host)
                return False
            with self.lock:
                self.image.paste(part, (x, y))
            return True
        if control > TIGHT_JPEG:
            raise DesktopError(f"Tight subencoding {control:#x}, which was not asked for")
        filter_id = self.read(1)[0] if control & TIGHT_EXPLICIT_FILTER else FILTER_COPY
        palette = b""
        bits = 24
        if filter_id == FILTER_PALETTE:
            colours = self.read(1)[0] + 1
            palette = self.read(colours * 3)
            bits = 1 if colours == 2 else 8
        elif filter_id not in (FILTER_COPY, FILTER_GRADIENT):
            raise DesktopError(f"Tight filter {filter_id}")
        size = ((w * bits + 7) // 8) * h
        if size < TIGHT_MIN_TO_COMPRESS:
            data = self.read(size)
        else:
            compressed = self.read(self._compact_length())
            stream = control & 0x03
            if self._zlib[stream] is None:
                self._zlib[stream] = zlib.decompressobj()
            try:
                data = self._zlib[stream].decompress(compressed, size + 1)
            except zlib.error as err:
                raise DesktopError(f"Tight zlib stream {stream}: {err}") from err
            if len(data) != size:
                raise DesktopError(f"Tight data of {len(data)} bytes, {size} expected")
        if filter_id == FILTER_PALETTE:
            if bits == 1:
                indexes = Image.frombytes("1", (w, h), data).convert("L").point(lambda v: 1 if v else 0)
                part = Image.frombytes("P", (w, h), indexes.tobytes())
            else:
                part = Image.frombytes("P", (w, h), data)
            part.putpalette(palette.ljust(768, b"\0"))
            part = part.convert("RGB")
        elif filter_id == FILTER_GRADIENT:
            part = Image.frombytes("RGB", (w, h), _ungradient(data, w, h))
        else:
            part = Image.frombytes("RGB", (w, h), data)
        with self.lock:
            self.image.paste(part, (x, y))
        return True

    # --- the cursor ------------------------------------------------------------------------

    def _cursor(self, hot_x: int, hot_y: int, w: int, h: int) -> None:
        pixels = self.read(w * h * 4)
        row = (w + 7) // 8
        mask = self.read(row * h)
        if w == 0 or h == 0:
            self.on_cursor(Cursor())
            return
        cw, ch = min(w, CURSOR_MAX), min(h, CURSOR_MAX)
        out = bytearray(cw * ch * 4)
        for cy in range(ch):
            for cx in range(cw):
                src = (cy * w + cx) * 4
                dst = (cy * cw + cx) * 4
                if mask[cy * row + cx // 8] & (0x80 >> (cx % 8)):  # else all 0: see-through
                    out[dst : dst + 3] = pixels[src : src + 3]  # B, G, R
                    out[dst + 3] = 0xFF
        self.on_cursor(Cursor(cw, ch, min(hot_x, cw - 1), min(hot_y, ch - 1), bytes(out)))

    # --- inputs ----------------------------------------------------------------------------

    def key(self, keysym: int, down: bool) -> None:
        self.send_quietly(struct.pack(">BBxxI", 4, 1 if down else 0, keysym))

    def pointer(self, x: int, y: int, buttons: int) -> None:
        self.send_quietly(struct.pack(">BBHH", 5, buttons, x, y))


def _ungradient(data: bytes, w: int, h: int) -> bytes:
    """GradientFilter undone: each component predicted from left, up and up-left (clamped), plus the
    difference sent (rfbproto: Tight, GradientFilter)."""
    out = bytearray(len(data))
    stride = w * 3
    for y in range(h):
        row = y * stride
        up = row - stride
        for i in range(stride):
            left = out[row + i - 3] if i >= 3 else 0
            above = out[up + i] if y else 0
            corner = out[up + i - 3] if y and i >= 3 else 0
            predicted = left + above - corner
            predicted = 0 if predicted < 0 else 255 if predicted > 255 else predicted
            out[row + i] = (predicted + data[row + i]) & 0xFF
    return bytes(out)
