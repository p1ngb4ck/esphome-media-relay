"""The photos and files of Telegram messages, kept for a day for the panels to fetch.

Each is stored under a random key in a folder only Home Assistant serves from; the key in the address
is the permission (the panels fetch without a Home Assistant login).
"""

from __future__ import annotations

import contextlib
from datetime import timedelta
import mimetypes
import os
import re
import secrets
import time
from urllib.parse import quote

from aiohttp import web

from homeassistant.components.http import HomeAssistantView
from homeassistant.core import HomeAssistant

from .const import DOMAIN

MEDIA_URL = f"/api/{DOMAIN}/telegram_media/"
KEY = re.compile(r"[0-9a-f]{48}")
OLD_NAME = re.compile(r"\d{10}_\d+(_.*)?")
KEEP_S = 24 * 3600
SWEEP_EVERY = timedelta(hours=1)
SHOWN_TYPES = ("image/", "audio/", "video/")


def media_folder(hass: HomeAssistant) -> str:
    return hass.config.path(DOMAIN, "telegram")


def new_file(folder: str) -> tuple[str, str]:
    """Executor: the key and the path of a file to store."""
    os.makedirs(folder, 0o700, exist_ok=True)
    key = secrets.token_hex(24)
    return key, os.path.join(folder, key)


def media_path(key: str, name: str) -> str:
    """The address of a stored file, without Home Assistant's own."""
    return f"{MEDIA_URL}{key}/{quote(name)}"


def sweep(folder: str) -> None:
    """Executor: the files older than KEEP_S go."""
    with contextlib.suppress(FileNotFoundError), os.scandir(folder) as entries:
        for entry in entries:
            with contextlib.suppress(OSError):
                if entry.is_file() and time.time() - entry.stat().st_mtime > KEEP_S:
                    os.remove(entry.path)


def public_leftovers(www: str) -> int:
    """Executor: how many files an older version left in Home Assistant's public folder."""
    try:
        return sum(OLD_NAME.fullmatch(name) is not None for name in os.listdir(os.path.join(www, "p4_messenger")))
    except OSError:
        return 0


def _waiting(path: str) -> bool:
    try:
        return time.time() - os.stat(path).st_mtime <= KEEP_S
    except OSError:
        return False


class TelegramMediaView(HomeAssistantView):
    url = MEDIA_URL + "{key}/{name}"
    name = f"api:{DOMAIN}:telegram_media"
    requires_auth = False

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass

    async def get(self, request: web.Request, key: str, name: str) -> web.StreamResponse:
        path = os.path.join(media_folder(self._hass), key)
        if not KEY.fullmatch(key) or not await self._hass.async_add_executor_job(_waiting, path):
            return web.Response(status=404)
        kind = await self._hass.async_add_executor_job(mimetypes.guess_type, name)
        content_type = kind[0] or ""
        if not content_type.startswith(SHOWN_TYPES) or "svg" in content_type:
            content_type = "application/octet-stream"
        safe = "".join(c if c.isascii() and (c.isalnum() or c in "._-") else "_" for c in name)
        return web.FileResponse(
            path,
            headers={
                "Content-Type": content_type,
                "Content-Disposition": f'attachment; filename="{safe}"',
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "private, no-store",
            },
        )
