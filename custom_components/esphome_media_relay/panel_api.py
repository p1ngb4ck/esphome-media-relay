"""What the panel itself asks for over this integration's HTTP API (Bearer token), besides the channels:

    GET  /api/esphome_media_relay/browse?type=audio|video|image[&id=<media source id>]
         no id: the media sources that have that type; an id: that folder, only its folders and the
         items of that type -- {"title", "path", "parent", "items": [{"title", "id", "dir"}], "total"}
    GET  /api/esphome_media_relay/image?id=<media source id>&w=<px>&h=<px>[&max=<bytes>]
         the picture as a baseline JPEG no larger than w x h and max bytes (the panel reads it as a file)
    GET  /api/esphome_media_relay/cover?port=<stream port>&w=<px>&h=<px>[&max=<bytes>]
         the cover art of the sound playing on the asking panel, a baseline JPEG fitted into w x h
         (larger or smaller) and max bytes; empty when there is none
    GET  /api/esphome_media_relay/options?port=<stream port>
         the asking panel's settings: {"values": {...}, "choices": {...}}
    POST /api/esphome_media_relay/options {"port", "key", "value"}
         one of them changed (as in its options in Home Assistant, which then reloads the panel)
    POST /api/esphome_media_relay/desktop {"port", "action": "start", "kind": "vnc"|"spice", "host", "server_port",
                                 "password", "connection_id" (SPICE)}
         the remote desktop to the asking panel's stream port (desktop/caster.py); answered once it is
         up -- {"ok": true}, or 502 {"message"} when the server or the panel was not reached
    POST /api/esphome_media_relay/desktop {"port", "action": "start", "kind": "browser"}
         the panel's Browser (desktop/browser_host.py): this host's browser in a VNC server of its own,
         started at the panel's size, shown as a VNC desktop; 502 {"message"} as above (its profile
         folder missing, no VNC server or browser here)
    POST /api/esphome_media_relay/desktop {"port", "action": "vnc", "width", "height"}
         the Browser for the panel's own VNC client (desktop/browser_door.py): {"ok": true, "port", "password"}, a
         port it connects to once, from its address; {"ok": false, "starting": true}
         while it still starts or is installed (ask again); 502 {"message"} as above
    POST /api/esphome_media_relay/desktop {"port", "action": "stop"}
         the panel's desktop ends
    POST /api/esphome_media_relay/cast {"port", "action": "start", "fps", "width", "height", "sound"}
         the panel's screencast taken in (cast.py): {"ok": true, "port", "token"}, the port it connects
         to from its address and sends "MEDIACAST <token>\\n" and its AVI on; saved as its options say
         (cast_dir, cast_name, cast_format)
    POST /api/esphome_media_relay/cast {"port", "action": "stop"}
         the screencast completed
    GET  /api/esphome_media_relay/cast/live?panel=<name|entry id|address>[&save=0|1]
         not the panel's: an administrator's (PC, agent). That panel's screencast live as MJPEG (multipart/x-mixed-replace,
         boundary relayframe, each part with Content-Length); waits for the cast, ends when it ends.
         Viewers there when the cast starts decide whether it is saved too (one with save=1: saved;
         save=0 all: live only); without viewers it is saved as before
    GET  /api/esphome_media_relay/keyboard[?layout=<name>]
         no layout: the keyboard layouts, a line "name<TAB>description" each, sorted by description;
         a layout ("de", "de(nodeadkeys)"): its table, as ESPHome's hid::parse_layout() takes it
         (those installed from xkeyboard-config, keyboard_layouts.py; till then keyboard/, written by
         ESPHome's script/export_hid_layouts.py)
    /options also has the keyboard layouts' sources (options "keyboard_source": xkeyboard-config's
    archive, "keyboard_keysyms": libxkbcommon's xkbcommon-keysyms.h) and "keyboard_status"; POST
    "keyboard_install" installs them from the panel's sources and answers once done (or failed).
"""

from __future__ import annotations

import asyncio
from collections import OrderedDict
from collections.abc import Iterable
import io
import ipaddress
import logging
import os
from pathlib import Path
import re
import socket
from typing import Any

from aiohttp import web

from homeassistant.components import media_source
from homeassistant.components.http import KEY_HASS_USER, HomeAssistantView
from homeassistant.components.media_player import BrowseError, BrowseMedia, MediaClass
from homeassistant.core import HomeAssistant

