"""The relay's Chromium (relay_core/browser.py, shared with the worker)."""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from .relay_core.browser import Browser, BrowserPool, Page  # noqa: F401

POOL_KEY = "esphome_media_relay_browser_pool"


def async_browser_pool(hass: HomeAssistant) -> BrowserPool:
    """The relay's Chromium pages (one Chromium for every panel)."""
    pool = hass.data.get(POOL_KEY)
    if pool is None:
        pool = hass.data[POOL_KEY] = BrowserPool(hass.async_add_executor_job, hass.config.path(".esphome_media_relay"))
    return pool
