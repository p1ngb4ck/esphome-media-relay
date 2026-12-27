from __future__ import annotations

import asyncio
from collections.abc import Callable
import io
import logging
from typing import TYPE_CHECKING, Any

import aiohttp

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .audio import ESPHOME_DOMAIN
from .link import PanelLink, Picture
from .relay_core.page import ACT_BACK
from .relay_core.udisp import HEARTBEAT, HEARTBEAT_S, JPEG_QUALITIES, UDISP_HEADER, UDISP_TYPE_JPG

if TYPE_CHECKING:
    from .relay import Panel, Relay

_LOGGER = logging.getLogger(__name__)

UDISP_TYPE_INPUT = 0x21
VIDEO_FPS = 15
CAMERA_FPS = 15
REMOTE_GONE_S = 3.0
PIP_PART = 4
MARGIN = 16
BUTTON = 112
CAMERA_TIMEOUT = aiohttp.ClientTimeout(total=None, sock_connect=10, sock_read=10)
HANG_UP_ACTIONS = (ACT_BACK,)
PANEL_VIDEO_PORT = 5063
PANEL_HANG_UP = b"X"
ACCESS_UNIT_MAX = 4 * 1024 * 1024


def find_camera_entity(hass: HomeAssistant, device_id: str | None) -> str | None:
    if not device_id:
        return None
    for entry in er.async_entries_for_device(er.async_get(hass), device_id):
        if entry.domain == "camera" and entry.platform == ESPHOME_DOMAIN and not entry.disabled_by:
            return entry.entity_id
    return None


