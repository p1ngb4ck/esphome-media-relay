"""The panel's sound: its own audio actions, else a media player entity.

A panel's media player with `extended_api_services` offers Home Assistant these actions (ESPHome names them
esphome.<device name>_<action>, homeassistant/components/esphome/manager.py build_service_name):
  media_play_audio(url, announce), media_audio_command(command), media_set_volume(volume)
  media_cover() when it shows cover art: the playing sound's changed (GET /api/esphome_media_relay/cover)
and reports its state on its status text sensor, as JSON:
  {"extended_api":1, "port", "state" (IDLE/PLAYING/PAUSED/ANNOUNCING/...), "volume", "muted", "playlist",
   "video" (a video file of the panel's own plays or is paused), "pause",
   "formats": [[format, rate, channels, sample bytes, purpose (0 default, 1 announcement)]]}
Its media player itself is internal: this integration's player is the panel's only one. What it
plays is converted to one of those formats by Home Assistant's ESPHome ffmpeg proxy, as Home
Assistant does for an ESPHome media player it sees (homeassistant/components/esphome/media_player.py).

A panel without those actions plays its sound on a media player entity set up with it (as before).
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.components import media_source
from homeassistant.components.media_player import MediaPlayerEntityFeature, MediaPlayerState
from homeassistant.components.media_player.browse_media import async_process_play_media_url
from homeassistant.components.media_player.const import (
    ATTR_MEDIA_ANNOUNCE,
    ATTR_MEDIA_CONTENT_ID,
    ATTR_MEDIA_CONTENT_TYPE,
    ATTR_MEDIA_ENQUEUE,
    ATTR_MEDIA_EXTRA,
    ATTR_MEDIA_VOLUME_LEVEL,
    ATTR_MEDIA_VOLUME_MUTED,
    SERVICE_PLAY_MEDIA,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_SUPPORTED_FEATURES,
    SERVICE_MEDIA_NEXT_TRACK,
    SERVICE_MEDIA_PAUSE,
    SERVICE_MEDIA_PLAY,
    SERVICE_MEDIA_PREVIOUS_TRACK,
    SERVICE_MEDIA_STOP,
    SERVICE_VOLUME_DOWN,
    SERVICE_VOLUME_MUTE,
    SERVICE_VOLUME_SET,
    SERVICE_VOLUME_UP,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er

from .const import DOMAIN, HA_SOUND_PLAYER

if TYPE_CHECKING:
    from .relay import Panel

_LOGGER = logging.getLogger(__name__)

ESPHOME_DOMAIN = "esphome"
MEDIA_PLAYER_DOMAIN = "media_player"
SENSOR_DOMAIN = "sensor"
CONF_DEVICE_NAME = "device_name"  # homeassistant/components/esphome/const.py
MEDIA_PLAY = "media_play_audio"
MEDIA_COMMAND = "media_audio_command"
MEDIA_VOLUME = "media_set_volume"
MEDIA_COVER = "media_cover"
AUDIO_CALL_S = 10  # longest wait for the audio player to take a command
PURPOSE_ANNOUNCEMENT = 1
BUSY = (MediaPlayerState.PLAYING, MediaPlayerState.PAUSED, MediaPlayerState.BUFFERING)
MEDIA_STATES = {
    "IDLE": MediaPlayerState.IDLE,
    "PLAYING": MediaPlayerState.PLAYING,
    "ANNOUNCING": MediaPlayerState.PLAYING,
    "PAUSED": MediaPlayerState.PAUSED,
    "ON": MediaPlayerState.ON,
    "OFF": MediaPlayerState.OFF,
}
MEDIA_FEATURES = (
    MediaPlayerEntityFeature.PLAY_MEDIA
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_STEP
    | MediaPlayerEntityFeature.VOLUME_MUTE
    | MediaPlayerEntityFeature.MEDIA_ANNOUNCE
)
# Taken over from a media player entity, as far as it has them.
ENTITY_FEATURES = (
    MediaPlayerEntityFeature.VOLUME_SET
    | MediaPlayerEntityFeature.VOLUME_STEP
    | MediaPlayerEntityFeature.VOLUME_MUTE
    | MediaPlayerEntityFeature.PAUSE
    | MediaPlayerEntityFeature.PLAY
    | MediaPlayerEntityFeature.NEXT_TRACK
    | MediaPlayerEntityFeature.PREVIOUS_TRACK
    | MediaPlayerEntityFeature.SEEK
    | MediaPlayerEntityFeature.MEDIA_ANNOUNCE
    | MediaPlayerEntityFeature.MEDIA_ENQUEUE
)
ENTITY_SERVICES = {
    "STOP": SERVICE_MEDIA_STOP,
    "PAUSE": SERVICE_MEDIA_PAUSE,
    "PLAY": SERVICE_MEDIA_PLAY,
    "NEXT": SERVICE_MEDIA_NEXT_TRACK,
    "PREVIOUS": SERVICE_MEDIA_PREVIOUS_TRACK,
    "VOLUME_UP": SERVICE_VOLUME_UP,
    "VOLUME_DOWN": SERVICE_VOLUME_DOWN,
}


def media_status(hass: HomeAssistant, entity_id: str | None) -> dict[str, Any] | None:
    """The status a panel's extended_api_services report on its text sensor, None when it is not one."""
    state = hass.states.get(entity_id) if entity_id else None
    if state is None or not state.state.startswith("{"):
        return None
    try:
        status = json.loads(state.state)
    except ValueError:
        return None
    return status if isinstance(status, dict) and "extended_api" in status else None


