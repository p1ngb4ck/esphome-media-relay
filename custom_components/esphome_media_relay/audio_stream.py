"""Sound for the panel's own audio player, from any position, converted to a format it decodes.

The relay serves it itself so that it can start anywhere (ffmpeg -ss): Home Assistant's ESPHome
ffmpeg proxy always starts at the beginning. The conversion matches that proxy's
(homeassistant/components/esphome/ffmpeg_proxy.py). The URL is signed like any Home Assistant
media URL (async_process_play_media_url); the view needs authentication.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
import secrets

from aiohttp import web

from homeassistant.components.ffmpeg import get_ffmpeg_manager
from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .relay_core.audioconv import audio_args, async_serve
from .relay_core.avi import duration_of  # noqa: F401 -- the relay's name for it

URL_PREFIX = "/api/esphome_media_relay/audio/"


@dataclass
class AudioStream:
    panel_id: str
    url: str
    media_format: str
    rate: int
    channels: int
    width: int
    offset: float
    on_duration: Callable[[float], None]


class AudioStreams:
    """The streams handed to the panels, at most one per panel."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._streams: dict[str, AudioStream] = {}
        self._procs: dict[str, asyncio.subprocess.Process] = {}

    def create(self, stream: AudioStream) -> str:
        """Its path (to be signed): /api/esphome_media_relay/audio/<id>.<format>."""
        for key in [key for key, old in self._streams.items() if old.panel_id == stream.panel_id]:
            del self._streams[key]
        key = secrets.token_hex(16)
        self._streams[key] = stream
        return f"{URL_PREFIX}{key}.{stream.media_format}"

    def drop(self, panel_id: str) -> None:
        for key in [key for key, old in self._streams.items() if old.panel_id == panel_id]:
            del self._streams[key]
        if (proc := self._procs.pop(panel_id, None)) is not None and proc.returncode is None:
            proc.kill()

    def get(self, key: str) -> AudioStream | None:
        return self._streams.get(key.partition(".")[0])

    def ffmpeg_args(self, stream: AudioStream) -> list[str]:
        return audio_args(
            get_ffmpeg_manager(self.hass).binary,
            stream.url,
            stream.media_format,
            stream.rate,
            stream.channels,
            stream.width,
            stream.offset,
        )

    def started(self, panel_id: str, proc: asyncio.subprocess.Process) -> None:
        """One conversion per panel: a new request ends the previous one."""
        old = self._procs.get(panel_id)
        if old is not None and old is not proc and old.returncode is None:
            old.kill()
        self._procs[panel_id] = proc

    def ended(self, panel_id: str, proc: asyncio.subprocess.Process) -> None:
        if self._procs.get(panel_id) is proc:
            del self._procs[panel_id]


class AudioStreamView(HomeAssistantView):
    """One stream to the panel's audio player."""

    url = URL_PREFIX + "{key}"
    name = "api:esphome_media_relay:audio"

    def __init__(self, streams: AudioStreams) -> None:
        self._streams = streams

    async def get(self, request: web.Request, key: str) -> web.StreamResponse:
        stream = self._streams.get(key)
        if stream is None:
            return web.Response(status=404)
        return await async_serve(
            request,
            self._streams.ffmpeg_args(stream),
            stream.media_format,
            stream.on_duration,
            lambda proc: self._streams.started(stream.panel_id, proc),
            lambda proc: self._streams.ended(stream.panel_id, proc),
            stream.panel_id,
        )
