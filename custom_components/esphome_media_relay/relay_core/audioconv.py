"""Sound for a panel's own audio player, from any position, converted to a format it decodes (as
Home Assistant's ESPHome ffmpeg proxy converts, homeassistant/components/esphome/ffmpeg_proxy.py),
served over HTTP -- by the relay and by its worker."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import contextlib
import logging

from aiohttp import web

from .avi import duration_of
from .urls import without_login

_LOGGER = logging.getLogger(__name__)

CHUNK = 16384
STOP_WAIT_S = 5
MIME = {"flac": "audio/flac", "mp3": "audio/mpeg", "wav": "audio/wav", "opus": "audio/ogg", "ogg": "audio/ogg"}
LOG_PROBLEM = ("[error]", "[fatal]", "[panic]")


def audio_args(
    ffmpeg: str, url: str, media_format: str, rate: int, channels: int, width: int, offset: float
) -> list[str]:
    args = [ffmpeg, "-hide_banner", "-nostdin", "-nostats", "-loglevel", "level+info"]
    if offset > 0:
        args += ["-ss", f"{offset:.3f}"]
    args += ["-i", url, "-vn", "-map_metadata", "-1", "-f", media_format]
    if rate:
        args += ["-ar", str(rate)]
    if channels:
        args += ["-ac", str(channels)]
    if width == 2:
        args += ["-sample_fmt", "s16"]
    return [*args, "pipe:1"]


async def async_serve(
    request: web.Request,
    args: list[str],
    media_format: str,
    on_duration: Callable[[float], None],
    started: Callable[[asyncio.subprocess.Process], None],
    ended: Callable[[asyncio.subprocess.Process], None],
    name: str,
) -> web.StreamResponse:
    """ffmpeg's output as the response, for as long as the player reads it."""
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    started(proc)
    stderr = asyncio.create_task(_read_stderr(proc, on_duration))
    response = web.StreamResponse()
    response.content_type = MIME.get(media_format, "application/octet-stream")
    try:
        await response.prepare(request)
        while chunk := await proc.stdout.read(CHUNK):
            await response.write(chunk)
    except (ConnectionError, OSError):
        pass
    finally:
        if proc.returncode is None:
            proc.kill()
        stderr.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await stderr
        try:
            async with asyncio.timeout(STOP_WAIT_S):
                await proc.communicate()
        except TimeoutError:
            _LOGGER.warning("ffmpeg for %s did not end within %d s", name, STOP_WAIT_S)
        ended(proc)
    return response


async def _read_stderr(proc: asyncio.subprocess.Process, on_duration: Callable[[float], None]) -> None:
    reported = False
    while line := await proc.stderr.readline():
        text = line.decode(errors="replace").rstrip()
        if not reported and (duration := duration_of(text)) is not None:
            reported = True
            on_duration(duration)
        elif text.startswith(LOG_PROBLEM):
            _LOGGER.warning("ffmpeg: %s", without_login(text))
