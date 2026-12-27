"""A picture source on a panel: ffmpeg writes an AVI (panel-sized MJPEG and sound in the panel's
format) that goes to the panel's stream port -- the relay's and the worker's.

The source is a URL ffmpeg opens, or (FEED) bytes handed to it on its standard input: what the relay
reads of a source only it reaches, passed on as they are (feed_args()).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import contextlib
from dataclasses import dataclass
from fractions import Fraction
import logging
import os
from pathlib import Path
import re
import shutil
from typing import Any

from .link import PanelLink, Picture, RelayError, audio_channel_args, audio_codec_args
from .shape import ShapeKeeper, shape_filters
from .urls import without_login

_LOGGER = logging.getLogger(__name__)

FEED = "pipe:0"
FORWARD_READ = 65536
FEED_READ = 65536
STATS_S = 5.0
VIDEO_CHUNK_ID = b"00dc"
RANGE_CHUNK_ID = b"rnge"
STOP_WAIT_S = 5  # longest wait for a killed ffmpeg to be gone
# A live source starts once ffmpeg has looked at this much of it. Its defaults (5 MB / 5 s, 7 s
# for MPEG-TS, libavformat/demux.c) run to the end whenever a stream stays unknown, as DVB
# subtitles and teletext do.
LIVE_PROBE_BYTES = 1_000_000
LIVE_ANALYZE_US = 1_000_000
DURATION = re.compile(r"Duration: (\d+):(\d\d):(\d\d(?:\.\d+)?)")
COMMAND_POLL_S = "0.1"
KEYFRAME = re.compile(r"(\d+),(\d+),(?:(\d+):(\d+))?")


def duration_of(line: str) -> float | None:
    """The input's length from ffmpeg's "Duration: HH:MM:SS.ss" line (libavformat/dump.c)."""
    if (match := DURATION.search(line)) is None:
        return None
    hours, minutes, seconds = match.groups()
    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def input_options(url: str, live: bool, offset: float) -> list[str]:
    options = []
    if live:
        # Keep what ffmpeg reads while looking at the source (-fflags nobuffer would drop it,
        # libavformat/demux.c): it goes to the panel at once and fills its buffer.
        options += [
            "-probesize",
            str(LIVE_PROBE_BYTES),
            "-analyzeduration",
            str(LIVE_ANALYZE_US),
            "-flags",
            "low_delay",
        ]
    if url.startswith(("rtsp://", "rtsps://")):
        options += ["-rtsp_transport", "tcp"]
    if offset > 0:
        options += ["-ss", f"{offset:.3f}"]
    return options


def feed_args(ffmpeg: str, url: str, live: bool, offset: float, container: str = "matroska") -> list[str]:
    """ffmpeg passing a source on unchanged (its first picture and sound, from the offset) as one
    Matroska stream: what the relay feeds the worker with when only the relay reaches the source."""
    return [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "level+info",
        "-nostats",
        "-nostdin",
        *input_options(url, live, offset),
        "-i",
        url,
        "-map",
        "0:v:0",
        "-map",
        "0:a:0?",
        "-c",
        "copy",
        "-f",
        container,
        "pipe:1",
    ]


def ffprobe_of(ffmpeg: str) -> str | None:
    """The ffprobe that came with this ffmpeg."""
    path = Path(ffmpeg)
    name = path.name.replace("ffmpeg", "ffprobe", 1)
    return shutil.which(str(path.with_name(name)) if path.parent != Path() else name)


def keyframe_args(ffprobe: str) -> list[str]:
    """ffprobe telling size and pixel aspect of every keyframe of the MPEG-TS on its standard input."""
    return [
        ffprobe,
        "-loglevel",
        "quiet",
        "-probesize",
        "500000",
        "-analyzeduration",
        "500000",
        "-skip_frame",
        "nokey",
        "-f",
        "mpegts",
        "-select_streams",
        "v:0",
        "-show_entries",
        "frame=width,height,sample_aspect_ratio",
        "-of",
        "csv=p=0",
        "pipe:0",
    ]


def avi_args(
    ffmpeg: str,
    job: AviJob,
    picture: Picture,
    channels: int,
    rate: int,
    codecs: int,
    feed_fd: int | None,
    source_fd: int | None,
) -> list[str]:
    """feed_fd: read the source there. source_fd: also pass the source's pictures on there, unchanged, as MPEG-TS."""
    upright_w, upright_h = picture.upright
    turn = {1: ["transpose=clock"], 2: ["hflip,vflip"], 3: ["transpose=cclock"]}.get(picture.turns, [])
    video_filter = [
        "yadif=deint=interlaced",
        f"fps={job.fps}",
        *shape_filters(upright_w, upright_h),
        *turn,
    ]
    if job.url == FEED:
        source = ["-probesize", str(LIVE_PROBE_BYTES), "-analyzeduration", str(LIVE_ANALYZE_US)]
        # With an input named pipe: ffmpeg takes no commands.
        source += ["-f", job.feed_format, "-i", f"/dev/fd/{feed_fd}"]
    else:
        source = [*input_options(job.url, job.live, job.offset), "-i", job.url]
    return [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "level+info",
        "-nostats",
        "-stats_period",
        COMMAND_POLL_S,
        *source,
        "-map",
        "0:v:0",
        "-vf",
        ",".join(video_filter),
        "-c:v",
        "mjpeg",
        "-q:v",
        str(job.quality),
        "-pix_fmt",
        "yuvj420p",
        "-map",
        "0:a:0?",
        *audio_channel_args(job.channels, channels),
        "-ar",
        str(rate),
        *audio_codec_args(job.audio_codec, codecs),
        "-f",
        "avi",
        "pipe:1",
        *([] if source_fd is None else source_copy_args(source_fd)),
    ]


