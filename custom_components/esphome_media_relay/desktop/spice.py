"""The display channel of a panel's SPICE session: the panel holds the session (main, inputs, cursor,
sound and USB channels) and hands over its connection id; this channel joins it (spice-server ties
channels to a session by that id alone, reds_handle_other_links()) and draws into the desktop.

Wire layouts: spice-protocol (spice/protocol.h, spice/enums.h) and spice-common's spice.proto. The
client asks for no image compression (dcc_handle_preferred_compression()): bitmaps come plain, JPEG
where the server turns images into it, and video areas as MJPEG streams.
"""

from __future__ import annotations

import io
import logging
import struct

from .session import DesktopError, Session

_LOGGER = logging.getLogger(__name__)

SPICE_MAGIC = b"REDQ"
VERSION_MAJOR, VERSION_MINOR = 2, 2
PUBKEY_BYTES = 162
CHANNEL_DISPLAY = 2
COMMON_CAPS = (1 << 0) | (1 << 1) | (1 << 3)  # AUTH_SELECTION, AUTH_SPICE, MINI_HEADER
DISPLAY_CAPS = (1 << 0) | (1 << 6)  # SIZED_STREAM, PREF_COMPRESSION (no MULTI_CODEC: MJPEG streams only)
AUTH_SPICE = 1
LINK_ERRORS = {
    5: "the server takes TLS connections only",
    7: "wrong password",
    8: "not part of a session (bad connection id)",
    9: "no display channel",
}
IMAGE_COMPRESSION_OFF = 1

MSG_SET_ACK, MSG_PING, MSG_DISCONNECTING, MSG_NOTIFY, MSG_LIST = 3, 4, 6, 7, 8
MSGC_ACK_SYNC, MSGC_ACK, MSGC_PONG = 1, 2, 3
MSG_COPY_BITS = 104
MSG_STREAM_CREATE, MSG_STREAM_DATA, MSG_STREAM_CLIP, MSG_STREAM_DESTROY, MSG_STREAM_DESTROY_ALL = 122, 123, 124, 125, 126
MSG_DRAW_FILL, MSG_DRAW_COPY = 302, 304
MSG_DRAW_FIRST, MSG_DRAW_LAST = 302, 313
MSG_SURFACE_CREATE, MSG_SURFACE_DESTROY, MSG_STREAM_DATA_SIZED, MSG_DRAW_COMPOSITE = 314, 315, 316, 318
MSGC_DISPLAY_INIT, MSGC_DISPLAY_PREFERRED_COMPRESSION = 101, 103

CLIP_RECTS = 1
BRUSH_NONE, BRUSH_SOLID = 0, 1
ROPD_OP_PUT = 1 << 3
IMAGE_BITMAP, IMAGE_JPEG, IMAGE_JPEG_ALPHA = 0, 105, 108
BITMAP_FLAGS_PAL_FROM_CACHE, BITMAP_FLAGS_TOP_DOWN = 1 << 1, 1 << 2
# bitmap_fmt -> Pillow raw mode: 16BIT (0555), 24BIT, 32BIT (xRGB LE), RGBA (ARGB LE; a desktop is opaque).
BITMAP_MODES = {6: ("BGR;15", 2), 7: ("BGR", 3), 8: ("BGRX", 4), 9: ("BGRX", 4)}
STREAM_TOP_DOWN = 1 << 0
CODEC_MJPEG = 1
SURFACE_PRIMARY = 1 << 0
MAX_STREAMS = 64


def _rect(data: bytes, at: int) -> tuple[int, int, int, int]:
    """SpiceRect (top, left, bottom, right) as Pillow's box (left, top, right, bottom)."""
    top, left, bottom, right = struct.unpack_from("<iiii", data, at)
    return left, top, right, bottom


def _clip(data: bytes, at: int) -> tuple[list[tuple[int, int, int, int]] | None, int]:
    """A Clip at `at`: its rectangles (None: none, all shows), and where what follows it starts."""
    kind = data[at]
    if kind != CLIP_RECTS:
        return None, at + 1
    (count,) = struct.unpack_from("<I", data, at + 1)
    return [_rect(data, at + 5 + 16 * i) for i in range(count)], at + 5 + 16 * count


