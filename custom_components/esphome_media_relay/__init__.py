"""ESPHome Media Relay: play TV, cameras and Home Assistant media on ESPHome panels.

Each panel is one media_player for pictures and sound (Home Assistant's media browser, automations,
announcements); the panel's own channel dropdown reads the same channels over this integration's
HTTP API (Bearer token):

    GET  /api/esphome_media_relay/channels[?refresh=1]      {"channels": [{"name", "ref"}]}
    POST /api/esphome_media_relay/play {"ref", "port", "width", "height", "turns"[, "host"]}   play ref on the caller
         (or host) in the picture the panel asks for; the same ref again changes only the picture
    POST /api/esphome_media_relay/stop                      stop what plays on the caller

and the panels' own audio players fetch their sound from GET /api/esphome_media_relay/audio/<id> (signed URL).
What else the panels ask for (Home Assistant media, their settings): panel_api.py.

esphome_media_relay.benchmark measures the direct (udisp) stream to a panel (benchmark.py). A panel's tests
(tester.py) start from its options, or from the panel: an "esphome.relay_test" event with "tests", the
tests' names comma-separated.
"""

from __future__ import annotations

import logging
import shutil

from aiohttp import web
import voluptuous as vol

from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_DOMAIN,
    ATTR_ENTITY_ID,
    ATTR_SERVICE,
    CONF_DEVICE_ID,
    CONF_HOST,
    CONF_PORT,
    EVENT_HOMEASSISTANT_STOP,
    EVENT_SERVICE_REGISTERED,
    Platform,
)
from homeassistant.core import Event, HomeAssistant, ServiceCall, ServiceResponse, SupportsResponse, callback
from homeassistant.exceptions import ConfigEntryNotReady, HomeAssistantError, ServiceValidationError
from homeassistant.helpers import config_validation as cv, entity_registry as er
from homeassistant.helpers.service import async_register_admin_service
from homeassistant.helpers.typing import ConfigType

from .const import (
    CONF_DASHBOARD_TOKEN,
    CONF_DASHBOARD_TOKEN_ID,
    CONF_DASHBOARD_USER,
    CONF_LINK_TOKEN,
    CONF_TYPE,
    DEFAULT_PANEL_PORT,
    DOMAIN,
    TYPE_ENIGMA2,
    TYPE_INSTALLER,
    TYPE_M3U,
    TYPE_PANEL,
    TYPE_TELEGRAM,
    TYPE_WORKER,
    CONF_API_HASH,
    CONF_API_ID,
    CONF_RING_PANEL,
    CONF_PANEL_WEB_USER,
    CONF_PANEL_WEB_PASSWORD,
    CONF_META_APP_SECRET,
    CONF_META_VERIFY_TOKEN,
    CONF_SESSION,
    CONF_SIP_GATEWAY,
    CONF_TOKEN,
)
from .audio import ESPHOME_DOMAIN, MEDIA_PLAY, media_prefix
from .audio_stream import AudioStreamView
from .call_video import PanelVideoServer
from .panel_api import (
    BrowseView,
    CastView,
    CertView,
    CoverView,
    DesktopView,
    ImageView,
    KeyboardView,
    LanguageView,
    LiveCastView,
    OptionsView,
)
from .panel_link import PanelLink, new_token, panel_auth, token_panel
from .installer import async_setup_installer
from .link import Picture, RelayError
from .messenger_webhook import MetaWebhookView
from .relay import Panel, Relay, esphome_entry_for_device
from .relay_core.urls import without_login
from .single_player import async_hide, async_show, install
from .sources import Enigma2Source, M3USource
from .telegram_media import TelegramMediaView, media_folder
from .tester import TESTS
from .worker_client import TASKS, WorkerClient

_LOGGER = logging.getLogger(__name__)

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)
PLATFORMS = [Platform.CAMERA, Platform.MEDIA_PLAYER, Platform.SELECT]

