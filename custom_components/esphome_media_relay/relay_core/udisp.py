"""The udisp stream a sender feeds a panel with: its header, and a picture as one JPEG still."""

from __future__ import annotations

import io
import struct

from .link import Picture

UDISP_TYPE_JPG = 3
UDISP_HEADER = struct.Struct("<HBBHHHHI")  # crc16, type, cmd, x, y, width, height, frame_id:10 | size:22
HEARTBEAT = bytes(UDISP_HEADER.size)  # type 0, nothing follows
HEARTBEAT_S = 10  # the panel drops a sender silent for 30 s
JPEG_QUALITIES = (90, 80, 70, 60, 50, 40)


def still_jpeg(
    data: bytes, picture: Picture, limit: int, max_quality: int = JPEG_QUALITIES[0], as_is: bool = False
) -> bytes | None:
    """The picture fitted onto the panel on black, turned onto it, as a baseline JPEG of at most
    `limit` bytes and `max_quality` (the panel's hardware decoder reads baseline JPEG). as_is: data is
    such a JPEG already; one of the panel's size that is not to be turned goes to it unchanged."""
    from PIL import Image, ImageOps, UnidentifiedImageError  # noqa: PLC0415

    try:
        with Image.open(io.BytesIO(data)) as source:
            if as_is and not picture.turns and source.size == picture.upright and len(data) <= limit:
                return data
            image = source.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError):
        return None
    size = picture.upright
    image = ImageOps.contain(image, size, Image.Resampling.LANCZOS)
    page = Image.new("RGB", size)
    page.paste(image, ((size[0] - image.width) // 2, (size[1] - image.height) // 2))
    turn = {1: Image.Transpose.ROTATE_270, 2: Image.Transpose.ROTATE_180, 3: Image.Transpose.ROTATE_90}
    if picture.turns in turn:  # Pillow's ROTATE_* turn counter-clockwise
        page = page.transpose(turn[picture.turns])
    for quality in (max_quality, *(q for q in JPEG_QUALITIES if q < max_quality)):
        out = io.BytesIO()
        page.save(out, "JPEG", quality=quality)
        if out.tell() <= limit:
            return out.getvalue()
    return None