from .cast import CAST_FORMATS
from .const import (
    AUDIO_CODECS,
    CHANNEL_MODES,
    CONF_AUDIO_CODEC,
    CONF_CAST_DIR,
    CONF_CAST_FORMAT,
    CONF_CAST_NAME,
    CONF_CHANNELS,
    CONF_DASHBOARD,
    CONF_DASHBOARD_FPS,
    CONF_DASHBOARD_KEEP,
    CONF_DASHBOARD_QUALITY,
    CONF_DEFAULT_OUTPUT,
    CONF_BROWSER_APP,
    CONF_BROWSER_HOME,
    CONF_BROWSER_KEEP,
    CONF_BROWSER_PROFILE,
    CONF_DESKTOP_FPS,
    CONF_DESKTOP_QUALITY,
    CONF_FPS,
    CONF_HA_SOUND,
    CONF_QUALITY,
    CONF_SAMPLE_RATE,
    CONF_TAP_TO_STOP,
    DEFAULT_PANEL_PORT,
    DOMAIN,
    HA_SOUND_PANEL,
    HA_SOUND_PLAYER,
    SAMPLE_RATES,
)
from .cover import PICTURE_MAX_BYTES, PictureSource, async_find_picture
from .dashboard import is_dashboard
from .desktop.browser_door import BrowserStarting
from .desktop.browser_host import BROWSERS
from .desktop.caster import KIND_BROWSER, KIND_SPICE, KIND_VNC
from .desktop.session import DesktopError
from .keyboard_layouts import (
    DEFAULT_KEYSYMS_URL,
    DEFAULT_XKB_URL,
    KEYBOARD_INSTALL,
    KEYBOARD_KEYSYMS,
    KEYBOARD_SOURCE,
    KEYBOARD_STATUS,
    KeyboardError,
)
from .output import find_output_entity, output_names
from .panel_link import panel_auth, token_panel
from .relay import Panel, Relay
from .relay_core.urls import start_page

_LOGGER = logging.getLogger(__name__)

AUDIO = "audio"
VIDEO = "video"
IMAGE = "image"
TYPES = (AUDIO, VIDEO, IMAGE)
ID_PREFIX = "media-source://"
ITEMS_MAX = 500  # a folder's items sent at most
FOLDERS_KEPT = 2000  # browsed folders remembered for their parent and path
IMAGE_MAX = 8192
IMAGE_QUALITIES = (90, 80, 70, 60, 50, 40)
BROWSER_MIN, BROWSER_MAX = 100, 4096

# Media sources that offer only some types; any other is listed under every type, its folders showing
# only the items of the type asked for.
SOURCE_TYPES: dict[str, tuple[str, ...]] = {
    "radio_browser": (AUDIO,),
    "camera": (VIDEO,),
    "image_upload": (IMAGE,),
    "tts": (),  # needs a text to speak
}
CLASS_TYPES = {
    MediaClass.MUSIC: AUDIO,
    MediaClass.PODCAST: AUDIO,
    MediaClass.TRACK: AUDIO,
    MediaClass.VIDEO: VIDEO,
    MediaClass.MOVIE: VIDEO,
    MediaClass.EPISODE: VIDEO,
    MediaClass.IMAGE: IMAGE,
}

# Settings the panel shows and changes (Settings > ESPHome Media Relay), with the kind of value each takes.
OPTION_KEYS: dict[str, Any] = {
    CONF_TAP_TO_STOP: bool,
    CONF_DASHBOARD: str,
    CONF_FPS: (1, 60),
    CONF_QUALITY: (2, 31),
    CONF_DASHBOARD_QUALITY: (20, 95),
    CONF_DASHBOARD_FPS: (0, 60),
    CONF_DASHBOARD_KEEP: (0, 1440),
    CONF_DESKTOP_QUALITY: (20, 95),
    CONF_DESKTOP_FPS: (0, 60),
    CONF_BROWSER_APP: ["", *BROWSERS],
    CONF_BROWSER_HOME: str,
    CONF_BROWSER_PROFILE: str,
    CONF_BROWSER_KEEP: (0, 1440),
    CONF_HA_SOUND: [HA_SOUND_PANEL, HA_SOUND_PLAYER],
    CONF_AUDIO_CODEC: AUDIO_CODECS,
    CONF_SAMPLE_RATE: SAMPLE_RATES,
    CONF_CHANNELS: CHANNEL_MODES,
    CONF_DEFAULT_OUTPUT: None,  # the panel's audio output names
    KEYBOARD_SOURCE: str,
    KEYBOARD_KEYSYMS: str,
    CONF_CAST_DIR: str,
    CONF_CAST_NAME: str,
    CONF_CAST_FORMAT: CAST_FORMATS,
}