def device_players(hass: HomeAssistant, device_id: str | None) -> list[str]:
    """The device's media players other than this integration's own."""
    if not device_id:
        return []
    return [
        entry.entity_id
        for entry in er.async_entries_for_device(er.async_get(hass), device_id)
        if entry.domain == MEDIA_PLAYER_DOMAIN and entry.platform != DOMAIN
    ]


def device_sensors(hass: HomeAssistant, device_id: str | None) -> list[str]:
    if not device_id:
        return []
    return [
        entry.entity_id
        for entry in er.async_entries_for_device(er.async_get(hass), device_id)
        if entry.domain == SENSOR_DOMAIN and entry.platform == ESPHOME_DOMAIN
    ]


def find_status_entity(hass: HomeAssistant, device_id: str | None) -> str | None:
    return next((e for e in device_sensors(hass, device_id) if media_status(hass, e) is not None), None)


def media_prefix(hass: HomeAssistant, esphome_entry: ConfigEntry | None) -> str | None:
    """esphome.<prefix>_media_play_audio etc., when the panel offers them."""
    name = esphome_entry.data.get(CONF_DEVICE_NAME) if esphome_entry is not None else None
    if not name:
        return None
    prefix = str(name).replace("-", "_")
    return prefix if hass.services.has_service(ESPHOME_DOMAIN, f"{prefix}_{MEDIA_PLAY}") else None


def esphome_device_id(hass: HomeAssistant, esphome_entry: ConfigEntry) -> str | None:
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), esphome_entry.entry_id)
    return devices[0].id if devices else None


def discover_panels(hass: HomeAssistant) -> list[tuple[str, str, ConfigEntry]]:
    """ESPHome devices that are media relay panels: (device id, name, ESPHome entry)."""
    found = []
    registry = dr.async_get(hass)
    for entry in hass.config_entries.async_entries(ESPHOME_DOMAIN):
        name = entry.data.get(CONF_DEVICE_NAME)
        link = bool(name) and hass.services.has_service(
            ESPHOME_DOMAIN, f"{str(name).replace('-', '_')}_relay_link_set"
        )
        for device in dr.async_entries_for_config_entry(registry, entry.entry_id):
            if link or media_prefix(hass, entry) or find_status_entity(hass, device.id):
                found.append((device.id, device.name_by_user or device.name or entry.title, entry))
    return found


async def resolve_url(hass: HomeAssistant, media_id: str, target: str | None) -> str:
    """A media source id or URL as a URL anyone can read (Home Assistant's own ones signed)."""
    if media_source.is_media_source_id(media_id):
        media_id = (await media_source.async_resolve_media(hass, media_id, target)).url
    return async_process_play_media_url(hass, media_id)


