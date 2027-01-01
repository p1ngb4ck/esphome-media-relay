"""Play anything on an ESPHome panel: pictures through the relay, sound on its audio player.

Pictures: ffmpeg reads the source and writes an AVI -- panel-sized MJPEG plus 16-bit PCM,
interleaved by timestamp exactly like the AVI files the panel plays from SD -- and the relay passes
it to the panel's stream port, which plays it through its file playback. Nothing is paced or
dropped here: when the panel's ring is full, TCP makes this wait and ffmpeg with it -- which is
also what paces a file or a video on demand. Written to a pipe, ffmpeg's AVI has no known length
and never starts a second RIFF (libavformat/avienc.c), so it is one endless AVI.

The picture is fitted to what the panel asks for when the relay connects (link.py): the
framebuffer turned like LVGL with direct display output, the canvas upright with canvas output.

Sound without pictures, and announcements, go to the panel's own audio player (audio.py); its
cover art the panel fetches and shows in its own UI (GET /api/esphome_media_relay/cover, told by media_cover).
Both share the panel's speaker, so starting one stops the other.
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
import contextlib
import io
from dataclasses import dataclass, field, replace
import json
from datetime import datetime
from functools import partial
import logging
import mimetypes
from typing import Any
from urllib.parse import unquote, urlsplit

import aiohttp
import voluptuous as vol

from homeassistant.components import media_source
from homeassistant.components.ffmpeg import get_ffmpeg_manager
from homeassistant.components.media_player import (
    BrowseError,
    BrowseMedia,
    MediaPlayerState,
    MediaType,
)
from homeassistant.components.media_player.browse_media import (
    async_process_play_media_url,
)
from homeassistant.components.media_player.const import (
    ATTR_MEDIA_ANNOUNCE,
    ATTR_MEDIA_ENQUEUE,
    ATTR_MEDIA_EXTRA,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_HOST, CONF_PORT, STATE_ON
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from .const import (
    CHANNELS_STEREO,
    RATE_DEVICE,
    AUTO,
    CONF_AUDIO_CODEC,
    CONF_AUDIO_ENTITY,
    CONF_CHANNELS,
    CONF_DASHBOARD,
    CONF_DASHBOARD_FPS,
    CONF_CAST_DIR,
    CONF_CAST_FORMAT,
    CONF_CAST_NAME,
    CONF_BROWSER_APP,
    CONF_BROWSER_HOME,
    CONF_BROWSER_KEEP,
    CONF_BROWSER_PROFILE,
    CONF_DESKTOP_FPS,
    CONF_DESKTOP_QUALITY,
    CONF_DASHBOARD_KEEP,
    CONF_DASHBOARD_QUALITY,
    CONF_DASHBOARD_SCHEME,
    CONF_DASHBOARD_TOKEN,
    CONF_LINK_TOKEN,
    CONF_DEFAULT_OUTPUT,
    CONF_OUTPUT_ENTITY,
    CONF_SAMPLE_RATE,
    CONF_FPS,
    CONF_HA_SOUND,
    CONF_QUALITY,
    CONF_TAP_TO_STOP,
    DEFAULT_DASHBOARD_FPS,
    DEFAULT_BROWSER_HOME,
    DEFAULT_BROWSER_KEEP,
    DEFAULT_DESKTOP_FPS,
    DEFAULT_DESKTOP_QUALITY,
    DEFAULT_DASHBOARD_KEEP,
    DEFAULT_DASHBOARD_QUALITY,
    DEFAULT_FPS,
    DEFAULT_PANEL_PORT,
    DEFAULT_QUALITY,
    DEFAULT_TAP_TO_STOP,
    DOMAIN,
    HA_SOUND_PANEL,
    ID_CAMERA,
    ID_E2,
    ID_M3U,
    SCHEME,
    SCHEME_PANEL,
    SIGNAL_SESSION,
)
from .audio import CONF_DEVICE_NAME, ESPHOME_DOMAIN, MEDIA_PLAYER_DOMAIN, PanelAudio, resolve_url
from .audio_stream import AudioStream, AudioStreams
from .benchmark import async_run_benchmark
from .browser import async_browser_pool
from .cast import DEFAULT_CAST_FORMAT, DEFAULT_CAST_NAME, CastReceiver, LiveFeed
from .dashboard import Dashboard, DashboardSettings, find_switch_entity
from .desktop.browser_door import BrowserDoor
from .desktop.browser_host import BrowserHost
from .desktop.caster import KIND_BROWSER, DesktopCaster
from .keyboard_layouts import KeyboardLayouts
from .tester import RESULT_PAGE_S, PanelTester, TestReport, page_url, result_page
from .cover import CoverSession, PictureSource, async_find_picture
from .output import PanelOutput
from .link import Picture, RelayError, channel_setting, rate_setting
from .relay_core.avi import FEED, AviJob, AviSender, SourceOpener
from .relay_core.urls import is_playable_url, without_login
from .worker_client import (
    TASK_AUDIO,
    TASK_DASHBOARD,
    TASK_VIDEO,
    WorkerClient,
    WorkerDashboard,
    WorkerSession,
    async_worker_audio,
    async_worker_audio_drop,
)
from .sources import Channel, Enigma2Source, M3USource, SourceError

_LOGGER = logging.getLogger(__name__)
ADDRESS_CACHE_S = 60  # s a panel's device addresses are kept (_addresses)

CONTENT_TYPE_TIMEOUT = aiohttp.ClientTimeout(total=5)
LIVE_SCHEMES = (
    "rtsp://",
    "rtsps://",
    "rtmp://",
    "rtmps://",
    "udp://",
    "rtp://",
    "srt://",
)
THUMBNAILS_KEPT = 2000
# play_media enqueue values (MediaPlayerEnqueue is a StrEnum), compared as plain strings
ENQUEUE_ADD, ENQUEUE_NEXT, ENQUEUE_PLAY = "add", "next", "play"
END_GUARD_S = 3  # an audio player that stops sooner after starting has not reached the end

AUDIO = "audio"
VIDEO = "video"
AUDIO_TYPES = {
    MediaType.MUSIC,
    MediaType.TRACK,
    MediaType.ALBUM,
    MediaType.ARTIST,
    MediaType.PLAYLIST,
    MediaType.PODCAST,
}
VIDEO_TYPES = {
    MediaType.VIDEO,
    MediaType.MOVIE,
    MediaType.TVSHOW,
    MediaType.SEASON,
    MediaType.EPISODE,
    MediaType.CHANNEL,
    MediaType.CHANNELS,
}


@dataclass
class Panel:
    """Where and how to play: one ESPHome panel."""

    id: str
    name: str
    host: str = ""  # empty: the address of the panel's ESPHome device
    port: int = DEFAULT_PANEL_PORT
    audio_entity: str | None = None
    fps: int = DEFAULT_FPS
    quality: int = DEFAULT_QUALITY
    tap_to_stop: bool = DEFAULT_TAP_TO_STOP
    # The AVI's sound; "auto": what the panel's audio_codec allows.
    audio_codec: str = AUTO
    sample_rate: str = RATE_DEVICE  # SAMPLE_RATES
    channels: str = CHANNELS_STEREO  # CHANNEL_MODES
    dashboard: str = ""  # URL or Home Assistant path shown while nothing else plays
    dashboard_token: str = ""  # long-lived access token for a Home Assistant dashboard
    link_token: str = ""
    dashboard_scheme: str = SCHEME_PANEL  # light, dark, or the panel's "Dashboard theme" select
    dashboard_quality: int = DEFAULT_DASHBOARD_QUALITY  # the highest JPEG quality of its stills
    dashboard_fps: int = DEFAULT_DASHBOARD_FPS  # stills per second at most; 0: no limit
    dashboard_keep: int = DEFAULT_DASHBOARD_KEEP  # minutes its browser page stays after it was last shown
    desktop_quality: int = DEFAULT_DESKTOP_QUALITY  # the highest JPEG quality of a remote desktop's pictures
    desktop_fps: int = DEFAULT_DESKTOP_FPS  # its pictures per second at most; 0: no limit
    browser_app: str = ""  # the Browser's browser (desktop/browser_host.py); empty: the first one found
    browser_home: str = DEFAULT_BROWSER_HOME  # its start page
    browser_profile: str = ""  # its profile folder; empty: one per panel and browser in <config>/esphome_media_relay/browser
    browser_keep: int = DEFAULT_BROWSER_KEEP  # minutes it keeps running after the panel left it
    device_id: str | None = None  # the panel's ESPHome device
    esphome_entry: ConfigEntry | None = field(default=None, repr=False, compare=False)
    status_entity: str | None = None  # its status text sensor, once found (audio.py)
    output_entity: str | None = None  # its audio output select; None: found on its device (output.py)
    default_output: str = ""  # selected whenever the panel comes online; empty: as it is
    ha_sound: str = HA_SOUND_PANEL  # where Home Assistant media sound plays
    cast_dir: str = ""  # where its screencasts go; empty: the media folder's screencasts/
    cast_name: str = DEFAULT_CAST_NAME  # their file name (strftime, {panel})
    cast_format: str = DEFAULT_CAST_FORMAT  # mkv / avi (as they come) or mp4 (H.264, AAC)

    @classmethod
    def from_conf(
        cls,
        entry_id: str,
        title: str,
        conf: dict[str, Any],
        device_id: str | None,
        esphome_entry: ConfigEntry | None,
    ) -> Panel:
        return cls(
            id=entry_id,
            name=title,
            host=conf.get(CONF_HOST) or "",
            port=conf.get(CONF_PORT, DEFAULT_PANEL_PORT),
            audio_entity=conf.get(CONF_AUDIO_ENTITY) or None,
            fps=conf.get(CONF_FPS, DEFAULT_FPS),
            quality=conf.get(CONF_QUALITY, DEFAULT_QUALITY),
            tap_to_stop=conf.get(CONF_TAP_TO_STOP, DEFAULT_TAP_TO_STOP),
            audio_codec=conf.get(CONF_AUDIO_CODEC, AUTO),
            sample_rate=rate_setting(conf.get(CONF_SAMPLE_RATE)),
            channels=channel_setting(conf.get(CONF_CHANNELS)),
            dashboard=conf.get(CONF_DASHBOARD) or "",
            dashboard_token=conf.get(CONF_DASHBOARD_TOKEN) or "",
            link_token=conf.get(CONF_LINK_TOKEN) or "",
            dashboard_scheme=conf.get(CONF_DASHBOARD_SCHEME) or SCHEME_PANEL,
            dashboard_quality=conf.get(CONF_DASHBOARD_QUALITY, DEFAULT_DASHBOARD_QUALITY),
            dashboard_fps=conf.get(CONF_DASHBOARD_FPS, DEFAULT_DASHBOARD_FPS),
            dashboard_keep=conf.get(CONF_DASHBOARD_KEEP, DEFAULT_DASHBOARD_KEEP),
            desktop_quality=conf.get(CONF_DESKTOP_QUALITY, DEFAULT_DESKTOP_QUALITY),
            desktop_fps=conf.get(CONF_DESKTOP_FPS, DEFAULT_DESKTOP_FPS),
            browser_app=conf.get(CONF_BROWSER_APP) or "",
            browser_home=conf.get(CONF_BROWSER_HOME) or DEFAULT_BROWSER_HOME,
            browser_profile=conf.get(CONF_BROWSER_PROFILE) or "",
            browser_keep=conf.get(CONF_BROWSER_KEEP, DEFAULT_BROWSER_KEEP),
            device_id=device_id,
            esphome_entry=esphome_entry,
            output_entity=conf.get(CONF_OUTPUT_ENTITY) or None,
            default_output=conf.get(CONF_DEFAULT_OUTPUT) or "",
            ha_sound=conf.get(CONF_HA_SOUND) or HA_SOUND_PANEL,
            cast_dir=conf.get(CONF_CAST_DIR) or "",
            cast_name=conf.get(CONF_CAST_NAME) or DEFAULT_CAST_NAME,
            cast_format=conf.get(CONF_CAST_FORMAT) or DEFAULT_CAST_FORMAT,
        )

    @property
    def address(self) -> str:
        """The set address, else the ESPHome device's current one (ESPHome keeps it up to date)."""
        if self.host:
            return self.host
        if self.esphome_entry is not None:
            return str(self.esphome_entry.data.get(CONF_HOST, ""))
        return ""