def _domain(media_id: str) -> str:
    return media_id[len(ID_PREFIX) :].split("/", 1)[0]


def _item_type(item: BrowseMedia) -> str | None:
    if kind := CLASS_TYPES.get(item.media_class):
        return kind
    content = (item.media_content_type or "").lower()
    return next((kind for kind in TYPES if content.startswith(f"{kind}/")), None)


class PanelBrowser:
    """Where each browsed folder was found, for its parent and the path shown above the list."""

    def __init__(self) -> None:
        self._folders: OrderedDict[str, tuple[str, str]] = OrderedDict()  # id -> (parent id, title)

    def remember(self, parent: str, folder: BrowseMedia) -> None:
        self._folders[folder.media_content_id] = (parent, folder.title)
        self._folders.move_to_end(folder.media_content_id)
        while len(self._folders) > FOLDERS_KEPT:
            self._folders.popitem(last=False)

    def parent(self, media_id: str) -> str:
        """The folder it was found in; else the one its id names, up to its source's top."""
        if found := self._folders.get(media_id):
            return found[0]
        top = ID_PREFIX + _domain(media_id)
        parent = media_id.rstrip("/").rsplit("/", 1)[0]
        return parent if parent.startswith(top) and parent != media_id else ""

    def path(self, media_id: str, title: str) -> str:
        names = [title]
        seen = {media_id}
        while (found := self._folders.get(media_id)) and found[0] and found[0] not in seen:
            media_id = found[0]
            seen.add(media_id)
            names.append(self._folders[media_id][1] if media_id in self._folders else "")
        return "/".join(reversed([name for name in names if name]))


class BrowseView(HomeAssistantView):
    url = "/api/esphome_media_relay/browse"
    name = "api:esphome_media_relay:browse"
    requires_auth = False

    def __init__(self, hass: HomeAssistant, relay: Relay) -> None:
        self._hass = hass
        self._relay = relay
        self._browser = PanelBrowser()

    @panel_auth
    async def get(self, request: web.Request) -> web.Response:
        kind = request.query.get("type", "")
        media_id = request.query.get("id", "")
        if kind not in TYPES:
            return self.json_message("type: audio, video or image", 400)

        def wanted(item: BrowseMedia) -> bool:
            return item.can_expand or (item.can_play and _item_type(item) == kind)

        try:
            if not media_id:
                root = await media_source.async_browse_media(self._hass, None)
                items = [
                    child
                    for child in root.children or []
                    if kind in SOURCE_TYPES.get(_domain(child.media_content_id), TYPES)
                ]
                for child in items:
                    self._browser.remember("", child)
                return self.json({"title": "", "path": "", "parent": "", "items": _items(items), "total": len(items)})
            folder = await media_source.async_browse_media(self._hass, media_id, content_filter=wanted)
        except (BrowseError, media_source.MediaSourceError, ValueError) as err:
            return self.json_message(str(err), 404)
        children = [child for child in folder.children or [] if wanted(child)]
        for child in children:
            if child.can_expand:
                self._browser.remember(media_id, child)
        # Next / previous on the panel's player step through this folder.
        self._relay.remember_thumbnails(children, media_id)
        return self.json(
            {
                "title": folder.title,
                "path": self._browser.path(media_id, folder.title),
                "parent": self._browser.parent(media_id),
                "items": _items(children[:ITEMS_MAX]),
                "total": len(children),
            }
        )


def _items(children: list[BrowseMedia]) -> list[dict[str, Any]]:
    return [{"title": c.title, "id": c.media_content_id, "dir": bool(c.can_expand)} for c in children]


