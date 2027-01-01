from __future__ import annotations

import asyncio
from datetime import datetime
import importlib
import io
import logging
import os
import socket
import time
from urllib.parse import quote
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.network import NoURLAvailableError, get_url

from .call_video import CAMERA_FPS, CallScreen, CameraFeed, find_camera_entity, jpeg_i420
from .link import RelayError
from .sip_gateway import PANEL_SIP_PORT, PCM_CHANNELS, PCM_RATE, SipCall, SipGateway
from .telegram_media import SWEEP_EVERY, media_folder, media_path, new_file, public_leftovers, sweep

if TYPE_CHECKING:
    from .relay import Panel, Relay

_LOGGER = logging.getLogger(__name__)

CALL_TIMEOUT_S = 60
MEDIA_MAX = 50 * 1024 * 1024
CHUNK_BYTES = PCM_RATE * PCM_CHANNELS * 2 // 100
VIDEO_WIDTH, VIDEO_HEIGHT = 1280, 720


async def async_import(hass: HomeAssistant) -> None:
    for module in ("pyrogram", "pytgcalls", "pytgcalls.types", "pytgcalls.types.raw", "pytgcalls.exceptions"):
        await hass.async_add_import_executor_job(importlib.import_module, module)


def make_client(name: str, api_id: int, api_hash: str, session: str | None = None) -> Any:
    from pyrogram import Client  # noqa: PLC0415

    if session:
        return Client(name, api_id=api_id, api_hash=api_hash, session_string=session, no_updates=False)
    return Client(name, api_id=api_id, api_hash=api_hash, in_memory=True, no_updates=False)


async def panel_ip(panel: Panel) -> str:
    infos = await asyncio.get_running_loop().getaddrinfo(
        panel.address, PANEL_SIP_PORT, family=socket.AF_INET, type=socket.SOCK_DGRAM
    )
    if not infos:
        raise RelayError(f"{panel.name} has no IPv4 address")
    return str(infos[0][4][0])


def user_name(user: Any) -> str:
    name = " ".join(part for part in (getattr(user, "first_name", ""), getattr(user, "last_name", "")) if part)
    return name or getattr(user, "username", "") or str(getattr(user, "id", ""))