@dataclass
class NowPlaying:
    """What plays on a panel: a video through the relay, or sound on the panel's own audio player
    (whose status does not say what it plays). Its position advances while it plays."""

    title: str
    image: str | None = None
    duration: float | None = None
    position: float = 0.0  # at updated_at
    updated_at: datetime = field(default_factory=dt_util.utcnow)
    advancing: bool = False
    seek: Callable[[float], Awaitable[None]] | None = None  # plays it again from a position
    media_id: str = ""  # what was played, for its neighbours (next / previous)
    video: bool = False  # through the relay; else sound on the panel's audio player

    @property
    def seekable(self) -> bool:
        return self.seek is not None and bool(self.duration)

    def run(self, advancing: bool) -> None:
        if advancing == self.advancing:
            return
        now = dt_util.utcnow()
        if self.advancing:
            self.position += (now - self.updated_at).total_seconds()
        self.updated_at = now
        self.advancing = advancing

    def current(self) -> float:
        if not self.advancing:
            return self.position
        return self.position + (dt_util.utcnow() - self.updated_at).total_seconds()

    def restart(self, position: float) -> None:
        self.position = position
        self.updated_at = dt_util.utcnow()
        self.advancing = False


@dataclass
class QueueItem:
    media_id: str
    media_type: str


@dataclass
class PanelQueue:
    """What plays one after another on a panel (play_media with enqueue); index: the current one."""

    items: list[QueueItem] = field(default_factory=list)
    index: int = -1
    resume_at: float | None = None  # stopped on the panel here: play goes on from it


@dataclass
class Playable:
    """A resolved picture source: what ffmpeg opens."""

    url: str
    title: str
    live: bool  # read with low-latency input options
    thumbnail: str | None = None
    media_id: str = ""
    output: str | None = None  # the audio output it plays on; None: the panel's selected one


def esphome_entry_for_device(hass: HomeAssistant, device_id: str) -> ConfigEntry | None:
    """The ESPHome config entry the device belongs to."""
    registry = dr.async_get(hass)
    for entry in hass.config_entries.async_entries(ESPHOME_DOMAIN):
        if any(device.id == device_id for device in dr.async_entries_for_config_entry(registry, entry.entry_id)):
            return entry
    return None


def audio_players_on_device(hass: HomeAssistant, device_id: str) -> list[str]:
    """The device's media players other than this integration's own."""
    return [
        entry.entity_id
        for entry in er.async_entries_for_device(er.async_get(hass), device_id)
        if entry.domain == MEDIA_PLAYER_DOMAIN and entry.platform != DOMAIN
    ]


def _kind(value: str | None) -> str | None:
    """Sound or pictures, from a MIME type or a media type -- None when it does not say."""
    if not value:
        return None
    value = value.lower()
    if value.startswith("audio/") or value in AUDIO_TYPES or value.startswith("application/ogg"):
        return AUDIO
    if value.startswith("video/") or value in VIDEO_TYPES or "mpegurl" in value:
        return VIDEO
    return None


def _title(media_id: str) -> str:
    return unquote(without_login(media_id).rstrip("/").rsplit("/", 1)[-1])


