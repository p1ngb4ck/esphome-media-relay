"""An ESPHome panel as one media player for pictures and sound.

Pictures play through the relay; sound, announcements, volume and the player controls are those of
the panel's audio player (audio.py), whose state this player shows while no picture plays. Its sound
modes are the panel's audio outputs (output.py).
"""

from __future__ import annotations

from typing import Any
from urllib.parse import quote, unquote

from homeassistant.components import media_source
from homeassistant.components.media_player import (
    BrowseError,
    BrowseMedia,
    MediaClass,
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
    MediaType,
)
from homeassistant.components.media_player.const import (
    ATTR_MEDIA_ALBUM_NAME,
    ATTR_MEDIA_ARTIST,
    ATTR_MEDIA_CONTENT_ID,
    ATTR_MEDIA_CONTENT_TYPE,
    ATTR_MEDIA_DURATION,
    ATTR_MEDIA_POSITION,
    ATTR_MEDIA_POSITION_UPDATED_AT,
    ATTR_MEDIA_SEEK_POSITION,
    ATTR_MEDIA_TITLE,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_ENTITY_PICTURE,
    CONF_DEVICE_ID,
    SERVICE_MEDIA_SEEK,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from .const import DOMAIN, ID_CAMERAS, ID_ROOT, ID_SOURCE, ID_TV, SIGNAL_SESSION
from .audio import MEDIA_PLAYER_DOMAIN, NoAudioError, PanelAudio
from .output import PanelOutput
from .relay import NowPlaying, Panel, Relay
from .sources import Channel, SourceError

CONTENT_TYPE = "relay"
NO_GROUP = "~"  # path part of the folder holding a source's channels without a group

OWN_FEATURES = (
    MediaPlayerEntityFeature.PLAY_MEDIA
    | MediaPlayerEntityFeature.BROWSE_MEDIA
    | MediaPlayerEntityFeature.STOP
    | MediaPlayerEntityFeature.MEDIA_ENQUEUE
)
# What this player shows of a media player entity while no picture plays.
MIRRORED = {
    "_attr_media_title": ATTR_MEDIA_TITLE,
    "_attr_media_artist": ATTR_MEDIA_ARTIST,
    "_attr_media_album_name": ATTR_MEDIA_ALBUM_NAME,
    "_attr_media_content_id": ATTR_MEDIA_CONTENT_ID,
    "_attr_media_content_type": ATTR_MEDIA_CONTENT_TYPE,
    "_attr_media_duration": ATTR_MEDIA_DURATION,
    "_attr_media_position": ATTR_MEDIA_POSITION,
    "_attr_media_position_updated_at": ATTR_MEDIA_POSITION_UPDATED_AT,
    "_attr_media_image_url": ATTR_ENTITY_PICTURE,
}


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    device_id = entry.data.get(CONF_DEVICE_ID)
    device = dr.async_get(hass).async_get(device_id) if device_id else None
    async_add_entities([PanelPlayer(hass.data[DOMAIN], entry, device)])


def _playable(item: BrowseMedia) -> bool:
    return item.media_content_type.startswith(("audio/", "video/"))


def _folder(media_id: str, title: str, thumbnail: str | None = None) -> BrowseMedia:
    return BrowseMedia(
        media_class=MediaClass.DIRECTORY,
        media_content_id=media_id,
        media_content_type=CONTENT_TYPE,
        title=title,
        can_play=False,
        can_expand=True,
        thumbnail=thumbnail,
    )


def _item(channel: Channel, media_class: MediaClass = MediaClass.CHANNEL) -> BrowseMedia:
    return BrowseMedia(
        media_class=media_class,
        media_content_id=channel.media_id,
        media_content_type=MediaType.CHANNEL,
        title=channel.name,
        can_play=True,
        can_expand=False,
        thumbnail=channel.thumbnail,
    )


class PanelPlayer(MediaPlayerEntity):
    """Pictures and sound on one panel."""

    _attr_has_entity_name = True
    _attr_name = "Player"
    _attr_device_class = MediaPlayerDeviceClass.TV
    _attr_media_image_remotely_accessible = True  # the audio player's own picture URL, as it is

    def __init__(self, relay: Relay, entry: ConfigEntry, device: dr.DeviceEntry | None) -> None:
        self._relay = relay
        self._entry_id = entry.entry_id
        self._attr_unique_id = entry.entry_id
        if device is not None:
            # On the panel's ESPHome device, next to its audio player.
            self.device_entry = device
        else:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, entry.entry_id)},
                name=entry.title,
                manufacturer="ESPHome",
                model="ESP32-P4 panel",
            )

    @property
    def _panel(self) -> Panel:
        return self._relay.panels[self._entry_id]

    @property
    def _audio(self) -> PanelAudio:
        return PanelAudio(self.hass, self._panel)

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_SESSION, self._session_changed))
        if followed := self._audio.followed():
            self.async_on_remove(async_track_state_change_event(self.hass, followed, self._audio_changed))
        if output := PanelOutput(self.hass, self._panel).entity_id:
            self.async_on_remove(async_track_state_change_event(self.hass, [output], self._output_changed))
        self._refresh()

    @callback
    def _session_changed(self, panel_id: str) -> None:
        if panel_id == self._entry_id:
            self._refresh()
            self.async_write_ha_state()

    @callback
    def _audio_changed(self, event: Event[EventStateChangedData]) -> None:
        self._refresh()
        self.async_write_ha_state()

    @callback
    def _output_changed(self, event: Event[EventStateChangedData]) -> None:
        old, new = event.data["old_state"], event.data["new_state"]
        default = self._panel.default_output
        online = new is not None and new.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
        was_online = old is not None and old.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
        if default and online and not was_online and new.state != default:
            # The panel came online: its default output, as set in its options.
            self.hass.async_create_task(PanelOutput(self.hass, self._panel).select(default))
        self._refresh()
        self.async_write_ha_state()

    @callback
    def _refresh(self) -> None:
        panel = self._panel
        audio = self._audio
        self._relay.follow_playlist(panel)
        self._attr_supported_features = OWN_FEATURES | audio.features()
        output = PanelOutput(self.hass, panel)
        self._attr_sound_mode_list = output.options() or None
        self._attr_sound_mode = output.current()
        if self._attr_sound_mode_list and self._attr_sound_mode is not None:
            self._attr_supported_features |= MediaPlayerEntityFeature.SELECT_SOUND_MODE
        self._attr_volume_level = audio.volume()
        self._attr_is_volume_muted = audio.muted()
        for name in MIRRORED:
            setattr(self, name, None)
        if self._relay.now_playing(panel) is not None:
            self._attr_state = MediaPlayerState.PLAYING
            if (playing := self._relay.playing.get(panel.id)) is not None:
                self._show(playing, MediaType.VIDEO)
            self._steps(playing)
            return
        state = audio.state()
        self._attr_state = MediaPlayerState.IDLE if state is None else state
        self._relay.follow_audio(panel, state)
        playing = self._relay.playing.get(panel.id)
        self._steps(playing)
        if audio.prefix:
            # The panel's own player says nothing of what it plays: what it was told to play.
            if playing is not None and state in (MediaPlayerState.PLAYING, MediaPlayerState.PAUSED):
                self._show(playing, MediaType.MUSIC)
            return
        attributes = audio.attributes()
        for name, attribute in MIRRORED.items():
            setattr(self, name, attributes.get(attribute))

    @callback
    def _steps(self, playing: NowPlaying | None) -> None:
        """Next / previous: through the queue, or to the channel or file next to what plays; play: on
        with what was stopped on the panel."""
        if self._relay.can_resume(self._panel):
            self._attr_supported_features |= MediaPlayerEntityFeature.PLAY
        if self._relay.queue_size(self._panel) > 1 or (playing is not None and Relay.has_neighbours(playing.media_id)):
            self._attr_supported_features |= (
                MediaPlayerEntityFeature.NEXT_TRACK | MediaPlayerEntityFeature.PREVIOUS_TRACK
            )

    @callback
    def _show(self, playing: NowPlaying, content_type: MediaType) -> None:
        self._attr_media_title = playing.title
        self._attr_media_image_url = playing.image
        self._attr_media_content_type = content_type
        self._attr_media_duration = playing.duration
        self._attr_media_position = playing.position
        self._attr_media_position_updated_at = playing.updated_at
        if playing.seekable:
            self._attr_supported_features |= MediaPlayerEntityFeature.SEEK

    async def async_play_media(self, media_type: MediaType | str, media_id: str, **kwargs: Any) -> None:
        await self._relay.async_play_media(self._panel, media_type, media_id, kwargs, self.entity_id)

    async def async_media_stop(self) -> None:
        if self._relay.now_playing(self._panel) is not None:
            await self._relay.async_stop(self._panel)
            await self._relay.async_restore_output(self._panel)
        else:
            await self._relay.async_stop_audio(self._panel)

    async def async_select_sound_mode(self, sound_mode: str) -> None:
        if not await PanelOutput(self.hass, self._panel).select(sound_mode):
            raise HomeAssistantError(f"{self._panel.name} has no audio output '{sound_mode}' to select")

    async def async_media_play(self) -> None:
        if (
            self._relay.now_playing(self._panel) is None
            and self._audio.state() != MediaPlayerState.PAUSED
            and self._relay.can_resume(self._panel)
        ):
            await self._relay.async_resume(self._panel, self.entity_id)
            return
        await self._audio.command("PLAY")

    async def async_media_pause(self) -> None:
        await self._audio.command("PAUSE")

    async def async_media_next_track(self) -> None:
        await self._step(1)

    async def async_media_previous_track(self) -> None:
        await self._step(-1)

    async def _step(self, step: int) -> None:
        playing = self._relay.playing.get(self._panel.id)
        if self._relay.queue_size(self._panel) > 1 or (playing is not None and Relay.has_neighbours(playing.media_id)):
            await self._relay.async_step(self._panel, step, self.entity_id)
        else:
            await self._audio.command("NEXT" if step > 0 else "PREVIOUS")

    async def async_media_seek(self, position: float) -> None:
        playing = self._relay.playing.get(self._panel.id)
        if playing is not None and playing.seekable:
            await self._relay.async_seek(self._panel, position)
            return
        entity_id = self._audio.entity
        if not entity_id:
            raise NoAudioError(self._panel.name)
        await self.hass.services.async_call(
            MEDIA_PLAYER_DOMAIN,
            SERVICE_MEDIA_SEEK,
            {ATTR_ENTITY_ID: entity_id, ATTR_MEDIA_SEEK_POSITION: position},
            blocking=True,
            context=self._context,
        )

    async def async_set_volume_level(self, volume: float) -> None:
        await self._audio.set_volume(volume)

    async def async_volume_up(self) -> None:
        await self._audio.command("VOLUME_UP")

    async def async_volume_down(self) -> None:
        await self._audio.command("VOLUME_DOWN")

    async def async_mute_volume(self, mute: bool) -> None:
        await self._audio.mute(mute)

    async def async_browse_media(
        self, media_content_type: MediaType | str | None = None, media_content_id: str | None = None
    ) -> BrowseMedia:
        if media_content_id in (None, "", ID_ROOT):
            return await self._browse_root()
        if media_source.is_media_source_id(media_content_id):
            item = await media_source.async_browse_media(self.hass, media_content_id, content_filter=_playable)
            self._relay.remember_thumbnails(item.children or [], media_content_id)
            return item
        if media_content_id == ID_TV:
            root = _folder(ID_TV, "Live TV")
            root.children = [
                _folder(f"{ID_SOURCE}{source.entry_id}", source.title) for source in self._relay.sources.values()
            ]
            return root
        if media_content_id.startswith(ID_SOURCE):
            return await self._browse_source(media_content_id)
        if media_content_id == ID_CAMERAS:
            root = _folder(ID_CAMERAS, "Cameras")
            root.children = [_item(c, MediaClass.VIDEO) for c in self._relay.camera_channels()]
            return root
        raise BrowseError(f"Unknown media {media_content_id}")

    async def _browse_root(self) -> BrowseMedia:
        root = _folder(ID_ROOT, self._panel.name)
        root.children = []
        if self._relay.sources:
            root.children.append(_folder(ID_TV, "Live TV"))
        if self._relay.camera_channels():
            root.children.append(_folder(ID_CAMERAS, "Cameras"))
        try:
            root.children.append(await media_source.async_browse_media(self.hass, None, content_filter=_playable))
        except BrowseError:
            pass
        return root

    async def _browse_source(self, media_content_id: str) -> BrowseMedia:
        entry_id, _, part = media_content_id[len(ID_SOURCE) :].partition("/")
        source = self._relay.sources.get(entry_id)
        if source is None:
            raise BrowseError(f"Unknown source {entry_id}")
        try:
            channels = await source.async_channels()
        except SourceError as err:
            raise BrowseError(str(err)) from err
        groups = list(dict.fromkeys(c.group for c in channels))
        if not part and len(groups) > 1:
            # Bouquets / playlist groups first, their channels one level down.
            folder = _folder(media_content_id, source.title)
            folder.children = [
                _folder(f"{ID_SOURCE}{entry_id}/{quote(name, safe='') if name else NO_GROUP}", name or "Other")
                for name in groups
            ]
            return folder
        group = "" if part == NO_GROUP else unquote(part)
        folder = _folder(media_content_id, group or source.title)
        folder.children = [_item(c) for c in channels if not part or c.group == group]
        self._relay.remember_thumbnails(folder.children)
        return folder