class TelegramCall:
    def __init__(self, gateway: TelegramGateway, panel: Panel, sip: SipCall, chat_id: int, outgoing: bool) -> None:
        self.gateway = gateway
        self.panel = panel
        self.sip = sip
        self.chat_id = chat_id
        self.outgoing = outgoing
        self.connected = False
        self.ended = False
        self.screen: CallScreen | None = None
        self.camera: CameraFeed | None = None
        self.camera_entity = find_camera_entity(gateway.hass, panel.device_id)
        self.video = gateway.relay.call_started(panel)
        self._own: bytes | None = None
        self._own_busy = False
        self._own_last = 0.0
        self._task: asyncio.Task | None = None
        sip.on_end = self._sip_ended
        sip.on_audio = self._panel_audio

    def stream(self) -> Any:
        from pytgcalls.types import ExternalMedia, MediaStream  # noqa: PLC0415
        from pytgcalls.types.raw import AudioParameters, VideoParameters  # noqa: PLC0415

        media = ExternalMedia.AUDIO | ExternalMedia.VIDEO if self.camera_entity else ExternalMedia.AUDIO
        return MediaStream(
            media,
            AudioParameters(PCM_RATE, PCM_CHANNELS),
            VideoParameters(VIDEO_WIDTH, VIDEO_HEIGHT, CAMERA_FPS, adjust_by_height=False),
        )

    async def connect(self) -> None:
        from pytgcalls.types import CallConfig, RecordStream  # noqa: PLC0415
        from pytgcalls.types.raw import AudioParameters  # noqa: PLC0415

        calls = self.gateway.calls
        await calls.play(self.chat_id, self.stream(), CallConfig(timeout=CALL_TIMEOUT_S))
        await calls.record(
            self.chat_id, RecordStream(True, AudioParameters(PCM_RATE, PCM_CHANNELS), camera=True, screen=True)
        )
        self.connected = True
        if self.video:
            self.screen = CallScreen(self.gateway.hass, self.panel, self.hang_up)
        if self.camera_entity:
            self.camera = CameraFeed(self.gateway.hass, self.camera_entity, self._own_frame)
            self.camera.start()

    def _panel_audio(self, pcm: bytes) -> None:
        if not self.connected or self.ended:
            return
        loop = asyncio.get_running_loop()
        for index, start in enumerate(range(0, len(pcm) - CHUNK_BYTES + 1, CHUNK_BYTES)):
            chunk = pcm[start : start + CHUNK_BYTES]
            if index == 0:
                self._send_mic(chunk)
            else:
                loop.call_later(0.01 * index, self._send_mic, chunk)

    def _send_mic(self, chunk: bytes) -> None:
        from pytgcalls.types import Device  # noqa: PLC0415

        if self.connected and not self.ended:
            self.gateway.hass.async_create_task(self._send_frame(Device.MICROPHONE, chunk))

    async def _send_frame(self, device: Any, data: bytes, info: Any = None) -> None:
        from pytgcalls.exceptions import NotInCallError  # noqa: PLC0415
        from pytgcalls.types import Frame  # noqa: PLC0415

        try:
            await self.gateway.calls.send_frame(self.chat_id, device, data, info or Frame.Info())
        except NotInCallError:
            pass
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Telegram frame to %s: %s", self.chat_id, err)

    def _own_frame(self, jpeg: bytes) -> None:
        if self.ended:
            return
        self._own = jpeg
        if self.screen is not None:
            self.screen.own = jpeg
        loop = asyncio.get_running_loop()
        if self._own_busy or loop.time() - self._own_last < 1 / CAMERA_FPS:
            return
        self._own_busy = True
        self._own_last = loop.time()
        self.gateway.hass.async_create_task(self._send_own(jpeg))

    async def _send_own(self, jpeg: bytes) -> None:
        from pytgcalls.types import Device, Frame  # noqa: PLC0415

        try:
            converted = await self.gateway.hass.async_add_executor_job(jpeg_i420, jpeg)
            if converted is not None and self.connected and not self.ended:
                data, width, height = converted
                await self._send_frame(Device.CAMERA, data, Frame.Info(width=width, height=height))
        finally:
            self._own_busy = False

    def update(self, update: Any) -> None:
        from pytgcalls.types import Device, Direction, StreamFrames  # noqa: PLC0415

        if not isinstance(update, StreamFrames) or self.ended or not update.direction & Direction.INCOMING:
            return
        if update.device & (Device.MICROPHONE | Device.SPEAKER):
            for frame in update.frames:
                self.sip.send_audio(frame.frame)
        elif update.device & (Device.CAMERA | Device.SCREEN) and self.screen is not None and update.frames:
            frame = update.frames[-1]
            self.screen.remote_frame(frame.frame, frame.info.width, frame.info.height)

    def _sip_ended(self, reason: str) -> None:
        _LOGGER.info("Telegram call with %s: panel side ended (%s)", self.chat_id, reason)
        self.gateway.hass.async_create_task(self.finish(leave=True))

    def hang_up(self) -> None:
        self.gateway.hass.async_create_task(self.finish(leave=True))

    def remote_ended(self) -> None:
        self.gateway.hass.async_create_task(self.finish(leave=False))

    async def finish(self, leave: bool) -> None:
        if self.ended:
            return
        self.ended = True
        if self._task is not None and self._task is not asyncio.current_task():
            self._task.cancel()
        if self.camera is not None:
            self.camera.stop()
        if self.screen is not None:
            self.screen.close()
        self.sip.hangup()
        self.gateway.relay.call_ended(self.panel)
        self.gateway.forget(self)
        if leave:
            from pytgcalls.exceptions import NotInCallError  # noqa: PLC0415

            try:
                await self.gateway.calls.leave_call(self.chat_id)
            except NotInCallError:
                pass
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Leaving the Telegram call with %s: %s", self.chat_id, err)