class ImageView(HomeAssistantView):
    url = "/api/esphome_media_relay/image"
    name = "api:esphome_media_relay:image"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    @panel_auth
    async def get(self, request: web.Request) -> web.Response:
        media_id = request.query.get("id", "")
        try:
            width = min(int(request.query["w"]), IMAGE_MAX)
            height = min(int(request.query["h"]), IMAGE_MAX)
            limit = int(request.query.get("max", 0)) or None
        except (KeyError, ValueError):
            return self.json_message("expected id, w and h", 400)
        if not media_source.is_media_source_id(media_id) or width < 1 or height < 1:
            return self.json_message("expected a media source id", 400)
        try:
            item = await media_source.async_resolve_media(self._hass, media_id, None)
        except (media_source.MediaSourceError, BrowseError, ValueError) as err:
            return self.json_message(str(err), 404)
        # A local file is the picture itself (async_find_picture's path is a sound's, for its cover).
        if item.path is not None:
            data = await self._hass.async_add_executor_job(_file_bytes, str(item.path))
        else:
            data = await async_find_picture(self._hass, PictureSource(url=item.url))
        if data is None:
            return self.json_message("no picture", 404)
        jpeg = await self._hass.async_add_executor_job(_fitted_jpeg, data, width, height, limit)
        if jpeg is None:
            return self.json_message("not a picture", 415)
        return web.Response(body=jpeg, content_type="image/jpeg")


class CoverView(HomeAssistantView):
    url = "/api/esphome_media_relay/cover"
    name = "api:esphome_media_relay:cover"
    requires_auth = False

    def __init__(self, hass: HomeAssistant, relay: Relay) -> None:
        self._hass = hass
        self._relay = relay

    @panel_auth
    async def get(self, request: web.Request) -> web.Response:
        try:
            port = int(request.query.get("port", DEFAULT_PANEL_PORT))
            width = min(int(request.query["w"]), IMAGE_MAX)
            height = min(int(request.query["h"]), IMAGE_MAX)
            limit = int(request.query.get("max", 0)) or None
        except (KeyError, ValueError):
            return self.json_message("expected port, w and h", 400)
        if width < 1 or height < 1:
            return self.json_message("expected w and h", 400)
        panel = await self._relay.async_asking_panel(token_panel(request), str(request.remote), port)
        source = self._relay.art(panel) if panel is not None else None
        data = await async_find_picture(self._hass, source) if source is not None else None
        jpeg = (
            await self._hass.async_add_executor_job(_fitted_jpeg, data, width, height, limit, True)
            if data is not None
            else None
        )
        # None: an empty answer (the panel shows no cover art then).
        return web.Response(body=jpeg or b"", content_type="image/jpeg")


KEYBOARD_NAME = re.compile(r"[\w-]+(\([\w-]+\))?")


class KeyboardView(HomeAssistantView):
    url = "/api/esphome_media_relay/keyboard"
    name = "api:esphome_media_relay:keyboard"
    requires_auth = False

    def __init__(self, hass: HomeAssistant, relay: Relay) -> None:
        self._hass = hass
        self._relay = relay

    @panel_auth
    async def get(self, request: web.Request) -> web.Response:
        layout = request.query.get("layout")
        directory = self._relay.keyboard.directory()
        if layout is None:
            path, kind = directory / "index.tsv", "text/tab-separated-values"
        elif KEYBOARD_NAME.fullmatch(layout):
            path, kind = directory / f"{layout}.kbl", "application/octet-stream"
        else:
            return self.json_message("layout: a name as XKB has it, e.g. de(nodeadkeys)", 400)
        data = await self._hass.async_add_executor_job(_keyboard_file, path)
        if data is None:
            return self.json_message("no such layout", 404)
        return web.Response(body=data, content_type=kind)


LANGUAGE_NAME = re.compile(r"[^\W_][\w .()-]{0,30}")
LANGUAGE_SUFFIX = ".yaml"
CERT_NAME = re.compile(r"[^\W_][\w.-]{0,62}")
CERT_MAX_BYTES = 10240


class LanguageView(HomeAssistantView):
    url = f"/api/{DOMAIN}/language"
    name = f"api:{DOMAIN}:language"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    @panel_auth
    async def get(self, request: web.Request) -> web.Response:
        directory = Path(self._hass.config.path(DOMAIN, "language"))
        name = request.query.get("name")
        if name is None:
            names = await self._hass.async_add_executor_job(_language_names, directory)
            return web.Response(text="".join(f"{n}\t{n}\n" for n in names), content_type="text/plain")
        if not LANGUAGE_NAME.fullmatch(name):
            return self.json_message("name: a language file's name", 400)
        data = await self._hass.async_add_executor_job(_keyboard_file, directory / f"{name}{LANGUAGE_SUFFIX}")
        if data is None:
            return self.json_message("no such language", 404)
        return web.Response(body=data, content_type="text/plain")


