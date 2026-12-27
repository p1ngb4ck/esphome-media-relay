"""A panel's screencast, taken in and saved (POST /api/esphome_media_relay/cast, panel_api.py).

The panel (screen_capture with relay: true, target relay or both) asks with

    POST /api/esphome_media_relay/cast {"port", "action": "start", "fps", "width", "height", "sound"}

and gets {"ok": true, "port": <TCP port>, "token": <hex>}: a port opened for this screencast alone,
taking one connection from the panel's address. The panel connects, sends "MEDIACAST <token>\\n" and
then the AVI as it makes it: MJPEG pictures (an empty chunk: the picture before once more), PCM sound,
sizes 0 (read to its end). ffmpeg makes the file of it, as the panel's options say: where (cast_dir),
named how (cast_name, strftime and {panel}), as what (cast_format: mkv or avi with pictures and sound
as they come, mp4 with H.264 and AAC). {"action": "stop"} or the end of the connection completes it.

Live: each picture also goes to the panel's LiveFeed, which GET /api/esphome_media_relay/cast/live
(panel_api.py) sends on as MJPEG. Viewers there before the cast decide whether it is saved too.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging
import os
import re
import secrets
import time

from homeassistant.components.ffmpeg import get_ffmpeg_manager
from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

CAST_FORMATS = ["mkv", "mp4", "avi"]
DEFAULT_CAST_FORMAT = "mkv"
DEFAULT_CAST_NAME = "{panel}_%Y-%m-%d_%H-%M-%S"
ACCEPT_TIMEOUT = 30  # s for the panel to connect
FINISH_TIMEOUT = 120  # s for ffmpeg to complete the file
READ_BYTES = 256 * 1024
MAX_PICTURE = 8 * 1024 * 1024  # a '00dc' larger than this is not taken as a picture (damage)


def default_cast_dir(hass: HomeAssistant) -> str:
    """Home Assistant's first media folder's screencasts/ (the media browser shows them)."""
    media = next(iter(hass.config.media_dirs.values()), None) or hass.config.path("media")
    return os.path.join(media, "screencasts")


def cast_path(directory: str, pattern: str, panel_name: str, extension: str) -> str:
    """The file's path: pattern through strftime, {panel} the panel's name (safe for a file name)."""
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", panel_name).strip("_") or "panel"
    name = time.strftime((pattern or DEFAULT_CAST_NAME).replace("{panel}", safe), time.localtime())
    name = name.replace("/", "_").replace("\\", "_")
    path = os.path.join(directory, f"{name}.{extension}")
    number = 2
    while os.path.exists(path):
        path = os.path.join(directory, f"{name}-{number}.{extension}")
        number += 1
    return path


def ffmpeg_args(binary: str, cast_format: str, fps: int, sound: bool, path: str) -> list[str]:
    args = [binary, "-hide_banner", "-loglevel", "error", "-f", "avi", "-i", "pipe:0"]
    if cast_format == "mp4":
        args += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-pix_fmt", "yuv420p"]
        # The empty chunks are repeated pictures: a constant frame rate as the panel took it.
        args += ["-fps_mode", "cfr", "-r", str(max(1, fps))]
        args += ["-c:a", "aac", "-b:a", "128k"] if sound else ["-an"]
        args += ["-movflags", "+faststart"]
    else:
        args += ["-c", "copy"]
    args += ["-y", path]
    return args


class AviPictures:
    """The JPEG pictures of the panel's AVI as it streams in (screen_capture):
    RIFF 'AVI ' / 'AVIX' and LIST 'movi' are stepped into (their sizes are 0 while streaming), every
    other LIST (hdrl, with its real size) and chunk (01wb, ix00, ix01, JUNK) passed over by its size;
    '00dc' of a size other than 0 is a picture (0: the one before once more)."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self._skip = 0

    def feed(self, data: bytes) -> list[bytes]:
        pictures: list[bytes] = []
        buf = self._buf
        buf += data
        pos = 0
        while True:
            if self._skip:
                step = min(self._skip, len(buf) - pos)
                pos += step
                self._skip -= step
                if self._skip:
                    break
                continue
            if len(buf) - pos < 12:
                break
            cid = bytes(buf[pos : pos + 4])
            size = int.from_bytes(buf[pos + 4 : pos + 8], "little")
            if cid == b"RIFF":
                pos += 12
            elif cid == b"LIST":
                kind = bytes(buf[pos + 8 : pos + 12])
                pos += 12
                if kind != b"movi":
                    self._skip = max(0, size - 4) + (size & 1)
            elif cid == b"00dc" and 0 < size <= MAX_PICTURE:
                end = pos + 8 + size
                if len(buf) < end:
                    break  # the rest of it to come
                pictures.append(bytes(buf[pos + 8 : end]))
                pos = end
                self._skip = size & 1
            else:
                pos += 8
                self._skip = size + (size & 1)
        del buf[:pos]
        return pictures


