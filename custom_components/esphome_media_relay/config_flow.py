"""UI setup: panels to play on, and Enigma2 receivers / M3U playlists as channel sources.

A panel is picked from the ESPHome devices found that offer the extended API services (their audio actions or their status
sensor), or given as another ESPHome device or an address. A panel with its own audio actions needs
no audio player; one without them is set up with a media player entity for its sound. A Home
Assistant dashboard on the panel gets its own Home Assistant user, made only when asked for here.
Home Assistant media sources and cameras need no setup: every panel can play them.
"""

from __future__ import annotations

import asyncio
import contextlib
from datetime import timedelta
import logging
from typing import Any
from urllib.parse import urlparse

import aiohttp
import voluptuous as vol

from homeassistant.auth.const import GROUP_ID_READ_ONLY, GROUP_ID_USER
from homeassistant.auth.models import TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN, User
from homeassistant.components.frontend import DATA_PANELS
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import (
    CONF_DEVICE_ID,
    CONF_HOST,
    CONF_NAME,
    CONF_PASSWORD,
    CONF_PORT,
    CONF_URL,
    CONF_USERNAME,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.data_entry_flow import section
from homeassistant.helpers import config_validation as cv, device_registry as dr, entity_registry as er
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.selector import (
    DeviceFilterSelectorConfig,
    DeviceSelector,
    DeviceSelectorConfig,
    EntityFilterSelectorConfig,
    EntitySelector,
    EntitySelectorConfig,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .cast import DEFAULT_CAST_FORMAT, DEFAULT_CAST_NAME
from .const import (
    CONF_HA_SOUND,
    HA_SOUND_PANEL,
    HA_SOUND_PLAYER,
    CHANNEL_MODES,
    SAMPLE_RATES,
    AUDIO_CODECS,
    AUTO,
    CONF_AUDIO_CODEC,
    CONF_AUDIO_ENTITY,
    CONF_AUDIO_OUTPUT,
    CONF_CAST_DIR,
    CONF_META_APP_SECRET,
    CONF_META_VERIFY_TOKEN,
    CONF_CAST_FORMAT,
    CONF_CAST_NAME,
    CONF_CHANNELS,
    CONF_DASHBOARD,
    CONF_DASHBOARD_ACCESS,
    CONF_DASHBOARD_GROUP,
    CONF_DASHBOARD_FPS,
    CONF_DASHBOARD_KEEP,
    CONF_DASHBOARD_QUALITY,
    CONF_DASHBOARD_SCHEME,
    CONF_DASHBOARD_EXISTING_USER,
    CONF_DASHBOARD_TOKEN,
    CONF_DASHBOARD_TOKEN_ID,
    CONF_DASHBOARD_USER,
    CONF_DEFAULT_OUTPUT,
    CONF_BROWSER_APP,
    CONF_BROWSER_HOME,
    CONF_BROWSER_KEEP,
    CONF_BROWSER_PROFILE,
    CONF_DESKTOP_FPS,
    CONF_DESKTOP_QUALITY,
    CONF_OUTPUT_ENTITY,
    CONF_PANEL,
    CONF_SAMPLE_RATE,
    CONF_BOUQUET,
    CONF_FPS,
    CONF_QUALITY,
    CONF_STREAM_PORT,
    CONF_TAP_TO_STOP,
    CONF_TOKEN,
    CONF_TYPE,
    CONF_WORKER_MEASURE,
    DEFAULT_E2_STREAM_PORT,
    DEFAULT_DASHBOARD_FPS,
    DEFAULT_DASHBOARD_KEEP,
    DEFAULT_DASHBOARD_QUALITY,
    DEFAULT_BROWSER_HOME,
    DEFAULT_BROWSER_KEEP,
    DEFAULT_DESKTOP_FPS,
    DEFAULT_DESKTOP_QUALITY,
    DEFAULT_FPS,
    DEFAULT_PANEL_PORT,
    DEFAULT_QUALITY,
    DEFAULT_TAP_TO_STOP,
    DOMAIN,
    MANUAL,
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
    CONF_SESSION,
    CONF_SIP_GATEWAY,
    SCHEME_DARK,
    SCHEME_LIGHT,
    SCHEME_PANEL,
)
from .dashboard import is_dashboard, is_own_url
from .desktop.browser_host import BROWSERS
from .link import RelayError, channel_setting, rate_setting
from .tester import TEST_NAMES, TEST_NETWORK, TEST_STREAM, TestReport
from .audio import (
    ESPHOME_DOMAIN,
    MEDIA_PLAYER_DOMAIN,
    discover_panels,
    find_status_entity,
    media_prefix,
    media_status,
)
from .installer import SITE as INSTALLER_SITE, TITLE as INSTALLER_TITLE, async_installer_form
from .keyboard_layouts import DEFAULT_KEYSYMS_URL, DEFAULT_XKB_URL, KEYBOARD_KEYSYMS, KEYBOARD_SOURCE
from .output import SELECT_DOMAIN, find_output_entity, output_names
from .relay import audio_players_on_device, esphome_entry_for_device
from .sources import Enigma2Source, M3USource, SourceError
from .relay_core.protocol import DEFAULT_PORT as DEFAULT_WORKER_PORT
from .relay_core.urls import start_page
from .worker_client import DEFAULT_MODES, MODES, TASKS, WorkerAuthError, async_check_worker

PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
_LOGGER = logging.getLogger(__name__)
QR_ROUNDS = 20
ESPHOME_DEVICE = DeviceSelector(DeviceSelectorConfig(filter=DeviceFilterSelectorConfig(integration=ESPHOME_DOMAIN)))
ENIGMA2_OPTION_KEYS = (CONF_USERNAME, CONF_PASSWORD, CONF_STREAM_PORT, CONF_BOUQUET)
DASHBOARD_GROUPS = SelectSelector(
    SelectSelectorConfig(
        options=[GROUP_ID_READ_ONLY, GROUP_ID_USER],
        mode=SelectSelectorMode.LIST,
        translation_key=CONF_DASHBOARD_GROUP,
    )
)
DASHBOARD_TOKEN_DAYS = 3650
PANEL_SECTIONS = {
    "dashboard_settings": (
        CONF_DASHBOARD_SCHEME,
        CONF_DASHBOARD_QUALITY,
        CONF_DASHBOARD_FPS,
        CONF_DASHBOARD_KEEP,
    ),
    "video_settings": (CONF_FPS, CONF_QUALITY, CONF_TAP_TO_STOP),
    "sound_settings": (
        CONF_HA_SOUND,
        CONF_OUTPUT_ENTITY,
        CONF_DEFAULT_OUTPUT,
        CONF_AUDIO_CODEC,
        CONF_SAMPLE_RATE,
        CONF_CHANNELS,
    ),
    "browser_settings": (CONF_BROWSER_APP, CONF_BROWSER_HOME, CONF_BROWSER_KEEP, CONF_BROWSER_PROFILE),
    "screencast_settings": (CONF_CAST_DIR, CONF_CAST_NAME, CONF_CAST_FORMAT),
    "messenger_settings": (CONF_META_VERIFY_TOKEN, CONF_META_APP_SECRET),
    "expert_settings": (
        CONF_HOST,
        CONF_PORT,
        CONF_DESKTOP_QUALITY,
        CONF_DESKTOP_FPS,
        KEYBOARD_SOURCE,
        KEYBOARD_KEYSYMS,
    ),
}


def _picture_schema(values: dict[str, Any]) -> dict[Any, Any]:
    """How a panel is fed: frame rate and JPEG quality (size and turn the panel says itself)."""
    return {
        vol.Required(CONF_FPS, default=values.get(CONF_FPS, DEFAULT_FPS)): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=60)
        ),
        vol.Required(CONF_QUALITY, default=values.get(CONF_QUALITY, DEFAULT_QUALITY)): vol.All(
            vol.Coerce(int), vol.Range(min=2, max=31)
        ),
        vol.Required(CONF_TAP_TO_STOP, default=values.get(CONF_TAP_TO_STOP, DEFAULT_TAP_TO_STOP)): bool,
        vol.Required(CONF_AUDIO_CODEC, default=values.get(CONF_AUDIO_CODEC, AUTO)): vol.In(AUDIO_CODECS),
        vol.Required(CONF_SAMPLE_RATE, default=rate_setting(values.get(CONF_SAMPLE_RATE))): vol.In(SAMPLE_RATES),
        vol.Required(CONF_CHANNELS, default=channel_setting(values.get(CONF_CHANNELS))): vol.In(CHANNEL_MODES),
    }