class TelegramGateway:
    def __init__(self, hass: HomeAssistant, relay: Relay, name: str, api_id: int, api_hash: str, session: str) -> None:
        self.hass = hass
        self.relay = relay
        self._name = name
        self._api_id = api_id
        self._api_hash = api_hash
        self._session = session
        self.ring_panel: str | None = None
        self.panel_web: tuple[str, str] = ("", "")
        self.client: Any = None
        self.calls: Any = None
        self.sip = SipGateway(self._find_panel, self._panel_call, relay.async_addresses)
        # Calls through Home Assistant: off, only messages go through the account.
        self.sip_on = True
        self._sweep_unsub: CALLBACK_TYPE | None = None
        self._active: dict[int, TelegramCall] = {}

    async def async_start(self) -> None:
        await async_import(self.hass)
        from pytgcalls import PyTgCalls  # noqa: PLC0415

        self.client = make_client(self._name, self._api_id, self._api_hash, self._session)

        async def _no_login() -> None:
            raise RelayError("The Telegram login has ended: log in again (ESPHome Media Relay, Telegram)")

        self.client.authorize = _no_login
        from pyrogram import filters  # noqa: PLC0415
        from pyrogram.handlers import MessageHandler  # noqa: PLC0415

        self.client.add_handler(MessageHandler(self._message, filters.private & filters.incoming))
        self.calls = PyTgCalls(self.client)
        self.calls.add_handler(self._update)
        await self.calls.start()
        try:
            await self.client.get_contacts()
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Telegram contacts: %s", err)
        await self.hass.async_add_executor_job(sweep, media_folder(self.hass))
        if left := await self.hass.async_add_executor_job(public_leftovers, self.hass.config.path("www")):
            _LOGGER.warning(
                "%d Telegram files of an older version are in <config>/www/p4_messenger, readable without a login: "
                "delete those you do not need",
                left,
            )
        self._sweep_unsub = async_track_time_interval(self.hass, self._sweep, SWEEP_EVERY)
        if self.sip_on:
            await self.sip.start()

    async def _sweep(self, _now: datetime) -> None:
        await self.hass.async_add_executor_job(sweep, media_folder(self.hass))

    async def async_stop(self) -> None:
        if self._sweep_unsub is not None:
            self._sweep_unsub()
            self._sweep_unsub = None
        for call in list(self._active.values()):
            await call.finish(leave=True)
        self.sip.stop()
        if self.client is not None and self.client.is_connected:
            try:
                await self.client.stop()
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Telegram stop: %s", err)

    def _panel_by_device(self, device: str) -> Panel | None:
        for panel in self.relay.panels.values():
            entry = panel.esphome_entry
            if device and entry is not None and entry.data.get("device_name") == device:
                return panel
        return next(iter(self.relay.panels.values()), None)

    async def async_messenger_out(self, data: dict[str, Any]) -> None:
        chat = int(data["chat_id"])
        kind = data.get("kind") or "text"
        text = data.get("text") or ""
        path = data.get("path") or ""
        if kind == "text" or not path:
            await self.client.send_message(chat, text)
            return
        panel = self._panel_by_device(data.get("panel") or "")
        if panel is None or not panel.address:
            raise RelayError("No panel to fetch the file from")
        content = await self._panel_file(panel, path)
        upload = io.BytesIO(content)
        upload.name = os.path.basename(path) or "file"
        send = {
            "photo": self.client.send_photo,
            "voice": self.client.send_voice,
            "audio": self.client.send_audio,
            "video": self.client.send_video,
        }.get(kind, self.client.send_document)
        await send(chat, upload, caption=text)

    async def _panel_file(self, panel: Panel, path: str) -> bytes:
        import httpx  # noqa: PLC0415

        from homeassistant.helpers.httpx_client import get_async_client  # noqa: PLC0415

        user, password = self.panel_web
        auth = httpx.DigestAuth(user, password) if user else None
        url = f"http://{panel.address}/files/download?path={quote(path)}"
        response = await get_async_client(self.hass, verify_ssl=False).get(url, auth=auth, timeout=60)
        if response.status_code != 200:
            raise RelayError(f"{panel.name}: {path}: HTTP {response.status_code}")
        if len(response.content) > MEDIA_MAX:
            raise RelayError(f"{path} is larger than {MEDIA_MAX} bytes")
        return response.content

    async def _message(self, _client: Any, message: Any) -> None:
        user = message.from_user
        if user is None or message.chat is None:
            return
        media = None
        kind = ""
        for name in ("photo", "voice", "audio", "video", "video_note", "animation", "document"):
            media = getattr(message, name, None)
            if media is not None:
                kind = {"video_note": "video", "animation": "video"}.get(name, name)
                break
        file_ref = file_name = ""
        size = 0
        if media is not None:
            size = int(getattr(media, "file_size", 0) or 0)
            file_name = getattr(media, "file_name", None) or ""
            if size <= MEDIA_MAX:
                try:
                    file_ref, stored = await self._store_media(message, file_name)
                    file_name = file_name or stored
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("Telegram message from %s: media not stored: %s", user.id, err)
            else:
                _LOGGER.warning("Telegram message from %s: its file of %d MB is too large", user.id, size >> 20)
        data = {
            "channel": "telegram",
            "chat_id": str(message.chat.id),
            "sender": user_name(user),
            "body": message.text or message.caption or "",
            "kind": kind if file_ref else "",
            "file_ref": file_ref,
            "file_name": file_name,
            "size": size,
        }
        for panel in self.relay.panels.values():
            entry = panel.esphome_entry
            device = str(entry.data.get("device_name", "")).replace("-", "_") if entry is not None else ""
            service = f"{device}_messenger_receive"
            if device and self.hass.services.has_service("esphome", service):
                await self.hass.services.async_call("esphome", service, data, blocking=False)

    async def _store_media(self, message: Any, file_name: str) -> tuple[str, str]:
        key, path = await self.hass.async_add_executor_job(new_file, media_folder(self.hass))
        safe = "".join(c if c.isalnum() or c in "._-" else "_" for c in file_name)
        stored_name = f"{int(time.time())}_{message.id}_{safe}" if safe else f"{int(time.time())}_{message.id}"
        stored = await message.download(file_name=path)
        if not stored:
            raise RelayError("the download failed")
        if str(stored) != path:
            await self.hass.async_add_executor_job(os.replace, str(stored), path)
        try:
            base = get_url(self.hass, allow_external=False)
        except NoURLAvailableError:
            base = ""
        return f"{base}{media_path(key, stored_name)}", stored_name

    def forget(self, call: TelegramCall) -> None:
        if self._active.get(call.chat_id) is call:
            del self._active[call.chat_id]

    async def _find_panel(self, address: str) -> Panel | None:
        return await self.relay.async_panel_at(address)

    def _panel_call(self, sip: SipCall, target: str) -> None:
        self.hass.async_create_task(self._outgoing(sip, target))

    async def _outgoing(self, sip: SipCall, target: str) -> None:
        from pytgcalls.exceptions import CallBusy, CallDeclined, TimedOutAnswer  # noqa: PLC0415

        if self._active:
            sip.reject(486)
            return
        try:
            peer = int(target) if target.lstrip("-").isdigit() else target
            user = await self.client.get_users(peer)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Telegram call to %s: no such user (%s)", target, err)
            sip.reject(404)
            return
        call = TelegramCall(self, sip.panel, sip, user.id, True)
        self._active[user.id] = call
        sip.ringing()
        call._task = asyncio.current_task()
        try:
            await call.connect()
        except asyncio.CancelledError:
            return
        except CallDeclined:
            sip.reject(603)
            await call.finish(leave=False)
            return
        except CallBusy:
            sip.reject(486)
            await call.finish(leave=False)
            return
        except TimedOutAnswer:
            sip.reject(480)
            await call.finish(leave=False)
            return
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Telegram call to %s failed: %s", user.id, err)
            sip.reject(503)
            await call.finish(leave=True)
            return
        if call.ended:
            return
        sip.answer()
        _LOGGER.info("Telegram call with %s (%s) on %s", user_name(user), user.id, sip.panel.name)

    async def _incoming(self, chat_id: int) -> None:
        panel = self.relay.panels.get(self.ring_panel) if self.ring_panel else None
        if panel is None:
            panel = next(iter(self.relay.panels.values()), None)
        if panel is None or self._active or self.sip.calls or not panel.address:
            await self._decline(chat_id)
            return
        try:
            user = await self.client.get_users(chat_id)
            name = user_name(user)
        except Exception:  # noqa: BLE001
            name = str(chat_id)
        try:
            address = await panel_ip(panel)
            sip = await self.sip.call_panel(panel, address, name, str(chat_id))
        except (OSError, RelayError) as err:
            _LOGGER.warning("Telegram call from %s: %s unreachable (%s)", chat_id, panel.name, err)
            await self._decline(chat_id)
            return
        call = TelegramCall(self, panel, sip, chat_id, False)
        self._active[chat_id] = call
        sip.on_answer = lambda: self._answered(call)
        _LOGGER.info("Telegram call from %s (%s): ringing %s", name, chat_id, panel.name)

    def _answered(self, call: TelegramCall) -> None:
        call._task = self.hass.async_create_task(self._accept(call))

    async def _accept(self, call: TelegramCall) -> None:
        try:
            await call.connect()
        except asyncio.CancelledError:
            return
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Telegram call from %s: %s", call.chat_id, err)
            await call.finish(leave=True)

    async def _decline(self, chat_id: int) -> None:
        try:
            await self.calls.leave_call(chat_id)
        except Exception as err:  # noqa: BLE001
            _LOGGER.debug("Declining the Telegram call from %s: %s", chat_id, err)

    async def _update(self, _client: Any, update: Any) -> None:
        from pytgcalls.types import ChatUpdate  # noqa: PLC0415

        call = self._active.get(update.chat_id)
        if isinstance(update, ChatUpdate):
            if update.status & ChatUpdate.Status.INCOMING_CALL:
                if call is None and self.sip_on:
                    await self._incoming(update.chat_id)
            elif update.status & ChatUpdate.Status.LEFT_CALL and call is not None:
                if call.outgoing and not call.connected:
                    return
                call.remote_ended()
            return
        if call is not None:
            call.update(update)