class LiveFeed:
    """One panel's cast for live viewers: the newest picture, and whether the cast is saved."""

    def __init__(self) -> None:
        self.picture: bytes | None = None
        self.number = 0  # pictures so far
        self.ends = 0  # casts ended so far
        self.running = False
        self.viewers = 0
        self.savers = 0  # viewers that want it saved too
        self._changed = asyncio.Event()

    def save(self) -> bool:
        """Saved as today without viewers; with viewers, when one of them asked for it."""
        return self.viewers == 0 or self.savers > 0

    def start(self) -> None:
        self.running = True
        self.picture = None
        self._wake()

    def put(self, picture: bytes) -> None:
        self.picture = picture
        self.number += 1
        self._wake()

    def end(self) -> None:
        self.running = False
        self.ends += 1
        self._wake()

    async def changed(self, timeout: float) -> None:
        """Returns on the next picture or end, or after timeout seconds."""
        try:
            await asyncio.wait_for(self._changed.wait(), timeout)
        except TimeoutError:
            pass

    def _wake(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()


class CastReceiver:
    """One screencast of one panel: its port, its connection, its ffmpeg (when saved), its live feed."""

    def __init__(
        self,
        hass: HomeAssistant,
        panel_id: str,
        panel_name: str,
        address: str,
        options: dict,
        on_end: Callable[[CastReceiver], None],
        live: LiveFeed,
    ) -> None:
        self.hass = hass
        self.panel_id = panel_id
        self.panel_name = panel_name
        self._address = address
        self._options = options
        self._on_end = on_end
        self.live = live
        self._save = live.save()  # decided when the cast starts
        self.token = secrets.token_hex(16)
        self.port = 0
        self.path: str | None = None
        self._server: asyncio.AbstractServer | None = None
        self._proc: asyncio.subprocess.Process | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._connected = False
        self._ended = False
        self._accept_timer: asyncio.TimerHandle | None = None

    async def start(self) -> None:
        self._server = await asyncio.start_server(self._client, host="0.0.0.0", port=0)
        self.port = self._server.sockets[0].getsockname()[1]
        self._accept_timer = asyncio.get_running_loop().call_later(
            ACCEPT_TIMEOUT, lambda: self.hass.async_create_task(self._accept_timeout())
        )

    async def _accept_timeout(self) -> None:
        if not self._connected:
            _LOGGER.warning("%s: the screencast's connection did not come", self.panel_name)
            await self.stop()

    def _close_server(self) -> None:
        if self._accept_timer is not None:
            self._accept_timer.cancel()
            self._accept_timer = None
        if self._server is not None:
            self._server.close()
            self._server = None

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        if self._connected or self._ended or peer is None or peer[0] != self._address:
            writer.close()
            return
        try:
            line = await asyncio.wait_for(reader.readline(), 10)
        except (TimeoutError, OSError):
            writer.close()
            return
        if line.strip() != f"MEDIACAST {self.token}".encode():
            writer.close()
            return
        self._connected = True
        self._writer = writer
        self._close_server()
        try:
            await self._receive(reader)
        finally:
            writer.close()
            await self._finish()

    async def _receive(self, reader: asyncio.StreamReader) -> None:
        self.live.start()
        pictures = AviPictures()
        if self._save:
            # No folder: not saved; without live viewers then nothing to take it
            if not await self._start_ffmpeg() and not self.live.viewers:
                return
        else:
            _LOGGER.info("%s: screencast live only (not saved)", self.panel_name)
        while True:
            try:
                data = await reader.read(READ_BYTES)
            except OSError:
                break
            if not data:
                break
            for picture in pictures.feed(data):
                self.live.put(picture)
            if self._proc is None or self._proc.stdin is None or self._proc.stdin.is_closing():
                continue
            try:
                self._proc.stdin.write(data)
                await self._proc.stdin.drain()
            except (BrokenPipeError, ConnectionResetError):
                _LOGGER.warning("%s: ffmpeg stopped taking the screencast", self.panel_name)
                if not self.live.viewers:
                    break
                self._proc.stdin.close()  # the live viewers get the rest

    async def _start_ffmpeg(self) -> bool:
        directory = self._options.get("cast_dir") or default_cast_dir(self.hass)
        cast_format = self._options.get("cast_format") or DEFAULT_CAST_FORMAT
        if cast_format not in CAST_FORMATS:
            cast_format = DEFAULT_CAST_FORMAT
        try:
            await self.hass.async_add_executor_job(os.makedirs, directory, 0o755, True)
        except OSError as err:
            _LOGGER.warning("%s: no screencast folder %s: %s", self.panel_name, directory, err)
            return False
        self.path = await self.hass.async_add_executor_job(
            cast_path, directory, self._options.get("cast_name") or DEFAULT_CAST_NAME, self.panel_name, cast_format
        )
        args = ffmpeg_args(
            get_ffmpeg_manager(self.hass).binary,
            cast_format,
            int(self._options.get("fps") or 25),
            bool(self._options.get("sound")),
            self.path,
        )
        self._proc = await asyncio.create_subprocess_exec(
            *args, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE
        )
        _LOGGER.info("%s: screencast into %s", self.panel_name, self.path)
        return True

    async def _finish(self) -> None:
        if self._ended:
            return
        self._ended = True
        self._close_server()
        self.live.end()  # its live viewers end with it (also when the panel never connected)
        proc = self._proc
        if proc is not None:
            if proc.stdin is not None and not proc.stdin.is_closing():
                proc.stdin.close()
            try:
                _, errors = await asyncio.wait_for(proc.communicate(), FINISH_TIMEOUT)
            except TimeoutError:
                proc.kill()
                errors = b""
            if proc.returncode not in (0, None):
                _LOGGER.warning(
                    "%s: the screencast %s: ffmpeg %s: %s",
                    self.panel_name,
                    self.path,
                    proc.returncode,
                    errors.decode(errors="replace").strip()[-500:],
                )
            else:
                _LOGGER.info("%s: screencast %s done", self.panel_name, self.path)
        self._on_end(self)

    async def stop(self) -> None:
        """Ends it: the connection closed (what came is completed), or the port given up."""
        if self._writer is not None:
            self._writer.close()
            return  # _client() completes it
        await self._finish()
