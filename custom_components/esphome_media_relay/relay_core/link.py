"""A connection to a panel's stream port, and what the panel says back on it.

Right after accepting, the panel's stream_receiver tells the sender how to feed it, 'S' last:
  'C' depth                      display color depth (direct display output only)
  'V' w:2 h:2 turns:1 still:4    the picture to send (little-endian): its size, the quarter turns
                                 clockwise from an upright picture onto it, and the largest JPEG
                                 still a udisp sender may send (0: none, canvas output)
  'A' kHz 50Hz-steps, 'N' n      the speaker's rate and channel count
  'L' kHz steps kHz steps        the lowest and highest rate it takes as they are (each as in 'A')
  'F' mask                       the audio codecs an AVI may carry: 1 PCM, 2 MP3, 4 FLAC
  'S' 0/1                        whether the sender's picture is shown (0 while a file plays)
and later 'T' touches, 'S' again, 'V' again when the panel wants another picture (its stream output
changed: full screen or its canvas), and 'E' 1/0 when an AVI's playback ended: played to its end /
stopped on the panel (the panel closes the connection right after).
Only after the sender asked for them (udisp type 0x21, x 1), while its picture is shown full screen:
  'K' action page:2 usage:2 mods pressed codepoint:4 level3
                                 a key of a keyboard or remote: its built-in action (the
                                 panel's key bindings: 0 up ... 13 delete; 0xFE one of the panel's
                                 own, run there; 0xFF none), HID page and usage, modifiers (1 shift,
                                 2 ctrl, 4 alt, 8 gui), pressed 1 / let go 0, what the keyboard's
                                 layout puts on the key at its level (bit 31: a dead key, the
                                 combining mark it puts on the next; 0: nothing), level3 1: Right
                                 Alt is the layout's AltGr
  'X' codepoint:4                a character typed
  'P' dx:2 dy:2 wheel buttons    a mouse moved (signed, as the panel shows it upright), its wheel
                                 (signed) and buttons (1 left, 2 right, 4 middle)
'M' n, then n values (4 bytes, little-endian) once a second, only after the sender asked for them
(udisp type 0x20, x 1; the panel's stream statistics): interval ms, bytes received, JPEG
rectangles received, rectangles skipped, ms waiting for a free buffer, rectangles drawn, ms decoding
and drawing them, sound bytes received, then (newer panels) pictures decoded by its player (an AVI), ms decoding them,
times its speaker feed found no sound.
'R' seq:2 answers udisp type 0x22 (x: seq) at once: the round trip.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
import logging
from typing import TYPE_CHECKING

try:
    from homeassistant.exceptions import HomeAssistantError as _ErrorBase
except ImportError:  # the worker: no Home Assistant
    _ErrorBase = Exception

from .constants import (
    CHANNEL_MODES,
    CHANNELS_LEFT,
    CHANNELS_RIGHT,
    CHANNELS_STEREO,
    PREFERRED_RATES,
    RATE_DEVICE,
    SAMPLE_RATES,
)

if TYPE_CHECKING:
    from typing import Any as Panel  # name, address, port, tap_to_stop, sample_rate

_LOGGER = logging.getLogger(__name__)

CONNECT_TIMEOUT_S = 5
FORMAT_WAIT_S = 1.0
CODEC_PCM, CODEC_MP3, CODEC_FLAC = 1, 2, 4
# What a panel without the 'V' message (older firmware) gets: the 10.1" P4 panel, turned once.
DEFAULT_PICTURE = (800, 1280, 1)


def rate_setting(value: object) -> str:
    """The sample_rate option; one of before (a number, auto) as its preference, else the device's."""
    value = str(value or "")
    if value in SAMPLE_RATES:
        return value
    return f"prefer_{value}" if f"prefer_{value}" in PREFERRED_RATES else RATE_DEVICE


def channel_setting(value: object) -> str:
    """The channels option; one of before (a count, auto) as stereo."""
    return str(value) if value in CHANNEL_MODES else CHANNELS_STEREO


def audio_channel_args(setting: str, channels: int) -> list[str]:
    """ffmpeg's sound in the panel's channel count; mono: the source's left or right channel alone in each
    (a mono source's one, more than two first mixed to stereo)."""
    if setting not in (CHANNELS_LEFT, CHANNELS_RIGHT):
        return ["-ac", str(channels)]
    picked = "c0" if setting == CHANNELS_LEFT else "c1"
    outputs = "|".join(f"c{i}={picked}" for i in range(channels))
    return ["-af", f"aformat=channel_layouts=stereo,pan={channels}c|{outputs}", "-ac", str(channels)]


