"""Cover art on the panel while its audio player plays -- no ffmpeg.

The picture is the browsed item's thumbnail, the cover embedded in a local file or the cover image
next to it (mutagen / plain file reads), fitted onto the panel and turned with Pillow, and sent as
one udisp JPEG still. The panel draws it on its display (pausing LVGL while the connection lasts)
or on its canvas; its 'V' message says how large a still it takes. The still
goes away when the audio player stops, the panel is tapped (tap_to_stop) or anything else plays.
"""

from __future__ import annotations

import asyncio
import base64
from collections.abc import Callable
from dataclasses import dataclass
import logging
import os
from typing import TYPE_CHECKING

import aiohttp

from homeassistant.components.media_player.browse_media import async_process_play_media_url
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import async_call_later, async_track_state_change_event

from .audio import PanelAudio
from .link import PanelLink
from .relay_core.udisp import (  # noqa: F401 -- also the other modules' names for them
    HEARTBEAT,
    HEARTBEAT_S,
    JPEG_QUALITIES,
    UDISP_HEADER,
    UDISP_TYPE_JPG,
    still_jpeg,
)
from .relay_core.urls import read_up_to

if TYPE_CHECKING:
    from .relay import Panel

_LOGGER = logging.getLogger(__name__)

START_WAIT_S = 30  # the audio player has this long to start playing
STOPPED_GRACE_S = 3  # between two tracks a player may be idle for a moment
PICTURE_TIMEOUT = aiohttp.ClientTimeout(total=10)
PICTURE_MAX_BYTES = 10 * 1024 * 1024
FOLDER_PICTURES = ("cover", "folder", "front", "album")
PICTURE_SUFFIXES = (".jpg", ".jpeg", ".png", ".webp")


@dataclass
class PictureSource:
    """Where a picture for the playing sound may be: a URL (thumbnail, logo), a local file."""

    url: str | None = None
    path: str | None = None


async def async_find_picture(hass: HomeAssistant, source: PictureSource) -> bytes | None:
    if source.path:
        if picture := await hass.async_add_executor_job(_local_picture, source.path):
            return picture
    if source.url:
        return await _async_fetch(hass, source.url)
    return None


async def _async_fetch(hass: HomeAssistant, url: str) -> bytes | None:
    try:
        url = async_process_play_media_url(hass, url)
    except HomeAssistantError:
        return None
    if not url.startswith(("http://", "https://")):
        return None
    session = async_get_clientsession(hass, verify_ssl=False)
    try:
        async with session.get(url, timeout=PICTURE_TIMEOUT) as response:
            if response.status != 200:
                return None
            data = await read_up_to(response.content, PICTURE_MAX_BYTES + 1)
    except (aiohttp.ClientError, TimeoutError):
        return None
    return data if 0 < len(data) <= PICTURE_MAX_BYTES else None


def _local_picture(path: str) -> bytes | None:
    """The cover embedded in the file, else a cover image in its folder."""
    if picture := _embedded_picture(path):
        return picture
    folder = os.path.dirname(path)
    try:
        names = os.listdir(folder)
    except OSError:
        return None
    for name in sorted(names):
        stem, suffix = os.path.splitext(name.lower())
        if stem in FOLDER_PICTURES and suffix in PICTURE_SUFFIXES:
            try:
                with open(os.path.join(folder, name), "rb") as file:
                    return file.read(PICTURE_MAX_BYTES)
            except OSError:
                return None
    return None


