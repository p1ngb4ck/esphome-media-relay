from __future__ import annotations

import hashlib
import hmac
import logging

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.const import CONF_DEVICE_ID
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .audio import ESPHOME_DOMAIN
from .const import CONF_META_APP_SECRET, CONF_META_VERIFY_TOKEN, CONF_TYPE, DOMAIN, TYPE_PANEL
from .relay import esphome_entry_for_device

_LOGGER = logging.getLogger(__name__)

MESSENGER_WEBHOOK = "messenger_webhook"
MAX_BODY = 256 * 1024


def _panels(hass: HomeAssistant) -> list[dict]:
    panels = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        if entry.data.get(CONF_TYPE) != TYPE_PANEL:
            continue
        conf = {**entry.data, **entry.options}
        if conf.get(CONF_META_VERIFY_TOKEN):
            panels.append(conf)
    return panels


class MetaWebhookView(HomeAssistantView):
    url = "/api/esphome_media_relay/meta_webhook"
    name = "api:esphome_media_relay:meta_webhook"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    async def get(self, request: web.Request) -> web.Response:
        mode = request.query.get("hub.mode")
        token = request.query.get("hub.verify_token", "")
        challenge = request.query.get("hub.challenge", "")
        if mode == "subscribe" and any(
            hmac.compare_digest(str(conf[CONF_META_VERIFY_TOKEN]).encode(), token.encode("utf-8", "replace"))
            for conf in _panels(self._hass)
        ):
            return web.Response(text=challenge, content_type="text/plain")
        return web.Response(status=403)

    async def post(self, request: web.Request) -> web.Response:
        body = await request.read()
        if len(body) > MAX_BODY:
            return web.Response(status=413)
        signature = request.headers.get("X-Hub-Signature-256", "").encode("utf-8", "replace")
        text = body.decode("utf-8", errors="replace")
        signed = False
        for conf in _panels(self._hass):
            secret = str(conf.get(CONF_META_APP_SECRET) or "")
            if not secret:
                continue
            expected = "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(expected.encode(), signature):
                continue
            signed = True
            device_id = conf.get(CONF_DEVICE_ID)
            esphome_entry = esphome_entry_for_device(self._hass, device_id) if device_id else None
            name = esphome_entry.data.get("device_name") if esphome_entry is not None else None
            if not name:
                continue
            service = f"{str(name).replace('-', '_')}_{MESSENGER_WEBHOOK}"
            if not self._hass.services.has_service(ESPHOME_DOMAIN, service):
                _LOGGER.warning("Panel %s has no %s action", name, service)
                continue
            try:
                await self._hass.services.async_call(ESPHOME_DOMAIN, service, {"payload": text}, blocking=False)
            except HomeAssistantError as err:
                _LOGGER.warning("Forwarding a Meta webhook to %s failed: %s", name, err)
        if not signed:
            return web.Response(status=403)
        return web.Response(text="EVENT_RECEIVED", content_type="text/plain")