def _language_names(directory: Path) -> list[str]:
    try:
        files = list(directory.iterdir())
    except OSError:
        return []
    return sorted(
        f.name[: -len(LANGUAGE_SUFFIX)]
        for f in files
        if f.is_file()
        and f.name.lower().endswith(LANGUAGE_SUFFIX)
        and LANGUAGE_NAME.fullmatch(f.name[: -len(LANGUAGE_SUFFIX)])
    )


class CertView(HomeAssistantView):
    url = f"/api/{DOMAIN}/cert"
    name = f"api:{DOMAIN}:cert"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    @panel_auth
    async def get(self, request: web.Request) -> web.Response:
        if token_panel(request) is None:
            return self.json_message("certificates go to a panel with its own token only", 403)
        name = request.query.get("name", "")
        if not CERT_NAME.fullmatch(name):
            return self.json_message("name: a certificate file's name", 400)
        data = await self._hass.async_add_executor_job(
            _keyboard_file, Path(self._hass.config.path(DOMAIN, "cert")) / name
        )
        if data is None or not 0 < len(data) <= CERT_MAX_BYTES:
            return self.json_message("no such certificate", 404)
        return web.Response(body=data, content_type="application/x-pem-file")


def _keyboard_file(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


def _file_bytes(path: str) -> bytes | None:
    try:
        with open(path, "rb") as file:
            data = file.read(PICTURE_MAX_BYTES + 1)
    except OSError:
        return None
    return data if 0 < len(data) <= PICTURE_MAX_BYTES else None


def _fitted_jpeg(data: bytes, width: int, height: int, limit: int | None, fill: bool = False) -> bytes | None:
    """No larger than width x height (fill: as large as fits), its own aspect kept, at most limit
    bytes; baseline (the panel's hardware decoder)."""
    from PIL import Image, ImageOps, UnidentifiedImageError  # noqa: PLC0415

    try:
        with Image.open(io.BytesIO(data)) as source:
            image = ImageOps.exif_transpose(source).convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError):
        return None
    if fill or image.width > width or image.height > height:
        image = ImageOps.contain(image, (width, height), Image.Resampling.LANCZOS)
    for quality in IMAGE_QUALITIES:
        out = io.BytesIO()
        image.save(out, "JPEG", quality=quality)
        if limit is None or out.tell() <= limit:
            return out.getvalue()
    return None


def _inside(folder: str, bases: list[str], or_one_of: Iterable[str] = ()) -> bool:
    """Whether folder is below one of the bases, or is one of the others itself, links resolved."""
    if not os.path.isabs(folder) or "\0" in folder:
        return False
    real = os.path.realpath(folder)
    if any(real == os.path.realpath(other) for other in or_one_of):
        return True
    return any(real.startswith(os.path.realpath(base).rstrip("/") + "/") for base in bases)


