"""A Home Assistant dashboard (or any page) on the panel while nothing else plays.

The page itself is relay_core/page.py's (shared with the worker); here is what comes from Home
Assistant: its address and login, its color scheme (the panel's "Dashboard theme" select), the keys
and holds that close it (the panel's settings) and how long its page stays (the panel's option).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
import logging
import socket
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .audio import ESPHOME_DOMAIN
from .browser import async_browser_pool
from .const import SCHEME_DARK, SCHEME_LIGHT, SCHEME_PANEL
from .link import RelayError
from .relay_core.page import (  # noqa: F401 -- the tests' names for them
    ACT_BACK,
    ACT_HOME,
    DEFAULT_HOLD_S,
    HOLD_KEY,
    HOLD_TOUCH,
    PageCaster,
)
from .relay_core.urls import web_origin

if TYPE_CHECKING:
    from .relay import Panel

_LOGGER = logging.getLogger(__name__)

# Panels and addresses the missing login was logged for.
_NO_LOGIN_TOLD: set[tuple[str, str]] = set()

THEME_NAME = "dashboard theme"  # the panel's select of the dashboard's color scheme
THEME_SUFFIX = "_dashboard_theme"
SWITCH_NAME = "dashboard"  # the panel's switch: the dashboard shown or not
SWITCH_SUFFIX = "_dashboard"
# The panel's settings for closing it: which key held long (select: Back, Home, Back or Home, Off),
# how long (number, s), and how long two fingers (number, s).
CLOSE_KEY = ("select", "dashboard close key", "_dashboard_close_key")
CLOSE_KEY_HOLD = ("number", "dashboard close hold", "_dashboard_close_hold")
TOUCH_HOLD = ("number", "dashboard touch hold", "_dashboard_touch_hold")


def _find_entity(hass: HomeAssistant, device_id: str | None, domain: str, name: str, suffix: str) -> str | None:
    """The device's ESPHome entity of the domain by its name (or entity id ending)."""
    if not device_id:
        return None
    for entry in er.async_entries_for_device(er.async_get(hass), device_id):
        if entry.domain != domain or entry.platform != ESPHOME_DOMAIN:
            continue
        if (entry.original_name or "").strip().lower() == name or entry.entity_id.endswith(suffix):
            return entry.entity_id
    return None


def find_theme_entity(hass: HomeAssistant, device_id: str | None) -> str | None:
    """The device's ESPHome select named "Dashboard theme"."""
    return _find_entity(hass, device_id, "select", THEME_NAME, THEME_SUFFIX)


def find_switch_entity(hass: HomeAssistant, device_id: str | None) -> str | None:
    """The device's ESPHome switch named "Dashboard"."""
    return _find_entity(hass, device_id, "switch", SWITCH_NAME, SWITCH_SUFFIX)


def _own_origins(hass: HomeAssistant, here: bool) -> set[str]:
    """Where this Home Assistant is reached: its internal, external and cloud address, its own IP and
    name; here: also as localhost, for a browser on this host (on the worker that is another machine)."""
    origins = set()
    for options in (
        {},
        {"allow_external": False, "allow_cloud": False},
        {"allow_internal": False, "allow_cloud": False},
        {"allow_internal": False, "prefer_cloud": True},
    ):
        try:
            origins.add(web_origin(get_url(hass, **options)))
        except NoURLAvailableError:
            pass
    if (api := hass.config.api) is not None:
        # homeassistant.local may be another host: only this one's own name.
        hosts = [f"{socket.gethostname().partition('.')[0].lower()}.local"]
        if api.local_ip:
            hosts.append(f"[{api.local_ip}]" if ":" in api.local_ip else api.local_ip)
        if here:
            hosts += ["localhost", "127.0.0.1"]
        scheme = "https" if api.use_ssl else "http"
        origins.update(web_origin(f"{scheme}://{host}:{api.port}") for host in hosts)
    origins.discard("")
    return origins


def is_own_url(hass: HomeAssistant, url: str, here: bool = True) -> bool:
    """Whether a dashboard is a page of this Home Assistant (a path, or its own address)."""
    return url.startswith("/") or web_origin(url) in _own_origins(hass, here)


def is_dashboard(url: str) -> bool:
    """A path of Home Assistant or an http(s) address; empty: no dashboard."""
    return not url or url.startswith("/") or bool(web_origin(url))