def audio_codec_args(setting: str, codecs: int) -> list[str]:
    """ffmpeg's sound codec for an AVI: the set one, or on auto the cheapest the panel plays (its 'F'):
    PCM, else MP3, else FLAC."""
    codec = setting
    if codec == "auto":
        codec = (
            "pcm" if codecs & CODEC_PCM else "mp3" if codecs & CODEC_MP3 else "flac" if codecs & CODEC_FLAC else "pcm"
        )
    if codec == "mp3":
        return ["-c:a", "libmp3lame", "-b:a", "192k"]
    if codec == "flac":
        # 16-bit: the panel's speaker format, which its FLAC decoder output must match.
        return ["-c:a", "flac", "-sample_fmt", "s16"]
    return ["-c:a", "pcm_s16le"]


class RelayError(_ErrorBase):
    """A source could not be resolved or opened, or the panel not reached."""


@dataclass
class Picture:
    """The picture a panel wants: its size, and the quarter turns clockwise onto it."""

    width: int
    height: int
    turns: int

    @property
    def upright(self) -> tuple[int, int]:
        """Size before the turn."""
        return (self.height, self.width) if self.turns % 2 else (self.width, self.height)


class PanelLink:
    """One connection to a panel's stream port."""

    def __init__(
        self,
        panel: Panel,
        on_end: Callable[[bool], None],
        on_shown: Callable[[], None] | None = None,
        on_touch: Callable[[list[tuple[int, int, int]]], None] | None = None,
        on_hidden: Callable[[], None] | None = None,
        on_picture: Callable[[], None] | None = None,
        on_stats: Callable[[list[int]], None] | None = None,
        on_key: Callable[[int, int, int, int, bool, int, bool], None] | None = None,
        on_text: Callable[[str], None] | None = None,
        on_pointer: Callable[[int, int, int, int], None] | None = None,
        on_echo: Callable[[int], None] | None = None,
        on_seek: Callable[[float], None] | None = None,
    ) -> None:
        """on_end(tapped): the panel went away, or was tapped with tap_to_stop set.
        on_shown / on_hidden: the sender's picture is shown again / no longer (a file plays, sleep).
        on_touch(contacts): every touch as (id, x, y) contacts, [] on release -- instead of tap_to_stop.
        on_picture: the panel wants another picture after the first ('V' again).
        on_stats(values): the panel's figures of the last second ('M').
        on_key(action, page, usage, mods, pressed, codepoint, level3), on_text(text), on_pointer(dx, dy, wheel, buttons):
        its keys, typed characters and mouse ('K', 'X', 'P'), once asked for."""
        self.panel = panel
        self.rate = 48000
        self.min_rate = self.max_rate = self.rate
        self.channels = 2
        self.codecs = CODEC_PCM  # a panel that does not say plays PCM
        self.picture = Picture(*DEFAULT_PICTURE)
        self.still = 0
        self.played_to_end: bool | None = None  # from 'E'; None: the panel did not say
        self.peer: str | None = None
        self.writer: asyncio.StreamWriter | None = None
        self._on_end = on_end
        self._on_shown = on_shown
        self._on_touch = on_touch
        self._on_hidden = on_hidden
        self._on_picture = on_picture
        self._on_stats = on_stats
        self._on_key = on_key
        self._on_text = on_text
        self._on_pointer = on_pointer
        self._on_echo = on_echo
        self._on_seek = on_seek
        self._ready = asyncio.Event()
        self._shown = True
        self._task: asyncio.Task | None = None

    def stream_rate(self) -> int:
        """The rate to send sound in: the panel's preferred one (its sample_rate option) where its audio
        output takes it, else the output's own."""
        preferred = PREFERRED_RATES.get(self.panel.sample_rate)
        return preferred if preferred and self.min_rate <= preferred <= self.max_rate else self.rate

    @property
    def shown(self) -> bool:
        """Whether the panel shows this sender's picture ('S'; not while a file plays or it sleeps)."""
        return self._shown

    async def open(self) -> None:
        address = self.panel.address
        if not address:
            raise RelayError(f"{self.panel.name} has no address")
        reader, self.writer = await asyncio.wait_for(
            asyncio.open_connection(address, self.panel.port), CONNECT_TIMEOUT_S
        )
        peer = self.writer.get_extra_info("peername")
        self.peer = peer[0] if peer else None
        self._task = asyncio.create_task(self._read(reader))
        try:
            await asyncio.wait_for(self._ready.wait(), FORMAT_WAIT_S)
        except TimeoutError:
            pass

    async def _read(self, reader: asyncio.StreamReader) -> None:
        try:
            while True:
                kind = (await reader.readexactly(1))[0]
                if kind == ord("A"):
                    khz, steps = await reader.readexactly(2)
                    self.rate = khz * 1000 + steps * 50
                    self.min_rate = self.max_rate = self.rate  # a panel without 'L'
                elif kind == ord("L"):
                    data = await reader.readexactly(4)
                    self.min_rate = data[0] * 1000 + data[1] * 50
                    self.max_rate = data[2] * 1000 + data[3] * 50
                elif kind == ord("N"):
                    self.channels = (await reader.readexactly(1))[0] or 2
                elif kind == ord("F"):
                    self.codecs = (await reader.readexactly(1))[0] or CODEC_PCM
                elif kind == ord("V"):
                    data = await reader.readexactly(9)
                    width = int.from_bytes(data[0:2], "little")
                    height = int.from_bytes(data[2:4], "little")
                    picture = Picture(width, height, data[4] % 4) if width and height else self.picture
                    changed = picture != self.picture
                    self.picture = picture
                    self.still = int.from_bytes(data[5:9], "little")
                    if changed and self._ready.is_set() and self._on_picture is not None:
                        self._on_picture()
                elif kind == ord("S"):
                    shown = (await reader.readexactly(1))[0] != 0
                    if shown and not self._shown and self._on_shown is not None:
                        self._on_shown()
                    if not shown and self._shown and self._on_hidden is not None:
                        self._on_hidden()
                    self._shown = shown
                    self._ready.set()
                elif kind == ord("E"):
                    self.played_to_end = (await reader.readexactly(1))[0] != 0
                elif kind == ord("C"):
                    await reader.readexactly(1)
                elif kind == ord("G"):
                    await reader.readexactly(15)
                elif kind == ord("K"):
                    data = await reader.readexactly(12)
                    if self._on_key is not None:
                        self._on_key(
                            data[0],
                            int.from_bytes(data[1:3], "little"),
                            int.from_bytes(data[3:5], "little"),
                            data[5],
                            data[6] != 0,
                            int.from_bytes(data[7:11], "little"),
                            data[11] != 0,
                        )
                elif kind == ord("X"):
                    code = int.from_bytes(await reader.readexactly(4), "little")
                    if self._on_text is not None and 0 < code <= 0x10FFFF and not 0xD800 <= code <= 0xDFFF:
                        self._on_text(chr(code))
                elif kind == ord("J"):
                    mark_ms = int.from_bytes(await reader.readexactly(4), "little")
                    if self._on_seek is not None:
                        self._on_seek(mark_ms / 1000)
                elif kind == ord("R"):
                    seq = int.from_bytes(await reader.readexactly(2), "little")
                    if self._on_echo is not None:
                        self._on_echo(seq)
                elif kind == ord("P"):
                    data = await reader.readexactly(6)
                    if self._on_pointer is not None:
                        self._on_pointer(
                            int.from_bytes(data[0:2], "little", signed=True),
                            int.from_bytes(data[2:4], "little", signed=True),
                            int.from_bytes(data[4:5], "little", signed=True),
                            data[5],
                        )
                elif kind == ord("M"):
                    count = (await reader.readexactly(1))[0]
                    data = await reader.readexactly(4 * count) if count else b""
                    if self._on_stats is not None:
                        self._on_stats([int.from_bytes(data[i * 4 : i * 4 + 4], "little") for i in range(count)])
                elif kind == ord("T"):
                    count = (await reader.readexactly(1))[0]
                    data = await reader.readexactly(5 * count) if count else b""
                    if self._on_touch is not None:
                        self._on_touch(
                            [
                                (
                                    data[i * 5],
                                    int.from_bytes(data[i * 5 + 1 : i * 5 + 3], "little"),
                                    int.from_bytes(data[i * 5 + 3 : i * 5 + 5], "little"),
                                )
                                for i in range(count)
                            ]
                        )
                    elif count and self.panel.tap_to_stop:
                        _LOGGER.info("Tap on %s: stopping", self.panel.name)
                        self._on_end(True)
                        return
        except (asyncio.IncompleteReadError, ConnectionError, OSError):
            self._on_end(False)

    def video_picture(self) -> Picture:
        return self.picture

    def close(self) -> None:
        if self._task is not None and self._task is not asyncio.current_task():
            self._task.cancel()
        if self.writer is not None:
            self.writer.close()