class Relay:
    """Sources, panels and the running relays (one per panel)."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.panels: dict[str, Panel] = {}
        self.sources: dict[str, Enigma2Source | M3USource] = {}
        self._sessions: dict[str, RelaySession] = {}
        self._covers: dict[str, CoverSession] = {}
        # The playing sound's cover art, by panel: the panel fetches it (GET /api/esphome_media_relay/cover).
        self._art: dict[str, PictureSource] = {}
        self._cover_tasks: dict[str, asyncio.Task] = {}
        self._dashboards: dict[str, Dashboard] = {}
        self._desktops: dict[str, DesktopCaster | BrowserDoor] = {}  # remote desktops the panels asked for
        self._browser_hosts: dict[str, BrowserHost] = {}  # the panels' Browsers (their VNC servers here)
        self.live_options: set[str] = set()
        self._casts: dict[str, CastReceiver] = {}  # screencasts the panels send (cast.py)
        self._live: dict[str, LiveFeed] = {}  # their live viewers' side, by panel (cast.py)
        # Each panel's device addresses (_addresses), with when they were found
        self._panel_addresses: dict[str, tuple[float, set[str]]] = {}
        # Each panel's "Dashboard" switch, followed: the dashboard shows only while it is on.
        self._dashboard_switches: dict[str, str] = {}
        self._switch_unsubs: dict[str, CALLBACK_TYPE] = {}
        self._benchmarks: set[str] = set()  # measured or tested: nothing else on the panel meanwhile
        self._calls: set[str] = set()
        self.telegram: Any = None
        self.panel_video: Any = None
        self.qr_pages: dict[str, tuple[bytes, str] | None] = {}
        self._playlists: set[str] = set()  # the panel's own playlist plays: it is not idle
        self._lock = asyncio.Lock()
        # The keyboard layouts the panels load (GET /api/esphome_media_relay/keyboard), and their installation.
        self.keyboard = KeyboardLayouts(hass)
        # Thumbnails of the items browsed on the panels' players, by media id: the cover art for
        # sound played from the media browser (play_media itself carries no picture).
        self._thumbnails: OrderedDict[str, str] = OrderedDict()
        # The folder each browsed media source item was listed in: where next / previous step.
        self._parents: OrderedDict[str, str] = OrderedDict()
        self.playing: dict[str, NowPlaying] = {}
        self.queues: dict[str, PanelQueue] = {}
        self.requests: dict[str, Picture] = {}
        self.audio_streams = AudioStreams(hass)
        self.worker: WorkerClient | None = None  # the worker entry's (worker_client.py)
        # Panels playing on a source's own audio output: (the output before, the source's output).
        self._outputs_before: dict[str, tuple[str, str]] = {}

    def remember_thumbnails(self, items: Iterable[BrowseMedia], folder: str | None = None) -> None:
        for item in items:
            if item.can_play and item.thumbnail:
                self._thumbnails[item.media_content_id] = item.thumbnail
                self._thumbnails.move_to_end(item.media_content_id)
            if folder and item.can_play and not item.can_expand:
                self._parents[item.media_content_id] = folder
                self._parents.move_to_end(item.media_content_id)
        for kept in (self._thumbnails, self._parents):
            while len(kept) > THUMBNAILS_KEPT:
                kept.popitem(last=False)

    # --- what can be played ---------------------------------------------------------------

    async def async_channels(self, force: bool = False) -> list[Channel]:
        """Everything the panel's dropdown lists: all source channels, then the cameras."""
        channels: list[Channel] = []
        for source in list(self.sources.values()):
            try:
                channels += await source.async_channels(force)
            except SourceError as err:
                _LOGGER.warning("Channel list failed: %s", err)
        channels += self.camera_channels()
        return channels

    def camera_channels(self) -> list[Channel]:
        return [
            Channel(
                state.attributes.get("friendly_name", state.entity_id),
                f"{ID_CAMERA}{state.entity_id}",
                "Cameras",
                state.attributes.get("entity_picture"),
            )
            for state in self.hass.states.async_all("camera")
        ]

    async def _enigma2(self, media_id: str) -> Playable:
        entry_id, _, ref = media_id[len(ID_E2) :].partition("/")
        source = self.sources.get(entry_id)
        if not isinstance(source, Enigma2Source):
            raise RelayError(f"No Enigma2 receiver for {media_id}")
        try:
            channels = await source.async_channels()
        except SourceError as err:
            raise RelayError(f"The receiver does not answer: {err}") from err
        name = next((c.name for c in channels if c.media_id == media_id), ref)
        return Playable(source.stream_url(ref), name, live=True, output=source.output)

    async def _m3u(self, media_id: str) -> Playable:
        entry_id, _, index = media_id[len(ID_M3U) :].partition("/")
        source = self.sources.get(entry_id)
        if not isinstance(source, M3USource) or not index.isdigit():
            raise RelayError(f"No playlist for {media_id}")
        try:
            url = await source.async_url(int(index))
            channels = await source.async_channels()
        except (SourceError, IndexError) as err:
            raise RelayError(f"Playlist entry {media_id}: {err}") from err
        if not is_playable_url(url):
            raise RelayError(f"Playlist entry {media_id} is no network address")
        channel = channels[int(index)] if int(index) < len(channels) else None
        return Playable(
            url,
            channel.name if channel else without_login(url),
            live=True,
            thumbnail=channel.thumbnail if channel else None,
            output=(channel.output if channel else None) or source.output,
        )

    async def _camera(self, media_id: str) -> Playable:
        from homeassistant.components.camera import async_get_stream_source  # noqa: PLC0415

        entity_id = media_id[len(ID_CAMERA) :]
        url = await async_get_stream_source(self.hass, entity_id)
        if not url:
            raise RelayError(f"{entity_id} has no stream")
        state = self.hass.states.get(entity_id)
        name = state.attributes.get("friendly_name", entity_id) if state else entity_id
        return Playable(url, name, live=True)

    async def _url_kind(self, url: str) -> str:
        """Sound or pictures behind a URL: its file name, else the type the server sends."""
        split = urlsplit(url)
        mime, _ = await self.hass.async_add_executor_job(mimetypes.guess_type, split.path)
        if kind := _kind(mime):
            return kind
        if split.scheme in ("http", "https"):
            session = async_get_clientsession(self.hass, verify_ssl=False)
            try:
                async with session.get(url, timeout=CONTENT_TYPE_TIMEOUT) as response:
                    if kind := _kind(response.headers.get(aiohttp.hdrs.CONTENT_TYPE)):
                        return kind
            except (aiohttp.ClientError, TimeoutError):
                pass
        return VIDEO

    # --- playing ---------------------------------------------------------------------------

    async def async_panel_at(self, address: str, port: int | None = None) -> Panel | None:
        panels = [panel for panel in self.panels.values() if port is None or panel.port == port]
        for panel in panels:
            if panel.address == address:
                return panel
        matches = await asyncio.gather(*(self._is_at(panel, address) for panel in panels))
        return next((panel for panel, match in zip(panels, matches) if match), None)

    async def async_asking_panel(self, panel: Panel | None, address: str, port: int) -> Panel | None:
        """The panel a request is from: the one whose token it came with, if it is at this address;
        without one (a Home Assistant login) the one at the address and stream port."""
        if panel is None:
            return await self.async_panel_at(address, port)
        return panel if await self._is_at(panel, address) else None

    async def async_addresses(self, panel: Panel) -> set[str]:
        return {panel.address} | await self._addresses(panel)

    async def async_find_panel(self, query: str) -> Panel | None:
        """A panel by its entry id, its name (any case) or its address (as set, or resolved)."""
        for panel in self.panels.values():
            if query in (panel.id, panel.address) or panel.name.casefold() == query.casefold():
                return panel
        return await self.async_panel_at(query)

    async def _is_at(self, panel: Panel, address: str) -> bool:
        if not panel.address:
            return False
        if panel.address == address:
            return True
        return address in await self._addresses(panel)

    async def _addresses(self, panel: Panel) -> set[str]:
        """Every address of the panel's device, for a panel with more than one interface (Ethernet and
        Wi-Fi): its address resolved, and its ESPHome device's <name>.local and mDNS announcement
        (_esphomelib._tcp, all the addresses it announces). Kept ADDRESS_CACHE_S seconds."""
        now = asyncio.get_running_loop().time()
        cached = self._panel_addresses.get(panel.id)
        if cached is not None and now - cached[0] < ADDRESS_CACHE_S:
            return cached[1]
        found: set[str] = set()
        device = panel.esphome_entry.data.get("device_name") if panel.esphome_entry is not None else None
        for name in (panel.address, f"{device}.local" if device else None):
            if not name or name.endswith(".local"):
                continue
            try:
                infos = await asyncio.get_running_loop().getaddrinfo(name, None)
            except OSError:
                continue
            found.update(str(info[4][0]) for info in infos)
        if device:
            try:
                from homeassistant.components import zeroconf
                from zeroconf.asyncio import AsyncServiceInfo

                aiozc = await zeroconf.async_get_async_instance(self.hass)
                info = AsyncServiceInfo("_esphomelib._tcp.local.", f"{device}._esphomelib._tcp.local.")
                if await info.async_request(aiozc.zeroconf, 1500):
                    found.update(info.parsed_addresses())
            except Exception as err:  # noqa: BLE001  # no zeroconf: the resolved ones only
                _LOGGER.debug("%s: no mDNS addresses: %s", panel.name, err)
        self._panel_addresses[panel.id] = (now, found)
        return found

    def now_playing(self, panel: Panel) -> str | None:
        session = self._sessions.get(panel.id)
        return session.playable.title if session is not None else None

    async def async_play_media(
        self,
        panel: Panel,
        media_type: str,
        media_id: str,
        options: dict[str, Any] | None = None,
        target: str | None = None,
        request: Picture | None = None,
    ) -> None:
        """Play a media id or URL, or queue it (enqueue: add, next, play, replace).

        options: the play_media extras (announce, enqueue, extra). request: the picture the panel asked
        for (its stream request), None when the play does not come from the panel.
        """
        if request is not None:
            self.requests[panel.id] = request
        else:
            self.requests.pop(panel.id, None)
        options = options or {}
        enqueue = options.get(ATTR_MEDIA_ENQUEUE)
        options = {key: value for key, value in options.items() if key != ATTR_MEDIA_ENQUEUE}
        if not options.get(ATTR_MEDIA_ANNOUNCE) and not self._enqueue(panel, QueueItem(media_id, media_type), enqueue):
            async_dispatcher_send(self.hass, SIGNAL_SESSION, panel.id)
            return
        await self._play_one(panel, media_type, media_id, options, target)

    def _enqueue(self, panel: Panel, item: QueueItem, enqueue: str | None) -> bool:
        """Into the panel's queue; False: queued only, something plays already."""
        queue = self.queues.setdefault(panel.id, PanelQueue())
        busy = panel.id in self.playing
        if not (busy and enqueue in (ENQUEUE_ADD, ENQUEUE_NEXT)):
            queue.resume_at = None
        if enqueue == ENQUEUE_ADD and busy:
            queue.items.append(item)
            return False
        if enqueue == ENQUEUE_NEXT and busy:
            queue.items.insert(queue.index + 1, item)
            return False
        if enqueue in (ENQUEUE_ADD, ENQUEUE_NEXT, ENQUEUE_PLAY):
            queue.items.insert(queue.index + 1, item)
            queue.index += 1
            return True
        queue.items = [item]
        queue.index = 0
        return True

    def queue_size(self, panel: Panel) -> int:
        queue = self.queues.get(panel.id)
        return len(queue.items) if queue is not None else 0

    async def _advance(self, panel: Panel, step: int, target: str | None) -> bool:
        """Play the queue's next (1) or previous (-1) item; False: there is none."""
        queue = self.queues.get(panel.id)
        if queue is None or not 0 <= queue.index + step < len(queue.items):
            return False
        queue.index += step
        queue.resume_at = None
        item = queue.items[queue.index]
        await self._play_one(panel, item.media_type, item.media_id, {}, target)
        return True

    def can_resume(self, panel: Panel) -> bool:
        queue = self.queues.get(panel.id)
        return queue is not None and queue.resume_at is not None and 0 <= queue.index < len(queue.items)

    async def async_resume(self, panel: Panel, target: str | None) -> None:
        """Play the queue's current item again from where it was stopped on the panel."""
        if not self.can_resume(panel):
            raise RelayError(f"Nothing stopped on {panel.name} to go on with")
        queue = self.queues[panel.id]
        offset, queue.resume_at = queue.resume_at or 0.0, None
        item = queue.items[queue.index]
        await self._play_one(panel, item.media_type, item.media_id, {}, target, offset)

    def follow_audio(self, panel: Panel, state: MediaPlayerState | None) -> None:
        """The panel's audio player changed state: its position runs while it plays, and when it ends
        by itself the queue goes on."""
        now = self.playing.get(panel.id)
        if now is None or now.video:
            return
        if now.advancing and state in (
            MediaPlayerState.IDLE,
            MediaPlayerState.ON,
            MediaPlayerState.OFF,
        ):
            # Right after it started, the player may still report the item it was told to leave.
            if (dt_util.utcnow() - now.updated_at).total_seconds() >= END_GUARD_S:
                now.run(False)
                del self.playing[panel.id]
                self.hass.async_create_task(self._advance_after_end(panel))
                return
        now.run(state == MediaPlayerState.PLAYING)

    async def _advance_after_end(self, panel: Panel) -> None:
        try:
            if not await self._advance(panel, 1, None):
                await self._clear_art(panel)
                await self.async_restore_output(panel)
                self.show_dashboard(panel)
        except (HomeAssistantError, OSError, TimeoutError) as err:
            _LOGGER.warning("Next in the queue on %s: %s", panel.name, err)
        async_dispatcher_send(self.hass, SIGNAL_SESSION, panel.id)

    async def _play_one(
        self,
        panel: Panel,
        media_type: str,
        media_id: str,
        options: dict[str, Any],
        target: str | None,
        offset: float = 0.0,
    ) -> None:
        """Play a media id or URL: pictures through the relay, sound on the panel's audio player."""
        own = media_id.startswith(SCHEME) or media_source.is_media_source_id(media_id)
        if "://" in media_id and not own and not is_playable_url(media_id):
            raise RelayError(f"Not a network address that can be played: {without_login(media_id)}")
        if options.get(ATTR_MEDIA_ANNOUNCE):
            await self._play_audio(panel, media_type, media_id, options, None, target)
            return
        if media_id.startswith(ID_E2):
            playable = await self._enigma2(media_id)
            await self._route(panel, playable.output)
        elif media_id.startswith(ID_CAMERA):
            playable = await self._camera(media_id)
            await self._route(panel, None)
        elif media_id.startswith(ID_M3U):
            playable = await self._m3u(media_id)
            await self._route(panel, playable.output)
            if await self._url_kind(playable.url) == AUDIO:
                picture = PictureSource(url=playable.thumbnail or self._thumbnails.get(media_id))
                await self._play_audio(
                    panel,
                    MediaType.MUSIC,
                    playable.url,
                    options,
                    picture,
                    target,
                    playable.title,
                    media_id,
                    offset,
                )
                return
        elif media_source.is_media_source_id(media_id):
            await self._route(panel, None)
            item = await media_source.async_resolve_media(self.hass, media_id, target)
            url = async_process_play_media_url(self.hass, item.url)
            kind = _kind(item.mime_type) or _kind(media_type) or await self._url_kind(url)
            if kind == AUDIO:
                # The audio player resolves the media source itself, for itself.
                picture = PictureSource(
                    url=self._thumbnails.get(media_id),
                    path=str(item.path) if item.path else None,
                )
                await self._play_audio(panel, media_type, media_id, options, picture, target, offset=offset)
                return
            playable = Playable(url, _title(media_id), live=False)
        elif "://" in media_id:
            await self._route(panel, None)
            if (_kind(media_type) or await self._url_kind(media_id)) == AUDIO:
                picture = PictureSource(url=self._thumbnails.get(media_id))
                await self._play_audio(panel, media_type, media_id, options, picture, target, offset=offset)
                return
            playable = Playable(media_id, without_login(media_id), live=media_id.startswith(LIVE_SCHEMES))
        else:
            raise RelayError(f"Cannot play {without_login(media_id)}")
        playable.media_id = media_id
        await self._play_video(panel, playable, 0.0 if playable.live else offset)

    # --- a source's own audio output, while one of its channels plays ---------------------------

    async def _route(self, panel: Panel, output: str | None) -> None:
        """Select the output of what plays next; None: back to the one before a source's own."""
        if not output:
            await self.async_restore_output(panel)
            return
        control = PanelOutput(self.hass, panel)
        current = control.current()
        if current is None or output not in control.options():
            if current is not None:
                _LOGGER.warning("%s has no audio output '%s'", panel.name, output)
            await self.async_restore_output(panel)
            return
        before = self._outputs_before.get(panel.id, (current, output))[0]
        self._outputs_before[panel.id] = (before, output)
        if current != output:
            await control.select(output)

    async def async_restore_output(self, panel: Panel) -> None:
        """Back to the output selected before a source's own -- unless it was changed meanwhile."""
        routed = self._outputs_before.pop(panel.id, None)
        if routed is None:
            return
        before, output = routed
        control = PanelOutput(self.hass, panel)
        if control.current() == output and before != output:
            await control.select(before)

    def restore_output(self, panel: Panel) -> None:
        if panel.id in self._outputs_before:
            self.hass.async_create_task(self.async_restore_output(panel))

    # --- next / previous: the channel next to it, or the item next to it in its folder ---------

    @staticmethod
    def has_neighbours(media_id: str) -> bool:
        return media_id.startswith((ID_E2, ID_M3U, ID_CAMERA)) or media_source.is_media_source_id(media_id)

    async def async_step(self, panel: Panel, step: int, target: str | None) -> None:
        """Play the next (1) or previous (-1) item of the queue when it holds more than one, else the
        channel -- around the end of the list -- or file of its folder (none past either end)."""
        if self.queue_size(panel) > 1:
            await self._advance(panel, step, target)
            return
        now = self.playing.get(panel.id)
        if now is None or not self.has_neighbours(now.media_id):
            raise RelayError(f"Nothing to step from on {panel.name}")
        items, wrap = await self._neighbours(now.media_id, target)
        ids = [media_id for media_id, _ in items]
        if now.media_id not in ids:
            raise RelayError(f"{now.title} is no longer listed")
        index = ids.index(now.media_id) + step
        if wrap:
            index %= len(ids)
        elif not 0 <= index < len(ids):
            return
        media_id, media_type = items[index]
        await self.async_play_media(panel, media_type, media_id, {}, target)

    async def _neighbours(self, media_id: str, target: str | None) -> tuple[list[tuple[str, str]], bool]:
        """The items next / previous step through, and whether they wrap around."""
        if media_id.startswith(ID_CAMERA):
            return [(c.media_id, MediaType.CHANNEL) for c in self.camera_channels()], True
        if media_id.startswith((ID_E2, ID_M3U)):
            prefix = ID_E2 if media_id.startswith(ID_E2) else ID_M3U
            source = self.sources.get(media_id[len(prefix) :].partition("/")[0])
            if source is None:
                return [], True
            try:
                channels = await source.async_channels()
            except SourceError as err:
                raise RelayError(str(err)) from err
            group = next((c.group for c in channels if c.media_id == media_id), "")
            return [(c.media_id, MediaType.CHANNEL) for c in channels if c.group == group], True
        # A media source item: the folder it was browsed in, else the one its id names.
        folder = self._parents.get(media_id) or media_id.rstrip("/").rsplit("/", 1)[0]
        try:
            listing = await media_source.async_browse_media(self.hass, folder)
        except (BrowseError, media_source.MediaSourceError, ValueError) as err:
            raise RelayError(f"No folder for {media_id}: {err}") from err
        children = [c for c in listing.children or [] if c.can_play and not c.can_expand]
        self.remember_thumbnails(children, folder)
        return [(c.media_content_id, c.media_content_type) for c in children], False

    # --- the dashboard: the panel takes one sender, so it steps aside for videos and cover art ---

    def setup_dashboard(self, panel: Panel) -> None:
        """Follow the panel's "Dashboard" switch, and show the dashboard if it is on."""
        if panel.dashboard and (entity := find_switch_entity(self.hass, panel.device_id)) is not None:
            self._dashboard_switches[panel.id] = entity
            self._switch_unsubs[panel.id] = async_track_state_change_event(
                self.hass, [entity], partial(self._switch_changed, panel)
            )
        self.show_dashboard(panel)

    @callback
    def _switch_changed(self, panel: Panel, _event: Event[EventStateChangedData]) -> None:
        if self._dashboard_wanted(panel):
            self.show_dashboard(panel)
        else:
            self.hass.async_create_task(self._hide_dashboard(panel))

    def _dashboard_wanted(self, panel: Panel) -> bool:
        entity = self._dashboard_switches.get(panel.id)
        if entity is None:
            return True  # a panel without the switch (older firmware): whenever nothing else plays
        state = self.hass.states.get(entity)
        return state is not None and state.state == STATE_ON

    def _close_dashboard(self, panel: Panel) -> None:
        """Closed on the panel (two fingers held): its switch off, which hides it."""
        if (entity := self._dashboard_switches.get(panel.id)) is not None:
            self.hass.async_create_task(self.hass.services.async_call("switch", "turn_off", {"entity_id": entity}))
        else:
            self.hass.async_create_task(self._hide_dashboard(panel))

    def show_dashboard(self, panel: Panel) -> None:
        """Attach the panel's dashboard, if it has one, its switch is on and nothing else is on the panel."""
        if not panel.dashboard or self._busy(panel) or not self._dashboard_wanted(panel):
            return
        self.hass.async_create_background_task(self._attach_dashboard(panel), f"esphome_media_relay dashboard {panel.name}")

    async def _attach_dashboard(self, panel: Panel) -> None:
        remote = self.worker is not None and self.worker.wants(TASK_DASHBOARD, panel)
        dashboard = self._dashboards.get(panel.id)
        if dashboard is not None and isinstance(dashboard, WorkerDashboard) != remote:
            # Moves to the worker, or back here.
            del self._dashboards[panel.id]
            await dashboard.close()
            dashboard = None
        if dashboard is None:
            close = partial(self._close_dashboard, panel)
            if remote:
                dashboard = WorkerDashboard(self.hass, self.worker, panel, close, partial(self.show_dashboard, panel))
            else:
                dashboard = Dashboard(self.hass, panel, close)
            self._dashboards[panel.id] = dashboard
        try:
            if not await dashboard.attach():
                _LOGGER.warning("%s takes no pictures from a sender: no dashboard", panel.name)
            elif self._busy(panel) or not self._dashboard_wanted(panel):
                await dashboard.detach()  # something else started, or the switch went off, meanwhile
        except Exception as err:  # noqa: BLE001 -- browser or panel: reported, retried next time
            if remote:
                _LOGGER.warning("Dashboard of %s on the worker: %s -- here instead", panel.name, err)
                if self._dashboards.get(panel.id) is dashboard:
                    del self._dashboards[panel.id]
                await dashboard.close()
                dashboard = self._dashboards[panel.id] = Dashboard(
                    self.hass, panel, partial(self._close_dashboard, panel)
                )
                try:
                    await dashboard.attach()
                except Exception as local_err:  # noqa: BLE001
                    _LOGGER.warning("Dashboard on %s: %s", panel.name, local_err)
                return
            _LOGGER.warning("Dashboard on %s: %s", panel.name, err)

    @contextlib.asynccontextmanager
    async def measuring(self, panel: Panel) -> AsyncIterator[bool]:
        """The panel to itself for a measurement (the worker's): True unless it is in use."""
        if self._busy(panel):
            yield False
            return
        self._benchmarks.add(panel.id)
        try:
            await self._hide_dashboard(panel)
            yield True
        finally:
            self._benchmarks.discard(panel.id)
            if self.panels.get(panel.id) is panel:
                self.show_dashboard(panel)

    def _busy(self, panel: Panel) -> bool:
        return (
            panel.id in self._sessions
            or panel.id in self._covers
            or panel.id in self._art
            or panel.id in self._benchmarks
            or panel.id in self._desktops
            or panel.id in self._casts
            or panel.id in self._calls
            or self.playlist_active(panel)
        )

    async def qr_png(self, text: str) -> bytes:
        import segno  # noqa: PLC0415

        def _png() -> bytes:
            out = io.BytesIO()
            segno.make_qr(text).save(out, kind="png", scale=8, border=2)
            return out.getvalue()

        return await self.hass.async_add_executor_job(_png)

    def call_started(self, panel: Panel) -> bool:
        free = not self._busy(panel)
        self._calls.add(panel.id)
        self.hass.async_create_task(self._hide_dashboard(panel))
        return free

    def call_ended(self, panel: Panel) -> None:
        if panel.id in self._calls:
            self._calls.discard(panel.id)
            if self.panels.get(panel.id) is panel:
                self.show_dashboard(panel)

    def playlist_active(self, panel: Panel) -> bool:
        """The panel's own media has it: its playlist plays (status "playlist": a track, or between
        two), or a video file of its own plays or is paused (status "video")."""
        status = PanelAudio(self.hass, panel).status
        return bool(status and (status.get("playlist") or status.get("video")))

    def follow_playlist(self, panel: Panel) -> None:
        """The panel's status changed: no dashboard while its own media plays, and again after."""
        active = self.playlist_active(panel)
        if active == (panel.id in self._playlists):
            return
        if active:
            self._playlists.add(panel.id)
            self.hass.async_create_task(self._hide_dashboard(panel))
        else:
            self._playlists.discard(panel.id)
            self.show_dashboard(panel)

    # --- a remote desktop the panel asked for (desktop/caster.py): it holds the panel meanwhile ---

    async def async_start_desktop(
        self, panel: Panel, kind: str, host: str, port: int, password: str, connection_id: int
    ) -> None:
        """Up once the server and the panel are reached (DesktopError if not)."""
        await self.async_stop_desktop(panel)
        await self._hide_dashboard(panel)
        await self._stop_cover(panel)
        browser = self._browser_host(panel) if kind == KIND_BROWSER else None
        caster = DesktopCaster(self.hass, panel, DashboardSettings(self.hass, panel), self._desktop_ended, browser)
        self._desktops[panel.id] = caster
        try:
            await caster.start(kind, host, port, password, connection_id)
        except BaseException:
            if self._desktops.get(panel.id) is caster:
                del self._desktops[panel.id]
            if browser is not None:
                browser.release()
            self.show_dashboard(panel)
            raise

    async def async_start_browser(self, panel: Panel, mobile: bool = False) -> None:
        """The panel's Browser: this host's browser in a VNC server of its own, as a VNC desktop."""
        self._browser_host(panel).mobile = mobile
        await self.async_start_desktop(panel, KIND_BROWSER, "127.0.0.1", 0, "", 0)

    async def async_open_browser(self, panel: Panel, address: str, size: tuple[int, int]) -> BrowserDoor:
        """The panel's Browser for its own VNC client: where it connects to, from this address, once."""
        await self.async_stop_desktop(panel)
        await self._hide_dashboard(panel)
        await self._stop_cover(panel)
        host = self._browser_host(panel)
        host.mobile = False
        door = BrowserDoor(panel, address, host, self._desktop_ended, partial(self._browser_unused, panel.id))
        self._desktops[panel.id] = door
        try:
            await door.start(size)
        except BaseException:
            if self._desktops.get(panel.id) is door:
                del self._desktops[panel.id]
                self.show_dashboard(panel)
            self._browser_unused(panel.id)
            raise
        return door

    def _browser_unused(self, panel_id: str) -> None:
        """A start that nobody waits for any more: the Browser ends as after use."""
        if panel_id not in self._desktops and (host := self._browser_hosts.get(panel_id)) is not None:
            host.release()

    def _browser_host(self, panel: Panel) -> BrowserHost:
        host = self._browser_hosts.get(panel.id)
        if host is None:
            host = self._browser_hosts[panel.id] = BrowserHost(self.hass, panel, partial(self._profile_user, panel.id))
            host.on_exit = partial(self._browser_exited, panel.id)
        host.panel = panel  # the panel's settings as they are now
        return host

    def _profile_user(self, panel_id: str, profile: str) -> str | None:
        """The name of another panel whose Browser runs with this profile folder."""
        for other_id, host in list(self._browser_hosts.items()):
            if other_id != panel_id and host.running and host.profile == profile:
                return host.panel.name
        return None

    def _browser_exited(self, panel_id: str) -> None:
        """The Browser's window was closed: the panel's session ends with it."""
        caster = self._desktops.get(panel_id)
        if caster is not None and caster.kind == KIND_BROWSER:
            self.hass.async_create_task(caster.stop())

    async def async_stop_desktop(self, panel: Panel) -> None:
        if (caster := self._desktops.get(panel.id)) is not None:
            await caster.stop()

    def _desktop_ended(self, caster: DesktopCaster | BrowserDoor, _reason: str | None) -> None:
        if self._desktops.get(caster.panel.id) is caster:
            del self._desktops[caster.panel.id]
            if caster.kind == KIND_BROWSER:
                self._browser_unused(caster.panel.id)
            if self.panels.get(caster.panel.id) is caster.panel:
                self.show_dashboard(caster.panel)

    # --- a screencast the panel sends (cast.py): no dashboard on it meanwhile ---

    async def async_start_cast(self, panel: Panel, address: str, fps: int, sound: bool) -> CastReceiver:
        """The port and token the panel connects with (OSError when no port could be opened)."""
        await self.async_stop_cast(panel)
        options = {
            CONF_CAST_DIR: panel.cast_dir,
            CONF_CAST_NAME: panel.cast_name,
            CONF_CAST_FORMAT: panel.cast_format,
            "fps": fps,
            "sound": sound,
        }
        live = self.live_feed(panel)
        receiver = CastReceiver(self.hass, panel.id, panel.name, address, options, self._cast_ended, live)
        self._casts[panel.id] = receiver
        try:
            await receiver.start()
        except BaseException:
            if self._casts.get(panel.id) is receiver:
                del self._casts[panel.id]
            raise
        return receiver

    async def async_stop_cast(self, panel: Panel) -> None:
        if (receiver := self._casts.get(panel.id)) is not None:
            await receiver.stop()

    def live_feed(self, panel: Panel) -> LiveFeed:
        """The panel's live feed (GET /api/esphome_media_relay/cast/live), made when first asked for."""
        if (live := self._live.get(panel.id)) is None:
            live = self._live[panel.id] = LiveFeed()
        return live

    def drop_live_feed(self, panel_id: str, live: LiveFeed) -> None:
        """Forgotten once no cast runs into it and no viewer waits on it."""
        if self._live.get(panel_id) is live and not live.running and not live.viewers:
            del self._live[panel_id]

    def _cast_ended(self, receiver: CastReceiver) -> None:
        self.drop_live_feed(receiver.panel_id, receiver.live)
        if self._casts.get(receiver.panel_id) is receiver:
            del self._casts[receiver.panel_id]
            if (panel := self.panels.get(receiver.panel_id)) is not None:
                self.show_dashboard(panel)

    async def async_benchmark(
        self,
        panel: Panel,
        grids: list[int],
        qualities: list[int],
        seconds: int,
        fps: int,
    ) -> dict[str, Any]:
        """Measure the direct stream to the panel (benchmark.py); its pictures stop meanwhile."""
        if panel.id in self._benchmarks:
            raise RelayError(f"{panel.name} is being measured already")
        self._benchmarks.add(panel.id)
        try:
            await self._hide_dashboard(panel)
            await self._stop_cover(panel)
            async with self._lock:
                await self._stop_locked(panel.id)
            async_dispatcher_send(self.hass, SIGNAL_SESSION, panel.id)
            return await async_run_benchmark(self.hass, panel, grids, qualities, seconds, fps)
        except (OSError, TimeoutError) as err:
            raise RelayError(f"{panel.name}: {err}") from err
        finally:
            self._benchmarks.discard(panel.id)
            self.show_dashboard(panel)

    async def async_test(
        self,
        panel: Panel,
        tests: list[str],
        thorough: bool,
        progress: Callable[[float], None] | None = None,
        then: Callable[[TestReport], Awaitable[None]] | None = None,
    ) -> TestReport:
        """Run the tests picked (tester.py); nothing else plays on the panel meanwhile, nor while
        `then` (the results page on the panel) runs."""
        if panel.id in self._benchmarks:
            raise RelayError(f"{panel.name} is being measured already")
        self._benchmarks.add(panel.id)
        try:
            await self._hide_dashboard(panel)
            await self._stop_cover(panel)
            await self._stop_audio(panel)
            async with self._lock:
                await self._stop_locked(panel.id)
            async_dispatcher_send(self.hass, SIGNAL_SESSION, panel.id)
            report = await PanelTester(
                self.hass, panel, thorough, progress, step=lambda t, s, x: self._tell_step(panel, t, s, x)
            ).run(tests)
            await self._tell_panel(panel, report)
            if then is not None:
                await then(report)
            return report
        finally:
            self._benchmarks.discard(panel.id)
            if self.panels.get(panel.id) is panel:
                self.show_dashboard(panel)

    def start_test_on_panel(self, panel: Panel, tests: list[str]) -> None:
        """Started on the panel: its results and suggestions to approve on a page there."""
        if panel.id in self._benchmarks:
            return
        self.hass.async_create_background_task(self._test_on_panel(panel, tests), f"esphome_media_relay test {panel.name}")

    async def _test_on_panel(self, panel: Panel, tests: list[str]) -> None:
        chosen: list[str] = []
        try:
            report = await self.async_test(
                panel, tests, False, then=lambda report: self._show_results(panel, report, chosen)
            )
        except RelayError as err:
            _LOGGER.warning("Testing %s: %s", panel.name, err)
            return
        self.apply_suggestions(panel, report, chosen)

    async def _show_results(self, panel: Panel, report: TestReport, chosen: list[str]) -> None:
        answered = asyncio.Event()

        def answer(payload: str) -> None:
            try:
                message = json.loads(payload)
            except ValueError:
                return
            chosen[:] = [str(key) for key in message.get("apply") or []]
            answered.set()

        page = Dashboard(
            self.hass,
            panel,
            answered.set,
            url=page_url(result_page(report)),
            bindings={"relayTest": answer},
            sound=False,
        )
        page.back_navigates = False
        try:
            if await page.attach():
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(answered.wait(), RESULT_PAGE_S)
        except RelayError as err:
            _LOGGER.warning("Test results on %s: %s", panel.name, err)
        finally:
            await page.close()

    def apply_suggestions(self, panel: Panel, report: TestReport, keys: list[str]) -> None:
        """The suggestions approved, into the panel's options (the panel's entry reloads)."""
        changes = {s.key: s.new for s in report.suggestions if s.key in keys}
        entry = self.hass.config_entries.async_get_entry(panel.id)
        if entry is not None and changes:
            _LOGGER.info("Settings of %s from its test: %s", panel.name, changes)
            self.hass.config_entries.async_update_entry(entry, options={**entry.options, **changes})

    async def _tell_step(self, panel: Panel, test: str, state: str, text: str) -> None:
        """The panel's relay_test_step action, if it has one: its list of the tests shows each one's state
        (running, then good / limit / bad / skipped with the finding's text) as the run goes on."""
        name = panel.esphome_entry.data.get(CONF_DEVICE_NAME) if panel.esphome_entry is not None else None
        service = f"{str(name).replace('-', '_')}_relay_test_step"
        if not name or not self.hass.services.has_service(ESPHOME_DOMAIN, service):
            return
        try:
            await self.hass.services.async_call(ESPHOME_DOMAIN, service, {"test": test, "state": state, "finding": text})
        except (HomeAssistantError, vol.Invalid) as err:
            _LOGGER.debug("%s.%s: %s", ESPHOME_DOMAIN, service, err)

    async def _tell_panel(self, panel: Panel, report: TestReport) -> None:
        """The panel's relay_test_done action, if it has one: its Tests page shows the last run, and with
        "run_log" and "stamp" it can keep the whole run (JSON) as a file."""
        name = panel.esphome_entry.data.get(CONF_DEVICE_NAME) if panel.esphome_entry is not None else None
        service = f"{str(name).replace('-', '_')}_relay_test_done"
        if not name or not self.hass.services.has_service(ESPHOME_DOMAIN, service):
            return
        data = {"summary": report.short(), "run_log": json.dumps(report.log(), indent=2), "stamp": report.stamp()}
        try:
            await self.hass.services.async_call(ESPHOME_DOMAIN, service, data)
        except (HomeAssistantError, vol.Invalid):
            # Firmware whose action takes only the summary.
            try:
                await self.hass.services.async_call(ESPHOME_DOMAIN, service, {"summary": report.short()})
            except (HomeAssistantError, vol.Invalid) as err:
                _LOGGER.debug("%s.%s: %s", ESPHOME_DOMAIN, service, err)

    async def _hide_dashboard(self, panel: Panel) -> None:
        if (dashboard := self._dashboards.get(panel.id)) is not None:
            await dashboard.detach()

    async def async_switch(self, panel: Panel, ref: str, request: Picture) -> bool:
        """The panel asks for the source that plays already, in another picture: only the output changes."""
        session = self._sessions.get(panel.id)
        now = self.playing.get(panel.id)
        if not isinstance(session, RelaySession) or now is None or now.media_id != ref:
            return False
        self.requests[panel.id] = request
        return await session.switch(request)

    async def _play_video(self, panel: Panel, playable: Playable, offset: float = 0.0) -> None:
        await self._hide_dashboard(panel)
        await self._stop_cover(panel)
        await self._stop_audio(panel)
        request = self.requests.get(panel.id)
        async with self._lock:
            await self._stop_locked(panel.id)
            now = NowPlaying(
                playable.title,
                playable.thumbnail,
                position=offset,
                media_id=playable.media_id,
                video=True,
            )
            if not playable.live:
                now.seek = partial(self._play_video, panel, playable)
            session: RelaySession | WorkerSession | None = None
            if request is None and self.worker is not None and self.worker.wants(TASK_VIDEO, panel):
                session = WorkerSession(self, self.worker, panel, playable, now, offset)
                self._sessions[panel.id] = session
                self.playing[panel.id] = now
                try:
                    await session.start()
                except Exception as err:  # noqa: BLE001 -- here instead
                    _LOGGER.warning("%s on the worker: %s -- here instead", playable.title, err)
                    await session.stop()
                    session = None
            if session is None:
                session = RelaySession(self, panel, playable, now, offset, request)
                self._sessions[panel.id] = session
                self.playing[panel.id] = now
                try:
                    await session.start()
                except Exception:
                    self._sessions.pop(panel.id, None)
                    self.playing.pop(panel.id, None)
                    await session.stop()
                    raise
        async_dispatcher_send(self.hass, SIGNAL_SESSION, panel.id)

    async def async_replay(self, session: RelaySession) -> None:
        """The panel wants another picture: the same source again for it, from where it is, or
        live."""
        panel = session.panel
        if self._sessions.get(panel.id) is not session:
            return
        offset = 0.0 if session.playable.live else session.now.current()
        _LOGGER.info(
            "%s wants a %dx%d picture: playing %s again%s",
            panel.name,
            session.picture.width,
            session.picture.height,
            session.playable.title,
            "" if session.playable.live else f" from {offset:.0f} s",
        )
        await self._play_video(panel, session.playable, offset)

    async def async_seek(self, panel: Panel, position: float) -> None:
        now = self.playing.get(panel.id)
        if now is None or not now.seekable:
            raise RelayError(f"Nothing to seek in on {panel.name}")
        await now.seek(max(0.0, min(position, now.duration or position)))

    async def async_panel_seek(self, session: RelaySession, position: float) -> None:
        panel = session.panel
        if self._sessions.get(panel.id) is not session:
            return
        _LOGGER.info("%s wants %s from %.0f s", panel.name, session.playable.title, position)
        try:
            await self.async_seek(panel, position)
        except RelayError as err:
            _LOGGER.info("%s: %s", panel.name, err)

    async def _play_audio(
        self,
        panel: Panel,
        media_type: str,
        media_id: str,
        options: dict[str, Any],
        picture: PictureSource | None,
        target: str | None,
        title: str | None = None,
        source_id: str | None = None,
        offset: float = 0.0,
    ) -> None:
        """source_id: the item the sound was found by (a playlist entry), when not media_id itself."""
        audio = PanelAudio(self.hass, panel)
        if not audio.available:
            raise RelayError(f"{panel.name} has no audio player, so it cannot play {without_login(media_id)}")
        art_before = self._art.get(panel.id) if options.get(ATTR_MEDIA_ANNOUNCE) else self._art.pop(panel.id, None)
        await self.async_stop(panel)
        if picture is not None:
            await self._stop_cover(panel)
            await self._hide_dashboard(panel)
        if audio.prefix and not options.get(ATTR_MEDIA_ANNOUNCE):
            metadata = (options.get(ATTR_MEDIA_EXTRA) or {}).get("metadata") or {}
            now = NowPlaying(
                str(metadata.get("title") or title or _title(media_id)),
                metadata.get("imageUrl") or (picture.url if picture is not None else None),
                media_id=source_id or media_id,
            )
            self.playing[panel.id] = now
            await self._play_own_audio(panel, await resolve_url(self.hass, media_id, target), now, offset)
        else:
            content_type = media_type if _kind(media_type) == AUDIO else MediaType.MUSIC
            await audio.play(content_type, media_id, options, target)
            if not options.get(ATTR_MEDIA_ANNOUNCE):
                # Shown by the media player entity itself; kept for the queue and next / previous.
                self.playing[panel.id] = NowPlaying(title or _title(media_id), media_id=source_id or media_id)
        # The panel shows the cover art itself, where its UI has room for it; never full screen by itself.
        if picture is not None and (picture.url or picture.path):
            self._art[panel.id] = picture
        # Fetched again by the panel only when it is another picture (or none now).
        if self._art.get(panel.id) != art_before:
            await audio.cover_changed()

    async def _play_own_audio(self, panel: Panel, url: str, now: NowPlaying, offset: float) -> None:
        """On the panel's own player, through this relay's stream, which can start anywhere."""
        audio = PanelAudio(self.hass, panel)
        media_format = audio.media_format()
        if media_format is None:  # the panel reports no formats: as it is, from the start only
            now.seek = None
            await audio.play_url(url, False)
            return

        def on_duration(duration: float) -> None:
            now.duration = duration
            async_dispatcher_send(self.hass, SIGNAL_SESSION, panel.id)

        name, rate, channels, width, _ = media_format
        now.restart(offset)
        now.seek = partial(self._play_own_audio, panel, url, now)
        if self.worker is not None and self.worker.wants(TASK_AUDIO, panel):
            try:
                worker_url = await async_worker_audio(
                    self.worker, panel, url, str(name), int(rate), int(channels), int(width), offset, on_duration
                )
            except RelayError as err:
                _LOGGER.warning("Sound for %s on the worker: %s -- here instead", panel.name, err)
                worker_url = None
            if worker_url is not None:
                self.audio_streams.drop(panel.id)
                await audio.play_url(worker_url, False)
                async_dispatcher_send(self.hass, SIGNAL_SESSION, panel.id)
                return
        path = self.audio_streams.create(
            AudioStream(
                panel.id,
                url,
                str(name),
                int(rate),
                int(channels),
                int(width),
                offset,
                on_duration,
            )
        )
        await audio.play_url(async_process_play_media_url(self.hass, path), False)
        async_dispatcher_send(self.hass, SIGNAL_SESSION, panel.id)

    async def _show_cover(self, panel: Panel, source: PictureSource) -> None:
        picture = await async_find_picture(self.hass, source)
        if picture is None:
            self.show_dashboard(panel)
            return
        cover = CoverSession(self.hass, panel, picture, self._cover_ended)
        self._covers[panel.id] = cover
        try:
            if await cover.start():
                return
        except (OSError, TimeoutError, RelayError) as err:
            _LOGGER.debug("No cover art on %s: %s", panel.name, err)
        if self._covers.get(panel.id) is cover:
            del self._covers[panel.id]
        await cover.stop()
        self.show_dashboard(panel)

    def _cover_ended(self, cover: CoverSession, tapped: bool) -> None:
        self.hass.async_create_task(self._async_cover_ended(cover, tapped))

    async def _async_cover_ended(self, cover: CoverSession, tapped: bool) -> None:
        if self._covers.get(cover.panel.id) is cover:
            del self._covers[cover.panel.id]
        await cover.stop()
        if tapped:
            await self._stop_audio(cover.panel)
            await self.async_restore_output(cover.panel)
        self.show_dashboard(cover.panel)

    async def _stop_cover(self, panel: Panel) -> None:
        task = self._cover_tasks.pop(panel.id, None)
        if task is not None and not task.done():
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
        cover = self._covers.pop(panel.id, None)
        if cover is not None:
            await cover.stop()

    async def _stop_audio(self, panel: Panel) -> None:
        self._forget_audio(panel)
        await PanelAudio(self.hass, panel).stop_if_busy()
        await self._clear_art(panel)

    def art(self, panel: Panel) -> PictureSource | None:
        """The cover art of the sound playing on the panel."""
        return self._art.get(panel.id)

    async def _clear_art(self, panel: Panel) -> None:
        if self._art.pop(panel.id, None) is not None:
            await PanelAudio(self.hass, panel).cover_changed()

    def _forget_audio(self, panel: Panel) -> None:
        """Stopped, not ended: the queue does not go on."""
        now = self.playing.get(panel.id)
        if now is not None and not now.video:
            del self.playing[panel.id]

    async def async_stop_audio(self, panel: Panel) -> None:
        self._forget_audio(panel)
        await PanelAudio(self.hass, panel).command("STOP")
        await self._clear_art(panel)
        await self.async_restore_output(panel)

    async def async_stop(self, panel: Panel) -> None:
        async with self._lock:
            stopped = await self._stop_locked(panel.id)
        async_dispatcher_send(self.hass, SIGNAL_SESSION, panel.id)
        if stopped:
            self.show_dashboard(panel)

    async def async_stop_at(self, address: str, asking: Panel | None = None) -> None:
        """Stop pictures and sound on the panel that asks, else on whatever panel is at this address."""
        candidates = [asking] if asking is not None else list(self.panels.values())
        matches = await asyncio.gather(*(self._is_at(panel, address) for panel in candidates))
        panels = [panel for panel, match in zip(candidates, matches) if match or panel is asking]
        ids = {panel.id for panel in panels}
        for panel in panels:
            await self._stop_cover(panel)
            await self._stop_audio(panel)
            self.restore_output(panel)
        async with self._lock:
            for key, session in list(self._sessions.items()):
                if key in ids or session.peer == address:
                    await self._stop_locked(key)
                    async_dispatcher_send(self.hass, SIGNAL_SESSION, key)

    async def async_unload_panel(self, panel: Panel) -> None:
        if (unsub := self._switch_unsubs.pop(panel.id, None)) is not None:
            unsub()
        self._dashboard_switches.pop(panel.id, None)
        self._outputs_before.pop(panel.id, None)
        self.audio_streams.drop(panel.id)
        if self.worker is not None:
            await async_worker_audio_drop(self.worker, panel)
        self.playing.pop(panel.id, None)
        if (dashboard := self._dashboards.pop(panel.id, None)) is not None:
            await dashboard.close()
        if (caster := self._desktops.pop(panel.id, None)) is not None:
            await caster.stop()
        if (browser := self._browser_hosts.pop(panel.id, None)) is not None:
            await browser.close()
        if (receiver := self._casts.pop(panel.id, None)) is not None:
            await receiver.stop()
        await self._stop_cover(panel)
        await self.async_stop(panel)

    def worker_ready(self) -> None:
        """The worker connected or was measured: each dashboard moves to where it is wanted now."""
        if self.worker is None:
            return
        for panel in list(self.panels.values()):
            dashboard = self._dashboards.get(panel.id)
            if dashboard is None or isinstance(dashboard, WorkerDashboard) == self.worker.wants(TASK_DASHBOARD, panel):
                continue
            self.show_dashboard(panel)

    async def async_drop_worker(self) -> None:
        """The worker's dashboards closed and shown here again (the worker entry went away)."""
        for panel_id, dashboard in list(self._dashboards.items()):
            if not isinstance(dashboard, WorkerDashboard):
                continue
            if self._dashboards.get(panel_id) is dashboard:
                del self._dashboards[panel_id]
            await dashboard.close()
            if (panel := self.panels.get(panel_id)) is not None:
                self.show_dashboard(panel)

    async def async_stop_all(self) -> None:
        for unsub in self._switch_unsubs.values():
            unsub()
        self._switch_unsubs.clear()
        self._dashboard_switches.clear()
        for dashboard in list(self._dashboards.values()):
            await dashboard.close()
        self._dashboards.clear()
        for caster in list(self._desktops.values()):
            await caster.stop()
        self._desktops.clear()
        for browser in list(self._browser_hosts.values()):
            await browser.close()
        self._browser_hosts.clear()
        for receiver in list(self._casts.values()):
            await receiver.stop()
        self._casts.clear()
        await async_browser_pool(self.hass).async_shutdown()
        for panel in list(self.panels.values()):
            await self._stop_cover(panel)
        async with self._lock:
            for key in list(self._sessions):
                await self._stop_locked(key)

    async def _stop_locked(self, key: str) -> bool:
        session = self._sessions.pop(key, None)
        if session is not None:
            self._forget(key, session.now)
            await session.stop()
        return session is not None

    def _forget(self, key: str, now: NowPlaying) -> None:
        if self.playing.get(key) is now:
            del self.playing[key]

    async def async_session_ended(self, session: RelaySession) -> None:
        panel = session.panel
        current = self.playing.get(panel.id) is session.now
        # 'E' may come after the connection already failed on this side.
        stopped = session.stopped_on_panel or session.played_to_end is False
        ended = session.finished and current and not stopped
        if current and stopped and (queue := self.queues.get(panel.id)) is not None:
            # Stopped on the panel (its stop, or a tap): the queue stays where it is, and play goes on
            # from here.
            queue.resume_at = session.now.current() if session.now.seekable else 0.0
        async with self._lock:
            if self._sessions.get(panel.id) is session:
                del self._sessions[panel.id]
        self._forget(panel.id, session.now)
        await session.stop()
        async_dispatcher_send(self.hass, SIGNAL_SESSION, panel.id)
        if ended:
            await self._advance_after_end(panel)
        else:
            if current:
                await self.async_restore_output(panel)
            self.show_dashboard(panel)