def _output_selector(names: list[str]) -> SelectSelector:
    """An audio output by name: one of those offered, or another one typed in."""
    return SelectSelector(SelectSelectorConfig(options=names, custom_value=True, mode=SelectSelectorMode.DROPDOWN))


def _output_schema(hass: HomeAssistant, values: dict[str, Any], device_id: str | None) -> dict[Any, Any]:
    """The panel's audio output select (empty: the one named "Audio output" on its device) and the
    output selected whenever the panel comes online."""
    entity_id = values.get(CONF_OUTPUT_ENTITY) or find_output_entity(hass, device_id)
    return {
        vol.Optional(CONF_OUTPUT_ENTITY): EntitySelector(
            EntitySelectorConfig(filter=EntityFilterSelectorConfig(domain=SELECT_DOMAIN, integration=ESPHOME_DOMAIN))
        ),
        vol.Optional(CONF_DEFAULT_OUTPUT): _output_selector(output_names(hass, entity_id)),
    }


def _source_output_schema(hass: HomeAssistant) -> dict[Any, Any]:
    """A source's own audio output, by name, on every panel that has it."""
    relay = hass.data.get(DOMAIN)
    names: list[str] = []
    for panel in relay.panels.values() if relay is not None else []:
        entity_id = panel.output_entity or find_output_entity(hass, panel.device_id)
        names += [name for name in output_names(hass, entity_id) if name not in names]
    return {vol.Optional(CONF_AUDIO_OUTPUT): _output_selector(names)}


