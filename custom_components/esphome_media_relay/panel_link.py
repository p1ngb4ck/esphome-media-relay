from __future__ import annotations

from collections.abc import Awaitable, Callable
import functools
import logging
import secrets
from typing import Any

from aiohttp import web

from homeassistant.const import ATTR_DOMAIN, ATTR_SERVICE, EVENT_SERVICE_REGISTERED, STATE_UNAVAILABLE
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.http import KEY_AUTHENTICATED, KEY_HASS
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

ESPHOME_DOMAIN = "esphome"
ACTION = "relay_link_set"
KEY_PANEL = f"{DOMAIN}_panel"


def new_token() -> str:
    return secrets.token_hex(24)


def authorized(request: web.Request) -> bool:
    if request.get(KEY_AUTHENTICATED):
        return True
    header = request.headers.get("Authorization", "")
    if not header.startswith("Bearer "):
        return False
    token = header[7:].strip().encode("utf-8", "replace")
    relay = request.app[KEY_HASS].data.get(DOMAIN)
    if not token or relay is None:
        return False
    for panel in relay.panels.values():
        if panel.link_token and secrets.compare_digest(panel.link_token.encode(), token):
            request[KEY_PANEL] = panel
            return True
    return False


def token_panel(request: web.Request) -> Any:
    """The panel whose token the request came with; None: it came with a Home Assistant login."""
    return request.get(KEY_PANEL)


def panel_auth(handler: Callable[..., Awaitable[web.StreamResponse]]) -> Callable[..., Awaitable[web.StreamResponse]]:
    @functools.wraps(handler)
    async def wrapper(self: Any, request: web.Request, *args: Any, **kwargs: Any) -> web.StreamResponse:
        if not authorized(request):
            return web.Response(status=401)
        return await handler(self, request, *args, **kwargs)

    return wrapper


class PanelLink:
    def __init__(self, hass: HomeAssistant, panel: Any) -> None:
        self._hass = hass
        self._panel = panel
        self._pushed = False
        self._pushing = False
        self._unsubs: list[CALLBACK_TYPE] = []

    @property
    def _service(self) -> str | None:
        entry = self._panel.esphome_entry
        name = entry.data.get("device_name") if entry is not None else None
        return f"{str(name).replace('-', '_')}_{ACTION}" if name else None

    def _entities(self) -> list[str]:
        if not self._panel.device_id:
            return []
        return [
            entry.entity_id
            for entry in er.async_entries_for_device(er.async_get(self._hass), self._panel.device_id)
            if entry.platform == ESPHOME_DOMAIN
        ]

    def _any_online(self, entity_ids: list[str]) -> bool:
        return any(
            (state := self._hass.states.get(entity_id)) is not None and state.state != STATE_UNAVAILABLE
            for entity_id in entity_ids
        )

    @callback
    def start(self) -> None:
        if self._service is None:
            return
        entity_ids = self._entities()
        if entity_ids:
            self._unsubs.append(async_track_state_change_event(self._hass, entity_ids, self._changed))
        self._unsubs.append(self._hass.bus.async_listen(EVENT_SERVICE_REGISTERED, self._registered))
        if self._any_online(entity_ids):
            self._schedule()

    @callback
    def stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()

    @callback
    def _changed(self, event: Event[EventStateChangedData]) -> None:
        new_state = event.data.get("new_state")
        if new_state is None or new_state.state == STATE_UNAVAILABLE:
            self._pushed = False
            return
        if not self._pushed:
            self._schedule()

    @callback
    def _registered(self, event: Event) -> None:
        if event.data.get(ATTR_DOMAIN) == ESPHOME_DOMAIN and event.data.get(ATTR_SERVICE) == self._service:
            self._pushed = False
            self._schedule()

    @callback
    def _schedule(self) -> None:
        if self._pushing:
            return
        self._pushing = True
        self._hass.async_create_background_task(self.async_push(), f"{DOMAIN} link {self._panel.name}")

    async def async_push(self) -> None:
        try:
            await self._push()
        finally:
            self._pushing = False

    async def _push(self) -> None:
        service = self._service
        if service is None or not self._hass.services.has_service(ESPHOME_DOMAIN, service):
            return
        try:
            base = get_url(self._hass, allow_external=False, allow_cloud=False)
        except NoURLAvailableError:
            _LOGGER.warning("%s: no internal URL of Home Assistant to give the panel", self._panel.name)
            return
        try:
            await self._hass.services.async_call(
                ESPHOME_DOMAIN,
                service,
                {"url": f"{base}/api/{DOMAIN}", "token": self._panel.link_token, "port": int(self._panel.port)},
                blocking=True,
            )
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("%s: relay_link_set not delivered: %s", self._panel.name, err)
            return
        self._pushed = True
