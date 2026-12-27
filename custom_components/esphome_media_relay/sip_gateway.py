from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
import logging
import random
import secrets
import socket
import struct
from typing import Any

import numpy as np

_LOGGER = logging.getLogger(__name__)

SIP_PORT = 5062
PANEL_SIP_PORT = 5060
T1 = 0.5
TRIES = 7
GONE_S = 32
PCM_RATE = 48000
PCM_CHANNELS = 2
FRAME_MS = 20
FRAME_BYTES = PCM_RATE * PCM_CHANNELS * 2 * FRAME_MS // 1000
PT_OPUS = 111
PT_G722 = 9
OPUS, G722 = "opus", "g722"
USER_AGENT = "esphome_media_relay"
ALLOW = "INVITE, ACK, CANCEL, BYE, OPTIONS"
COMPACT = {"v": "via", "f": "from", "t": "to", "i": "call-id", "m": "contact", "l": "content-length", "c": "content-type"}
REASONS = {
    180: "Ringing",
    200: "OK",
    403: "Forbidden",
    404: "Not Found",
    405: "Method Not Allowed",
    408: "Request Timeout",
    480: "Temporarily Unavailable",
    481: "Call/Transaction Does Not Exist",
    486: "Busy Here",
    487: "Request Terminated",
    488: "Not Acceptable Here",
    500: "Server Internal Error",
    503: "Service Unavailable",
    603: "Decline",
}


class SipMessage:
    def __init__(self, data: bytes) -> None:
        head, _, self.body = data.partition(b"\r\n\r\n")
        lines = head.decode("utf-8", "replace").split("\r\n")
        self.start = lines[0]
        self.headers: list[tuple[str, str]] = []
        for line in lines[1:]:
            if line[:1] in (" ", "\t") and self.headers:
                name, value = self.headers[-1]
                self.headers[-1] = (name, f"{value} {line.strip()}")
                continue
            name, sep, value = line.partition(":")
            if sep:
                key = name.strip().lower()
                self.headers.append((COMPACT.get(key, key), value.strip()))
        parts = self.start.split(" ", 2)
        self.is_request = not self.start.startswith("SIP/2.0")
        self.method = parts[0] if self.is_request else ""
        self.uri = parts[1] if self.is_request and len(parts) > 1 else ""
        self.status = int(parts[1]) if not self.is_request and len(parts) > 1 and parts[1].isdigit() else 0

    def get(self, name: str) -> str:
        return next((value for key, value in self.headers if key == name), "")

    def all(self, name: str) -> list[str]:
        return [value for key, value in self.headers if key == name]

    def cseq(self) -> tuple[int, str]:
        number, _, method = self.get("cseq").partition(" ")
        return (int(number) if number.isdigit() else 0), method.strip().upper()


def header_param(value: str, name: str) -> str:
    rest = value[value.rfind(">") + 1 :] if ">" in value else value
    for part in rest.split(";")[1:]:
        key, _, found = part.partition("=")
        if key.strip().lower() == name:
            return found.strip()
    return ""


def uri_of(value: str) -> str:
    if "<" in value and ">" in value:
        return value[value.find("<") + 1 : value.find(">")]
    return value.split(";")[0].strip()


def uri_user(uri: str) -> str:
    rest = uri.split(":", 1)[1] if ":" in uri else uri
    return rest.split("@", 1)[0].split(";")[0] if "@" in rest else ""


@dataclass
class Media:
    address: str
    port: int
    codec: str
    pt: int