def _cut(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> tuple[int, int, int, int] | None:
    box = (max(a[0], b[0]), max(a[1], b[1]), min(a[2], b[2]), min(a[3], b[3]))
    return box if box[0] < box[2] and box[1] < box[3] else None


class SpiceDisplay(Session):
    """The display channel of the session with connection_id."""

    def __init__(self, host: str, port: int, password: str, connection_id: int) -> None:
        super().__init__(host, port, password)
        self.connection_id = connection_id
        self._mini = False
        self._serial = 0
        self._ack_window = 0
        self._ack_count = 0
        self._surface: int | None = None
        self._streams: dict[int, dict] = {}

    # --- the link (spice-gtk's spice_channel_send_link(), spice_channel_recv_link_msg()) ----------

    def connect(self) -> None:
        self._open()
        try:
            self._link()
        except (OSError, ConnectionError, struct.error) as err:
            self.close()
            raise DesktopError(str(err) or "the server closed the connection") from err
        except DesktopError:
            self.close()
            raise

    def _link(self) -> None:
        from cryptography.hazmat.primitives import hashes, serialization  # noqa: PLC0415
        from cryptography.hazmat.primitives.asymmetric import padding  # noqa: PLC0415

        mess = struct.pack("<IBBIII", self.connection_id, CHANNEL_DISPLAY, 0, 1, 1, 18) + struct.pack(
            "<II", COMMON_CAPS, DISPLAY_CAPS
        )
        self.send(SPICE_MAGIC + struct.pack("<III", VERSION_MAJOR, VERSION_MINOR, len(mess)) + mess)
        header = self.read(16)
        if header[:4] != SPICE_MAGIC or struct.unpack_from("<I", header, 4)[0] != VERSION_MAJOR:
            raise DesktopError("not a SPICE server (or another protocol version)")
        (size,) = struct.unpack_from("<I", header, 12)
        reply = self.read(size)
        (error,) = struct.unpack_from("<I", reply, 0)
        if error:
            raise DesktopError(LINK_ERRORS.get(error, f"link refused ({error})"))
        pubkey = reply[4 : 4 + PUBKEY_BYTES]
        num_common, _num_channel, caps_offset = struct.unpack_from("<III", reply, 4 + PUBKEY_BYTES)
        common = struct.unpack_from("<I", reply, caps_offset)[0] if num_common and caps_offset + 4 <= size else 0
        if common & COMMON_CAPS & 1:
            if not common & 2:
                raise DesktopError("the server takes no SPICE ticket (SASL only?)")
            self.send(struct.pack("<I", AUTH_SPICE))
        key = serialization.load_der_public_key(pubkey)
        ticket = key.encrypt(
            self.password.encode() + b"\0",
            padding.OAEP(mgf=padding.MGF1(hashes.SHA1()), algorithm=hashes.SHA1(), label=None),  # noqa: S303
        )
        self.send(ticket)
        (result,) = struct.unpack("<I", self.read(4))
        if result:
            raise DesktopError(LINK_ERRORS.get(result, f"login refused ({result})"))
        self._mini = bool(common & (1 << 3))
        # No image cache and no GLZ window: nothing comes from a cache (dcc_handle_init()).
        self._message(MSGC_DISPLAY_INIT, bytes([1]) + bytes(8) + bytes([1]) + bytes(4))
        self._message(MSGC_DISPLAY_PREFERRED_COMPRESSION, bytes([IMAGE_COMPRESSION_OFF]))
        # The primary surface comes first: its size is the desktop's.
        while self.image is None:
            self._one()

    def _message(self, kind: int, body: bytes) -> None:
        if self._mini:
            self.send(struct.pack("<HI", kind, len(body)) + body)
        else:
            self._serial += 1
            self.send(struct.pack("<QHII", self._serial, kind, len(body), 0) + body)

    # --- the server's messages -------------------------------------------------------------

    def loop(self) -> None:
        while True:
            self._one()

    def _one(self) -> None:
        if self._mini:
            kind, size = struct.unpack("<HI", self.read(6))
        else:
            _serial, kind, size, _sub = struct.unpack("<QHII", self.read(18))
        body = self.read(size)
        # Counted as it arrives (spice_channel_recv_msg()): a SET_ACK starts the count.
        if self._ack_count > 0:
            self._ack_count -= 1
            if self._ack_count == 0:
                self._ack_count = self._ack_window
                self._message(MSGC_ACK, b"")
        self._handle(kind, body)

    def _handle(self, kind: int, body: bytes) -> None:
        if kind == MSG_SET_ACK:
            generation, window = struct.unpack_from("<II", body)
            self._ack_window = self._ack_count = window
            self._message(MSGC_ACK_SYNC, struct.pack("<I", generation))
        elif kind == MSG_PING:
            self._message(MSGC_PONG, body[:12])
        elif kind == MSG_DISCONNECTING:
            raise DesktopError("the server disconnects")
        elif kind == MSG_LIST:
            (count,) = struct.unpack_from("<H", body)
            for i in range(count):
                (at,) = struct.unpack_from("<I", body, 2 + 4 * i)
                sub_kind, sub_size = struct.unpack_from("<HI", body, at)
                self._handle(sub_kind, body[at + 6 : at + 6 + sub_size])
        elif kind in (MSG_NOTIFY,):
            pass
        elif kind == MSG_SURFACE_CREATE:
            surface, width, height, _format, flags = struct.unpack_from("<IIIII", body)
            if flags & SURFACE_PRIMARY:
                self._surface = surface
                self._new_image(width, height)
                self.on_change()
        elif kind == MSG_SURFACE_DESTROY:
            if struct.unpack_from("<I", body)[0] == self._surface:
                self._surface = None
        elif kind == MSG_DRAW_FILL:
            self._changed(self._fill(body))
        elif kind == MSG_DRAW_COPY:
            self._changed(self._copy(body))
        elif kind == MSG_COPY_BITS:
            self._changed(self._copy_bits(body))
        elif kind == MSG_STREAM_CREATE:
            self._stream_create(body)
        elif kind in (MSG_STREAM_DATA, MSG_STREAM_DATA_SIZED):
            self._changed(self._stream_data(body, kind == MSG_STREAM_DATA_SIZED))
        elif kind == MSG_STREAM_CLIP:
            (stream_id,) = struct.unpack_from("<I", body)
            if (stream := self._streams.get(stream_id)) is not None:
                stream["clips"] = _clip(body, 4)[0]
        elif kind == MSG_STREAM_DESTROY:
            self._streams.pop(struct.unpack_from("<I", body)[0], None)
        elif kind == MSG_STREAM_DESTROY_ALL:
            self._streams.clear()
        elif MSG_DRAW_FIRST <= kind <= MSG_DRAW_LAST or kind == MSG_DRAW_COMPOSITE:
            self.warn_once(f"draw{kind}", "SPICE %s: drawing command %d is not drawn", self.host, kind)
        # Mode, marks, resets, cache and monitor messages: nothing to do here.

    def _changed(self, drawn: bool) -> None:
        if drawn:
            self.on_change()

    def _new_image(self, width: int, height: int) -> None:
        from PIL import Image  # noqa: PLC0415

        self.check_size(width, height)
        with self.lock:
            self.image = Image.new("RGB", (max(1, width), max(1, height)))

    def _base(self, body: bytes) -> tuple[tuple[int, int, int, int], list | None, int] | None:
        """DisplayBase: the box, the clip rectangles, where the drawing's data starts; None: another
        surface than the desktop."""
        (surface,) = struct.unpack_from("<I", body)
        if surface != self._surface or self.image is None:
            return None
        clips, at = _clip(body, 20)
        return _rect(body, 4), clips, at

    def _paste(self, part, box: tuple[int, int, int, int], clips: list | None, origin: tuple[int, int]) -> bool:
        """part (whose top left lands at origin) into the desktop, only inside box and the clips."""
        with self.lock:
            bounds = (0, 0, *self.image.size)
            for clip in clips if clips is not None else [box]:
                area = _cut(_cut(clip, box) or (0, 0, 0, 0), bounds)
                if area is None:
                    continue
                piece = part.crop((area[0] - origin[0], area[1] - origin[1], area[2] - origin[0], area[3] - origin[1]))
                self.image.paste(piece, area[:2])
        return True

    def _fill(self, body: bytes) -> bool:
        base = self._base(body)
        if base is None:
            return False
        box, clips, at = base
        brush = body[at]
        if brush != BRUSH_SOLID:
            if brush != BRUSH_NONE:
                self.warn_once("pattern", "SPICE %s: a pattern fill is not drawn", self.host)
            return False
        (colour,) = struct.unpack_from("<I", body, at + 1)
        (rop,) = struct.unpack_from("<H", body, at + 5)
        (mask,) = struct.unpack_from("<I", body, at + 7 + 9)
        if rop != ROPD_OP_PUT or mask:
            self.warn_once("fillrop", "SPICE %s: a masked or combined fill is not drawn", self.host)
            return False
        rgb = ((colour >> 16) & 0xFF, (colour >> 8) & 0xFF, colour & 0xFF)
        with self.lock:
            bounds = (0, 0, *self.image.size)
            for clip in clips if clips is not None else [box]:
                area = _cut(_cut(clip, box) or (0, 0, 0, 0), bounds)
                if area is not None:
                    self.image.paste(rgb, area)
        return True

    def _copy(self, body: bytes) -> bool:
        """DRAW_COPY: DisplayBase, then the image's offset, src_area, rop, scale mode, mask."""
        base = self._base(body)
        if base is None:
            return False
        box, clips, at = base
        image_at, = struct.unpack_from("<I", body, at)
        src = _rect(body, at + 4)
        (rop,) = struct.unpack_from("<H", body, at + 20)
        (mask,) = struct.unpack_from("<I", body, at + 32)
        if rop != ROPD_OP_PUT or mask:
            self.warn_once("copyrop", "SPICE %s: a masked or blended copy is not drawn", self.host)
            return False
        picture = self._image(body, image_at)
        if picture is None:
            return False
        if (box[2] - box[0], box[3] - box[1]) != (src[2] - src[0], src[3] - src[1]):
            # Scaled by the server's guest: fitted here (the relay fits pictures).
            from PIL import Image  # noqa: PLC0415

            self.check_size(abs(src[2] - src[0]), abs(src[3] - src[1]))
            self.check_size(abs(box[2] - box[0]), abs(box[3] - box[1]))
            picture = picture.crop(src).resize((box[2] - box[0], box[3] - box[1]), Image.Resampling.BILINEAR)
            return self._paste(picture, box, clips, box[:2])
        return self._paste(picture, box, clips, (box[0] - src[0], box[1] - src[1]))

    def _image(self, body: bytes, at: int):
        """The SpiceImage at offset at as a Pillow RGB image, None if not drawable here."""
        from PIL import Image  # noqa: PLC0415

        if not at or at + 18 > len(body):
            return None
        _id, kind, _flags, width, height = struct.unpack_from("<QBBII", body, at)
        if kind == IMAGE_JPEG or kind == IMAGE_JPEG_ALPHA:
            if kind == IMAGE_JPEG:
                (size,) = struct.unpack_from("<I", body, at + 18)
                data_at = at + 22
            else:
                (size,) = struct.unpack_from("<I", body, at + 19)  # the JPEG part; the alpha plane after it
                data_at = at + 27
            try:
                with Image.open(io.BytesIO(body[data_at : data_at + size])) as jpeg:
                    return jpeg.convert("RGB")
            except OSError:
                self.warn_once("jpeg", "SPICE %s: a JPEG image could not be read", self.host)
                return None
        if kind != IMAGE_BITMAP:
            self.warn_once(f"image{kind}", "SPICE %s: images of type %d are not drawn", self.host, kind)
            return None
        fmt, flags, x, y, stride = struct.unpack_from("<BBIII", body, at + 18)
        mode = BITMAP_MODES.get(fmt)
        if mode is None:
            self.warn_once(f"bitmap{fmt}", "SPICE %s: bitmaps of format %d are not drawn", self.host, fmt)
            return None
        data_at = at + 32 + (8 if flags & BITMAP_FLAGS_PAL_FROM_CACHE else 4)
        data = body[data_at : data_at + stride * y]
        if x != width or y != height or len(data) < stride * y or stride < x * mode[1]:
            return None
        orientation = 1 if flags & BITMAP_FLAGS_TOP_DOWN else -1
        return Image.frombytes("RGB", (x, y), data, "raw", mode[0], stride, orientation)

    def _copy_bits(self, body: bytes) -> bool:
        base = self._base(body)
        if base is None:
            return False
        box, clips, at = base
        src_x, src_y = struct.unpack_from("<ii", body, at)
        self.check_size(abs(box[2] - box[0]), abs(box[3] - box[1]))
        with self.lock:
            part = self.image.crop((src_x, src_y, src_x + box[2] - box[0], src_y + box[3] - box[1]))
        return self._paste(part, box, clips, box[:2])

    # --- MJPEG streams ---------------------------------------------------------------------

    def _stream_create(self, body: bytes) -> None:
        surface, stream_id, flags, codec = struct.unpack_from("<IIBB", body)
        if surface != self._surface or stream_id >= MAX_STREAMS:
            return
        if codec != CODEC_MJPEG:
            self.warn_once(f"codec{codec}", "SPICE %s: a stream in codec %d is not drawn", self.host, codec)
            return
        self._streams[stream_id] = {
            "top_down": bool(flags & STREAM_TOP_DOWN),
            "dest": _rect(body, 34),
            "clips": _clip(body, 50)[0],
        }

    def _stream_data(self, body: bytes, sized: bool) -> bool:
        from PIL import Image, ImageOps  # noqa: PLC0415

        (stream_id,) = struct.unpack_from("<I", body)
        stream = self._streams.get(stream_id)
        if stream is None:
            return False
        dest = stream["dest"]
        if sized:
            dest = _rect(body, 16)
            (size,) = struct.unpack_from("<I", body, 32)
            data_at = 36
        else:
            (size,) = struct.unpack_from("<I", body, 8)
            data_at = 12
        try:
            with Image.open(io.BytesIO(body[data_at : data_at + size])) as jpeg:
                picture = jpeg.convert("RGB")
        except OSError:
            self.warn_once("mjpeg", "SPICE %s: a stream picture could not be read", self.host)
            return False
        if not stream["top_down"]:
            picture = ImageOps.flip(picture)
        size_wanted = (dest[2] - dest[0], dest[3] - dest[1])
        if picture.size != size_wanted and size_wanted[0] > 0 and size_wanted[1] > 0:
            self.check_size(*size_wanted)
            picture = picture.resize(size_wanted, Image.Resampling.BILINEAR)
        return self._paste(picture, dest, stream["clips"], dest[:2])
