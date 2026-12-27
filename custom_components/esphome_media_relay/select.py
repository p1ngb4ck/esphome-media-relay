"""The panel's keyboard layouts in Home Assistant.

The panel's "Keyboard device" select (keyboard_layouts: device_select) picks a
keyboard's standard or a device, its "Keyboard device layout" sensor shows that one's layout. This
select offers every layout the relay serves (keyboard_layouts.py) and sets the one picked through the
panel's relay_keyboard_layout action; "standard": none of its own.
"""

from __future__ import annotations

from collections.abc import Callable

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_DEVICE_ID, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_state_change_event

from .audio import CONF_DEVICE_NAME, ESPHOME_DOMAIN
from .const import DOMAIN
from .keyboard_layouts import SIGNAL_KEYBOARD
from .relay import Panel, Relay

DEVICE_SELECT_NAME = "keyboard device"
LAYOUT_SENSOR_NAME = "keyboard device layout"
ACTION = "relay_keyboard_layout"
STANDARD = "standard"
NONE_WORDS = ("standard", "own", "")  # the sensor's words for none of its own


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback) -> None:
    device_id = entry.data.get(CONF_DEVICE_ID)
    device = dr.async_get(hass).async_get(device_id) if device_id else None
    async_add_entities([KeyboardLayoutSelect(hass.data[DOMAIN], entry, device)])


def _find(hass: HomeAssistant, device_id: str | None, domain: str, name: str) -> str | None:
    """The panel's ESPHome entity of that domain and name."""
    if not device_id:
        return None
    for entry in er.async_entries_for_device(er.async_get(hass), device_id):
        if entry.domain == domain and entry.platform == ESPHOME_DOMAIN and (entry.original_name or "").strip().lower() == name:
            return entry.entity_id
    return None


class KeyboardLayoutSelect(SelectEntity):
    """The layout of the keyboard device the panel's "Keyboard device" select picks."""

    _attr_has_entity_name = True
    _attr_name = "Keyboard layout"
    _attr_icon = "mdi:keyboard-settings"

    def __init__(self, relay: Relay, entry: ConfigEntry, device: dr.DeviceEntry | None) -> None:
        self._relay = relay
        self._entry_id = entry.entry_id
        self._attr_unique_id = f"{entry.entry_id}_keyboard_layout"
        if device is not None:
            self.device_entry = device
        else:
            self._attr_device_info = DeviceInfo(
                identifiers={(DOMAIN, entry.entry_id)},
                name=entry.title,
                manufacturer="ESPHome",
                model="ESP32-P4 panel",
            )
        self._attr_options = [STANDARD, *relay.keyboard.names]
        self._device_select: str | None = None
        self._layout_sensor: str | None = None
        self._unwatch: Callable[[], None] | None = None

    @property
    def _panel(self) -> Panel:
        return self._relay.panels[self._entry_id]

    async def async_added_to_hass(self) -> None:
        self._watch()
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_KEYBOARD, self._layouts_changed))
        # The panel's entities may come later (ESPHome connecting after this): found then.
        self.async_on_remove(self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_changed))
        self._refresh()

    @callback
    def _watch(self) -> None:
        device_select = _find(self.hass, self._panel.device_id, "select", DEVICE_SELECT_NAME)
        layout_sensor = _find(self.hass, self._panel.device_id, "sensor", LAYOUT_SENSOR_NAME)
        if (device_select, layout_sensor) == (self._device_select, self._layout_sensor):
            return
        self._device_select, self._layout_sensor = device_select, layout_sensor
        if self._unwatch is not None:
            self._unwatch()
            self._unwatch = None
        watched = [e for e in (device_select, layout_sensor) if e]
        if watched:
            self._unwatch = async_track_state_change_event(self.hass, watched, self._changed)

    async def async_will_remove_from_hass(self) -> None:
        if self._unwatch is not None:
            self._unwatch()
            self._unwatch = None

    @callback
    def _registry_changed(self, _event: Event) -> None:
        if self._device_select is not None and self._layout_sensor is not None:
            return
        self._watch()
        self._refresh()
        self.async_write_ha_state()

    @callback
    def _changed(self, _event: Event[EventStateChangedData]) -> None:
        self._refresh()
        self.async_write_ha_state()

    @callback
    def _layouts_changed(self) -> None:
        self._refresh()
        self.async_write_ha_state()

    def _state(self, entity_id: str | None) -> str | None:
        state = self.hass.states.get(entity_id) if entity_id else None
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        return state.state

    @callback
    def _refresh(self) -> None:
        names = self._relay.keyboard.names
        layout = self._state(self._layout_sensor)
        device = self._state(self._device_select)
        options = [STANDARD, *names]
        # A layout the panel has that the relay does not serve (any more) stays shown.
        if layout is not None and layout not in NONE_WORDS and layout not in names:
            options.append(layout)
        self._attr_options = options
        self._attr_available = layout is not None and device is not None
        self._attr_current_option = None if layout is None else STANDARD if layout in NONE_WORDS else layout

    def _action(self) -> str | None:
        entry = self._panel.esphome_entry
        name = entry.data.get(CONF_DEVICE_NAME) if entry is not None else None
        if not name:
            return None
        action = f"{str(name).replace('-', '_')}_{ACTION}"
        return action if self.hass.services.has_service(ESPHOME_DOMAIN, action) else None

    async def async_select_option(self, option: str) -> None:
        device = self._state(self._device_select)
        action = self._action()
        if device is None or action is None:
            raise HomeAssistantError(f"The panel or its {ACTION} action is not there")
        await self.hass.services.async_call(
            ESPHOME_DOMAIN,
            action,
            {"device": device, "layout": "" if option == STANDARD else option},
            blocking=True,
        )
