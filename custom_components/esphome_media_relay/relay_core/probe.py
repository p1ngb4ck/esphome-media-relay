"""Measurements that decide what the worker takes over: the network to a panel (round trips and
what it takes), and how fast ffmpeg encodes a panel's pictures."""

from __future__ import annotations

import asyncio
from statistics import median
from typing import Any

from .link import PanelLink
from .udisp import UDISP_HEADER

UDISP_TYPE_STATS = 0x20
UDISP_TYPE_ECHO = 0x22  # the panel answers 'R' with x at once
UDISP_TYPE_FILL = 0x7E  # counted out by the panel unread: the network's throughput
FILL_BYTES = 256 * 1024
ECHO_TIMEOUT_S = 1.0
SETTLE_S = 1.2  # a first report also holds what came before
MS, BYTES = 0, 1  # 'M' values: interval ms, bytes received
ENCODE_SIZE = (800, 1280)
ENCODE_FPS = 25
ENCODE_QUALITY = 7


async def async_probe_panel(panel: Any, seconds: float = 4.0, echoes: int = 10) -> dict[str, Any]:
    """Round trips (the panel's echo) and the throughput it takes (its own count, else what went out)."""
    loop = asyncio.get_running_loop()
    reports: list[tuple[float, list[int]]] = []
    answers: dict[int, asyncio.Future] = {}

    def echo(seq: int) -> None:
        if (future := answers.get(seq)) is not None and not future.done():
            future.set_result(loop.time())

    link = PanelLink(
        panel,
        lambda _tapped: None,
        on_stats=lambda values: reports.append((loop.time(), values)),
        on_echo=echo,
    )
    await link.open()
    try:
        writer = link.writer
        rtts: list[float] = []
        for seq in range(echoes):
            answers[seq] = loop.create_future()
            sent = loop.time()
            writer.write(UDISP_HEADER.pack(0, UDISP_TYPE_ECHO, 0, seq, 0, 0, 0, 0))
            await writer.drain()
            try:
                rtts.append((await asyncio.wait_for(answers[seq], ECHO_TIMEOUT_S) - sent) * 1000)
            except TimeoutError:
                pass
            await asyncio.sleep(0.05)
        writer.write(UDISP_HEADER.pack(0, UDISP_TYPE_STATS, 0, 1, 0, 0, 0, 0))
        chunk = UDISP_HEADER.pack(0, UDISP_TYPE_FILL, 0, 0, 0, 0, 0, FILL_BYTES << 10) + bytes(FILL_BYTES)
        start = loop.time()
        sent_bytes = 0
        while loop.time() - start < seconds:
            writer.write(chunk)
            await writer.drain()
            sent_bytes += len(chunk)
        end = loop.time()
        writer.write(UDISP_HEADER.pack(0, UDISP_TYPE_STATS, 0, 0, 0, 0, 0, 0))
        await writer.drain()
        window = [values for at, values in reports if start + SETTLE_S <= at <= end + 0.5]
        ms = sum(r[MS] for r in window if len(r) > MS)
        if ms:
            mbit = sum(r[BYTES] for r in window if len(r) > BYTES) * 8 / 1e6 / (ms / 1000)
        else:
            mbit = sent_bytes * 8 / 1e6 / (end - start)
    finally:
        link.close()
    return {
        "mbit": round(mbit, 2),
        "echo_ms": round(median(rtts), 1) if rtts else None,
        "picture": [link.picture.width, link.picture.height, link.picture.turns],
    }


async def async_probe_encode(ffmpeg: str, seconds: float = 4.0) -> float:
    """How many times real time ffmpeg encodes a moving test picture the size of a 10" panel."""
    loop = asyncio.get_running_loop()
    width, height = ENCODE_SIZE
    started = loop.time()
    proc = await asyncio.create_subprocess_exec(
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostdin",
        "-f",
        "lavfi",
        "-i",
        f"testsrc2=size={width}x{height}:rate={ENCODE_FPS}",
        "-t",
        str(seconds),
        "-c:v",
        "mjpeg",
        "-q:v",
        str(ENCODE_QUALITY),
        "-pix_fmt",
        "yuvj420p",
        "-f",
        "null",
        "-",
        stdout=asyncio.subprocess.DEVNULL,
        stderr=asyncio.subprocess.DEVNULL,
    )
    await proc.wait()
    if proc.returncode != 0:
        return 0.0
    return round(seconds / max(loop.time() - started, 0.001), 2)