class OptionsView(HomeAssistantView):
    url = "/api/esphome_media_relay/options"
    name = "api:esphome_media_relay:options"
    requires_auth = False

    def __init__(self, hass: HomeAssistant, relay: Relay) -> None:
        self._hass = hass
        self._relay = relay

    async def _panel(self, request: web.Request, port: Any) -> Panel | None:
        try:
            port = int(port) if port is not None else DEFAULT_PANEL_PORT
        except (TypeError, ValueError):
            return None
        return await self._relay.async_asking_panel(token_panel(request), str(request.remote), port)

    def _refused(self, key: str, value: str) -> str | None:
        """Executor: why a panel may not set the option to this value; None: it may."""
        config = self._hass.config
        if key in (KEYBOARD_SOURCE, KEYBOARD_KEYSYMS):
            return "is set in Home Assistant only"
        if key == CONF_BROWSER_HOME and start_page(value) is None:
            return "an http(s) address or about:blank"
        if key == CONF_DASHBOARD and not is_dashboard(value):
            return "a path of Home Assistant or an http(s) address"
        if key == CONF_BROWSER_PROFILE and value and not _inside(value, [config.path(DOMAIN, "browser")]):
            return "a folder in <config>/esphome_media_relay/browser"
        media = list(config.media_dirs.values())
        if key == CONF_CAST_DIR and value and not _inside(value, [config.path(DOMAIN), *media], media):
            return "a folder in Home Assistant's media folders or in <config>/esphome_media_relay"
        return None

    def _choices(self, panel: Panel) -> dict[str, list[str]]:
        entity_id = panel.output_entity or find_output_entity(self._hass, panel.device_id)
        choices = {key: list(kind) for key, kind in OPTION_KEYS.items() if isinstance(kind, (list, dict))}
        choices[CONF_DEFAULT_OUTPUT] = ["", *output_names(self._hass, entity_id)]
        return choices

    @panel_auth
    async def get(self, request: web.Request) -> web.Response:
        panel = await self._panel(request, request.query.get("port"))
        entry = self._hass.config_entries.async_get_entry(panel.id) if panel is not None else None
        if panel is None or entry is None:
            return self.json_message("no ESPHome Media Relay panel at this address and port", 404)
        values = {
            CONF_TAP_TO_STOP: panel.tap_to_stop,
            CONF_DASHBOARD: panel.dashboard,
            CONF_FPS: panel.fps,
            CONF_QUALITY: panel.quality,
            CONF_DASHBOARD_QUALITY: panel.dashboard_quality,
            CONF_DASHBOARD_FPS: panel.dashboard_fps,
            CONF_DASHBOARD_KEEP: panel.dashboard_keep,
            CONF_DESKTOP_QUALITY: panel.desktop_quality,
            CONF_DESKTOP_FPS: panel.desktop_fps,
            CONF_BROWSER_APP: panel.browser_app,
            CONF_BROWSER_HOME: panel.browser_home,
            CONF_BROWSER_PROFILE: panel.browser_profile,
            CONF_BROWSER_KEEP: panel.browser_keep,
            CONF_HA_SOUND: panel.ha_sound,
            CONF_AUDIO_CODEC: panel.audio_codec,
            CONF_SAMPLE_RATE: panel.sample_rate,
            CONF_CHANNELS: panel.channels,
            CONF_DEFAULT_OUTPUT: panel.default_output,
            KEYBOARD_SOURCE: entry.options.get(KEYBOARD_SOURCE) or DEFAULT_XKB_URL,
            KEYBOARD_KEYSYMS: entry.options.get(KEYBOARD_KEYSYMS) or DEFAULT_KEYSYMS_URL,
            KEYBOARD_STATUS: self._relay.keyboard.status(),
            CONF_CAST_DIR: panel.cast_dir,
            CONF_CAST_NAME: panel.cast_name,
            CONF_CAST_FORMAT: panel.cast_format,
        }
        return self.json({"values": values, "choices": self._choices(panel)})

    @panel_auth
    async def post(self, request: web.Request) -> web.Response:
        try:
            data = await request.json()
            key = str(data["key"])
            value = data["value"]
        except (ValueError, KeyError, TypeError):
            return self.json_message('expected {"port", "key", "value"}', 400)
        panel = await self._panel(request, data.get("port"))
        entry = self._hass.config_entries.async_get_entry(panel.id) if panel is not None else None
        if panel is None or entry is None:
            return self.json_message("no ESPHome Media Relay panel at this address and port", 404)
        # The keyboard layouts, installed for every panel from this one's sources (its options).
        if key == KEYBOARD_INSTALL:
            try:
                count = await self._relay.keyboard.async_install(
                    entry.options.get(KEYBOARD_SOURCE) or DEFAULT_XKB_URL,
                    entry.options.get(KEYBOARD_KEYSYMS) or DEFAULT_KEYSYMS_URL,
                )
            except KeyboardError as err:
                return self.json_message(str(err), 502)
            return self.json({"ok": True, "count": count})
        kind = OPTION_KEYS.get(key, ...)
        try:
            if kind is ...:
                raise ValueError(key)
            if kind is bool:
                value = value if isinstance(value, bool) else str(value).lower() in ("1", "true", "on")
            elif kind is str:
                value = str(value)
            elif isinstance(kind, tuple):
                value = int(value)
                if not kind[0] <= value <= kind[1]:
                    raise ValueError(value)
            else:
                value = str(value)
                if value not in self._choices(panel)[key]:
                    raise ValueError(value)
        except (TypeError, ValueError):
            return self.json_message(f"{key}: not a value it takes", 400)
        # Sent back as it was shown: nothing to set.
        shown = {KEYBOARD_SOURCE: DEFAULT_XKB_URL, KEYBOARD_KEYSYMS: DEFAULT_KEYSYMS_URL}
        if key in shown and value == (entry.options.get(key) or shown[key]):
            return self.json({"ok": True})
        if isinstance(value, str) and value != entry.options.get(key):
            if reason := await self._hass.async_add_executor_job(self._refused, key, value):
                return self.json_message(f"{key}: {reason}", 403)
        live = key in (CONF_BROWSER_HOME, CONF_DASHBOARD)
        if live:
            setattr(panel, key, value)
            self._relay.live_options.add(entry.entry_id)
        if not self._hass.config_entries.async_update_entry(entry, options={**entry.options, key: value}) and live:
            self._relay.live_options.discard(entry.entry_id)
        return self.json({"ok": True})