class RelaySession:
    """One picture source playing on one panel, until stopped or either end goes away: here
    (relay_core/avi.py's AviSender), or on the worker (worker.py's WorkerSession, the same interface)."""

    def __init__(
        self,
        relay: Relay,
        panel: Panel,
        playable: Playable,
        now: NowPlaying,
        offset: float,
        request: Picture | None = None,
    ) -> None:
        self._relay = relay
        self.panel = panel
        self.playable = playable
        self.now = now
        self._ffmpeg = get_ffmpeg_manager(relay.hass).binary
        self._job = avi_job(panel, playable, offset)
        self.request = request
        self._opener = SourceOpener(self._ffmpeg, self._job) if request is not None and playable.live else None
        self._sender = self._transcoder(request, offset)

    def _transcoder(self, request: Picture | None, offset: float) -> AviSender:
        job = replace(self._job, offset=offset)
        feed = None
        if self._opener is not None:
            job = replace(job, url=FEED, feed_format="mpegts", offset=0.0)
            feed = self._opener.reader()
        return AviSender(
            self._ffmpeg,
            self.panel,
            job,
            self._end,
            on_started=self._started,
            on_duration=self._duration,
            on_picture=self._picture_changed if request is None else None,
            feed=feed,
            on_seek=self._seek,
            request=request,
        )

    @property
    def finished(self) -> bool:
        return self._sender.finished

    @property
    def stopped_on_panel(self) -> bool:
        return self._sender.stopped_on_panel

    @property
    def peer(self) -> str | None:
        return self._sender.peer

    @property
    def played_to_end(self) -> bool | None:
        return self._sender.played_to_end

    @property
    def picture(self) -> Picture:
        return self._sender.picture

    async def start(self) -> None:
        if self._opener is not None:
            await self._opener.start()
        await self._sender.start()

    async def switch(self, request: Picture) -> bool:
        if self.request is None or (self._opener is not None and self._opener.finished):
            return False
        offset = self.now.current() if self.now.seekable else 0.0
        await self._sender.stop()
        self.request = request
        self._sender = self._transcoder(request, offset)
        await self._sender.start()
        return True

    def _started(self) -> None:
        self.now.run(True)
        async_dispatcher_send(self._relay.hass, SIGNAL_SESSION, self.panel.id)

    def _duration(self, duration: float) -> None:
        if self.now.duration is None:
            self.now.duration = duration
            async_dispatcher_send(self._relay.hass, SIGNAL_SESSION, self.panel.id)

    def _picture_changed(self) -> None:
        self._relay.hass.async_create_task(self._relay.async_replay(self))

    def _seek(self, position: float) -> None:
        self._relay.hass.async_create_task(self._relay.async_panel_seek(self, position))

    def _end(self) -> None:
        self._relay.hass.async_create_task(self._relay.async_session_ended(self))

    async def stop(self) -> None:
        await self._sender.stop()
        if self._opener is not None:
            await self._opener.stop()


def avi_job(panel: Panel, playable: Playable, offset: float) -> AviJob:
    """The AVI the panel's settings make of a source."""
    return AviJob(
        playable.url,
        playable.title,
        live=playable.live,
        offset=offset,
        fps=panel.fps,
        quality=panel.quality,
        channels=panel.channels,
        audio_codec=panel.audio_codec,
    )
