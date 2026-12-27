"""The panel's audio output: the select of an audio_router speaker on its ESPHome device.

  select:
    - platform: audio_router
      audio_router_id: ...
      name: "Audio output"

Found by that name on the panel's device, or set in the panel's options. Its options are the
router's output names; the panel's player offers them as sound modes.
"""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_OPTION,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event

from .audio import ESPHOME_DOMAIN

if TYPE_CHECKING:
    from .relay import Panel

_LOGGER = logging.getLogger(__name__)

SELECT_DOMAIN = "select"
SERVICE_SELECT_OPTION = "select_option"
OUTPUT_NAME = "audio output"
OUTPUT_SUFFIX = "_audio_output"
SWITCH_TIMEOUT_S = 3.0


def find_output_entity(hass: HomeAssistant, device_id: str | None) -> str | None:
    """The device's ESPHome select named "Audio output"."""
    if not device_id:
        return None
    for entry in er.async_entries_for_device(er.async_get(hass), device_id):
        if entry.domain != SELECT_DOMAIN or entry.platform != ESPHOME_DOMAIN:
            continue
        if (entry.original_name or "").strip().lower() == OUTPUT_NAME or entry.entity_id.endswith(OUTPUT_SUFFIX):
            return entry.entity_id
    return None


def output_names(hass: HomeAssistant, entity_id: str | None) -> list[str]:
    state = hass.states.get(entity_id) if entity_id else None
    return [str(o) for o in state.attributes.get("options") or []] if state is not None else []


class PanelOutput:
    """Read and set the panel's audio output."""

    def __init__(self, hass: HomeAssistant, panel: Panel) -> None:
        self._hass = hass
        self.panel = panel
        self.entity_id = panel.output_entity or find_output_entity(hass, panel.device_id)

    def options(self) -> list[str]:
        return output_names(self._hass, self.entity_id)

    def current(self) -> str | None:
        """The selected output, None while the panel is offline."""
        state = self._hass.states.get(self.entity_id) if self.entity_id else None
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        return state.state

    async def select(self, output: str) -> bool:
        """Returns once the panel plays on that output: its select reports it after the router switched,
        so a stream started next gets that output's format ('A'/'N'). False when the panel is offline,
        has no output of that name, or did not switch in time."""
        current = self.current()
        if current is None or output not in self.options():
            _LOGGER.warning("%s: no audio output '%s' to select", self.panel.name, output)
            return False
        if current == output:
            return True
        switched = asyncio.Event()

        @callback
        def _changed(event: Event[EventStateChangedData]) -> None:
            new_state = event.data["new_state"]
            if new_state is not None and new_state.state == output:
                switched.set()

        unsubscribe = async_track_state_change_event(self._hass, self.entity_id, _changed)
        try:
            await self._hass.services.async_call(
                SELECT_DOMAIN,
                SERVICE_SELECT_OPTION,
                {ATTR_ENTITY_ID: self.entity_id, ATTR_OPTION: output},
                blocking=True,
            )
            if self.current() != output:
                await asyncio.wait_for(switched.wait(), SWITCH_TIMEOUT_S)
        except HomeAssistantError as err:
            _LOGGER.warning("%s: selecting audio output '%s': %s", self.panel.name, output, err)
            return False
        except TimeoutError:
            _LOGGER.warning(
                "%s: audio output '%s' not reported within %.0f s",
                self.panel.name,
                output,
                SWITCH_TIMEOUT_S,
            )
            return False
        finally:
            unsubscribe()
        return True