class DashboardSettings:
    """What the panel's dashboard takes from Home Assistant -- for the page here or on the worker."""

    def __init__(self, hass: HomeAssistant, panel: Panel, url: str | None = None) -> None:
        self._hass = hass
        self.panel = panel
        self._url_override = url
        self._theme_entity: str | None = None
        self._theme_unsub: CALLBACK_TYPE | None = None
        self.on_scheme: Callable[[], None] | None = None

    def url(self) -> str:
        if self._url_override:
            return self._url_override
        url = self.panel.dashboard
        if url.startswith("/"):
            try:
                url = get_url(self._hass) + url
            except NoURLAvailableError as err:
                raise RelayError("No Home Assistant URL for the dashboard") from err
        if not web_origin(url):
            raise RelayError("The dashboard is neither a path of Home Assistant nor an http(s) address")
        return url

    def token(self, url: str, here: bool = True) -> str:
        """The dashboard's token, for a page of this Home Assistant only; here: shown by this host."""
        if self._url_override or not self.panel.dashboard_token:
            return ""
        if is_own_url(self._hass, url, here):
            return self.panel.dashboard_token
        if (told := (self.panel.id, web_origin(url))) not in _NO_LOGIN_TOLD:
            _NO_LOGIN_TOLD.add(told)
            _LOGGER.warning(
                "%s: the dashboard at %s gets no login, it is not known as this Home Assistant's own address. "
                "For a page of Home Assistant enter its path, such as /lovelace/0",
                self.panel.name,
                told[1],
            )
        return ""

    def scheme(self) -> str:
        """light, dark, or "" (the browser's own) when the panel's select says neither."""
        if self.panel.dashboard_scheme in (SCHEME_LIGHT, SCHEME_DARK):
            return self.panel.dashboard_scheme
        state = self._hass.states.get(self._theme_entity) if self._theme_entity else None
        value = state.state.lower() if state is not None else ""
        return SCHEME_DARK if SCHEME_DARK in value else SCHEME_LIGHT if SCHEME_LIGHT in value else ""

    def follow(self) -> None:
        self.unfollow()
        if self.panel.dashboard_scheme != SCHEME_PANEL:
            return
        self._theme_entity = find_theme_entity(self._hass, self.panel.device_id)
        if self._theme_entity is not None:
            self._theme_unsub = async_track_state_change_event(self._hass, [self._theme_entity], self._theme_changed)

    def unfollow(self) -> None:
        if self._theme_unsub is not None:
            self._theme_unsub()
            self._theme_unsub = None

    @callback
    def _theme_changed(self, _event: Event[EventStateChangedData]) -> None:
        if self.on_scheme is not None:
            self.on_scheme()

    def _setting(self, setting: tuple[str, str, str]) -> str | None:
        """The state of one of the panel's dashboard settings, None without it."""
        entity = _find_entity(self._hass, self.panel.device_id, *setting)
        state = self._hass.states.get(entity) if entity else None
        return state.state if state is not None else None

    def hold_s(self, kind: str) -> float:
        try:
            return max(0.1, float(self._setting(CLOSE_KEY_HOLD if kind == HOLD_KEY else TOUCH_HOLD) or DEFAULT_HOLD_S))
        except ValueError:
            return DEFAULT_HOLD_S

    def close_actions(self) -> tuple[int, ...]:
        """The keys whose long press closes the dashboard (default: Back)."""
        value = (self._setting(CLOSE_KEY) or "back").lower()
        if value == "off":
            return ()
        return tuple(a for a, name in ((ACT_BACK, "back"), (ACT_HOME, "home")) if name in value) or (ACT_BACK,)

    def keep_s(self) -> float:
        return max(0, self.panel.dashboard_keep) * 60

    def as_dict(self) -> dict[str, Any]:
        """All of it at once, for the worker."""
        url = self.url()
        return {
            "url": url,
            "token": self.token(url, here=False),
            "scheme": self.scheme(),
            "close_actions": list(self.close_actions()),
            "key_hold": self.hold_s(HOLD_KEY),
            "touch_hold": self.hold_s(HOLD_TOUCH),
            "keep": self.keep_s(),
            "quality": self.panel.dashboard_quality,
            "fps": self.panel.dashboard_fps,
        }


class Dashboard(PageCaster):
    """The panel's dashboard (or a test's page) here, in the relay's own Chromium."""

    def __init__(
        self,
        hass: HomeAssistant,
        panel: Panel,
        on_close: Callable[[], None],
        url: str | None = None,
        observer: Callable[[str, Any], None] | None = None,
        stats: Callable[[list[int]], None] | None = None,
        bindings: dict[str, Callable[[str], None]] | None = None,
        sound: bool = True,
    ) -> None:
        super().__init__(
            async_browser_pool(hass),
            panel,
            on_close,
            url=url,
            observer=observer,
            stats=stats,
            bindings=bindings,
            sound=sound,
        )
        self._hass = hass
        self.settings = DashboardSettings(hass, panel, url)
        self.settings.on_scheme = self.scheme_changed
        self.max_quality = panel.dashboard_quality
        self.max_fps = panel.dashboard_fps

    def url(self) -> str:
        return self.settings.url()

    def token(self, url: str) -> str:
        return self.settings.token(url)

    def scheme(self) -> str:
        return self.settings.scheme()

    def close_actions(self) -> tuple[int, ...]:
        return self.settings.close_actions()

    def hold_s(self, kind: str) -> float:
        return self.settings.hold_s(kind)

    def keep_s(self) -> float:
        return self.settings.keep_s()

    def follow(self) -> None:
        self.settings.follow()

    def unfollow(self) -> None:
        self.settings.unfollow()

    def spawn(self, coro: Awaitable[Any]) -> None:
        self._hass.async_create_task(coro)

    async def run(self, func: Callable[..., Any], *args: Any) -> Any:
        return await self._hass.async_add_executor_job(func, *args)