class NoAudioError(HomeAssistantError):
    """The panel has no way to play sound."""

    def __init__(self, name: str) -> None:
        super().__init__(f"{name} has no audio player")


class PanelAudio:
    """The sound of one panel, whichever way it plays."""

    def __init__(self, hass: HomeAssistant, panel: Panel) -> None:
        self._hass = hass
        self.panel = panel
        to_player = panel.ha_sound == HA_SOUND_PLAYER
        self.prefix = None if to_player else media_prefix(hass, panel.esphome_entry)
        # The media player entity: the one set up with the panel, else (sound to a media player) the
        # panel device's own.
        self.entity = panel.audio_entity
        if to_player and not self.entity:
            self.entity = next(iter(device_players(hass, panel.device_id)), None)

    @property
    def available(self) -> bool:
        return bool(self.prefix or self.entity)

    @property
    def status(self) -> dict[str, Any] | None:
        panel = self.panel
        status = media_status(self._hass, panel.status_entity)
        if status is None and panel.device_id:
            panel.status_entity = find_status_entity(self._hass, panel.device_id)
            status = media_status(self._hass, panel.status_entity)
        return status

    def followed(self) -> list[str]:
        """The entities whose changes may change the sound's state."""
        entities = device_sensors(self._hass, self.panel.device_id)
        if self.entity:
            entities.append(self.entity)
        return entities

    def state(self) -> MediaPlayerState | None:
        if self.prefix:
            status = self.status
            return MEDIA_STATES.get(str(status.get("state")), MediaPlayerState.IDLE) if status else None
        state = self._hass.states.get(self.entity) if self.entity else None
        if state is None:
            return None
        try:
            return MediaPlayerState(state.state)
        except ValueError:
            return None

    def busy(self) -> bool:
        return self.state() in BUSY

    def attributes(self) -> dict[str, Any]:
        """The media player entity's attributes (nothing with the panel's own actions)."""
        if self.prefix or not self.entity:
            return {}
        state = self._hass.states.get(self.entity)
        return dict(state.attributes) if state is not None else {}

    def volume(self) -> float | None:
        if self.prefix:
            status = self.status
            return float(status["volume"]) if status and "volume" in status else None
        return self.attributes().get(ATTR_MEDIA_VOLUME_LEVEL)

    def muted(self) -> bool | None:
        if self.prefix:
            status = self.status
            return bool(status["muted"]) if status and "muted" in status else None
        return self.attributes().get(ATTR_MEDIA_VOLUME_MUTED)

    def features(self) -> MediaPlayerEntityFeature:
        if self.prefix:
            features = MEDIA_FEATURES
            if (self.status or {}).get("pause"):
                features |= MediaPlayerEntityFeature.PAUSE | MediaPlayerEntityFeature.PLAY
            return features
        if not self.entity or not (attributes := self.attributes()):
            return MediaPlayerEntityFeature(0)
        return MediaPlayerEntityFeature(attributes.get(ATTR_SUPPORTED_FEATURES, 0)) & ENTITY_FEATURES

    # --- commands ---------------------------------------------------------------------------

    async def play(self, media_type: str, media_id: str, options: dict[str, Any], target: str | None) -> None:
        if self.prefix:
            await self._media_play(media_id, bool(options.get(ATTR_MEDIA_ANNOUNCE)), target)
            return
        if not self.entity:
            raise NoAudioError(self.panel.name)
        data: dict[str, Any] = {
            ATTR_ENTITY_ID: self.entity,
            ATTR_MEDIA_CONTENT_ID: media_id,
            ATTR_MEDIA_CONTENT_TYPE: media_type,
        }
        for key in (ATTR_MEDIA_ENQUEUE, ATTR_MEDIA_ANNOUNCE, ATTR_MEDIA_EXTRA):
            if options.get(key):
                data[key] = options[key]
        await self._entity_call(SERVICE_PLAY_MEDIA, data)

    async def _media_play(self, media_id: str, announce: bool, target: str | None) -> None:
        url = await resolve_url(self._hass, media_id, target)
        await self.play_url(self._converted(url, announce), announce)

    async def play_url(self, url: str, announce: bool) -> None:
        """Play a URL the panel's own player can read as it is."""
        await self._media_call(MEDIA_PLAY, {"url": url, "announce": announce})

    def media_format(self, announce: bool = False) -> list[Any] | None:
        """[format, rate, channels, sample bytes, purpose] the panel's player decodes."""
        formats = [f for f in (self.status or {}).get("formats", []) if isinstance(f, list) and len(f) == 5]
        chosen = next((f for f in formats if announce and f[4] == PURPOSE_ANNOUNCEMENT), None)
        return chosen or next((f for f in formats if f[4] != PURPOSE_ANNOUNCEMENT), None)

    def _converted(self, url: str, announce: bool) -> str:
        """Through Home Assistant's ESPHome ffmpeg proxy, into a format the panel's player decodes."""
        chosen = self.media_format(announce)
        if chosen is None or not self.panel.device_id or not url.startswith(("http://", "https://")):
            return url
        try:
            from homeassistant.components.esphome.ffmpeg_proxy import (  # noqa: PLC0415
                async_create_proxy_url,
            )

            proxy = async_create_proxy_url(
                self._hass,
                self.panel.device_id,
                url,
                media_format=str(chosen[0]),
                rate=int(chosen[1]) or None,
                channels=int(chosen[2]) or None,
                width=int(chosen[3]) or None,
            )
        except (ImportError, KeyError, ValueError, TypeError) as err:
            _LOGGER.debug("No ffmpeg proxy for %s: %s", self.panel.name, err)
            return url
        return async_process_play_media_url(self._hass, proxy)

    async def command(self, command: str) -> None:
        """STOP, PAUSE, PLAY, NEXT, PREVIOUS, VOLUME_UP, VOLUME_DOWN."""
        if self.prefix:
            await self._media_call(MEDIA_COMMAND, {"command": command})
        elif self.entity:
            await self._entity_call(ENTITY_SERVICES[command], {ATTR_ENTITY_ID: self.entity})
        else:
            raise NoAudioError(self.panel.name)

    async def cover_changed(self) -> None:
        """The panel fetches the playing sound's cover art again, when it shows any."""
        if not self.prefix or not self._hass.services.has_service(ESPHOME_DOMAIN, f"{self.prefix}_{MEDIA_COVER}"):
            return
        try:
            await self._media_call(MEDIA_COVER, {})
        except HomeAssistantError as err:
            _LOGGER.debug("Cover art on %s: %s", self.panel.name, err)

    async def stop_if_busy(self) -> None:
        if self.available and self.busy():
            await self.command("STOP")

    async def set_volume(self, volume: float) -> None:
        if self.prefix:
            await self._media_call(MEDIA_VOLUME, {"volume": float(volume)})
        elif self.entity:
            await self._entity_call(
                SERVICE_VOLUME_SET, {ATTR_ENTITY_ID: self.entity, ATTR_MEDIA_VOLUME_LEVEL: volume}
            )
        else:
            raise NoAudioError(self.panel.name)

    async def mute(self, mute: bool) -> None:
        if self.prefix:
            await self._media_call(MEDIA_COMMAND, {"command": "MUTE" if mute else "UNMUTE"})
        elif self.entity:
            await self._entity_call(
                SERVICE_VOLUME_MUTE, {ATTR_ENTITY_ID: self.entity, ATTR_MEDIA_VOLUME_MUTED: mute}
            )
        else:
            raise NoAudioError(self.panel.name)

    async def _media_call(self, action: str, data: dict[str, Any]) -> None:
        await self._bounded(ESPHOME_DOMAIN, f"{self.prefix}_{action}", data)

    async def _entity_call(self, service: str, data: dict[str, Any]) -> None:
        await self._bounded(MEDIA_PLAYER_DOMAIN, service, data)

    async def _bounded(self, domain: str, service: str, data: dict[str, Any]) -> None:
        """One that never answers must not hold up every later command."""
        try:
            async with asyncio.timeout(AUDIO_CALL_S):
                await self._hass.services.async_call(domain, service, data, blocking=True)
        except TimeoutError:
            _LOGGER.warning("%s.%s for %s took over %d s: given up", domain, service, self.panel.name, AUDIO_CALL_S)