def _panel_schema(
    hass: HomeAssistant,
    values: dict[str, Any],
    own_audio: bool,
    device_id: str | None = None,
) -> dict[Any, Any]:
    """The panel's address (empty: the ESPHome device's), stream port, dashboard, picture and audio
    output; without its own audio actions also the media player for its sound."""
    schema: dict[Any, Any] = {}
    if own_audio:
        schema[vol.Required(CONF_HA_SOUND, default=values.get(CONF_HA_SOUND, HA_SOUND_PANEL))] = vol.In(
            [HA_SOUND_PANEL, HA_SOUND_PLAYER]
        )
    if not own_audio:
        own = [entry.entity_id for entry in er.async_get(hass).entities.values() if entry.platform == DOMAIN]
        schema[vol.Optional(CONF_AUDIO_ENTITY)] = EntitySelector(
            EntitySelectorConfig(
                filter=EntityFilterSelectorConfig(domain=MEDIA_PLAYER_DOMAIN),
                exclude_entities=own,
            )
        )
    return {
        **schema,
        vol.Optional(CONF_HOST): str,
        vol.Required(CONF_PORT, default=values.get(CONF_PORT, DEFAULT_PANEL_PORT)): vol.All(
            vol.Coerce(int), vol.Range(min=1, max=65535)
        ),
        vol.Optional(CONF_DASHBOARD): str,
        vol.Required(
            CONF_DASHBOARD_SCHEME,
            default=values.get(CONF_DASHBOARD_SCHEME, SCHEME_PANEL),
        ): vol.In(
            {
                SCHEME_PANEL: 'The panel\'s own (its "Dashboard theme" select)',
                SCHEME_LIGHT: "Light",
                SCHEME_DARK: "Dark",
            }
        ),
        vol.Required(
            CONF_DASHBOARD_QUALITY, default=values.get(CONF_DASHBOARD_QUALITY, DEFAULT_DASHBOARD_QUALITY)
        ): vol.All(vol.Coerce(int), vol.Range(min=20, max=95)),
        vol.Required(CONF_DASHBOARD_FPS, default=values.get(CONF_DASHBOARD_FPS, DEFAULT_DASHBOARD_FPS)): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=60)
        ),
        vol.Required(CONF_DASHBOARD_KEEP, default=values.get(CONF_DASHBOARD_KEEP, DEFAULT_DASHBOARD_KEEP)): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=1440)
        ),
        vol.Required(
            CONF_DESKTOP_QUALITY, default=values.get(CONF_DESKTOP_QUALITY, DEFAULT_DESKTOP_QUALITY)
        ): vol.All(vol.Coerce(int), vol.Range(min=20, max=95)),
        vol.Required(CONF_DESKTOP_FPS, default=values.get(CONF_DESKTOP_FPS, DEFAULT_DESKTOP_FPS)): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=60)
        ),
        # The panel's Browser (desktop/browser_host.py): which browser, its start page, its profile
        # folder (made by the user) and how long it keeps running after the panel left it.
        vol.Optional(CONF_BROWSER_APP, default=values.get(CONF_BROWSER_APP, "")): vol.In(
            {"": "The first one found", **{name: name for name in BROWSERS}}
        ),
        vol.Required(CONF_BROWSER_HOME, default=values.get(CONF_BROWSER_HOME, DEFAULT_BROWSER_HOME)): str,
        vol.Optional(
            CONF_BROWSER_PROFILE, description={"suggested_value": values.get(CONF_BROWSER_PROFILE, "")}
        ): str,
        vol.Required(CONF_BROWSER_KEEP, default=values.get(CONF_BROWSER_KEEP, DEFAULT_BROWSER_KEEP)): vol.All(
            vol.Coerce(int), vol.Range(min=0, max=1440)
        ),
        # Where the keyboard layouts come from when the panel installs them (Settings > ESPHome Media Relay).
        vol.Required(KEYBOARD_SOURCE, default=values.get(KEYBOARD_SOURCE, DEFAULT_XKB_URL)): str,
        vol.Required(KEYBOARD_KEYSYMS, default=values.get(KEYBOARD_KEYSYMS, DEFAULT_KEYSYMS_URL)): str,
        # The panel's screencasts sent here (cast.py): the folder (empty: the media folder's
        # screencasts/), the file name (strftime, {panel}), the format.
        vol.Optional(CONF_CAST_DIR, description={"suggested_value": values.get(CONF_CAST_DIR, "")}): str,
        vol.Required(CONF_CAST_NAME, default=values.get(CONF_CAST_NAME, DEFAULT_CAST_NAME)): str,
        vol.Required(CONF_CAST_FORMAT, default=values.get(CONF_CAST_FORMAT, DEFAULT_CAST_FORMAT)): vol.In(
            {
                "mkv": "Matroska, pictures and sound as they come",
                "avi": "AVI, pictures and sound as they come",
                "mp4": "MP4, made into H.264 and AAC",
            }
        ),
        vol.Optional(
            CONF_META_VERIFY_TOKEN, description={"suggested_value": values.get(CONF_META_VERIFY_TOKEN, "")}
        ): str,
        vol.Optional(
            CONF_META_APP_SECRET, description={"suggested_value": values.get(CONF_META_APP_SECRET, "")}
        ): PASSWORD,
        **_output_schema(hass, values, device_id),
        **_picture_schema(values),
    }


def _in_sections(schema: vol.Schema) -> vol.Schema:
    """The panel's form: what everyone needs on top, the rest in closed sections."""
    left = dict(schema.schema)
    grouped = {}
    for name, keys in PANEL_SECTIONS.items():
        if fields := {marker: left.pop(marker) for marker in list(left) if marker.schema in keys}:
            grouped[vol.Required(name)] = section(vol.Schema(fields), {"collapsed": True})
    return vol.Schema({**left, **grouped})


def _without_sections(user_input: dict[str, Any] | None) -> dict[str, Any] | None:
    """What the form sends, as the flat options they are kept as."""
    if user_input is None:
        return None
    flat = {key: value for key, value in user_input.items() if key not in PANEL_SECTIONS}
    for name in PANEL_SECTIONS:
        flat.update(user_input.get(name) or {})
    return flat


def _panel_errors(values: dict[str, Any]) -> dict[str, str]:
    """What of a panel's settings is not taken; a section's field is told for the whole form."""
    if not is_dashboard(values.get(CONF_DASHBOARD) or ""):
        return {CONF_DASHBOARD: "dashboard_address"}
    if start_page(values.get(CONF_BROWSER_HOME) or "") is None:
        return {"base": "browser_home_address"}
    if values.get(CONF_META_VERIFY_TOKEN) and not values.get(CONF_META_APP_SECRET):
        return {"base": "meta_app_secret_needed"}
    return {}


def _panel_facts(hass: HomeAssistant, device_id: str | None) -> tuple[bool, int | None]:
    """Whether the panel has its own audio actions, and the stream port its status reports."""
    esphome_entry = esphome_entry_for_device(hass, device_id) if device_id else None
    status = media_status(hass, find_status_entity(hass, device_id))
    port = status.get("port") if status else None
    return media_prefix(hass, esphome_entry) is not None, int(port) if port else None


def _dashboard_access_schema() -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_DASHBOARD_ACCESS, default=False): bool,
            vol.Required(CONF_DASHBOARD_GROUP, default=GROUP_ID_READ_ONLY): DASHBOARD_GROUPS,
        }
    )


async def _create_dashboard_user(hass: HomeAssistant, panel_name: str, group: str) -> dict[str, str]:
    """A Home Assistant user for the panel's dashboard -- local network only, in the chosen group --
    and a long-lived access token of it, which only this integration keeps."""
    user = await hass.auth.async_create_user(f"Media Relay {panel_name}", group_ids=[group], local_only=True)
    refresh_token = await hass.auth.async_create_refresh_token(
        user,
        client_name="ESPHome Media Relay dashboard",
        token_type=TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN,
        access_token_expiration=timedelta(days=DASHBOARD_TOKEN_DAYS),
    )
    return {
        CONF_DASHBOARD_USER: user.id,
        CONF_DASHBOARD_TOKEN: hass.auth.async_create_access_token(refresh_token),
    }