def source_copy_args(fd: int) -> list[str]:
    """ffmpeg's second output; the fifo muxer keeps its trouble (a codec MPEG-TS lacks, a slow reader) from the first."""
    return [
        "-map",
        "0:v:0",
        "-c:v",
        "copy",
        "-f",
        "fifo",
        "-fifo_format",
        "mpegts",
        "-drop_pkts_on_overflow",
        "1",
        "-attempt_recovery",
        "1",
        "-recover_any_error",
        "1",
        f"pipe:{fd}",
    ]


@dataclass
class AviJob:
    """What to play and how: the panel's settings for its pictures and sound."""

    url: str  # FEED: from the standard input
    title: str
    live: bool = False
    offset: float = 0.0
    fps: int = 25
    quality: int = 7
    channels: str = "stereo"  # the panel's channels option (CHANNEL_MODES)
    audio_codec: str = "auto"
    feed_format: str = "matroska"

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> AviJob:
        return cls(**{key: data[key] for key in cls.__dataclass_fields__ if key in data})


class AviSender:
    """One AVI on one panel, until stopped or either end goes away."""

    def __init__(
        self,
        ffmpeg: str,
        panel: Any,
        job: AviJob,
        on_end: Callable[[], None],
        on_started: Callable[[], None] | None = None,
        on_duration: Callable[[float], None] | None = None,
        on_picture: Callable[[], None] | None = None,
        feed: Any = None,
        on_seek: Callable[[float], None] | None = None,
        request: Picture | None = None,
    ) -> None:
        """panel: name, address, port, tap_to_stop, sample_rate. on_end: once, the panel or ffmpeg
        ended (finished / stopped_on_panel say how). feed: what ffmpeg reads (an object with an async
        read(n), b"" at its end) when job.url is FEED. request: the picture the panel asked for in its
        stream request (else the one its connection reports)."""
        self.panel = panel
        self._request = request
        self.job = job
        self.finished = False  # the source came to its end (not stopped, not gone)
        self.stopped_on_panel = False  # stopped there: its stop ('E' 0), or a tap
        self._ffmpeg = ffmpeg
        self._on_end = on_end
        self._on_started = on_started
        self._on_duration = on_duration
        self._on_picture = on_picture
        self._feed = feed
        self._link = PanelLink(panel, self._end, on_picture=self._picture_changed, on_seek=on_seek)
        self._range_due = False
        self._proc: asyncio.subprocess.Process | None = None
        self._probe: asyncio.subprocess.Process | None = None
        self._pipes: list[asyncio.BaseTransport] = []
        self._feed_writer: asyncio.StreamWriter | None = None
        self._shape: ShapeKeeper | None = None
        self._tasks: list[asyncio.Task] = []
        self._closing = False
        self._ended = False
        self._started_at = 0.0
        self._ready_after = 0.0
        self.duration: float | None = None

    @property
    def peer(self) -> str | None:
        return self._link.peer

    @property
    def played_to_end(self) -> bool | None:
        return self._link.played_to_end

    @property
    def picture(self) -> Picture:
        return self._request if self._request is not None else self._link.video_picture()

    async def start(self) -> None:
        loop = asyncio.get_running_loop()
        self._started_at = loop.time()
        await self._link.open()
        await self._still_wanted()
        self._ready_after = loop.time() - self._started_at
        self._shape = ShapeKeeper(*self.picture.upright, self._command)
        source_fd = await self._start_probe()
        feed_fd = await self._open_feed() if self._feed is not None else None
        fds = [fd for fd in (feed_fd, source_fd) if fd is not None]
        try:
            self._proc = await asyncio.create_subprocess_exec(
                *self.ffmpeg_args(feed_fd, source_fd),
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                pass_fds=fds,
            )
        finally:
            for fd in fds:
                os.close(fd)
        await self._still_wanted()
        self._tasks += [
            asyncio.create_task(self._forward()),
            asyncio.create_task(self._read_stderr()),
        ]
        if self._feed is not None:
            self._tasks.append(asyncio.create_task(self._pump()))
        picture = self.picture
        _LOGGER.info(
            "Playing %s on %s (%s:%d, %dx%d)",
            self.job.title,
            self.panel.name,
            self.panel.address,
            self.panel.port,
            picture.width,
            picture.height,
        )

    async def _still_wanted(self) -> None:
        """stop() may have come while something was starting that it could not see yet."""
        if self._closing:
            await self.stop()
            raise RelayError(f"{self.job.title} on {self.panel.name}: stopped while starting")

    async def _open_feed(self) -> int:
        loop = asyncio.get_running_loop()
        read_fd, write_fd = os.pipe()
        transport, protocol = await loop.connect_write_pipe(
            lambda: asyncio.streams.FlowControlMixin(loop=loop), os.fdopen(write_fd, "wb", 0)
        )
        self._pipes.append(transport)
        self._feed_writer = asyncio.StreamWriter(transport, protocol, None, loop)
        return read_fd

    async def _start_probe(self) -> int | None:
        """Starts ffprobe on the source's keyframes; returns where ffmpeg writes them."""
        if (ffprobe := ffprobe_of(self._ffmpeg)) is None:
            _LOGGER.debug("No ffprobe: a source's change of its pixel aspect goes unseen")
            return None
        loop = asyncio.get_running_loop()
        read_fd, write_fd = os.pipe()
        # ffprobe holds its lines back on a pipe, not on a terminal.
        lines_fd, terminal_fd = os.openpty()
        try:
            self._probe = await asyncio.create_subprocess_exec(
                *keyframe_args(ffprobe), stdin=read_fd, stdout=terminal_fd, stderr=asyncio.subprocess.DEVNULL
            )
        except OSError as err:
            _LOGGER.debug("ffprobe: %s", err)
            os.close(write_fd)
            os.close(lines_fd)
            return None
        finally:
            os.close(read_fd)
            os.close(terminal_fd)
        reader = asyncio.StreamReader()
        transport, _ = await loop.connect_read_pipe(
            lambda: asyncio.StreamReaderProtocol(reader), os.fdopen(lines_fd, "rb", 0)
        )
        self._pipes.append(transport)
        self._tasks.append(asyncio.create_task(self._read_keyframes(reader)))
        return write_fd

    async def _read_keyframes(self, reader: asyncio.StreamReader) -> None:
        with contextlib.suppress(OSError):
            while line := await reader.readline():
                if (match := KEYFRAME.match(line.decode(errors="replace"))) is None:
                    continue
                width, height, num, den = (int(part or 0) for part in match.groups())
                self._shape.source(width, height, Fraction(num, den) if num and den else Fraction(1))

    def _command(self, target: str, option: str, value: str) -> None:
        """A command to a filter of the running ffmpeg (its interactive key 'c')."""
        stdin = self._proc.stdin if self._proc is not None else None
        if stdin is not None and not stdin.is_closing():
            _LOGGER.debug("%s: %s %s=%s", self.panel.name, target, option, value)
            stdin.write(f"c{target} -1 {option} {value}\n".encode())

    def ffmpeg_args(self, feed_fd: int | None = None, source_fd: int | None = None) -> list[str]:
        return avi_args(
            self._ffmpeg,
            self.job,
            self.picture,
            self._link.channels,
            self._link.stream_rate(),
            self._link.codecs,
            feed_fd,
            source_fd,
        )

    async def _pump(self) -> None:
        writer = self._feed_writer
        try:
            while data := await self._feed.read(FEED_READ):
                writer.write(data)
                await writer.drain()
        except (ConnectionError, OSError):
            pass
        finally:
            with contextlib.suppress(ConnectionError, OSError):
                writer.close()

    async def _forward(self) -> None:
        # ffmpeg's AVI, passed on chunk by chunk, with two things done on the way:
        # - Nothing goes out before the first picture: the panel starts playing as soon as the
        #   header arrives, and a source can take a few seconds to deliver. What comes before it
        #   (header, early sound) goes out together with it.
        # - ffmpeg fills a jump in the picture timestamps with empty picture chunks, AVI for "the
        #   previous picture again" (write_skip_frames, libavformat/avienc.c). The panel's player
        #   reads an empty chunk as the end of the stream, so each goes out as the previous picture.
        loop = asyncio.get_running_loop()
        stdout = self._proc.stdout
        buf = bytearray()
        out = bytearray()
        in_movi = False
        started = False
        last_picture = b""
        stats_at = loop.time()
        total_bytes = 0
        pictures = 0
        try:
            while True:
                data = await stdout.read(FORWARD_READ)
                if not data:
                    break
                buf += data
                if not in_movi:
                    at = buf.find(b"movi")
                    if at < 0:
                        continue
                    out += buf[: at + 4]
                    del buf[: at + 4]
                    in_movi = True
                while len(buf) >= 8:
                    chunk_id = bytes(buf[:4])
                    if chunk_id == b"LIST":
                        # A list inside movi: pass its header on, its chunks follow one by one.
                        if len(buf) < 12:
                            break
                        out += buf[:12]
                        del buf[:12]
                        continue
                    size = int.from_bytes(buf[4:8], "little")
                    total = 8 + size + (size & 1)
                    if len(buf) < total:
                        break
                    chunk = bytes(buf[:total])
                    del buf[:total]
                    if chunk_id == VIDEO_CHUNK_ID:
                        if size == 0:
                            chunk = last_picture
                        else:
                            last_picture = chunk
                            if not started:
                                started = True
                                self._range_due = False
                                out += self._range_chunk()
                                if self._on_started is not None:
                                    self._on_started()
                                _LOGGER.debug(
                                    "%s on %s: panel ready after %.1f s, first picture after %.1f s",
                                    self.job.title,
                                    self.panel.name,
                                    self._ready_after,
                                    loop.time() - self._started_at,
                                )
                        if chunk:
                            pictures += 1
                    out += chunk
                    if started and self._range_due:
                        self._range_due = False
                        out += self._range_chunk()
                if started and out:
                    self._link.writer.write(bytes(out))
                    total_bytes += len(out)
                    out.clear()
                    await self._link.writer.drain()
                now = loop.time()
                if now - stats_at >= STATS_S:
                    elapsed = now - stats_at
                    _LOGGER.debug(
                        "%s: %.1f fps, %.0f KiB/frame, %.1f MiB/s",
                        self.panel.name,
                        pictures / elapsed,
                        total_bytes / pictures / 1024 if pictures else 0.0,
                        total_bytes / elapsed / 1024 / 1024,
                    )
                    pictures = 0
                    total_bytes = 0
                    stats_at = now
            self.finished = not self._closing
            if self.finished and started and out:
                self._link.writer.write(bytes(out))
            if self.finished:
                # All sent: the panel plays the rest of its buffer and closes the connection once it
                # has played (stream_receiver.cpp), which ends this session.
                self._link.writer.write_eof()
                await self._link.writer.drain()
                _LOGGER.info("%s sent to %s", self.job.title, self.panel.name)
                return
        except (ConnectionError, OSError):
            pass
        _LOGGER.info("%s ended on %s", self.job.title, self.panel.name)
        self._end(False)

    async def _read_stderr(self) -> None:
        # -loglevel level+info: every line starts with its level; the input's length is an info line.
        loop = asyncio.get_running_loop()
        while line := await self._proc.stderr.readline():
            text = line.decode(errors="replace").rstrip()
            if self._shape.line(text, loop.time()):
                continue
            if self.duration is None and (duration := duration_of(text)) is not None:
                self.duration = duration
                self._range_due = True
                if not self.job.live and self._on_duration is not None:
                    self._on_duration(duration)
            elif text.startswith(("[error]", "[fatal]", "[panic]")):
                _LOGGER.warning("ffmpeg: %s", without_login(text))

    def _range_chunk(self) -> bytes:
        seekable = not self.job.live and bool(self.duration)
        length_ms = int((self.duration or 0.0) * 1000) if seekable else 0
        start_ms = int(self.job.offset * 1000) if seekable else 0
        payload = (
            (1 if seekable else 0).to_bytes(4, "little")
            + max(0, start_ms).to_bytes(4, "little")
            + max(0, length_ms).to_bytes(4, "little")
        )
        return RANGE_CHUNK_ID + len(payload).to_bytes(4, "little") + payload

    def _picture_changed(self) -> None:
        if not self._closing and self._on_picture is not None:
            self._on_picture()

    def _end(self, tapped: bool) -> None:
        if tapped or self._link.played_to_end is False:
            self.finished = False
            self.stopped_on_panel = True
        if not self._closing and not self._ended:
            self._closing = True
            self._ended = True
            self._on_end()

    async def stop(self) -> None:
        self._closing = True
        current = asyncio.current_task()
        tasks = [task for task in self._tasks if task is not current]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        if self._proc is not None:
            if self._proc.returncode is None:
                self._proc.kill()
            # Read ffmpeg's pipes to their end: before Python 3.13, wait() returns only once every pipe
            # has reported its end (asyncio/base_subprocess.py, _call_connection_lost), and nothing
            # reads them any more.
            try:
                async with asyncio.timeout(STOP_WAIT_S):
                    await self._proc.communicate()
            except TimeoutError:
                _LOGGER.warning(
                    "ffmpeg for %s on %s did not end within %d s",
                    self.job.title,
                    self.panel.name,
                    STOP_WAIT_S,
                )
        if self._probe is not None:
            if self._probe.returncode is None:
                self._probe.kill()
            await self._probe.wait()
        for pipe in self._pipes:
            pipe.close()
        self._link.close()