def _is_loopback(address: str) -> bool:
    found = ipaddress.ip_address(address.partition("%")[0])
    found = getattr(found, "ipv4_mapped", None) or found
    return found.is_loopback or found.is_unspecified


async def _desktop_address(hass: HomeAssistant, host: str) -> str | None:
    """The address to connect to (OSError: none found); None: only this machine's own loopback,
    whose services may have no login."""
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM)
    except UnicodeError as err:
        raise OSError(f"not a host name: {host}") from err
    # IPv4 first: only one address is tried.
    found = [str(info[4][0]) for info in sorted(infos, key=lambda info: info[0] != socket.AF_INET)]
    if (address := next((a for a in found if not _is_loopback(a)), None)) is not None:
        return address
    # Debian gives the host's own name 127.0.1.1: its LAN address is meant.
    own = hass.config.api.local_ip if hass.config.api is not None else ""
    is_own_name = host.partition(".")[0].lower() == socket.gethostname().partition(".")[0].lower()
    return own if is_own_name and host.lower() != "localhost" and own and not _is_loopback(own) else None


class DesktopView(HomeAssistantView):
    url = "/api/esphome_media_relay/desktop"
    name = "api:esphome_media_relay:desktop"
    requires_auth = False

    def __init__(self, relay: Relay) -> None:
        self._relay = relay

    @panel_auth
    async def post(self, request: web.Request) -> web.Response:
        try:
            data = await request.json()
            action = str(data.get("action", "start"))
            port = int(data.get("port") or DEFAULT_PANEL_PORT)
        except (ValueError, TypeError):
            return self.json_message('expected {"port", "action", ...}', 400)
        panel = await self._relay.async_asking_panel(token_panel(request), str(request.remote), port)
        if panel is None:
            return self.json_message("no ESPHome Media Relay panel at this address and port", 404)
        if action == "stop":
            await self._relay.async_stop_desktop(panel)
            return self.json({"ok": True})
        if action == "vnc":
            try:
                size = (int(data["width"]), int(data["height"]))
            except (KeyError, ValueError, TypeError):
                size = (0, 0)
            if not all(BROWSER_MIN <= side <= BROWSER_MAX for side in size):
                return self.json_message('expected {"width", "height"}: the panel\'s picture', 400)
            try:
                door = await self._relay.async_open_browser(panel, str(request.remote), size)
            except BrowserStarting:
                return self.json({"ok": False, "starting": True})
            except (DesktopError, OSError) as err:
                _LOGGER.warning("%s: no Browser: %s", panel.name, err)
                return self.json_message(str(err), 502)
            return self.json({"ok": True, "port": door.port, "password": door.password})
        if data.get("kind") == KIND_BROWSER:
            try:
                await self._relay.async_start_browser(panel, bool(data.get("mobile")))
            except DesktopError as err:
                _LOGGER.warning("%s: no Browser: %s", panel.name, err)
                return self.json_message(str(err), 502)
            return self.json({"ok": True})
        try:
            kind = str(data["kind"])
            host = str(data["host"])
            server_port = int(data["server_port"])
            password = str(data.get("password") or "")
            connection_id = int(data.get("connection_id") or 0)
            if kind not in (KIND_VNC, KIND_SPICE) or not host or not 0 < server_port < 65536:
                raise ValueError(kind)
        except (KeyError, ValueError, TypeError):
            return self.json_message('expected {"kind": "vnc"|"spice", "host", "server_port", ...}', 400)
        try:
            address = await _desktop_address(self._relay.hass, host)
        except OSError as err:
            return self.json_message(f"{host} not found: {err}", 502)
        if address is None:
            return self.json_message("Home Assistant's own host is no remote desktop", 403)
        try:
            await self._relay.async_start_desktop(panel, kind, address, server_port, password, connection_id)
        except DesktopError as err:
            _LOGGER.warning("%s: no desktop of %s:%d: %s", panel.name, host, server_port, err)
            return self.json_message(str(err), 502)
        return self.json({"ok": True})


