"""The P4NOS installer on this Home Assistant: the web flasher in flasher/ and its sidebar page.

flasher/ is a copy of the P4NOS website's flasher, written by a script and never changed by hand; its
version.json names every file and the default repositories. Only while the entry's option is on:

    GET /esphome_media_relay_installer/flasher/              the flasher
    GET /esphome_media_relay_installer/flasher/config.json   its repositories, from the options
    GET /esphome_media_relay_installer/panel.js              the sidebar page (installer_panel.js)

All of it is open without a login: a new browser tab sends none, and nothing in it is secret.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from aiohttp import web
import voluptuous as vol
from yarl import URL

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import HomeAssistantView
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback

DATA_INSTALLER = "esphome_media_relay_installer"
CONF_PROVIDE = "provide_installer"
CONF_BUILDS = "builds_repository"
CONF_PACKAGES = "package_repository"

TITLE = "P4NOS installer"
SITE = "https://p4nos.vmzone.de/"
URL_BASE = "/esphome_media_relay_installer"
SIDEBAR_PATH = "p4nos-installer"
SIDEBAR_ELEMENT = "p4nos-installer-panel"
FOLDER = Path(__file__).parent / "flasher"
PANEL_FILE = Path(__file__).parent / "installer_panel.js"
PAGE = "flasher/"
INDEX = PAGE + "index.html"
CONFIG = PAGE + "config.json"
# What the panel's list of repositories holds of an address.
PACKAGES_MAX = 127


@dataclass
class Installer:
    """What version.json says, and what is served now (config None: nothing)."""

    version: str
    files: frozenset[str]
    builds: str
    packages: str
    config: dict[str, str] | None = None
    policy: str = ""
    registered: bool = False


def _load() -> Installer:
    data = json.loads((FOLDER / "version.json").read_text(encoding="utf-8"))
    defaults = data["defaults"]
    return Installer(data["version"], frozenset(data["files"]), defaults["builds"], defaults["packages"])


async def _async_installer(hass: HomeAssistant) -> Installer:
    if DATA_INSTALLER not in hass.data:
        installer = await hass.async_add_executor_job(_load)
        hass.data.setdefault(DATA_INSTALLER, installer)
    return hass.data[DATA_INSTALLER]


def https_address(value: str) -> str:
    """The address without a trailing slash; empty when it is no plain https address."""
    try:
        url = URL(value.strip())
        if url.scheme != "https" or not url.host or not url.port:
            return ""
    except ValueError:
        return ""
    if url.raw_user or url.raw_password or url.query_string or url.fragment:
        return ""
    return str(url).rstrip("/")


async def async_installer_form(
    hass: HomeAssistant, user_input: dict[str, Any] | None, options: dict[str, Any]
) -> tuple[vol.Schema, dict[str, Any] | None, dict[str, str]]:
    """The form's fields, the options once they are given and right, and the errors.

    An address is kept only when it is not the default, so that a later default reaches everybody else."""
    installer = await _async_installer(hass)
    defaults = {CONF_PROVIDE: True, CONF_BUILDS: installer.builds, CONF_PACKAGES: installer.packages}
    errors: dict[str, str] = {}
    if user_input is not None:
        given = {**defaults, **{key: value for key, value in user_input.items() if value != ""}}
        clean = {CONF_PROVIDE: given[CONF_PROVIDE]}
        for key in (CONF_BUILDS, CONF_PACKAGES):
            address = https_address(given[key])
            if not address:
                errors[key] = "https_address"
            elif key == CONF_PACKAGES and len(address) > PACKAGES_MAX:
                errors[key] = "address_too_long"
            elif address != defaults[key]:
                clean[key] = address
        if not errors:
            return vol.Schema({}), clean, errors
    values = {**defaults, **(options if user_input is None else user_input)}
    schema = vol.Schema(
        {
            vol.Required(CONF_PROVIDE, default=values[CONF_PROVIDE]): bool,
            vol.Optional(CONF_BUILDS, description={"suggested_value": values[CONF_BUILDS]}): str,
            vol.Optional(CONF_PACKAGES, description={"suggested_value": values[CONF_PACKAGES]}): str,
        }
    )
    return schema, None, errors


async def async_setup_installer(hass: HomeAssistant, entry: ConfigEntry) -> None:
    """Serve the flasher and list its page in the sidebar, when the option is on, until the entry unloads."""
    if not entry.options.get(CONF_PROVIDE):
        return
    installer = await _async_installer(hass)
    builds = entry.options.get(CONF_BUILDS) or installer.builds
    packages = entry.options.get(CONF_PACKAGES) or installer.packages
    config = {"site": SITE}
    if builds != installer.builds:
        config["builds"] = builds
    if packages != installer.packages:
        config["packages"] = packages
    if not installer.registered:
        hass.http.register_view(InstallerView(installer))
        installer.registered = True
    await panel_custom.async_register_panel(
        hass,
        frontend_url_path=SIDEBAR_PATH,
        webcomponent_name=SIDEBAR_ELEMENT,
        sidebar_title=TITLE,
        sidebar_icon="mdi:usb",
        module_url=f"{URL_BASE}/panel.js?v={installer.version}",
        config={"page": f"{URL_BASE}/{PAGE}", "site": f"{SITE}{PAGE}"},
        require_admin=True,
    )
    installer.policy = content_policy(builds)
    installer.config = config

    @callback
    def _off() -> None:
        installer.config = None
        frontend.async_remove_panel(hass, SIDEBAR_PATH)

    entry.async_on_unload(_off)


def content_policy(builds: str) -> str:
    """Only this server's own scripts run in the page, and it reaches only this server and the builds."""
    return (
        "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        f"manifest-src 'self'; connect-src 'self' {URL(builds).origin()}; "
        "base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )


class InstallerView(HomeAssistantView):
    """The files of flasher/, the flasher's config.json and the sidebar page's script.

    A view and no static path: Home Assistant cannot take a static path back when the option goes off."""

    url = URL_BASE + "/{path:.*}"
    name = "esphome_media_relay:installer"
    requires_auth = False

    def __init__(self, installer: Installer) -> None:
        self._installer = installer

    async def get(self, request: web.Request, path: str) -> web.StreamResponse:
        installer = self._installer
        if installer.config is None:
            raise web.HTTPNotFound
        headers = {"Cache-Control": "no-cache"}
        if path == "panel.js":
            return web.FileResponse(PANEL_FILE, headers=headers)
        if path == CONFIG:
            return self.json(installer.config, headers=headers)
        if path == PAGE:
            path = INDEX
        if path not in installer.files:
            raise web.HTTPNotFound
        return web.FileResponse(FOLDER / path, headers={**headers, "Content-Security-Policy": installer.policy})