def i420_image(data: bytes, width: int, height: int) -> Any:
    import av  # noqa: PLC0415
    import numpy as np  # noqa: PLC0415

    size = width * height * 3 // 2
    if width % 2 or height % 2 or len(data) < size:
        return None
    planes = np.frombuffer(data, np.uint8, size).reshape(height * 3 // 2, width)
    return av.VideoFrame.from_ndarray(planes, format="yuv420p").to_image()


def jpeg_i420(data: bytes) -> tuple[bytes, int, int] | None:
    import av  # noqa: PLC0415
    from PIL import Image, UnidentifiedImageError  # noqa: PLC0415

    try:
        with Image.open(io.BytesIO(data)) as source:
            image = source.convert("RGB")
    except (UnidentifiedImageError, OSError, ValueError):
        return None
    width, height = image.width & ~1, image.height & ~1
    if width < 2 or height < 2:
        return None
    if (width, height) != image.size:
        image = image.crop((0, 0, width, height))
    frame = av.VideoFrame.from_image(image).reformat(format="yuv420p")
    return frame.to_ndarray().tobytes(), width, height


def button_box(size: tuple[int, int]) -> tuple[int, int, int, int]:
    left = (size[0] - BUTTON) // 2
    top = size[1] - BUTTON - 2 * MARGIN
    return left, top, left + BUTTON, top + BUTTON


def compose(remote: Any, own: bytes | None, picture: Picture, limit: int) -> bytes | None:
    from PIL import Image, ImageDraw, ImageOps, UnidentifiedImageError  # noqa: PLC0415

    size = picture.upright
    page = Image.new("RGB", size)
    if remote is not None:
        fitted = ImageOps.contain(remote, size, Image.Resampling.BILINEAR)
        page.paste(fitted, ((size[0] - fitted.width) // 2, (size[1] - fitted.height) // 2))
    if own is not None:
        try:
            with Image.open(io.BytesIO(own)) as source:
                small = ImageOps.contain(
                    source.convert("RGB"), (size[0] // PIP_PART, size[1] // PIP_PART), Image.Resampling.BILINEAR
                )
            page.paste(small, (size[0] - small.width - MARGIN, size[1] - small.height - MARGIN))
        except (UnidentifiedImageError, OSError, ValueError):
            pass
    draw = ImageDraw.Draw(page)
    box = button_box(size)
    draw.ellipse(box, fill=(211, 47, 47))
    inset = BUTTON * 3 // 10
    width = max(4, BUTTON // 12)
    draw.line((box[0] + inset, box[1] + inset, box[2] - inset, box[3] - inset), fill=(255, 255, 255), width=width)
    draw.line((box[0] + inset, box[3] - inset, box[2] - inset, box[1] + inset), fill=(255, 255, 255), width=width)
    turn = {1: Image.Transpose.ROTATE_270, 2: Image.Transpose.ROTATE_180, 3: Image.Transpose.ROTATE_90}
    if picture.turns in turn:
        page = page.transpose(turn[picture.turns])
    for quality in JPEG_QUALITIES:
        out = io.BytesIO()
        page.save(out, "JPEG", quality=quality)
        if out.tell() <= limit:
            return out.getvalue()
    return None


def to_upright(picture: Picture, x: int, y: int) -> tuple[int, int]:
    upright_w, upright_h = picture.upright
    if picture.turns == 1:
        return y, upright_h - 1 - x
    if picture.turns == 2:
        return upright_w - 1 - x, upright_h - 1 - y
    if picture.turns == 3:
        return upright_w - 1 - y, x
    return x, y


class CameraFeed:
    def __init__(self, hass: HomeAssistant, entity_id: str, on_frame: Callable[[bytes], None]) -> None:
        self._hass = hass
        self._entity_id = entity_id
        self._on_frame = on_frame
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        self._task = self._hass.async_create_background_task(self._run(), f"esphome_media_relay call camera {self._entity_id}")

    def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None

    async def _run(self) -> None:
        state = self._hass.states.get(self._entity_id)
        token = state.attributes.get("access_token") if state is not None else None
        if not token:
            _LOGGER.warning("Call camera %s: no access token", self._entity_id)
            return
        try:
            base = get_url(self._hass, allow_external=False)
        except NoURLAvailableError:
            _LOGGER.warning("Call camera %s: no Home Assistant URL", self._entity_id)
            return
        url = f"{base}/api/camera_proxy_stream/{self._entity_id}?token={token}"
        session = async_get_clientsession(self._hass, verify_ssl=False)
        try:
            async with session.get(url, timeout=CAMERA_TIMEOUT) as response:
                if response.status != 200:
                    _LOGGER.warning("Call camera %s: HTTP %d", self._entity_id, response.status)
                    return
                reader = response.content
                while True:
                    length = 0
                    while True:
                        line = await reader.readline()
                        if not line:
                            return
                        text = line.strip()
                        if not text and length:
                            break
                        name, _, value = text.decode("latin-1").partition(":")
                        if name.strip().lower() == "content-length" and value.strip().isdigit():
                            length = int(value.strip())
                    self._on_frame(await reader.readexactly(length))
        except (aiohttp.ClientError, TimeoutError, asyncio.IncompleteReadError) as err:
            _LOGGER.info("Call camera %s ended: %s", self._entity_id, err)


class CallScreen:
    def __init__(self, hass: HomeAssistant, panel: Panel, on_hang_up: Callable[[], None]) -> None:
        self._hass = hass
        self.panel = panel
        self._on_hang_up = on_hang_up
        self._link: PanelLink | None = None
        self._remote: tuple[bytes, int, int] | None = None
        self.own: bytes | None = None
        self._frame = asyncio.Event()
        self._tasks: list[asyncio.Task] = []
        self._opening = False
        self._refused = False
        self._closed = False
        self._gone: asyncio.TimerHandle | None = None
        self._touching = False

    def remote_frame(self, data: bytes, width: int, height: int) -> None:
        if self._closed or self._refused or width <= 0 or height <= 0:
            return
        self._remote = (data, width, height)
        if self._gone is not None:
            self._gone.cancel()
        self._gone = asyncio.get_running_loop().call_later(REMOTE_GONE_S, self._remote_gone)
        if self._link is None and not self._opening:
            self._opening = True
            self._hass.async_create_background_task(self._open(), f"esphome_media_relay call video {self.panel.name}")
        self._frame.set()

    async def _open(self) -> None:
        link = PanelLink(self.panel, self._ended, self._frame.set, on_touch=self._touch, on_key=self._key)
        try:
            await link.open()
        except Exception as err:  # noqa: BLE001
            _LOGGER.info("Call video on %s: %s", self.panel.name, err)
            self._refused = True
            self._opening = False
            return
        self._opening = False
        if self._closed or self._remote is None or not link.still:
            link.close()
            self._refused = self._refused or not link.still
            return
        self._link = link
        link.writer.write(UDISP_HEADER.pack(0, UDISP_TYPE_INPUT, 0, 1, 0, 0, 0, 0))
        self._tasks = [asyncio.create_task(self._send_loop(link)), asyncio.create_task(self._heartbeat(link))]

    def _remote_gone(self) -> None:
        self._gone = None
        self._remote = None
        self._drop_link()

    def _drop_link(self) -> None:
        for task in self._tasks:
            if task is not asyncio.current_task():
                task.cancel()
        self._tasks = []
        if self._link is not None:
            self._link.close()
            self._link = None

    def _ended(self, _tapped: bool) -> None:
        self._refused = True
        self._drop_link()

    def _touch(self, contacts: list[tuple[int, int, int]]) -> None:
        link = self._link
        if link is None:
            return
        if not contacts:
            self._touching = False
            return
        if self._touching:
            return
        self._touching = True
        x, y = to_upright(link.picture, contacts[0][1], contacts[0][2])
        left, top, right, bottom = button_box(link.picture.upright)
        if left <= x <= right and top <= y <= bottom:
            self._on_hang_up()

    def _key(self, action: int, _page: int, _usage: int, _mods: int, pressed: bool, *_: Any) -> None:
        if pressed and action in HANG_UP_ACTIONS:
            self._on_hang_up()

    async def _send_loop(self, link: PanelLink) -> None:
        loop = asyncio.get_running_loop()
        last = 0.0
        try:
            while True:
                await self._frame.wait()
                self._frame.clear()
                if (wait := last + 1 / VIDEO_FPS - loop.time()) > 0:
                    await asyncio.sleep(wait)
                remote = self._remote
                if remote is None:
                    continue
                last = loop.time()
                still = await self._hass.async_add_executor_job(self._still, remote, self.own, link.picture, link.still)
                if still is None or link.writer is None:
                    continue
                picture = link.picture
                header = UDISP_HEADER.pack(0, UDISP_TYPE_JPG, 0, 0, 0, picture.width, picture.height, len(still) << 10)
                link.writer.write(header + still)
                await link.writer.drain()
        except (ConnectionError, OSError):
            self._ended(False)

    @staticmethod
    def _still(remote: tuple[bytes, int, int], own: bytes | None, picture: Picture, limit: int) -> bytes | None:
        image = i420_image(*remote)
        return compose(image, own, picture, limit) if image is not None else None

    async def _heartbeat(self, link: PanelLink) -> None:
        try:
            while True:
                await asyncio.sleep(HEARTBEAT_S)
                link.writer.write(HEARTBEAT)
                await link.writer.drain()
        except (ConnectionError, OSError):
            self._ended(False)

    def close(self) -> None:
        self._closed = True
        if self._gone is not None:
            self._gone.cancel()
            self._gone = None
        self._drop_link()


class H264Decoder:
    def __init__(self) -> None:
        import av  # noqa: PLC0415

        self._av = av
        self._codec = av.CodecContext.create("h264", "r")

    def decode(self, data: bytes) -> tuple[bytes, int, int] | None:
        last = None
        try:
            for frame in self._codec.decode(self._av.Packet(data)):
                last = frame
        except (self._av.error.FFmpegError, ValueError):
            return None
        if last is None or last.width % 2 or last.height % 2:
            return None
        return last.reformat(format="yuv420p").to_ndarray().tobytes(), last.width, last.height


class PanelVideoCall:
    def __init__(self, hass: HomeAssistant, relay: Relay, panel: Panel, writer: asyncio.StreamWriter) -> None:
        self._hass = hass
        self._relay = relay
        self._panel = panel
        self._writer = writer
        self.screen: CallScreen | None = None
        self.camera: CameraFeed | None = None
        if relay.call_started(panel):
            self.screen = CallScreen(hass, panel, self._hang_up)
            if entity := find_camera_entity(hass, panel.device_id):
                self.camera = CameraFeed(hass, entity, self._own_frame)
                self.camera.start()

    def _own_frame(self, jpeg: bytes) -> None:
        if self.screen is not None:
            self.screen.own = jpeg

    def _hang_up(self) -> None:
        if not self._writer.is_closing():
            self._writer.write(PANEL_HANG_UP)

    async def run(self, reader: asyncio.StreamReader) -> None:
        if self.screen is None:
            return
        decoder = await self._hass.async_add_executor_job(H264Decoder)
        try:
            while True:
                size = int.from_bytes(await reader.readexactly(4), "big")
                if size == 0 or size > ACCESS_UNIT_MAX:
                    return
                data = await reader.readexactly(size)
                picture = await self._hass.async_add_executor_job(decoder.decode, data)
                if picture is not None and self.screen is not None:
                    self.screen.remote_frame(*picture)
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            return

    def close(self) -> None:
        if self.camera is not None:
            self.camera.stop()
            self.camera = None
        if self.screen is not None:
            self.screen.close()
            self.screen = None
        self._relay.call_ended(self._panel)


class PanelVideoServer:
    def __init__(self, hass: HomeAssistant, relay: Relay) -> None:
        self._hass = hass
        self._relay = relay
        self._server: asyncio.AbstractServer | None = None
        self._lock = asyncio.Lock()

    async def async_start(self) -> None:
        """Listens until stop(): while the Telegram account's option for calls is on."""
        async with self._lock:
            if self._server is not None:
                return
            try:
                self._server = await asyncio.start_server(self._client, host="0.0.0.0", port=PANEL_VIDEO_PORT)
            except OSError as err:
                _LOGGER.warning("Panel video calls: port %d not available: %s", PANEL_VIDEO_PORT, err)

    def stop(self) -> None:
        if self._server is not None:
            self._server.close()
            self._server = None

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        panel = await self._relay.async_panel_at(peer[0]) if peer else None
        if panel is None:
            writer.close()
            return
        _LOGGER.info("Video call on %s", panel.name)
        call = PanelVideoCall(self._hass, self._relay, panel, writer)
        try:
            await call.run(reader)
        finally:
            call.close()
            writer.close()
            _LOGGER.info("Video call on %s ended", panel.name)