def parse_sdp(body: bytes) -> Media | None:
    session_address = ""
    audio_address = ""
    port = 0
    formats: list[int] = []
    rtpmap: dict[int, str] = {}
    audio = False
    seen = False
    for line in body.decode("utf-8", "replace").splitlines():
        key, _, value = line.strip().partition("=")
        if key == "c":
            fields = value.split()
            address = fields[-1] if fields else ""
            if audio:
                audio_address = address
            elif not seen:
                session_address = address
        elif key == "m":
            fields = value.split()
            audio = bool(fields) and fields[0] == "audio" and not port
            if fields and fields[0] == "audio":
                seen = True
            if audio and len(fields) >= 4 and fields[1].isdigit():
                port = int(fields[1])
                formats = [int(f) for f in fields[3:] if f.isdigit()]
        elif key == "a" and audio and value.startswith("rtpmap:"):
            pt, _, encoding = value[7:].partition(" ")
            if pt.isdigit():
                rtpmap[int(pt)] = encoding.strip().lower()
    if not port:
        return None
    for pt in formats:
        encoding = rtpmap.get(pt, "g722/8000" if pt == PT_G722 else "")
        if encoding.startswith("opus/48000"):
            return Media(audio_address or session_address, port, OPUS, pt)
        if encoding.startswith("g722/"):
            return Media(audio_address or session_address, port, G722, pt)
    return None


def write_sdp(ip: str, port: int, session: int, codecs: list[tuple[str, int]]) -> bytes:
    lines = [
        "v=0",
        f"o=- {session} {session} IN IP4 {ip}",
        "s=esphome_media_relay",
        f"c=IN IP4 {ip}",
        "t=0 0",
        f"m=audio {port} RTP/AVP " + " ".join(str(pt) for _, pt in codecs),
    ]
    for codec, pt in codecs:
        if codec == OPUS:
            lines += [f"a=rtpmap:{pt} opus/48000/2", f"a=fmtp:{pt} stereo=1;sprop-stereo=1;useinbandfec=1"]
        else:
            lines.append(f"a=rtpmap:{pt} G722/8000")
    lines += ["a=ptime:20", "a=sendrecv"]
    return ("\r\n".join(lines) + "\r\n").encode()


def local_ip_for(address: str) -> str:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
        sock.connect((address, PANEL_SIP_PORT))
        return sock.getsockname()[0]


class AudioCodec:
    def __init__(self, codec: str) -> None:
        import av  # noqa: PLC0415

        self._av = av
        opus = codec == OPUS
        rate = PCM_RATE if opus else 16000
        layout = "stereo" if opus else "mono"
        name = "libopus" if opus else "g722"
        frame_size = rate * FRAME_MS // 1000
        self.step = frame_size if opus else 8000 * FRAME_MS // 1000
        self._encoder = av.CodecContext.create(name, "w")
        self._encoder.sample_rate = rate
        self._encoder.layout = layout
        self._encoder.format = "s16"
        if opus:
            self._encoder.bit_rate = 64000
            self._encoder.options = {"application": "voip", "frame_duration": str(FRAME_MS)}
        self._decoder = av.CodecContext.create(name, "r")
        self._decoder.sample_rate = rate
        self._decoder.layout = layout
        self._to_codec = av.AudioResampler(format="s16", layout=layout, rate=rate, frame_size=frame_size)
        self._to_pcm = av.AudioResampler(format="s16", layout="stereo", rate=PCM_RATE)

    def encode(self, pcm: bytes) -> list[bytes]:
        frame = self._av.AudioFrame.from_ndarray(
            np.frombuffer(pcm, np.int16).reshape(1, -1), format="s16", layout="stereo"
        )
        frame.sample_rate = PCM_RATE
        return [bytes(p) for f in self._to_codec.resample(frame) for p in self._encoder.encode(f)]

    def decode(self, payload: bytes) -> bytes:
        out = bytearray()
        for frame in self._decoder.decode(self._av.Packet(payload)):
            for converted in self._to_pcm.resample(frame):
                out += converted.to_ndarray().tobytes()
        return bytes(out)


class _Udp(asyncio.DatagramProtocol):
    def __init__(self, on_data: Callable[[bytes, tuple[str, int]], None]) -> None:
        self._on_data = on_data

    def datagram_received(self, data: bytes, addr: tuple[str, int]) -> None:
        self._on_data(data, addr)