async def _dashboard_users(hass: HomeAssistant, dashboard: str) -> list[SelectOptionDict]:
    """The existing users that may open the dashboard: active, not made by the system, and admins only
    when its Home Assistant panel requires them (as the frontend lists panels)."""
    path = urlparse(dashboard).path.strip("/").split("/", 1)[0]
    panel = hass.data.get(DATA_PANELS, {}).get(path)
    admin_only = panel is not None and panel.require_admin
    users = [
        user
        for user in await hass.auth.async_get_users()
        if user.is_active and not user.system_generated and (user.is_admin or not admin_only)
    ]
    return [
        SelectOptionDict(value=user.id, label=user.name or user.id)
        for user in sorted(users, key=lambda u: u.name or "")
    ]


async def _existing_user_token(hass: HomeAssistant, user: User, panel_name: str) -> dict[str, str]:
    """A long-lived access token of an existing user for the panel's dashboard; one made for this panel
    before is replaced (Home Assistant takes one per name)."""
    client_name = f"ESPHome Media Relay dashboard ({panel_name})"
    for token in list(user.refresh_tokens.values()):
        if token.client_name == client_name and token.token_type == TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN:
            hass.auth.async_remove_refresh_token(token)
    refresh_token = await hass.auth.async_create_refresh_token(
        user,
        client_name=client_name,
        token_type=TOKEN_TYPE_LONG_LIVED_ACCESS_TOKEN,
        access_token_expiration=timedelta(days=DASHBOARD_TOKEN_DAYS),
    )
    return {
        CONF_DASHBOARD_TOKEN_ID: refresh_token.id,
        CONF_DASHBOARD_TOKEN: hass.auth.async_create_access_token(refresh_token),
    }


def _dashboard_user_schema(users: list[SelectOptionDict]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_DASHBOARD_EXISTING_USER): SelectSelector(
                SelectSelectorConfig(options=users, mode=SelectSelectorMode.DROPDOWN)
            )
        }
    )


def _esphome_address(hass: HomeAssistant, device_id: str | None) -> str:
    entry = esphome_entry_for_device(hass, device_id) if device_id else None
    return str(entry.data.get(CONF_HOST, "")) if entry is not None else ""


def _worker_report(summary: str) -> str:
    """The worker's measurements as a markdown list."""
    return "\n".join(f"  - {line.strip()}" if line.startswith(" ") else f"- {line}" for line in summary.splitlines())


def _enigma2_schema(values: dict[str, Any]) -> dict[Any, Any]:
    return {
        vol.Optional(CONF_USERNAME, default=values.get(CONF_USERNAME, "")): str,
        vol.Optional(CONF_PASSWORD, default=values.get(CONF_PASSWORD, "")): PASSWORD,
        vol.Required(
            CONF_STREAM_PORT,
            default=values.get(CONF_STREAM_PORT, DEFAULT_E2_STREAM_PORT),
        ): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
        vol.Optional(CONF_BOUQUET, default=values.get(CONF_BOUQUET, "")): str,
    }


class EsphomeMediaRelayConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a panel or a channel source."""

    VERSION = 1

    def __init__(self) -> None:
        self._device_id: str | None = None
        self._device_name = ""
        self._host = ""
        self._options: dict[str, Any] = {}
        self._telegram: dict[str, Any] = {}
        self._client: Any = None
        self._qr_key = ""
        self._qr_task: asyncio.Task | None = None
        self._qr_result = ""

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_show_menu(
            step_id="user",
            menu_options=[TYPE_PANEL, TYPE_ENIGMA2, TYPE_M3U, TYPE_WORKER, TYPE_TELEGRAM, TYPE_INSTALLER],
        )

    async def async_step_telegram(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(TYPE_TELEGRAM)
        self._abort_if_unique_id_configured()
        errors: dict[str, str] = {}
        if user_input is not None:
            from .telegram_call import async_import, make_client  # noqa: PLC0415

            self._telegram = {
                CONF_API_ID: int(user_input[CONF_API_ID]),
                CONF_API_HASH: user_input[CONF_API_HASH].strip(),
            }
            try:
                await async_import(self.hass)
                await self._drop_client()
                self._client = make_client(
                    "esphome_media_relay_login", self._telegram[CONF_API_ID], self._telegram[CONF_API_HASH]
                )
                await self._client.connect()
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Telegram login: %s", err)
                await self._drop_client()
                errors["base"] = "telegram_login"
            else:
                return await self.async_step_telegram_qr()
        values = user_input or {}
        schema = {
            vol.Required(CONF_API_ID, default=values.get(CONF_API_ID, "")): str,
            vol.Required(CONF_API_HASH, default=values.get(CONF_API_HASH, "")): str,
        }
        return self.async_show_form(step_id="telegram", data_schema=vol.Schema(schema), errors=errors)

    async def async_step_telegram_qr(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if self._qr_task is None:
            import secrets  # noqa: PLC0415

            self._qr_key = secrets.token_urlsafe(16)
            self.hass.data[DOMAIN].qr_pages[self._qr_key] = None
            self._qr_task = self.hass.async_create_task(self._qr_loop())
            try:
                url = get_url(self.hass)
            except NoURLAvailableError:
                url = ""
            return self.async_external_step(step_id="telegram_qr", url=f"{url}/api/esphome_media_relay/telegram_qr/{self._qr_key}")
        return self.async_external_step_done(next_step_id="telegram_qr_done")

    @callback
    def async_remove(self) -> None:
        if self._qr_task is not None and not self._qr_task.done() and self._qr_task is not asyncio.current_task():
            self._qr_task.cancel()
        if self._qr_key:
            self.hass.data[DOMAIN].qr_pages.pop(self._qr_key, None)
        if self._client is not None:
            self.hass.async_create_task(self._drop_client())

    async def async_step_telegram_qr_done(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        self.hass.data[DOMAIN].qr_pages.pop(self._qr_key, None)
        if self._qr_result == "ok":
            return await self._telegram_entry()
        if self._qr_result == "password":
            return await self.async_step_telegram_password()
        await self._drop_client()
        return self.async_abort(reason="telegram_qr_failed")

    async def _qr_loop(self) -> None:
        import base64  # noqa: PLC0415
        import time  # noqa: PLC0415

        from pyrogram import raw  # noqa: PLC0415
        from pyrogram.errors import SessionPasswordNeeded  # noqa: PLC0415
        from pyrogram.session import Auth, Session  # noqa: PLC0415

        client = self._client
        relay = self.hass.data[DOMAIN]
        scanned = asyncio.Event()

        async def _updates(updates: Any) -> None:
            items = [updates.update] if isinstance(updates, raw.types.UpdateShort) else getattr(updates, "updates", [])
            if any(isinstance(item, raw.types.UpdateLoginToken) for item in items or []):
                scanned.set()

        client.handle_updates = _updates
        self._qr_result = "failed"
        try:
            for _ in range(QR_ROUNDS):
                result = await client.invoke(
                    raw.functions.auth.ExportLoginToken(
                        api_id=self._telegram[CONF_API_ID], api_hash=self._telegram[CONF_API_HASH], except_ids=[]
                    )
                )
                if isinstance(result, raw.types.auth.LoginTokenMigrateTo):
                    await client.session.stop()
                    await client.storage.dc_id(result.dc_id)
                    test_mode = await client.storage.test_mode()
                    await client.storage.auth_key(await Auth(client, result.dc_id, test_mode).create())
                    client.session = Session(client, result.dc_id, await client.storage.auth_key(), test_mode)
                    await client.session.start()
                    result = await client.invoke(raw.functions.auth.ImportLoginToken(token=result.token))
                if isinstance(result, raw.types.auth.LoginTokenSuccess):
                    await client.storage.user_id(result.authorization.user.id)
                    await client.storage.is_bot(False)
                    self._qr_result = "ok"
                    break
                link = "tg://login?token=" + base64.urlsafe_b64encode(result.token).decode().rstrip("=")
                if self._qr_key not in relay.qr_pages:
                    return
                relay.qr_pages[self._qr_key] = (await relay.qr_png(link), link)
                scanned.clear()
                try:
                    await asyncio.wait_for(scanned.wait(), max(5.0, result.expires - time.time()))
                except TimeoutError:
                    pass
        except SessionPasswordNeeded:
            self._qr_result = "password"
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Telegram QR login: %s", err)
        try:
            await self.hass.config_entries.flow.async_configure(flow_id=self.flow_id)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Telegram QR login flow: %s", err)

    async def async_step_telegram_password(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                await self._client.check_password(user_input[CONF_PASSWORD])
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Telegram login password: %s", err)
                errors["base"] = "telegram_password"
            else:
                return await self._telegram_entry()
        return self.async_show_form(
            step_id="telegram_password", data_schema=vol.Schema({vol.Required(CONF_PASSWORD): PASSWORD}), errors=errors
        )

    async def _telegram_entry(self) -> ConfigFlowResult:
        session = await self._client.export_session_string()
        me = await self._client.get_me()
        await self._drop_client()
        title = f"Telegram {me.first_name or me.username or me.id}"
        return self.async_create_entry(
            title=title,
            data={CONF_TYPE: TYPE_TELEGRAM, **self._telegram, CONF_SESSION: session},
            options={CONF_SIP_GATEWAY: False},
        )

    async def _drop_client(self) -> None:
        client, self._client = self._client, None
        if client is not None and client.is_connected:
            try:
                await client.disconnect()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Telegram login client: %s", err)

    async def async_step_panel(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """A panel found among the ESPHome devices, or another one."""
        configured = {entry.unique_id for entry in self._async_current_entries(include_ignore=False)}
        found = [(d, name) for d, name, _ in discover_panels(self.hass) if f"panel:{d}" not in configured]
        if user_input is not None:
            if user_input[CONF_PANEL] == MANUAL:
                return await self.async_step_panel_manual()
            self._device_id = user_input[CONF_PANEL]
            await self.async_set_unique_id(f"panel:{self._device_id}")
            self._abort_if_unique_id_configured()
            self._device_name = dict(found).get(self._device_id, "")
            return await self.async_step_panel_setup()
        if not found:
            return await self.async_step_panel_manual()
        choices = [SelectOptionDict(value=d, label=name) for d, name in found]
        choices.append(SelectOptionDict(value=MANUAL, label=MANUAL))
        schema = vol.Schema(
            {
                vol.Required(CONF_PANEL): SelectSelector(
                    SelectSelectorConfig(
                        options=choices,
                        mode=SelectSelectorMode.LIST,
                        translation_key=CONF_PANEL,
                    )
                )
            }
        )
        return self.async_show_form(step_id="panel", data_schema=schema)

    async def async_step_panel_manual(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """An ESPHome device not found as a panel (older firmware), or just an address."""
        errors: dict[str, str] = {}
        if user_input is not None:
            device_id = user_input.get(CONF_DEVICE_ID) or None
            host = (user_input.get(CONF_HOST) or "").strip()
            if not device_id and not host:
                errors["base"] = "device_or_host"
            else:
                await self.async_set_unique_id(f"panel:{device_id or host}")
                self._abort_if_unique_id_configured()
                self._device_id, self._host = device_id, host
                device = dr.async_get(self.hass).async_get(device_id) if device_id else None
                device_name = (device.name_by_user or device.name or "") if device is not None else ""
                self._device_name = (user_input.get(CONF_NAME) or "").strip() or device_name or host
                return await self.async_step_panel_setup()
        schema = vol.Schema(
            {
                vol.Optional(CONF_DEVICE_ID): ESPHOME_DEVICE,
                vol.Optional(CONF_HOST): str,
                vol.Optional(CONF_NAME): str,
            }
        )
        return self.async_show_form(step_id="panel_manual", data_schema=schema, errors=errors)

    async def async_step_panel_setup(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Its address, stream port, dashboard and picture (and, without its own, an audio player)."""
        user_input = _without_sections(user_input)
        errors = _panel_errors(user_input) if user_input is not None else {}
        if user_input is not None and not errors:
            self._options = user_input
            dashboard = user_input.get(CONF_DASHBOARD)
            if dashboard and is_own_url(self.hass, dashboard):
                return await self.async_step_dashboard_access()
            return self._create_panel({})
        own_audio, port = _panel_facts(self.hass, self._device_id)
        suggested: dict[str, Any] = {}
        if self._host:
            suggested[CONF_HOST] = self._host
        if not own_audio and self._device_id and (players := audio_players_on_device(self.hass, self._device_id)):
            suggested[CONF_AUDIO_ENTITY] = players[0]
        values = {CONF_PORT: port} if port else {}
        schema = self.add_suggested_values_to_schema(
            vol.Schema(_panel_schema(self.hass, values, own_audio, self._device_id)),
            {**suggested, **(user_input or {})},
        )
        return self.async_show_form(
            step_id="panel_setup" if own_audio else "panel_setup_audio",
            data_schema=_in_sections(schema),
            errors=errors,
            description_placeholders={"address": _esphome_address(self.hass, self._device_id) or "-"},
        )

    async def async_step_panel_setup_audio(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self.async_step_panel_setup(user_input)

    async def async_step_dashboard_access(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Make a Home Assistant user for the dashboard -- only when asked to here -- or take an existing one."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input[CONF_DASHBOARD_ACCESS]:
                return self._create_panel(
                    await _create_dashboard_user(self.hass, self._title, user_input[CONF_DASHBOARD_GROUP])
                )
            if await _dashboard_users(self.hass, self._options[CONF_DASHBOARD]):
                return await self.async_step_dashboard_user()
            errors["base"] = "no_dashboard_user"
        return self.async_show_form(
            step_id="dashboard_access",
            data_schema=_dashboard_access_schema(),
            errors=errors,
            description_placeholders={"user": f"Media Relay {self._title}"},
        )

    async def async_step_dashboard_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """An existing user for the dashboard, one that may open it."""
        users = await _dashboard_users(self.hass, self._options[CONF_DASHBOARD])
        errors: dict[str, str] = {}
        if user_input is not None:
            user_id = user_input[CONF_DASHBOARD_EXISTING_USER]
            user = await self.hass.auth.async_get_user(user_id) if user_id in {u["value"] for u in users} else None
            if user is not None:
                return self._create_panel(await _existing_user_token(self.hass, user, self._title))
            errors["base"] = "no_dashboard_user"
        return self.async_show_form(step_id="dashboard_user", data_schema=_dashboard_user_schema(users), errors=errors)

    @property
    def _title(self) -> str:
        return self._device_name or self._host or "Video panel"

    def _create_panel(self, extra: dict[str, str]) -> ConfigFlowResult:
        data = {CONF_TYPE: TYPE_PANEL, CONF_DEVICE_ID: self._device_id, **extra}
        return self.async_create_entry(title=self._title, data=data, options=self._options)

    async def async_step_enigma2(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            url = user_input[CONF_URL].rstrip("/")
            await self.async_set_unique_id(f"enigma2:{url}")
            self._abort_if_unique_id_configured()
            conf = {**user_input, CONF_URL: url}
            try:
                channels = await Enigma2Source(self.hass, "check", "", conf).async_channels(force=True)
            except SourceError:
                errors["base"] = "cannot_connect"
            else:
                if not channels:
                    errors["base"] = "no_channels"
                else:
                    data = {CONF_TYPE: TYPE_ENIGMA2, CONF_URL: url}
                    options = {key: conf[key] for key in ENIGMA2_OPTION_KEYS if key in conf}
                    return self.async_create_entry(title=user_input[CONF_NAME], data=data, options=options)
        values = user_input or {}
        schema = {
            vol.Required(CONF_NAME, default=values.get(CONF_NAME, "Enigma2")): str,
            vol.Required(CONF_URL, default=values.get(CONF_URL, "http://")): str,
            **_enigma2_schema(values),
        }
        return self.async_show_form(step_id="enigma2", data_schema=vol.Schema(schema), errors=errors)

    async def async_step_m3u(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            await self.async_set_unique_id(f"m3u:{user_input[CONF_URL]}")
            self._abort_if_unique_id_configured()
            try:
                channels = await M3USource(self.hass, "check", "", user_input).async_channels(force=True)
            except SourceError:
                errors["base"] = "cannot_connect"
            else:
                if not channels:
                    errors["base"] = "no_channels"
                else:
                    data = {CONF_TYPE: TYPE_M3U, CONF_URL: user_input[CONF_URL]}
                    return self.async_create_entry(title=user_input[CONF_NAME], data=data)
        values = user_input or {}
        schema = {
            vol.Required(CONF_NAME, default=values.get(CONF_NAME, "Playlist")): str,
            vol.Required(CONF_URL, default=values.get(CONF_URL, "")): str,
        }
        return self.async_show_form(step_id="m3u", data_schema=vol.Schema(schema), errors=errors)

    async def async_step_worker(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """ESPHome Media Relay's worker on another machine: its address and token."""
        await self.async_set_unique_id(TYPE_WORKER)
        self._abort_if_unique_id_configured()
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            try:
                await async_check_worker(self.hass, host, user_input[CONF_PORT], user_input[CONF_TOKEN])
            except WorkerAuthError:
                errors["base"] = "invalid_auth"
            except RelayError:
                errors["base"] = "cannot_connect"
            else:
                data = {CONF_TYPE: TYPE_WORKER, CONF_HOST: host, CONF_PORT: user_input[CONF_PORT]}
                data[CONF_TOKEN] = user_input[CONF_TOKEN]
                return self.async_create_entry(title=f"Worker {host}", data=data, options=dict(DEFAULT_MODES))
        values = user_input or {}
        schema = {
            vol.Required(CONF_HOST, default=values.get(CONF_HOST, "")): str,
            vol.Required(CONF_PORT, default=values.get(CONF_PORT, DEFAULT_WORKER_PORT)): vol.All(
                vol.Coerce(int), vol.Range(min=1, max=65535)
            ),
            vol.Required(CONF_TOKEN): PASSWORD,
        }
        return self.async_show_form(step_id="worker", data_schema=vol.Schema(schema), errors=errors)

    async def async_step_installer(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The P4NOS installer on this Home Assistant, one for all."""
        await self.async_set_unique_id(TYPE_INSTALLER)
        self._abort_if_unique_id_configured()
        schema, options, errors = await async_installer_form(self.hass, user_input, {})
        if options is not None:
            return self.async_create_entry(title=INSTALLER_TITLE, data={CONF_TYPE: TYPE_INSTALLER}, options=options)
        return self.async_show_form(
            step_id="installer", data_schema=schema, errors=errors, description_placeholders={"site": INSTALLER_SITE}
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return EsphomeMediaRelayOptionsFlow()


class EsphomeMediaRelayOptionsFlow(OptionsFlow):
    """Change a panel's address, dashboard and picture, or test it; or a receiver's login and bouquet."""

    def __init__(self) -> None:
        self._options: dict[str, Any] = {}
        self._settings = False  # the panel's settings form, not its menu
        self._tests: list[str] = []
        self._thorough = False
        self._test_task: asyncio.Task[TestReport] | None = None
        self._report: TestReport | None = None
        self._error = ""
        self._measure_task: asyncio.Task | None = None

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        kind = self.config_entry.data[CONF_TYPE]
        values = {**self.config_entry.data, **self.config_entry.options}
        if kind == TYPE_WORKER:
            return await self.async_step_worker()
        if kind == TYPE_TELEGRAM:
            return await self.async_step_telegram()
        if kind == TYPE_INSTALLER:
            return await self.async_step_installer()
        if kind == TYPE_PANEL:
            device_id = self.config_entry.data.get(CONF_DEVICE_ID)
            if user_input is None and not self._settings:
                return self.async_show_menu(
                    step_id="init",
                    menu_options=["settings", "test"],
                    description_placeholders={"address": _esphome_address(self.hass, device_id) or "-"},
                )
            user_input = _without_sections(user_input)
            errors = _panel_errors(user_input) if user_input is not None else {}
            if user_input is not None and not errors:
                # Kept: a dashboard token set by hand before the dashboard had its own user.
                self._options = {**user_input}
                if token := self.config_entry.options.get(CONF_DASHBOARD_TOKEN):
                    self._options[CONF_DASHBOARD_TOKEN] = token
                data = self.config_entry.data
                dashboard = user_input.get(CONF_DASHBOARD)
                if dashboard and is_own_url(self.hass, dashboard) and not (
                    data.get(CONF_DASHBOARD_USER) or data.get(CONF_DASHBOARD_TOKEN)
                ):
                    return await self.async_step_dashboard_access()
                return self.async_create_entry(data=self._options)
            own_audio, _ = _panel_facts(self.hass, device_id)
            keys = (
                CONF_AUDIO_ENTITY,
                CONF_HOST,
                CONF_DASHBOARD,
                CONF_OUTPUT_ENTITY,
                CONF_DEFAULT_OUTPUT,
            )
            suggested = {key: values[key] for key in keys if values.get(key)} if user_input is None else user_input
            schema = self.add_suggested_values_to_schema(
                vol.Schema(_panel_schema(self.hass, values, own_audio, device_id)),
                suggested,
            )
            address = _esphome_address(self.hass, device_id)
            return self.async_show_form(
                step_id="init" if own_audio else "init_audio",
                data_schema=_in_sections(schema),
                errors=errors,
                description_placeholders={"address": address or "-"},
            )
        output = self.add_suggested_values_to_schema(
            vol.Schema(_source_output_schema(self.hass)),
            {CONF_AUDIO_OUTPUT: values[CONF_AUDIO_OUTPUT]} if values.get(CONF_AUDIO_OUTPUT) else {},
        ).schema
        if kind == TYPE_ENIGMA2:
            errors = {}
            if user_input is not None:
                receiver = Enigma2Source(self.hass, "check", "", {**self.config_entry.data, **user_input})
                # A receiver that is off now keeps no setting from being saved.
                with contextlib.suppress(SourceError):
                    if user_input.get(CONF_BOUQUET) and not await receiver.async_channels(force=True):
                        errors[CONF_BOUQUET] = "no_bouquet"
                if not errors:
                    return self.async_create_entry(data=user_input)
                values, output = {**values, **user_input}, self.add_suggested_values_to_schema(
                    vol.Schema(output), user_input
                ).schema
            schema = vol.Schema({**_enigma2_schema(values), **output})
            return self.async_show_form(step_id="enigma2", data_schema=schema, errors=errors)
        if kind == TYPE_M3U:
            if user_input is not None:
                return self.async_create_entry(data=user_input)
            return self.async_show_form(step_id="m3u", data_schema=vol.Schema(output))
        return self.async_abort(reason="nothing_to_change")

    async def async_step_init_audio(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self.async_step_init(user_input)

    async def async_step_telegram(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        panels = [
            SelectOptionDict(value=entry.entry_id, label=entry.title)
            for entry in self.hass.config_entries.async_entries(DOMAIN)
            if entry.data.get(CONF_TYPE) == TYPE_PANEL
        ]
        # An entry from before this option has its calls on.
        calls = self.config_entry.options.get(CONF_SIP_GATEWAY, True)
        schema = vol.Schema(
            {
                vol.Required(CONF_SIP_GATEWAY, default=calls): bool,
                vol.Optional(CONF_RING_PANEL): SelectSelector(
                    SelectSelectorConfig(options=panels, mode=SelectSelectorMode.DROPDOWN)
                ),
                vol.Optional(CONF_PANEL_WEB_USER): str,
                vol.Optional(CONF_PANEL_WEB_PASSWORD): PASSWORD,
            }
        )
        return self.async_show_form(
            step_id="telegram", data_schema=self.add_suggested_values_to_schema(schema, dict(self.config_entry.options))
        )

    async def async_step_installer(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        schema, options, errors = await async_installer_form(self.hass, user_input, dict(self.config_entry.options))
        if options is not None:
            return self.async_create_entry(data=options)
        return self.async_show_form(
            step_id="installer", data_schema=schema, errors=errors, description_placeholders={"site": INSTALLER_SITE}
        )

    async def async_step_settings(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        self._settings = True
        return await self.async_step_init()

    async def async_step_test(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The tests to run (tester.py)."""
        if user_input is not None:
            self._tests = list(user_input["tests"])
            self._thorough = user_input["thorough"]
            return await self.async_step_test_run()
        schema = vol.Schema(
            {
                vol.Required("tests", default=[TEST_STREAM, TEST_NETWORK]): cv.multi_select(TEST_NAMES),
                vol.Required("thorough", default=False): bool,
            }
        )
        return self.async_show_form(step_id="test", data_schema=schema)

    async def async_step_test_run(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        relay = self.hass.data[DOMAIN]
        panel = relay.panels.get(self.config_entry.entry_id)
        if self._test_task is None:
            if panel is None:
                return self.async_abort(reason="test_failed", description_placeholders={"error": "panel not set up"})
            self._test_task = self.hass.async_create_task(
                relay.async_test(panel, self._tests, self._thorough, progress=self.async_update_progress)
            )
        if not self._test_task.done():
            return self.async_show_progress(
                step_id="test_run",
                progress_action="testing",
                progress_task=self._test_task,
                description_placeholders={"panel": self.config_entry.title},
            )
        try:
            self._report = self._test_task.result()
        except (RelayError, OSError, TimeoutError) as err:
            self._error = str(err)
            return self.async_show_progress_done(next_step_id="test_failed")
        return self.async_show_progress_done(next_step_id="test_result")

    async def async_step_test_result(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The results, and the suggestions to take."""
        report = self._report
        if user_input is not None:
            taken = [s.key for s in report.suggestions if user_input.get(s.label)]
            if not taken:
                return self.async_abort(reason="tested")
            changes = {s.key: s.new for s in report.suggestions if s.key in taken}
            return self.async_create_entry(data={**self.config_entry.options, **changes})
        schema = vol.Schema({vol.Optional(s.label, default=False): bool for s in report.suggestions})
        return self.async_show_form(
            step_id="test_result",
            data_schema=schema,
            description_placeholders={"report": report.markdown()},
        )

    async def async_step_test_failed(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_abort(reason="test_failed", description_placeholders={"error": self._error})

    async def async_step_dashboard_access(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Make a Home Assistant user for the dashboard -- only when asked to here -- or take an existing one."""
        name = self.config_entry.title
        errors: dict[str, str] = {}
        if user_input is not None:
            if user_input[CONF_DASHBOARD_ACCESS]:
                made = await _create_dashboard_user(self.hass, name, user_input[CONF_DASHBOARD_GROUP])
                self.hass.config_entries.async_update_entry(self.config_entry, data={**self.config_entry.data, **made})
                return self.async_create_entry(data=self._options)
            if await _dashboard_users(self.hass, self._options[CONF_DASHBOARD]):
                return await self.async_step_dashboard_user()
            errors["base"] = "no_dashboard_user"
        return self.async_show_form(
            step_id="dashboard_access",
            data_schema=_dashboard_access_schema(),
            errors=errors,
            description_placeholders={"user": f"Media Relay {name}"},
        )

    async def async_step_dashboard_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """An existing user for the dashboard, one that may open it."""
        users = await _dashboard_users(self.hass, self._options[CONF_DASHBOARD])
        errors: dict[str, str] = {}
        if user_input is not None:
            user_id = user_input[CONF_DASHBOARD_EXISTING_USER]
            user = await self.hass.auth.async_get_user(user_id) if user_id in {u["value"] for u in users} else None
            if user is not None:
                made = await _existing_user_token(self.hass, user, self.config_entry.title)
                self.hass.config_entries.async_update_entry(self.config_entry, data={**self.config_entry.data, **made})
                return self.async_create_entry(data=self._options)
            errors["base"] = "no_dashboard_user"
        return self.async_show_form(step_id="dashboard_user", data_schema=_dashboard_user_schema(users), errors=errors)

    async def async_step_enigma2(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self.async_step_init(user_input)

    async def async_step_worker(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Per task: on the worker as measured (Auto), always on the worker, or always here; and measuring."""
        worker = self.hass.data[DOMAIN].worker
        if user_input is not None:
            self._options = {task: user_input[task] for task in TASKS}
            if user_input.get(CONF_WORKER_MEASURE):
                return await self.async_step_worker_measure()
            return self.async_create_entry(data=self._options)
        values = {**DEFAULT_MODES, **self.config_entry.options}
        schema = vol.Schema(
            {
                **{vol.Required(task, default=values[task]): vol.In(MODES) for task in TASKS},
                vol.Required(CONF_WORKER_MEASURE, default=False): bool,
            }
        )
        return self.async_show_form(
            step_id="worker",
            data_schema=schema,
            description_placeholders={
                "state": "connected" if worker is not None and worker.connected else "not connected",
                "report": _worker_report(worker.summary() if worker is not None else "Not set up."),
            },
        )

    async def async_step_worker_measure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        relay = self.hass.data[DOMAIN]
        worker = relay.worker
        if self._measure_task is None:
            if worker is None or not worker.connected:
                return self.async_abort(reason="measure_failed", description_placeholders={"error": "not connected"})
            self._measure_task = self.hass.async_create_task(worker.async_assess(relay))
        if not self._measure_task.done():
            return self.async_show_progress(
                step_id="worker_measure",
                progress_action="measuring",
                progress_task=self._measure_task,
                description_placeholders={"worker": self.config_entry.title},
            )
        try:
            self._measure_task.result()
        except (RelayError, OSError, TimeoutError, aiohttp.ClientError) as err:
            self._error = str(err) or type(err).__name__
            return self.async_show_progress_done(next_step_id="worker_failed")
        return self.async_show_progress_done(next_step_id="worker_result")

    async def async_step_worker_result(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The measurements, and what Auto gives the worker by them."""
        if user_input is not None:
            return self.async_create_entry(data=self._options)
        worker = self.hass.data[DOMAIN].worker
        return self.async_show_form(
            step_id="worker_result",
            data_schema=vol.Schema({}),
            description_placeholders={"report": _worker_report(worker.summary() if worker is not None else "")},
        )

    async def async_step_worker_failed(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return self.async_abort(reason="measure_failed", description_placeholders={"error": self._error})

    async def async_step_m3u(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        return await self.async_step_init(user_input)
