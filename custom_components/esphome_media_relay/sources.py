"""Channel sources: an Enigma2 receiver (OpenWebif) and M3U playlists."""

from __future__ import annotations

from dataclasses import dataclass
import logging
import re
import time
from typing import Any
from urllib.parse import quote, urlsplit

import aiohttp

from homeassistant.const import CONF_NAME, CONF_PASSWORD, CONF_URL, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .const import CONF_AUDIO_OUTPUT, CONF_BOUQUET, CONF_STREAM_PORT, DEFAULT_E2_STREAM_PORT, ID_E2, ID_M3U
from .relay_core.urls import without_login

_LOGGER = logging.getLogger(__name__)

CHANNEL_CACHE_S = 300
HTTP_TIMEOUT = aiohttp.ClientTimeout(total=15)


@dataclass
class Channel:
    """One playable item of a source."""

    name: str
    media_id: str
    group: str = ""
    thumbnail: str | None = None
    output: str | None = None  # the panel's audio output it plays on (M3U: audio-output="...")


class SourceError(Exception):
    """The source could not be reached or read."""


class Enigma2Source:
    """Channels of an Enigma2 receiver, read from OpenWebif and streamed from its streaming port."""

    def __init__(self, hass: HomeAssistant, entry_id: str, title: str, conf: dict[str, Any]) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.title = title
        self._base = conf[CONF_URL].rstrip("/")
        self._host = urlsplit(conf[CONF_URL]).hostname
        self._stream_port = conf.get(CONF_STREAM_PORT, DEFAULT_E2_STREAM_PORT)
        self._bouquet = conf.get(CONF_BOUQUET) or None
        self._username = conf.get(CONF_USERNAME) or None
        self._password = conf.get(CONF_PASSWORD) or ""
        self.output: str | None = conf.get(CONF_AUDIO_OUTPUT) or None
        self._channels: list[Channel] = []
        self._channels_at = 0.0

    async def async_channels(self, force: bool = False) -> list[Channel]:
        if not force and self._channels and time.monotonic() - self._channels_at < CHANNEL_CACHE_S:
            return self._channels
        auth = aiohttp.BasicAuth(self._username, self._password) if self._username else None
        try:
            async with async_get_clientsession(self.hass).get(
                f"{self._base}/api/getallservices", auth=auth, timeout=HTTP_TIMEOUT
            ) as resp:
                resp.raise_for_status()
                data = await resp.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise SourceError(f"{self.title}: {without_login(str(err))}") from err
        seen: set[str] = set()
        channels: list[Channel] = []
        for group in data.get("services", []):
            bouquet = group.get("servicename", "")
            if self._bouquet and bouquet != self._bouquet:
                continue
            for service in group.get("subservices", []):
                ref = service.get("servicereference", "")
                fields = ref.split(":")
                # Markers (flag 64) are separators in a bouquet, not channels.
                if len(fields) < 2 or not fields[1].isdigit() or int(fields[1]) & 64 or ref in seen:
                    continue
                seen.add(ref)
                channels.append(Channel(service.get("servicename", ref), f"{ID_E2}{self.entry_id}/{ref}", bouquet))
        if self._bouquet and not channels:
            _LOGGER.warning("%s: the receiver has no channels in a bouquet named '%s'", self.title, self._bouquet)
        self._channels = channels
        self._channels_at = time.monotonic()
        return channels

    def stream_url(self, ref: str) -> str:
        userinfo = ""
        if self._username:
            userinfo = f"{quote(self._username, safe='')}:{quote(self._password, safe='')}@"
        return f"http://{userinfo}{self._host}:{self._stream_port}/{ref}"


_EXTINF = re.compile(r"#EXTINF:[^,]*?(?P<attrs>(?:\s+[\w-]+=\"[^\"]*\")*)\s*,(?P<name>.*)$")
_ATTR = re.compile(r'([\w-]+)="([^"]*)"')


@dataclass
class M3UEntry:
    name: str
    url: str
    group: str = ""
    logo: str | None = None
    output: str | None = None


def parse_m3u(text: str) -> list[M3UEntry]:
    """Every entry of an M3U/M3U8 playlist; audio-output="<name>" picks the panel's audio output."""
    entries: list[M3UEntry] = []
    name, group, logo, output = "", "", None, None
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line.startswith("#EXTINF"):
            match = _EXTINF.match(line)
            attrs = dict(_ATTR.findall(match.group("attrs"))) if match else {}
            name = (match.group("name").strip() if match else "") or ""
            group = attrs.get("group-title", "")
            logo = attrs.get("tvg-logo") or None
            output = attrs.get("audio-output") or None
            continue
        if line.startswith("#"):
            continue
        entries.append(M3UEntry(name or without_login(line), line, group, logo, output))
        name, group, logo, output = "", "", None, None
    return entries


class M3USource:
    """Entries of an M3U/M3U8 playlist (IPTV channels, radio stations, any URL ffmpeg can read)."""

    def __init__(self, hass: HomeAssistant, entry_id: str, title: str, conf: dict[str, Any]) -> None:
        self.hass = hass
        self.entry_id = entry_id
        self.title = conf.get(CONF_NAME) or title
        self._location = conf[CONF_URL]
        self.output: str | None = conf.get(CONF_AUDIO_OUTPUT) or None
        self._urls: list[str] = []
        self._channels: list[Channel] = []
        self._channels_at = 0.0

    async def async_read(self) -> str:
        if urlsplit(self._location).scheme in ("http", "https"):
            try:
                async with async_get_clientsession(self.hass).get(self._location, timeout=HTTP_TIMEOUT) as resp:
                    resp.raise_for_status()
                    return await resp.text(errors="replace")
            except (aiohttp.ClientError, TimeoutError) as err:
                raise SourceError(f"{self.title}: {without_login(str(err))}") from err

        def _read() -> str:
            with open(self._location, encoding="utf-8", errors="replace") as file:
                return file.read()

        try:
            return await self.hass.async_add_executor_job(_read)
        except OSError as err:
            raise SourceError(f"{self.title}: {err}") from err

    async def async_channels(self, force: bool = False) -> list[Channel]:
        if not force and self._channels and time.monotonic() - self._channels_at < CHANNEL_CACHE_S:
            return self._channels
        entries = parse_m3u(await self.async_read())
        self._urls = [entry.url for entry in entries]
        self._channels = [
            Channel(entry.name, f"{ID_M3U}{self.entry_id}/{index}", entry.group, entry.logo, entry.output)
            for index, entry in enumerate(entries)
        ]
        self._channels_at = time.monotonic()
        return self._channels

    async def async_url(self, index: int) -> str:
        if not self._urls:
            await self.async_channels(force=True)
        return self._urls[index]
