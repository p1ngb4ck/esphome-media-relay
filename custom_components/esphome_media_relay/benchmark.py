"""Measure the direct (udisp) stream to a panel: what its connection and its JPEG decoder take.

Synthetic pictures at the panel's picture size (made upright, turned onto it as it wants) go to it as JPEG rectangles, as fast as it takes them
(or at a set rate) -- each frame whole, or split into a grid of tiles -- once for every grid and JPEG
quality asked for. The panel reports what arrived and what it drew once a second ('M', its
stream_statistics); each step's reports are summed up into one row.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
import io
from itertools import pairwise
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant

from .cover import UDISP_HEADER, UDISP_TYPE_JPG
from .link import PanelLink, Picture, RelayError

if TYPE_CHECKING:
    from .relay import Panel

_LOGGER = logging.getLogger(__name__)

UDISP_TYPE_STATS = 0x20
FRAMES_PER_CYCLE = 24
SETTLE_S = 1.2  # a step's first report also holds the step before
STEP_PAUSE_S = 0.5

# 'M' values, in order
MS, BYTES, RECTS, SKIPPED, WAIT_MS, DRAWN, DRAW_MS, SOUND_BYTES = range(8)


@dataclass
class Step:
    grid: int
    quality: int


def _page(width: int, height: int) -> Any:
    """Twice the panel wide: a dashboard-like page that scrolls through the frames."""
    from PIL import Image, ImageDraw  # noqa: PLC0415

    page_w = width * 2
    ramp = Image.linear_gradient("L")
    page = Image.merge(
        "RGB",
        (
            ramp.rotate(90).resize((page_w, height)),
            ramp.resize((page_w, height)),
            ramp.rotate(45, expand=True).resize((page_w, height)),
        ),
    )
    draw = ImageDraw.Draw(page)
    card_w, card_h, gap = max(width // 5, 32), max(height // 4, 32), 16
    for top in range(gap, height - card_h, card_h + gap):
        for left in range(gap, page_w - card_w, card_w + gap):
            shade = (left * 7 + top * 3) % 200
            draw.rounded_rectangle(
                (left, top, left + card_w, top + card_h), radius=12, fill=(30 + shade // 4, 34, 50 + shade // 2)
            )
            for line in range(4):
                draw.text(
                    (left + 10, top + 10 + line * 14), f"Sensor {left // 16}.{top // 16}.{line}", fill=(230, 230, 230)
                )
    return page


def _frames(picture: Picture, grid: int, quality: int) -> list[list[tuple[int, int, int, int, bytes]]]:
    """FRAMES_PER_CYCLE frames, each as its tiles (x, y, w, h, JPEG); tile edges on 16-pixel blocks."""
    from PIL import Image  # noqa: PLC0415

    width, height = picture.width, picture.height
    upright_w, upright_h = picture.upright
    page = _page(upright_w, upright_h)
    # Clockwise quarter turns onto the panel, as the stream's (relay.py).
    turn = {1: Image.Transpose.ROTATE_270, 2: Image.Transpose.ROTATE_180, 3: Image.Transpose.ROTATE_90}.get(
        picture.turns % 4
    )

    def edges(size: int) -> list[int]:
        cuts = {(size * i // grid + 15) // 16 * 16 for i in range(grid)}
        return sorted(cut for cut in cuts if cut < size) + [size]

    xs, ys = edges(width), edges(height)
    frames = []
    for index in range(FRAMES_PER_CYCLE):
        offset = upright_w * index // FRAMES_PER_CYCLE
        frame = page.crop((offset, 0, offset + upright_w, upright_h))
        if turn is not None:
            frame = frame.transpose(turn)
        tiles = []
        for top, bottom in pairwise(ys):
            for left, right in pairwise(xs):
                out = io.BytesIO()
                frame.crop((left, top, right, bottom)).save(out, "JPEG", quality=quality)
                tiles.append((left, top, right - left, bottom - top, out.getvalue()))
        frames.append(tiles)
    return frames


def _header(kind: int, x: int, y: int, w: int, h: int, size: int, frame_id: int = 0) -> bytes:
    return UDISP_HEADER.pack(0, kind, 0, x, y, w, h, (size << 10) | (frame_id & 0x3FF))


def _row(step: Step, frames: list, sent_frames: int, sent_s: float, reports: list[list[int]]) -> dict[str, Any]:
    tiles = step.grid * step.grid
    jpeg = sum(len(t[4]) for frame in frames for t in frame) / len(frames)
    row: dict[str, Any] = {
        "grid": f"{step.grid}x{step.grid}",
        "quality": step.quality,
        "jpeg_kb_per_frame": round(jpeg / 1024, 1),
        "sent_fps": round(sent_frames / sent_s, 1) if sent_s else 0.0,
    }
    ms = sum(r[MS] for r in reports)
    if not ms:
        row["note"] = "no figures from the panel (stream_statistics not built in?)"
        return row
    per_s = 1000 / ms
    drawn = sum(r[DRAWN] for r in reports)
    row.update(
        {
            "kbit_per_s": round(sum(r[BYTES] for r in reports) * 8 / 1024 * per_s),
            "rects_per_s": round(sum(r[RECTS] for r in reports) * per_s, 1),
            "drawn_fps": round(drawn / tiles * per_s, 1),
            "skipped_per_s": round(sum(r[SKIPPED] for r in reports) * per_s, 1),
            "buffer_wait_ms_per_s": round(sum(r[WAIT_MS] for r in reports) * per_s),
            "draw_ms_per_rect": round(sum(r[DRAW_MS] for r in reports) / drawn, 1) if drawn else None,
            "draw_ms_per_frame": round(sum(r[DRAW_MS] for r in reports) / drawn * tiles, 1) if drawn else None,
        }
    )
    return row


async def async_run_benchmark(
    hass: HomeAssistant, panel: Panel, grids: list[int], qualities: list[int], seconds: int, fps: int
) -> dict[str, Any]:
    reports: list[tuple[float, list[int]]] = []
    loop = asyncio.get_running_loop()
    ended = asyncio.Event()
    link = PanelLink(panel, lambda _tapped: ended.set(), on_stats=lambda values: reports.append((loop.time(), values)))
    await link.open()
    try:
        if not link.shown:
            raise RelayError(f"{panel.name} does not show a sender's picture now (a file plays, or it sleeps)")
        if not link.still:
            raise RelayError(f"{panel.name} takes no JPEG rectangles")
        picture = link.picture
        writer = link.writer
        writer.write(_header(UDISP_TYPE_STATS, 1, 0, 0, 0, 0))
        await writer.drain()
        rows = []
        for grid in grids:
            for quality in qualities:
                step = Step(grid, quality)
                frames = await hass.async_add_executor_job(_frames, picture, grid, quality)
                largest = max(len(t[4]) for frame in frames for t in frame)
                if largest > link.still:
                    rows.append(
                        {
                            "grid": f"{grid}x{grid}",
                            "quality": quality,
                            "note": f"a rectangle of {largest} bytes is over the panel's {link.still}",
                        }
                    )
                    continue
                start = loop.time()
                sent = 0
                while (now := loop.time()) - start < seconds and not ended.is_set():
                    tiles = frames[sent % len(frames)]
                    writer.write(
                        b"".join(_header(UDISP_TYPE_JPG, x, y, w, h, len(j), sent) + j for x, y, w, h, j in tiles)
                    )
                    await writer.drain()
                    sent += 1
                    if fps:
                        await asyncio.sleep(max(0.0, start + sent / fps - loop.time()))
                if ended.is_set():
                    raise RelayError(f"{panel.name} closed the connection")
                sent_s = now - start
                window = [values for at, values in reports if start + SETTLE_S <= at <= now]
                rows.append(_row(step, frames, sent, sent_s, window))
                await asyncio.sleep(STEP_PAUSE_S)
        writer.write(_header(UDISP_TYPE_STATS, 0, 0, 0, 0, 0))
        await writer.drain()
    finally:
        link.close()
    result = {
        "panel": panel.name,
        "picture": f"{picture.width}x{picture.height}",
        "seconds": seconds,
        "fps": fps,
        "steps": rows,
    }
    for row in rows:
        _LOGGER.info("Benchmark %s %s: %s", panel.name, result["picture"], row)
    return result
