"""Which addresses the relay and its worker open, and how addresses are shown (without logins)."""

from __future__ import annotations

import re
from typing import Any
from urllib.parse import urlsplit

PLAY_SCHEMES = frozenset({"http", "https", "rtsp", "rtsps", "rtmp", "rtmps", "srt", "udp", "rtp"})
WEB_PORTS = {"http": 80, "https": 443}
BLANK_PAGE = "about:blank"

_PLAY = re.compile(r"([A-Za-z]+)://[^/\s]")
_WEB = re.compile(r"https?://[^\s\\/?#]+([/?#][^\x00-\x1f]*)?", re.IGNORECASE)
_BARE_HOST = re.compile(r"[A-Za-z0-9][\w.-]*(:\d{1,5})?([/?#][^\x00-\x1f]*)?")
_LOGIN = re.compile(r"([A-Za-z][\w+.-]*://)[^/\s?#]*@")
_SECRET = re.compile(
    r"([?&](?:username|pass|password|pwd|key|api_?key|token|access_token|auth|authSig)=)[^&\s\"']+", re.IGNORECASE
)


def is_playable_url(url: str) -> bool:
    """A network address ffmpeg may open: no file:, no concat: and the like."""
    match = _PLAY.match(url)
    return match is not None and match[1].lower() in PLAY_SCHEMES


def web_origin(url: str) -> str:
    """scheme://host[:port] of an http(s) address as a browser writes it, "" for any other."""
    if _WEB.fullmatch(url) is None:
        return ""
    try:
        split = urlsplit(url)
        host, port = split.hostname, split.port
    except ValueError:
        return ""
    if not host:
        return ""
    if ":" in host:
        host = f"[{host}]"
    return f"{split.scheme}://{host}" if port in (None, WEB_PORTS[split.scheme]) else f"{split.scheme}://{host}:{port}"


def start_page(value: str) -> str | None:
    """The browser's start page as given to it; None: not an http(s) address or about:blank."""
    value = value.strip()
    if value in ("", BLANK_PAGE):
        return BLANK_PAGE
    if _BARE_HOST.fullmatch(value) is not None:
        value = f"http://{value}"
    return value if web_origin(value) else None


async def read_up_to(content: Any, most: int) -> bytes:
    """An answer's body, its first `most` bytes at most (read(n) alone gives only what is there)."""
    data = bytearray()
    while len(data) < most and (chunk := await content.read(most - len(data))):
        data += chunk
    return bytes(data)


def without_login(text: str) -> str:
    """The text with user names, passwords and tokens taken out of the addresses in it."""
    return _SECRET.sub(r"\1***", _LOGIN.sub(r"\1", text))