SERVICE_BENCHMARK = "benchmark"
MESSENGER_OUT_SCHEMA = vol.Schema(
    {
        vol.Required("channel"): cv.string,
        vol.Required("chat_id"): cv.string,
        vol.Optional("kind", default="text"): cv.string,
        vol.Optional("text", default=""): cv.string,
        vol.Optional("path", default=""): cv.string,
        vol.Optional("panel", default=""): cv.string,
    }
)
EVENT_TEST = "esphome.relay_test"  # from a panel: homeassistant.event with data "tests"
BENCHMARK_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_ENTITY_ID): cv.entity_id,
        vol.Optional("grids", default=[1, 2, 4]): vol.All(
            cv.ensure_list, [vol.All(vol.Coerce(int), vol.Range(min=1, max=8))]
        ),
        vol.Optional("qualities", default=[50, 70, 85]): vol.All(
            cv.ensure_list, [vol.All(vol.Coerce(int), vol.Range(min=10, max=95))]
        ),
        vol.Optional("seconds", default=5): vol.All(vol.Coerce(int), vol.Range(min=3, max=60)),
        vol.Optional("fps", default=0): vol.All(vol.Coerce(int), vol.Range(min=0, max=60)),
    }
)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    install(hass)
    relay = Relay(hass)
    hass.data[DOMAIN] = relay
    await relay.keyboard.async_load()
    hass.http.register_view(ChannelsView(relay))
    hass.http.register_view(PlayView(relay))
    hass.http.register_view(StopView(relay))
    hass.http.register_view(AudioStreamView(relay.audio_streams))
    hass.http.register_view(BrowseView(hass, relay))
    hass.http.register_view(ImageView(hass))
    hass.http.register_view(CoverView(hass, relay))
    hass.http.register_view(OptionsView(hass, relay))
    hass.http.register_view(DesktopView(relay))
    hass.http.register_view(CastView(relay))
    hass.http.register_view(LiveCastView(relay))
    hass.http.register_view(KeyboardView(hass, relay))
    hass.http.register_view(LanguageView(hass))
    hass.http.register_view(CertView(hass))
    hass.http.register_view(MetaWebhookView(hass))
    hass.http.register_view(TelegramQrView(relay))
    hass.http.register_view(TelegramMediaView(hass))
    panel_video = relay.panel_video = PanelVideoServer(hass, relay)

    async def _stop(_: Event) -> None:
        panel_video.stop()
        if relay.telegram is not None:
            await relay.telegram.async_stop()
        await relay.async_stop_all()

    hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _stop)

    async def _benchmark(call: ServiceCall) -> ServiceResponse:
        entity = er.async_get(hass).async_get(call.data[ATTR_ENTITY_ID])
        panel = relay.panels.get(entity.config_entry_id) if entity is not None and entity.platform == DOMAIN else None
        if panel is None:
            raise ServiceValidationError(f"{call.data[ATTR_ENTITY_ID]} is not an ESPHome Media Relay panel")
        try:
            return await relay.async_benchmark(
                panel, call.data["grids"], call.data["qualities"], call.data["seconds"], call.data["fps"]
            )
        except RelayError as err:
            raise HomeAssistantError(str(err)) from err

    hass.services.async_register(
        DOMAIN, SERVICE_BENCHMARK, _benchmark, schema=BENCHMARK_SCHEMA, supports_response=SupportsResponse.OPTIONAL
    )

    @callback
    def _test(event: Event) -> None:
        device_id = event.data.get(CONF_DEVICE_ID)
        panel = next((p for p in relay.panels.values() if device_id and p.device_id == device_id), None)
        tests = [t for t in str(event.data.get("tests", "")).replace(" ", "").split(",") if t in TESTS]
        if panel is None:
            _LOGGER.warning("A test asked for by device %s, which is no ESPHome Media Relay panel", device_id)
        elif tests:
            relay.start_test_on_panel(panel, tests)

    hass.bus.async_listen(EVENT_TEST, _test)

    async def _messenger_out(call: ServiceCall) -> None:
        data = dict(call.data)
        if data.get("channel") == "telegram":
            if relay.telegram is None:
                raise HomeAssistantError("No Telegram account set up in ESPHome Media Relay")
            await relay.telegram.async_messenger_out(data)
        elif hass.services.has_service("script", "p4_messenger_out"):
            data.pop("panel", None)
            await hass.services.async_call("script", "p4_messenger_out", data, blocking=False)
        else:
            _LOGGER.warning("A %s message from a panel was not sent: script.p4_messenger_out is missing", data["channel"])

    # A panel's call has no user and passes.
    async_register_admin_service(hass, DOMAIN, "messenger_out", _messenger_out, schema=MESSENGER_OUT_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    relay: Relay = hass.data[DOMAIN]
    conf = {**entry.data, **entry.options}
    if entry.data.get(CONF_DASHBOARD_TOKEN):  # made with the dashboard's user (config_flow.py)
        conf[CONF_DASHBOARD_TOKEN] = entry.data[CONF_DASHBOARD_TOKEN]
    kind = entry.data[CONF_TYPE]
    if kind == TYPE_PANEL:
        if not entry.data.get(CONF_LINK_TOKEN):
            hass.config_entries.async_update_entry(entry, data={**entry.data, CONF_LINK_TOKEN: new_token()})
        conf[CONF_LINK_TOKEN] = entry.data[CONF_LINK_TOKEN]
        device_id = entry.data.get(CONF_DEVICE_ID)
        esphome_entry = esphome_entry_for_device(hass, device_id) if device_id else None
        relay.panels[entry.entry_id] = Panel.from_conf(entry.entry_id, entry.title, conf, device_id, esphome_entry)
        if conf.get(CONF_META_VERIFY_TOKEN) and not conf.get(CONF_META_APP_SECRET):
            _LOGGER.warning("%s: no Meta app secret in its options, so no Meta messages are taken", entry.title)
        relay.setup_dashboard(relay.panels[entry.entry_id])
        link = PanelLink(hass, relay.panels[entry.entry_id])
        link.start()
        entry.async_on_unload(link.stop)
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
        if media_prefix(hass, esphome_entry):
            await async_hide(hass, esphome_entry)
        elif esphome_entry is not None and (name := esphome_entry.data.get("device_name")):
            wanted = f"{str(name).replace('-', '_')}_{MEDIA_PLAY}"

            @callback
            def _registered(event: Event) -> None:
                if event.data.get(ATTR_DOMAIN) == ESPHOME_DOMAIN and event.data.get(ATTR_SERVICE) == wanted:
                    hass.async_create_task(async_hide(hass, esphome_entry))

            entry.async_on_unload(hass.bus.async_listen(EVENT_SERVICE_REGISTERED, _registered))
    elif kind == TYPE_ENIGMA2:
        relay.sources[entry.entry_id] = Enigma2Source(hass, entry.entry_id, entry.title, conf)
    elif kind == TYPE_M3U:
        relay.sources[entry.entry_id] = M3USource(hass, entry.entry_id, entry.title, conf)
    elif kind == TYPE_WORKER:
        worker = WorkerClient(
            hass,
            entry.entry_id,
            conf[CONF_HOST],
            conf[CONF_PORT],
            conf[CONF_TOKEN],
            {task: conf.get(task) for task in TASKS if conf.get(task)},
            relay,
        )
        relay.worker = worker
        await worker.async_start()
    elif kind == TYPE_INSTALLER:
        await async_setup_installer(hass, entry)
    elif kind == TYPE_TELEGRAM:
        from .telegram_call import TelegramGateway  # noqa: PLC0415

        gateway = TelegramGateway(
            hass, relay, f"esphome_media_relay_{entry.entry_id}", conf[CONF_API_ID], conf[CONF_API_HASH], conf[CONF_SESSION]
        )
        gateway.sip_on = conf.get(CONF_SIP_GATEWAY, True)
        gateway.ring_panel = conf.get(CONF_RING_PANEL) or None
        gateway.panel_web = (conf.get(CONF_PANEL_WEB_USER) or "", conf.get(CONF_PANEL_WEB_PASSWORD) or "")
        try:
            await gateway.async_start()
        except Exception as err:
            await gateway.async_stop()
            raise ConfigEntryNotReady(f"Telegram: {err}") from err
        relay.telegram = gateway
        if gateway.sip_on:
            await relay.panel_video.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    relay: Relay = hass.data[DOMAIN]
    if entry.data[CONF_TYPE] == TYPE_PANEL:
        if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
            return False
        panel = relay.panels.pop(entry.entry_id, None)
        if panel is not None:
            await relay.async_unload_panel(panel)
        return True
    if entry.data[CONF_TYPE] == TYPE_TELEGRAM:
        relay.panel_video.stop()
        gateway, relay.telegram = relay.telegram, None
        if gateway is not None:
            await gateway.async_stop()
        return True
    if entry.data[CONF_TYPE] == TYPE_WORKER:
        worker, relay.worker = relay.worker, None
        if worker is not None:
            await relay.async_drop_worker()
            await worker.async_stop()
        return True
    relay.sources.pop(entry.entry_id, None)
    return True


async def async_remove_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """A removed panel takes the Home Assistant user made for its dashboard with it, or the token it was
    given of an existing user; a removed Telegram account the files of its messages."""
    if entry.data.get(CONF_TYPE) == TYPE_TELEGRAM:
        await hass.async_add_executor_job(shutil.rmtree, media_folder(hass), True)
    if entry.data.get(CONF_TYPE) == TYPE_PANEL and (device_id := entry.data.get(CONF_DEVICE_ID)):
        await async_show(hass, esphome_entry_for_device(hass, device_id))
    if (user_id := entry.data.get(CONF_DASHBOARD_USER)) and (user := await hass.auth.async_get_user(user_id)):
        await hass.auth.async_remove_user(user)
        _LOGGER.info("Removed user %s (dashboard of %s)", user.name, entry.title)
    if (token_id := entry.data.get(CONF_DASHBOARD_TOKEN_ID)) and (token := hass.auth.async_get_refresh_token(token_id)):
        hass.auth.async_remove_refresh_token(token)
        _LOGGER.info("Removed the dashboard token of %s from user %s", entry.title, token.user.name)


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    relay: Relay = hass.data[DOMAIN]
    if entry.entry_id in relay.live_options:
        relay.live_options.discard(entry.entry_id)
        return
    await hass.config_entries.async_reload(entry.entry_id)


class ChannelsView(HomeAssistantView):
    """The panel's dropdown: every channel of every source, then the cameras."""

    url = "/api/esphome_media_relay/channels"
    name = "api:esphome_media_relay:channels"
    requires_auth = False

    def __init__(self, relay: Relay) -> None:
        self._relay = relay

    @panel_auth
    async def get(self, request: web.Request) -> web.Response:
        channels = await self._relay.async_channels(force=request.query.get("refresh") == "1")
        return self.json({"channels": [{"name": c.name, "ref": c.media_id} for c in channels]})


class PlayView(HomeAssistantView):
    """Play a channel (or any media id / URL) on the panel that asks, or on `host`."""

    url = "/api/esphome_media_relay/play"
    name = "api:esphome_media_relay:play"
    requires_auth = False

    def __init__(self, relay: Relay) -> None:
        self._relay = relay

    @panel_auth
    async def post(self, request: web.Request) -> web.Response:
        try:
            data = await request.json()
            ref = str(data["ref"])
            port = int(data.get("port", DEFAULT_PANEL_PORT))
            width = int(data["width"])
            height = int(data["height"])
            turns = int(data.get("turns", 0)) % 4
        except (ValueError, KeyError, TypeError):
            return self.json_message('expected {"ref", "port", "width", "height", "turns"}', 400)
        if width <= 0 or height <= 0:
            return self.json_message("no picture size", 400)
        picture = Picture(width, height, turns)
        panel = token_panel(request) if not data.get("host") else None
        if panel is None:
            panel = await self._relay.async_panel_at(str(data.get("host") or request.remote), port)
        if panel is None:
            return self.json_message("no ESPHome Media Relay panel at this address and port", 404)

        async def play() -> None:
            try:
                if await self._relay.async_switch(panel, ref, picture):
                    return
                await self._relay.async_play_media(panel, "", ref, request=picture)
            except (HomeAssistantError, OSError, TimeoutError) as err:
                _LOGGER.warning("Playing %s on %s failed: %s", without_login(ref), panel.name, without_login(str(err)))

        self._relay.hass.async_create_background_task(play(), f"esphome_media_relay play {panel.name}")
        return self.json({"ok": True})


QR_PAGE = (
    '<!doctype html><html><head><meta charset="utf-8">'
    '<meta name="viewport" content="width=device-width,initial-scale=1">'
    '<meta http-equiv="refresh" content="3"><title>Telegram login</title></head>'
    '<body style="font-family:sans-serif;text-align:center;background:#fff;color:#000;margin:24px">'
    "<p>Telegram app: Settings &gt; Devices &gt; Link Desktop Device, then scan this code.</p>{body}</body></html>"
)


class TelegramQrView(HomeAssistantView):
    url = "/api/esphome_media_relay/telegram_qr/{key}"
    name = "api:esphome_media_relay:telegram_qr"
    requires_auth = False

    def __init__(self, relay: Relay) -> None:
        self._relay = relay

    async def get(self, request: web.Request, key: str) -> web.Response:
        headers = {"Cache-Control": "no-store"}
        page_key = key.removesuffix(".png")
        if page_key not in self._relay.qr_pages:
            return web.Response(
                text=QR_PAGE.format(body="<p>This login has ended. Close this window.</p>"),
                content_type="text/html",
                headers=headers,
            )
        page = self._relay.qr_pages[page_key]
        if key.endswith(".png"):
            if page is None:
                return web.Response(status=404, headers=headers)
            return web.Response(body=page[0], content_type="image/png", headers=headers)
        if page is None:
            body = "<p>Preparing the code...</p>"
        else:
            body = (
                f'<img src="{page_key}.png?{id(page)}" width="320" height="320" alt="QR code">'
                f'<p><a href="{page[1]}">Open in Telegram on this device</a></p>'
            )
        return web.Response(text=QR_PAGE.format(body=body), content_type="text/html", headers=headers)


class StopView(HomeAssistantView):
    """Stop pictures and sound on the panel that asks."""

    url = "/api/esphome_media_relay/stop"
    name = "api:esphome_media_relay:stop"
    requires_auth = False

    def __init__(self, relay: Relay) -> None:
        self._relay = relay

    @panel_auth
    async def post(self, request: web.Request) -> web.Response:
        await self._relay.async_stop_at(str(request.remote), token_panel(request))
        return self.json({"ok": True})