TS_PACKET = 188
TS_SYNC = 0x47
TS_VIDEO_TYPES = frozenset({0x01, 0x02, 0x10, 0x1B, 0x24})
GOP_MAX_BYTES = 16 * 1024 * 1024
OPENER_QUEUE = 256


class OpenerReader:
    """One transcoder's view of the opener: what it reads on its standard input (read(n), b"" at the end)."""

    def __init__(self, opener: SourceOpener) -> None:
        self._opener = opener
        self._queue: asyncio.Queue = asyncio.Queue(maxsize=OPENER_QUEUE)
        self._rest = b""

    def put(self, data: bytes) -> None:
        if self._queue.full():
            with contextlib.suppress(asyncio.QueueEmpty):
                self._queue.get_nowait()
        self._queue.put_nowait(data)

    async def read(self, n: int) -> bytes:
        if not self._rest:
            self._rest = await self._queue.get()
            if not self._rest:
                return b""
        data, self._rest = self._rest[:n], self._rest[n:]
        return data

    def close(self) -> None:
        self._opener.detach(self)


class SourceOpener:
    """A live source opened once for a session: ffmpeg passes it on unchanged as MPEG-TS, and every
    transcoder the panel's requests start reads it from the last keyframe on, so a new picture size
    restarts only the transcoder, never the source."""

    def __init__(self, ffmpeg: str, job: AviJob) -> None:
        self.job = job
        self.finished = False
        self._args = feed_args(ffmpeg, job.url, True, 0.0, "mpegts")
        self._proc: asyncio.subprocess.Process | None = None
        self._task: asyncio.Task | None = None
        self._reader: OpenerReader | None = None
        self._pat = b""
        self._pmt = b""
        self._pmt_pid = -1
        self._video_pid = -1
        self._gop: list[bytes] = []
        self._gop_bytes = 0

    async def start(self) -> None:
        self._proc = await asyncio.create_subprocess_exec(
            *self._args,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        self._task = asyncio.create_task(self._read())

    def reader(self) -> OpenerReader:
        reader = OpenerReader(self)
        start = self._pat + self._pmt + b"".join(self._gop)
        if start:
            reader.put(start)
        if self.finished:
            reader.put(b"")
        self._reader = reader
        return reader

    def detach(self, reader: OpenerReader) -> None:
        if self._reader is reader:
            self._reader = None

    def _section(self, packet: bytes) -> bytes | None:
        at = 4
        if packet[3] & 0x20:
            at += 1 + packet[4]
        if at >= TS_PACKET:
            return None
        at += 1 + packet[at]
        return packet[at:] if at < TS_PACKET else None

    def _table(self, pid: int, packet: bytes) -> None:
        section = self._section(packet)
        if section is None or len(section) < 12:
            return
        section = section[: ((section[1] & 0x0F) << 8 | section[2]) + 3]
        if pid == 0:
            self._pat = packet
            for at in range(8, len(section) - 7, 4):
                program = section[at] << 8 | section[at + 1]
                if program != 0:
                    self._pmt_pid = (section[at + 2] & 0x1F) << 8 | section[at + 3]
                    return
        elif pid == self._pmt_pid:
            self._pmt = packet
            info = (section[10] & 0x0F) << 8 | section[11]
            at = 12 + info
            while at + 5 <= len(section) - 4:
                stream_type = section[at]
                stream_pid = (section[at + 1] & 0x1F) << 8 | section[at + 2]
                es_info = (section[at + 3] & 0x0F) << 8 | section[at + 4]
                if stream_type in TS_VIDEO_TYPES:
                    self._video_pid = stream_pid
                    return
                at += 5 + es_info

    def _keep(self, packet: bytes) -> None:
        pid = (packet[1] & 0x1F) << 8 | packet[2]
        if packet[1] & 0x40 and (pid == 0 or pid == self._pmt_pid):
            self._table(pid, packet)
            return
        if pid == self._video_pid and packet[3] & 0x20 and packet[4] > 0 and packet[5] & 0x40:
            self._gop = [packet]
            self._gop_bytes = TS_PACKET
        elif self._gop and self._gop_bytes + TS_PACKET <= GOP_MAX_BYTES:
            self._gop.append(packet)
            self._gop_bytes += TS_PACKET
        elif self._gop:
            self._gop = []
            self._gop_bytes = 0

    async def _read(self) -> None:
        stdout = self._proc.stdout
        buf = bytearray()
        try:
            while data := await stdout.read(FEED_READ):
                buf += data
                while buf and buf[0] != TS_SYNC:
                    at = buf.find(bytes([TS_SYNC]))
                    del buf[: at if at >= 0 else len(buf)]
                usable = len(buf) - len(buf) % TS_PACKET
                if usable == 0:
                    continue
                block = bytes(buf[:usable])
                del buf[:usable]
                for at in range(0, usable, TS_PACKET):
                    self._keep(block[at : at + TS_PACKET])
                if self._reader is not None:
                    self._reader.put(block)
        except (ConnectionError, OSError):
            pass
        self.finished = True
        if self._reader is not None:
            self._reader.put(b"")

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
        if self._proc is not None:
            if self._proc.returncode is None:
                self._proc.kill()
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(STOP_WAIT_S):
                    await self._proc.communicate()
