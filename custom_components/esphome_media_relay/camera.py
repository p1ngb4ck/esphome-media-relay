from __future__ import annotations

from homeassistant.components.camera import Camera, CameraEntityFeature
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_DEVICE_ID
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN
from .relay import Relay

RTSP_PORT = 554


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    device_id = entry.data.get(CONF_DEVICE_ID)
    device = dr.async_get(hass).async_get(device_id) if device_id else None
    async_add_entities([PanelStreamCamera(hass.data[DOMAIN], entry, device)])


class PanelStreamCamera(Camera):
    _attr_has_entity_name = True
    _attr_name = "Camera stream"
    _attr_icon = "mdi:cctv"
    _attr_supported_features = CameraEntityFeature.STREAM

    def __init__(self, relay: Relay, entry: ConfigEntry, device: dr.DeviceEntry | None) -> None:
        super().__init__()
        self._relay = relay
        self._entry_id = entry.entry_id
        self._attr_unique_id = f"{entry.entry_id}_camera_stream"
        if device is not None:
            self.device_entry = device
        else:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, entry.entry_id)},
                name=entry.title,
                manufacturer="ESPHome",
                model="ESP32-P4 panel",
            )

    async def stream_source(self) -> str | None:
        panel = self._relay.panels.get(self._entry_id)
        if panel is None or not panel.address:
            return None
        address = panel.address
        if ":" in address and not address.startswith("["):
            address = f"[{address}]"
        return f"rtsp://{address}:{RTSP_PORT}/"

    async def async_camera_image(self, width: int | None = None, height: int | None = None) -> bytes | None:
        return None