class SipCall:
    def __init__(self, gateway: SipGateway, panel: Any, address: tuple[str, int], from_panel: bool, call_id: str) -> None:
        self.gateway = gateway
        self.panel = panel
        self.address = address
        # All of the panel's: it may answer from its other interface.
        self.addresses = {address[0]}
        self.from_panel = from_panel
        self.call_id = call_id
        self.local_ip = local_ip_for(address[0])
        self.local_tag = secrets.token_hex(4)
        self.local_hdr = ""
        self.remote_hdr = ""
        self.remote_target = f"sip:panel@{address[0]}:{address[1]}"
        self.cseq = random.randint(1, 1000)
        self.invite: SipMessage | None = None
        self.invite_via = ""
        self.media: Media | None = None
        self.codec: AudioCodec | None = None
        self.established = False
        self.ended = False
        self.peer_name = ""
        self.on_answer: Callable[[], None] | None = None
        self.on_end: Callable[[str], None] | None = None
        self.on_audio: Callable[[bytes], None] | None = None
        self._rtp: asyncio.DatagramTransport | None = None
        self.rtp_port = 0
        self._session = random.randint(1, 1 << 30)
        self._ssrc = random.getrandbits(32)
        self._seq = random.getrandbits(16)
        self._ts = random.getrandbits(32)
        self._pending = bytearray()
        self._last_response: bytes | None = None

    async def open_rtp(self) -> None:
        loop = asyncio.get_running_loop()
        transport, _ = await loop.create_datagram_endpoint(lambda: _Udp(self._rtp_in), local_addr=("0.0.0.0", 0))
        self._rtp = transport
        self.rtp_port = transport.get_extra_info("sockname")[1]

    def use_media(self, media: Media) -> None:
        if self.media is None or self.media.codec != media.codec:
            self.codec = AudioCodec(media.codec)
        self.media = media

    def sdp(self) -> bytes:
        codecs = [(self.media.codec, self.media.pt)] if self.media is not None else [(OPUS, PT_OPUS), (G722, PT_G722)]
        return write_sdp(self.local_ip, self.rtp_port, self._session, codecs)

    def _rtp_in(self, data: bytes, addr: tuple[str, int]) -> None:
        media = self.media
        if addr[0] not in self.addresses:
            return
        if len(data) < 12 or data[0] >> 6 != 2 or media is None or self.codec is None or self.ended:
            return
        if data[1] & 0x7F != media.pt:
            return
        offset = 12 + (data[0] & 0x0F) * 4
        if data[0] & 0x10 and len(data) >= offset + 4:
            offset += 4 + int.from_bytes(data[offset + 2 : offset + 4], "big") * 4
        end = len(data) - data[-1] if data[0] & 0x20 else len(data)
        if offset >= end:
            return
        try:
            pcm = self.codec.decode(data[offset:end])
        except Exception:  # noqa: BLE001
            return
        if pcm and self.on_audio is not None:
            self.on_audio(pcm)

    def send_audio(self, pcm: bytes) -> None:
        media = self.media
        if not self.established or self.ended or media is None or self.codec is None or self._rtp is None:
            return
        self._pending += pcm
        while len(self._pending) >= FRAME_BYTES:
            frame = bytes(self._pending[:FRAME_BYTES])
            del self._pending[:FRAME_BYTES]
            try:
                payloads = self.codec.encode(frame)
            except Exception:  # noqa: BLE001
                return
            for payload in payloads:
                header = struct.pack("!BBHII", 0x80, media.pt, self._seq, self._ts, self._ssrc)
                self._seq = (self._seq + 1) & 0xFFFF
                self._ts = (self._ts + self.codec.step) & 0xFFFFFFFF
                target = media.address if media.address in self.addresses else self.address[0]
                self._rtp.sendto(header + payload, (target, media.port))

    def ringing(self) -> None:
        if self.from_panel and not self.ended and self.invite is not None:
            self.gateway.respond(self, self.invite, 180)

    def answer(self) -> None:
        if not self.from_panel or self.ended or self.invite is None or self.established:
            return
        self.established = True
        self.gateway.respond(self, self.invite, 200, self.sdp(), reliable=True)

    def reject(self, status: int) -> None:
        if self.from_panel and not self.established and not self.ended and self.invite is not None:
            self.gateway.respond(self, self.invite, status)
        self.close()

    def hangup(self) -> None:
        if self.ended:
            return
        if self.established:
            self.gateway.request(self, "BYE")
        elif self.from_panel:
            if self.invite is not None:
                self.gateway.respond(self, self.invite, 487)
        else:
            self.gateway.cancel(self)
        self.close()

    def close(self) -> None:
        self.ended = True
        self.gateway.forget(self)
        if self._rtp is not None:
            self._rtp.close()
            self._rtp = None

    def finish(self, reason: str) -> None:
        if self.ended:
            return
        self.close()
        if self.on_end is not None:
            self.on_end(reason)