class CastView(HomeAssistantView):
    url = "/api/esphome_media_relay/cast"
    name = "api:esphome_media_relay:cast"
    requires_auth = False

    def __init__(self, relay: Relay) -> None:
        self._relay = relay

    @panel_auth
    async def post(self, request: web.Request) -> web.Response:
        try:
            data = await request.json()
            action = str(data.get("action", "start"))
            port = int(data.get("port") or DEFAULT_PANEL_PORT)
            fps = int(data.get("fps") or 25)
            sound = bool(data.get("sound"))
        except (ValueError, TypeError):
            return self.json_message('expected {"port", "action", ...}', 400)
        address = str(request.remote)
        panel = await self._relay.async_asking_panel(token_panel(request), address, port)
        if panel is None:
            return self.json_message("no ESPHome Media Relay panel at this address and port", 404)
        if action == "stop":
            await self._relay.async_stop_cast(panel)
            return self.json({"ok": True})
        try:
            receiver = await self._relay.async_start_cast(panel, address, fps, sound)
        except OSError as err:
            _LOGGER.warning("%s: no port for its screencast: %s", panel.name, err)
            return self.json_message(str(err), 502)
        return self.json({"ok": True, "port": receiver.port, "token": receiver.token})


LIVE_BOUNDARY = "relayframe"
LIVE_POLL = 5  # s between looks whether the viewer is still there while no picture comes


class LiveCastView(HomeAssistantView):
    """A panel's screencast live, for a viewer anywhere (not the panel): MJPEG over HTTP."""

    url = "/api/esphome_media_relay/cast/live"
    name = "api:esphome_media_relay:cast:live"

    def __init__(self, relay: Relay) -> None:
        self._relay = relay

    async def get(self, request: web.Request) -> web.StreamResponse:
        if not request[KEY_HASS_USER].is_admin:
            return self.json_message("only an administrator may watch a panel", 403)
        query =str(request.query.get("panel") or "").strip()
        save = str(request.query.get("save", "1")) not in ("0", "false", "no")
        panel = await self._relay.async_find_panel(query) if query else None
        if panel is None:
            return self.json_message("no ESPHome Media Relay panel of that name, id or address", 404)
        live = self._relay.live_feed(panel)
        live.viewers += 1
        live.savers += save
        ends = live.ends
        number = live.number
        response = web.StreamResponse(
            headers={
                "Content-Type": f"multipart/x-mixed-replace; boundary={LIVE_BOUNDARY}",
                "Cache-Control": "no-store",
            }
        )
        try:
            await response.prepare(request)
            # Ends when a cast running now or coming later ends, or when the viewer goes.
            while live.ends == ends:
                if live.number != number and live.picture is not None:
                    number = live.number
                    picture = live.picture
                    await response.write(
                        f"--{LIVE_BOUNDARY}\r\nContent-Type: image/jpeg\r\n"
                        f"Content-Length: {len(picture)}\r\n\r\n".encode()
                        + picture
                        + b"\r\n"
                    )
                    continue
                if request.transport is None or request.transport.is_closing():
                    break
                await live.changed(LIVE_POLL)
            if request.transport is not None and not request.transport.is_closing():
                await response.write(f"--{LIVE_BOUNDARY}--\r\n".encode())
        except (ConnectionResetError, ConnectionError):
            pass
        finally:
            live.viewers -= 1
            live.savers -= save
            self._relay.drop_live_feed(panel.id, live)
        return response
