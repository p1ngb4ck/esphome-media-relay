from __future__ import annotations

from aioesphomeapi import MediaPlayerInfo

from homeassistant.components.esphome.entry_data import RuntimeEntryData
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN

HIDDEN = f"{DOMAIN}_hidden_players"


def _mac(esphome_entry: ConfigEntry | None) -> str:
    return (esphome_entry.unique_id or "").upper() if esphome_entry is not None else ""


def install(hass: HomeAssistant) -> None:
    hass.data.setdefault(HIDDEN, set())
    original = RuntimeEntryData.async_update_static_infos
    if getattr(original, DOMAIN, False):
        return

    async def update(self, hass_, entry, infos, mac, *args, **kwargs):
        if mac and mac.upper() in hass_.data.get(HIDDEN, ()):
            infos = [info for info in infos if not isinstance(info, MediaPlayerInfo)]
        return await original(self, hass_, entry, infos, mac, *args, **kwargs)

    setattr(update, DOMAIN, True)
    RuntimeEntryData.async_update_static_infos = update


async def async_hide(hass: HomeAssistant, esphome_entry: ConfigEntry | None) -> None:
    mac = _mac(esphome_entry)
    hidden = hass.data.setdefault(HIDDEN, set())
    if not mac or mac in hidden:
        return
    hidden.add(mac)
    data = getattr(esphome_entry, "runtime_data", None)
    if data is None or data.device_info is None:
        return
    infos = [info for by_key in data.info.values() for info in by_key.values()]
    await data.async_update_static_infos(hass, esphome_entry, infos, mac)
    data.async_save_to_store()


async def async_show(hass: HomeAssistant, esphome_entry: ConfigEntry | None) -> None:
    mac = _mac(esphome_entry)
    hidden = hass.data.setdefault(HIDDEN, set())
    if not mac or mac not in hidden:
        return
    hidden.discard(mac)
    await hass.config_entries.async_reload(esphome_entry.entry_id)