class SipGateway:
    def __init__(
        self,
        find_panel: Callable[[str], Awaitable[Any]],
        on_panel_call: Callable[[SipCall, str], None],
        addresses_of: Callable[[Any], Awaitable[set[str]]],
    ) -> None:
        self._find_panel = find_panel
        self._addresses_of = addresses_of
        self._on_panel_call = on_panel_call
        self._transport: asyncio.DatagramTransport | None = None
        self.calls: dict[str, SipCall] = {}
        self._gone: dict[str, SipCall] = {}
        self._arriving: set[str] = set()
        self._retransmits: dict[tuple[str, str], asyncio.Task] = {}

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self._transport, _ = await loop.create_datagram_endpoint(
            lambda: _Udp(self._received), local_addr=("0.0.0.0", SIP_PORT)
        )

    def stop(self) -> None:
        for call in list(self.calls.values()):
            call.hangup()
        for task in self._retransmits.values():
            task.cancel()
        self._retransmits.clear()
        if self._transport is not None:
            self._transport.close()
            self._transport = None

    def forget(self, call: SipCall) -> None:
        if self.calls.get(call.call_id) is call:
            del self.calls[call.call_id]
            self._gone[call.call_id] = call
            asyncio.get_running_loop().call_later(GONE_S, self._gone.pop, call.call_id, None)

    def _send(self, data: bytes, address: tuple[str, int]) -> None:
        if self._transport is not None:
            self._transport.sendto(data, address)

    def _reliable(self, key: tuple[str, str], data: bytes, address: tuple[str, int]) -> None:
        self._stop_retransmit(key)
        self._retransmits[key] = asyncio.get_running_loop().create_task(self._retransmit(key, data, address))

    async def _retransmit(self, key: tuple[str, str], data: bytes, address: tuple[str, int]) -> None:
        wait = T1
        try:
            for _ in range(TRIES):
                self._send(data, address)
                await asyncio.sleep(wait)
                wait = min(wait * 2, 4.0)
        finally:
            if self._retransmits.get(key) is asyncio.current_task():
                del self._retransmits[key]
        call = self.calls.get(key[1])
        if call is not None and key[0] in ("invite", "ok"):
            call.finish("timeout")

    def _stop_retransmit(self, key: tuple[str, str]) -> None:
        if (task := self._retransmits.pop(key, None)) is not None:
            task.cancel()

    def _via(self, call: SipCall, branch: str) -> str:
        return f"SIP/2.0/UDP {call.local_ip}:{SIP_PORT};branch=z9hG4bK{branch};rport"

    def respond(self, call: SipCall, request: SipMessage, status: int, body: bytes = b"", reliable: bool = False) -> None:
        to = request.get("to")
        if not header_param(to, "tag") and status > 100:
            to = f"{to};tag={call.local_tag}"
        lines = [f"SIP/2.0 {status} {REASONS.get(status, 'OK')}"]
        lines += [f"Via: {via}" for via in request.all("via")]
        lines += [f"From: {request.get('from')}", f"To: {to}", f"Call-ID: {request.get('call-id')}"]
        lines.append(f"CSeq: {request.get('cseq')}")
        if request.method == "INVITE" and status < 300:
            user = uri_user(call.local_hdr and uri_of(call.local_hdr)) or "relay"
            lines.append(f"Contact: <sip:{user}@{call.local_ip}:{SIP_PORT}>")
        if status == 405:
            lines.append(f"Allow: {ALLOW}")
        lines.append(f"User-Agent: {USER_AGENT}")
        if body:
            lines.append("Content-Type: application/sdp")
        lines.append(f"Content-Length: {len(body)}")
        data = ("\r\n".join(lines) + "\r\n\r\n").encode() + body
        if request.method == "INVITE":
            call.local_hdr = to
            call._last_response = data
        if reliable:
            self._reliable(("ok", call.call_id), data, call.address)
        else:
            self._send(data, call.address)

    def _respond_plain(self, request: SipMessage, status: int, address: tuple[str, int]) -> None:
        to = request.get("to")
        if not header_param(to, "tag"):
            to = f"{to};tag={secrets.token_hex(4)}"
        lines = [f"SIP/2.0 {status} {REASONS.get(status, 'OK')}"]
        lines += [f"Via: {via}" for via in request.all("via")]
        lines += [f"From: {request.get('from')}", f"To: {to}", f"Call-ID: {request.get('call-id')}"]
        lines += [f"CSeq: {request.get('cseq')}", f"Allow: {ALLOW}", f"User-Agent: {USER_AGENT}", "Content-Length: 0"]
        self._send(("\r\n".join(lines) + "\r\n\r\n").encode(), address)

    def _request(self, call: SipCall, method: str, cseq: int, branch: str, body: bytes = b"", to: str = "") -> bytes:
        uri = call.remote_target
        lines = [
            f"{method} {uri} SIP/2.0",
            f"Via: {self._via(call, branch)}",
            "Max-Forwards: 70",
            f"From: {call.local_hdr}",
            f"To: {to or call.remote_hdr}",
            f"Call-ID: {call.call_id}",
            f"CSeq: {cseq} {method}",
        ]
        if method == "INVITE":
            user = uri_user(uri_of(call.local_hdr)) or "relay"
            lines.append(f"Contact: <sip:{user}@{call.local_ip}:{SIP_PORT}>")
            lines.append(f"Allow: {ALLOW}")
        lines.append(f"User-Agent: {USER_AGENT}")
        if body:
            lines.append("Content-Type: application/sdp")
        lines.append(f"Content-Length: {len(body)}")
        return ("\r\n".join(lines) + "\r\n\r\n").encode() + body

    def request(self, call: SipCall, method: str) -> None:
        call.cseq += 1
        data = self._request(call, method, call.cseq, secrets.token_hex(8))
        self._reliable((method.lower(), call.call_id), data, call.address)

    def cancel(self, call: SipCall) -> None:
        self._stop_retransmit(("invite", call.call_id))
        if not call.invite_via:
            return
        to = uri_of(call.remote_hdr)
        data = self._request(call, "CANCEL", call.cseq, call.invite_via, to=f"<{to}>")
        self._reliable(("cancel", call.call_id), data, call.address)

    async def call_panel(self, panel: Any, address: str, name: str, user: str) -> SipCall:
        call_id = f"{secrets.token_hex(8)}@esphome_media_relay"
        call = SipCall(self, panel, (address, PANEL_SIP_PORT), False, call_id)
        call.addresses |= await self._addresses_of(panel)
        await call.open_rtp()
        call.peer_name = name
        safe = name.replace('"', "'")
        call.local_hdr = f'"{safe}" <sip:{user}@{call.local_ip}:{SIP_PORT}>;tag={call.local_tag}'
        call.remote_hdr = f"<sip:panel@{address}>"
        call.remote_target = f"sip:panel@{address}:{PANEL_SIP_PORT}"
        call.invite_via = secrets.token_hex(8)
        self.calls[call_id] = call
        data = self._request(call, "INVITE", call.cseq, call.invite_via, call.sdp())
        self._reliable(("invite", call_id), data, call.address)
        return call

    def _received(self, data: bytes, address: tuple[str, int]) -> None:
        if len(data) < 16 or data[:4] in (b"\r\n\r\n",):
            return
        try:
            message = SipMessage(data)
        except (ValueError, IndexError):
            return
        call_id = message.get("call-id")
        call = self.calls.get(call_id) or self._gone.get(call_id)
        if call is not None and address[0] not in call.addresses:
            return
        if message.is_request:
            self._handle_request(message, address, call)
        elif call is not None:
            self._handle_response(message, call)

    def _handle_request(self, message: SipMessage, address: tuple[str, int], call: SipCall | None) -> None:
        method = message.method
        if method == "INVITE":
            if call is not None:
                if header_param(message.get("to"), "tag"):
                    if (media := parse_sdp(message.body)) is not None and call.media is not None:
                        call.media = Media(media.address, media.port, call.media.codec, call.media.pt)
                    self.respond(call, message, 200, call.sdp())
                elif call._last_response is not None:
                    self._send(call._last_response, call.address)
                return
            if message.get("call-id") not in self._arriving:
                self._arriving.add(message.get("call-id"))
                asyncio.get_running_loop().create_task(self._panel_invite(message, address))
        elif method == "ACK":
            if call is not None:
                self._stop_retransmit(("ok", call.call_id))
        elif method == "BYE":
            if call is None:
                self._respond_plain(message, 481, address)
                return
            self._respond_plain(message, 200, address)
            call.finish("hangup")
        elif method == "CANCEL":
            if call is None or call.established:
                self._respond_plain(message, 481, address)
                return
            self._respond_plain(message, 200, address)
            if call.invite is not None:
                self.respond(call, call.invite, 487)
            call.finish("cancelled")
        elif method == "OPTIONS":
            self._respond_plain(message, 200, address)
        else:
            self._respond_plain(message, 405, address)

    async def _panel_invite(self, message: SipMessage, address: tuple[str, int]) -> None:
        call_id = message.get("call-id")
        try:
            await self._panel_invite_arrived(message, address, call_id)
        finally:
            self._arriving.discard(call_id)

    async def _panel_invite_arrived(self, message: SipMessage, address: tuple[str, int], call_id: str) -> None:
        panel = await self._find_panel(address[0])
        if panel is None:
            self._respond_plain(message, 403, address)
            return
        addresses = await self._addresses_of(panel)
        if self.calls:
            self._respond_plain(message, 486, address)
            return
        media = parse_sdp(message.body)
        if media is None:
            self._respond_plain(message, 488, address)
            return
        try:
            call = SipCall(self, panel, address, True, call_id)
        except OSError as err:
            _LOGGER.warning("Call from %s: %s", address[0], err)
            self._respond_plain(message, 500, address)
            return
        call.addresses |= addresses
        self.calls[call_id] = call
        call.invite = message
        call.remote_hdr = message.get("from")
        call.remote_target = uri_of(message.get("contact")) or call.remote_target
        call.cseq = message.cseq()[0]
        try:
            await call.open_rtp()
            call.use_media(media)
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Call from %s: no audio path: %s", address[0], err)
            self.respond(call, message, 500)
            call.close()
            return
        self.respond(call, message, 100)
        self._on_panel_call(call, uri_user(message.uri))

    def _handle_response(self, message: SipMessage, call: SipCall) -> None:
        _, method = message.cseq()
        status = message.status
        if method == "INVITE":
            self._stop_retransmit(("invite", call.call_id))
            if status < 200:
                return
            to = message.get("to")
            if status < 300:
                call.remote_hdr = to
                call.remote_target = uri_of(message.get("contact")) or call.remote_target
                ack = self._request(call, "ACK", message.cseq()[0], secrets.token_hex(8))
                self._send(ack, call.address)
                if call.established:
                    return
                if call.ended:
                    call.cseq += 1
                    self._send(self._request(call, "BYE", call.cseq, secrets.token_hex(8)), call.address)
                    return
                media = parse_sdp(message.body)
                if media is None:
                    call.cseq += 1
                    self._send(self._request(call, "BYE", call.cseq, secrets.token_hex(8)), call.address)
                    call.finish("no_codec")
                    return
                try:
                    call.use_media(media)
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("Call to %s: codec %s: %s", call.address[0], media.codec, err)
                    call.cseq += 1
                    self._send(self._request(call, "BYE", call.cseq, secrets.token_hex(8)), call.address)
                    call.finish("no_codec")
                    return
                call.established = True
                if call.on_answer is not None:
                    call.on_answer()
                return
            ack = self._request(call, "ACK", message.cseq()[0], call.invite_via, to=to)
            self._send(ack, call.address)
            call.finish({486: "busy", 600: "busy", 603: "declined", 487: "cancelled"}.get(status, "failed"))
        elif method in ("BYE", "CANCEL"):
            self._stop_retransmit((method.lower(), call.call_id))