def _embedded_picture(path: str) -> bytes | None:
    try:
        import mutagen  # noqa: PLC0415
        from mutagen.flac import Picture as FlacPicture  # noqa: PLC0415
    except ImportError:
        return None
    try:
        audio = mutagen.File(path)
    except (mutagen.MutagenError, OSError, ValueError):
        return None
    if audio is None:
        return None
    for picture in getattr(audio, "pictures", None) or []:  # FLAC
        return picture.data
    tags = audio.tags
    if tags is None:
        return None
    if hasattr(tags, "getall"):  # ID3
        for frame in tags.getall("APIC"):
            return frame.data
    covers = tags.get("covr") if hasattr(tags, "get") else None  # MP4
    if covers:
        return bytes(covers[0])
    blocks = tags.get("metadata_block_picture") if hasattr(tags, "get") else None  # Ogg
    for block in blocks or []:
        try:
            return FlacPicture(base64.b64decode(block)).data
        except (ValueError, mutagen.MutagenError):
            continue
    return None


class CoverSession:
    """One still on one panel, for as long as the panel's audio player plays."""

    def __init__(
        self,
        hass: HomeAssistant,
        panel: Panel,
        picture: bytes,
        on_end: Callable[[CoverSession, bool], None],
    ) -> None:
        self._hass = hass
        self.panel = panel
        self._picture = picture
        self._on_end = on_end
        self._link = PanelLink(panel, self._end, self._resend)
        self._still: bytes | None = None
        self._tasks: list[asyncio.Task] = []
        self._unsubscribe: list[CALLBACK_TYPE] = []
        self._grace: CALLBACK_TYPE | None = None
        self._playing = False
        self._closing = False

    @property
    def peer(self) -> str | None:
        return self._link.peer

    async def start(self) -> bool:
        """False when the panel takes no stills ('V' still 0) or the picture is unusable."""
        await self._link.open()
        if not self._link.still:
            return False
        self._still = await self._hass.async_add_executor_job(
            still_jpeg, self._picture, self._link.picture, self._link.still
        )
        if self._still is None:
            return False
        await self._send_still()
        self._tasks.append(asyncio.create_task(self._heartbeat()))
        audio = PanelAudio(self._hass, self.panel)
        self._playing = audio.busy()
        if followed := audio.followed():
            self._unsubscribe.append(async_track_state_change_event(self._hass, followed, self._audio_changed))
        self._unsubscribe.append(async_call_later(self._hass, START_WAIT_S, self._start_timeout))
        return True

    async def _send_still(self) -> None:
        picture = self._link.picture
        header = UDISP_HEADER.pack(0, UDISP_TYPE_JPG, 0, 0, 0, picture.width, picture.height, len(self._still) << 10)
        self._link.writer.write(header + self._still)
        await self._link.writer.drain()

    @callback
    def _resend(self) -> None:
        # Shown again after a file played on the panel: the still is drawn anew.
        if self._still is not None and not self._closing:
            self._tasks.append(asyncio.create_task(self._send_again()))

    async def _send_again(self) -> None:
        try:
            await self._send_still()
        except (ConnectionError, OSError):
            self._end(False)

    async def _heartbeat(self) -> None:
        try:
            while True:
                await asyncio.sleep(HEARTBEAT_S)
                self._link.writer.write(HEARTBEAT)
                await self._link.writer.drain()
        except (ConnectionError, OSError):
            self._end(False)

    @callback
    def _audio_changed(self, event: Event[EventStateChangedData]) -> None:
        if PanelAudio(self._hass, self.panel).busy():
            self._playing = True
            if self._grace is not None:
                self._grace()
                self._grace = None
        elif self._playing and self._grace is None:
            self._grace = async_call_later(self._hass, STOPPED_GRACE_S, self._stopped)

    @callback
    def _stopped(self, _now: object) -> None:
        self._grace = None
        self._end(False)

    @callback
    def _start_timeout(self, _now: object) -> None:
        if not self._playing:
            self._end(False)

    @callback
    def _end(self, tapped: bool) -> None:
        if not self._closing:
            self._closing = True
            self._on_end(self, tapped)

    async def stop(self) -> None:
        self._closing = True
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe.clear()
        if self._grace is not None:
            self._grace()
            self._grace = None
        current = asyncio.current_task()
        for task in self._tasks:
            if task is not current:
                task.cancel()
        self._link.close()
