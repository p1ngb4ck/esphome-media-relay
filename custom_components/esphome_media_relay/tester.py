"""Tests of a panel and the relay feeding it, each picked on its own: the direct stream and the panel's
decoder, the network, the dashboard, TV (ffmpeg's AVI), sound and the panel's inputs. Each ends in a
line in plain words; from the figures come settings to suggest, applied only when approved.

Started from the panel's options (config_flow.py) or from the panel itself (an "esphome.relay_test"
event), which then shows the results and the suggestions to approve on a page of its own.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
import html
import json
import logging
import math
from statistics import median
import struct
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

from homeassistant.components.ffmpeg import get_ffmpeg_manager
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .benchmark import BYTES, DRAW_MS, DRAWN, MS, SETTLE_S, SOUND_BYTES, UDISP_TYPE_STATS, async_run_benchmark
from .const import CONF_DASHBOARD_FPS, CONF_DASHBOARD_QUALITY, CONF_FPS, CONF_QUALITY
from .cover import UDISP_HEADER
from .dashboard import ACT_BACK, Dashboard
from .link import PanelLink, RelayError, audio_channel_args, audio_codec_args

if TYPE_CHECKING:
    from .relay import Panel

_LOGGER = logging.getLogger(__name__)

TEST_STREAM = "stream"
TEST_NETWORK = "network"
TEST_DASHBOARD = "dashboard"
TEST_TV = "tv"
TEST_SOUND = "sound"
TEST_INPUT = "input"
TESTS = (TEST_STREAM, TEST_NETWORK, TEST_DASHBOARD, TEST_TV, TEST_SOUND, TEST_INPUT)
TEST_NAMES = {
    TEST_STREAM: "Stream / decoder",
    TEST_NETWORK: "Network",
    TEST_DASHBOARD: "Dashboard",
    TEST_TV: "TV / AVI",
    TEST_SOUND: "Sound",
    TEST_INPUT: "Input",
}
GOOD, LIMIT, BAD, SKIPPED = "good", "limit", "bad", "skipped"
MARKS = {GOOD: "🟢", LIMIT: "🟡", BAD: "🔴", SKIPPED: "⚪"}

# 'M' values after benchmark.py's: pictures decoded by the panel's player, ms decoding them, sound waits
FRAMES, FRAME_MS, SOUND_WAITS = 8, 9, 10
UDISP_TYPE_PCM = 0x10
UDISP_TYPE_ECHO = 0x22  # the panel answers 'R' with x at once
UDISP_TYPE_FILL = 0x7E  # counted out by the panel unread: the network's throughput
FILL_BYTES = 256 * 1024
ECHO_TIMEOUT_S = 1.0
SOUND_CHUNK_S = 0.05
SOUND_LEVEL = 0.1  # of full scale: a quiet tone
TV_END_WAIT_S = 15
INPUT_IDLE_S = 30  # the input test ends this long after the last input
RESULT_PAGE_S = 600  # the results page closes by itself after this long
SWIPE_PX = 40


@dataclass
class Finding:
    test: str
    level: str
    text: str


@dataclass
class Suggestion:
    key: str  # the panel's option
    old: Any
    new: Any
    label: str
    reason: str


@dataclass
class TestReport:
    panel: str
    when: datetime
    findings: list[Finding] = field(default_factory=list)
    suggestions: list[Suggestion] = field(default_factory=list)
    tests: list[str] = field(default_factory=list)
    thorough: bool = False
    settings: dict[str, Any] = field(default_factory=dict)  # the panel's options the tests ran with
    figures: dict[str, Any] = field(default_factory=dict)  # per test, what was measured

    def log(self) -> dict[str, Any]:
        """The whole run, for the panel's log file (relay_test_done)."""
        return {
            "panel": self.panel,
            "time": dt_util.as_local(self.when).isoformat(timespec="seconds"),
            "tests": [TEST_NAMES[test] for test in self.tests],
            "thorough": self.thorough,
            "settings": self.settings,
            "results": [
                {"test": TEST_NAMES[f.test], "level": f.level, "text": f.text, "figures": self.figures.get(f.test)}
                for f in self.findings
            ],
            "suggestions": [
                {"option": s.key, "old": s.old, "new": s.new, "label": s.label, "reason": s.reason}
                for s in self.suggestions
            ],
        }

    def stamp(self) -> str:
        """The run's time in a file name."""
        return f"{dt_util.as_local(self.when):%Y%m%d-%H%M%S}"

    def markdown(self) -> str:
        lines = [f"**{self.panel}**, {dt_util.as_local(self.when):%Y-%m-%d %H:%M}", ""]
        lines += [f"- {MARKS[f.level]} **{TEST_NAMES[f.test]}**: {f.text}" for f in self.findings]
        if self.suggestions:
            lines += ["", "**Suggested** (tick what to take):"]
            lines += [f"- {s.label}: {s.reason}" for s in self.suggestions]
        else:
            lines += ["", "Nothing to change."]
        return "\n".join(lines)

    def short(self) -> str:
        count = len(self.suggestions)
        return f"{dt_util.as_local(self.when):%d.%m. %H:%M} - {count} suggestion{'' if count == 1 else 's'}"


def _sum(reports: list[list[int]], index: int) -> int:
    return sum(r[index] for r in reports if len(r) > index)


def _window(reports: list[tuple[float, list[int]]], start: float, end: float) -> list[list[int]]:
    return [values for at, values in reports if start + SETTLE_S <= at <= end + 0.5]


class PanelTester:
    """The tests picked, one after another, on one panel that nothing else uses meanwhile."""

    def __init__(
        self,
        hass: HomeAssistant,
        panel: Panel,
        thorough: bool,
        progress: Callable[[float], None] | None = None,
        step: Callable[[str, str, str], Awaitable[None]] | None = None,
    ) -> None:
        self._hass = hass
        self.panel = panel
        self._thorough = thorough
        self._progress = progress
        self._step = step  # each test as it starts ("running") and ends (its worst finding and its text)
        self._loop = asyncio.get_running_loop()
        self._net_mbit: float | None = None
        self.report = TestReport(panel.name, dt_util.utcnow(), thorough=thorough)

    async def run(self, tests: list[str]) -> TestReport:
        picked = [test for test in TESTS if test in tests]
        self.report.tests = picked
        self.report.settings = {
            "fps": self.panel.fps,
            "quality": self.panel.quality,
            "audio_codec": self.panel.audio_codec,
            "sample_rate": self.panel.sample_rate,
            "channels": self.panel.channels,
            "dashboard_quality": self.panel.dashboard_quality,
            "dashboard_fps": self.panel.dashboard_fps,
        }
        steps = {
            TEST_STREAM: self._stream,
            TEST_NETWORK: self._network,
            TEST_DASHBOARD: self._dashboard,
            TEST_TV: self._tv,
            TEST_SOUND: self._sound,
            TEST_INPUT: self._input,
        }
        for done, test in enumerate(picked):
            if self._progress is not None:
                self._progress(done / len(picked))
            _LOGGER.info("Testing %s on %s", TEST_NAMES[test], self.panel.name)
            await self._tell_step(test, "running", "")
            try:
                await steps[test]()
            except (RelayError, OSError, TimeoutError) as err:
                self._find(test, BAD, f"failed: {err}")
            found = [f for f in self.report.findings if f.test == test]
            worst = next((level for level in (BAD, LIMIT, GOOD, SKIPPED) if any(f.level == level for f in found)), GOOD)
            await self._tell_step(test, worst, next((f.text for f in found if f.level == worst), ""))
            await asyncio.sleep(0.5)  # the panel's connection from the last test closes
        if self._progress is not None:
            self._progress(1.0)
        for finding in self.report.findings:
            _LOGGER.info("Test %s on %s: %s", TEST_NAMES[finding.test], self.panel.name, finding.text)
        return self.report

    async def _tell_step(self, test: str, state: str, text: str) -> None:
        if self._step is None:
            return
        try:
            await self._step(test, state, text)
        except Exception as err:  # noqa: BLE001 - the panel's display of the steps never stops a test
            _LOGGER.debug("Test step to %s: %s", self.panel.name, err)

    def _find(self, test: str, level: str, text: str) -> None:
        self.report.findings.append(Finding(test, level, text))

    def _suggest(self, key: str, old: Any, new: Any, name: str, reason: str) -> None:
        if new != old:
            self.report.suggestions.append(Suggestion(key, old, new, f"{name}: {old} → {new}", reason))

    def _seconds(self, short: float, thorough: float) -> float:
        return thorough if self._thorough else short

    # --- stream / decoder: benchmark.py's synthetic pages as whole frames ---

    async def _stream(self) -> None:
        grids = [1, 2] if self._thorough else [1]
        qualities = [45, 60, 75, 90] if self._thorough else [60, 75, 90]
        result = await async_run_benchmark(self._hass, self.panel, grids, qualities, int(self._seconds(3, 6)), 0)
        rows = [row for row in result["steps"] if "drawn_fps" in row]
        if not rows:
            note = next((row.get("note") for row in result["steps"] if row.get("note")), "no figures")
            self._find(TEST_STREAM, SKIPPED, f"{note} (the panel needs stream_statistics: built in)")
            return
        self.report.figures[TEST_STREAM] = rows
        best = max(rows, key=lambda row: row["drawn_fps"])
        parts = [
            f"quality {row['quality']}: {row['drawn_fps']} pictures/s, {row['draw_ms_per_frame']} ms each, "
            f"{row['jpeg_kb_per_frame']} KB"
            for row in rows
            if row["grid"] == "1x1"
        ]
        fps = best["drawn_fps"]
        level = GOOD if fps >= 20 else LIMIT if fps >= 10 else BAD
        self._find(TEST_STREAM, level, f"{result['picture']} full frames — " + "; ".join(parts))

    # --- network: echo round trips, then as much as the panel takes ---

    async def _network(self) -> None:
        reports: list[tuple[float, list[int]]] = []
        answers: dict[int, asyncio.Future] = {}

        def echo(seq: int) -> None:
            if (future := answers.get(seq)) is not None and not future.done():
                future.set_result(self._loop.time())

        link = PanelLink(
            self.panel,
            lambda _tapped: None,
            on_stats=lambda values: reports.append((self._loop.time(), values)),
            on_echo=echo,
        )
        await link.open()
        try:
            writer = link.writer
            rtts: list[float] = []
            for seq in range(int(self._seconds(10, 30))):
                answers[seq] = self._loop.create_future()
                sent = self._loop.time()
                writer.write(UDISP_HEADER.pack(0, UDISP_TYPE_ECHO, 0, seq, 0, 0, 0, 0))
                await writer.drain()
                try:
                    rtts.append((await asyncio.wait_for(answers[seq], ECHO_TIMEOUT_S) - sent) * 1000)
                except TimeoutError:
                    pass
                await asyncio.sleep(0.05)
            writer.write(UDISP_HEADER.pack(0, UDISP_TYPE_STATS, 0, 1, 0, 0, 0, 0))
            chunk = UDISP_HEADER.pack(0, UDISP_TYPE_FILL, 0, 0, 0, 0, 0, FILL_BYTES << 10) + bytes(FILL_BYTES)
            start = self._loop.time()
            sent_bytes = 0
            while self._loop.time() - start < self._seconds(3, 8):
                writer.write(chunk)
                await writer.drain()
                sent_bytes += len(chunk)
            end = self._loop.time()
            writer.write(UDISP_HEADER.pack(0, UDISP_TYPE_STATS, 0, 0, 0, 0, 0, 0))
            await writer.drain()
            window = _window(reports, start, end)
            ms = _sum(window, MS)
            if ms:
                mbit = _sum(window, BYTES) * 8 / 1e6 / (ms / 1000)
                where = "received by the panel"
            else:
                mbit = sent_bytes * 8 / 1e6 / (end - start)
                where = "sent by the relay (no figures from the panel)"
        finally:
            link.close()
        self._net_mbit = mbit
        self.report.figures[TEST_NETWORK] = {
            "mbit": round(mbit, 2),
            "measured": where,
            "echo_ms": [round(r, 1) for r in rtts],
        }
        if rtts:
            echo_text = f"echo {median(rtts):.0f} ms (at most {max(rtts):.0f} ms, {len(rtts)} of {len(answers)})"
            slow = median(rtts) >= 30
        else:
            echo_text = "no echo (the panel's firmware does not answer one)"
            slow = False
        level = GOOD if mbit >= 20 and not slow else LIMIT if mbit >= 8 else BAD
        self._find(TEST_NETWORK, level, f"{mbit:.1f} Mbit/s {where}; {echo_text}")

    # --- dashboard: Chromium's screencast of a moving page, at several JPEG qualities ---

    async def _dashboard(self) -> None:
        reports: list[tuple[float, list[int]]] = []
        dashboard = Dashboard(
            self._hass,
            self.panel,
            lambda: None,
            url=page_url(ANIMATION_PAGE),
            stats=lambda values: reports.append((self._loop.time(), values)),
            sound=False,
        )
        dashboard.max_fps = 0
        rows = []
        try:
            if not await dashboard.attach():
                self._find(TEST_DASHBOARD, SKIPPED, "the panel takes no stills (direct display output only)")
                return
            for quality in [90, 75, 60, 45] if self._thorough else [90, 70, 50]:
                dashboard.max_quality = quality
                await asyncio.sleep(SETTLE_S)
                for key in dashboard.counters:
                    dashboard.counters[key] = 0
                start = self._loop.time()
                await asyncio.sleep(self._seconds(3, 6))
                end = self._loop.time()
                counters = dict(dashboard.counters)
                window = _window(reports, start, end)
                stills = counters["stills"] or 1
                drawn = _sum(window, DRAWN)
                ms = _sum(window, MS)
                rows.append(
                    {
                        "quality": quality,
                        "page_fps": counters["frames"] / (end - start),
                        "encode_ms": counters["encode_s"] / stills * 1000,
                        "kb": counters["bytes"] / stills / 1024,
                        "panel_fps": drawn / (ms / 1000) if ms else counters["stills"] / (end - start),
                        "draw_ms": _sum(window, DRAW_MS) / drawn if drawn else None,
                    }
                )
        except RelayError as err:
            self._find(TEST_DASHBOARD, SKIPPED, f"no page shown: {err}")
            return
        finally:
            await dashboard.close()
        parts = [
            f"quality {r['quality']}: {r['panel_fps']:.1f} pictures/s on the panel"
            + (f" ({r['draw_ms']:.0f} ms each)" if r["draw_ms"] is not None else "")
            + f", {r['kb']:.0f} KB, {r['encode_ms']:.0f} ms to make"
            for r in rows
        ]
        self.report.figures[TEST_DASHBOARD] = rows
        best = max(r["panel_fps"] for r in rows)
        picked = max((r for r in rows if r["panel_fps"] >= 0.9 * best), key=lambda r: r["quality"])
        level = GOOD if best >= 10 else LIMIT if best >= 4 else BAD
        self._find(
            TEST_DASHBOARD,
            level,
            f"Chromium {rows[0]['page_fps']:.0f} pictures/s of a moving page — " + "; ".join(parts),
        )
        self._suggest(
            CONF_DASHBOARD_QUALITY,
            self.panel.dashboard_quality,
            picked["quality"],
            "Dashboard JPEG quality",
            f"the best quality the panel shows at almost its full rate ({picked['panel_fps']:.1f} pictures/s)",
        )
        cap = max(1, math.floor(picked["panel_fps"]))
        if self.panel.dashboard_fps == 0 or self.panel.dashboard_fps > cap + 1:
            self._suggest(
                CONF_DASHBOARD_FPS,
                self.panel.dashboard_fps,
                cap,
                "Dashboard pictures per second",
                "what the panel shows anyway; the relay's host makes no more than that",
            )

    # --- TV / AVI: the relay's own ffmpeg settings on a test picture ---

    async def _tv(self) -> None:
        ffmpeg = get_ffmpeg_manager(self._hass).binary
        seconds = self._seconds(6, 15)
        fps, quality = self.panel.fps, self.panel.quality
        reports: list[tuple[float, list[int]]] = []
        ended = asyncio.Event()
        link = PanelLink(
            self.panel,
            lambda _tapped: ended.set(),
            on_stats=lambda values: reports.append((self._loop.time(), values)),
        )
        # The panel's picture and sound first (it closes a connection that sends nothing for long).
        await link.open()
        picture, rate = link.picture, link.stream_rate()
        channels, codecs = link.channels, link.codecs
        link.close()
        await asyncio.sleep(0.5)
        upright_w, upright_h = picture.upright
        turn = {1: ",transpose=clock", 2: ",hflip,vflip", 3: ",transpose=cclock"}.get(picture.turns, "")
        source = f"testsrc2=size={upright_w}x{upright_h}:rate={fps}"
        video = ["-vf", f"setsar=1{turn},fps={fps}", "-c:v", "mjpeg", "-q:v", str(quality), "-pix_fmt", "yuvj420p"]
        base = [ffmpeg, "-hide_banner", "-loglevel", "error", "-nostdin"]

        # How fast the relay's host encodes it.
        started = self._loop.time()
        proc = await asyncio.create_subprocess_exec(
            *base, "-f", "lavfi", "-i", source, "-t", str(seconds), *video, "-f", "null", "-",
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.DEVNULL,
        )  # fmt: skip
        await proc.wait()
        speed = seconds / max(self._loop.time() - started, 0.001)

        # What the panel makes of it in real time.
        link = PanelLink(
            self.panel,
            lambda _tapped: ended.set(),
            on_stats=lambda values: reports.append((self._loop.time(), values)),
        )
        await link.open()
        writer = link.writer
        proc = await asyncio.create_subprocess_exec(
            *base,
            "-re", "-f", "lavfi", "-i", source,
            "-re", "-f", "lavfi", "-i", f"sine=frequency=440:sample_rate={rate}",
            "-t", str(seconds), "-map", "0:v", *video,
            "-map", "1:a", *audio_channel_args(self.panel.channels, channels), "-ar", str(rate),
            *audio_codec_args(self.panel.audio_codec, codecs),
            "-f", "avi", "pipe:1",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )  # fmt: skip
        sent = 0
        start = self._loop.time()
        try:
            while data := await proc.stdout.read(65536):
                writer.write(data)
                await writer.drain()
                sent += len(data)
            end = self._loop.time()
            writer.write_eof()
            await asyncio.wait_for(ended.wait(), TV_END_WAIT_S)
        except (ConnectionError, OSError, TimeoutError):
            end = self._loop.time()
        finally:
            if proc.returncode is None:
                proc.kill()
            await proc.wait()
            link.close()
        mbit = sent * 8 / 1e6 / max(end - start, 0.001)
        window = _window(reports, start, end)
        ms = _sum(window, MS)
        frames = _sum(window, FRAMES)
        if not ms or not any(len(r) > SOUND_WAITS for r in window):
            self._find(
                TEST_TV,
                SKIPPED if not sent else LIMIT,
                f"{fps} pictures/s at quality {quality}: the host encodes {speed:.1f}× real time, {mbit:.1f} Mbit/s; "
                "no figures from the panel (its firmware needs stream_statistics: and the AVI figures)",
            )
            return
        decoded = frames / (ms / 1000)
        decode_ms = _sum(window, FRAME_MS) / frames if frames else 0.0
        waits = _sum(window, SOUND_WAITS)
        self.report.figures[TEST_TV] = {
            "fps": fps,
            "quality": quality,
            "encode_speed": round(speed, 2),
            "mbit": round(mbit, 2),
            "decoded_fps": round(decoded, 2),
            "decode_ms": round(decode_ms, 1),
            "sound_waits": waits,
        }
        level = (
            GOOD
            if decoded >= 0.95 * fps and speed >= 1.5 and not waits
            else LIMIT
            if decoded >= 0.8 * fps and speed >= 1.1
            else BAD
        )
        self._find(
            TEST_TV,
            level,
            f"{fps} pictures/s at quality {quality}: the host encodes {speed:.1f}× real time; the panel decoded "
            f"{decoded:.1f} pictures/s, {decode_ms:.0f} ms each; {mbit:.1f} Mbit/s; sound ran dry {waits}×",
        )
        budget_ms = 1000 / fps
        limits = []
        if decode_ms > 0.85 * budget_ms or decoded < 0.95 * fps:
            limits.append(1000 / decode_ms * 0.85 if decode_ms else decoded)
        if speed < 1.2:
            limits.append(fps * speed / 1.2)
        if limits:
            new_fps = max(5, min(fps, math.floor(min(limits))))
            self._suggest(
                CONF_FPS,
                fps,
                new_fps,
                "TV pictures per second",
                f"the panel decodes {decoded:.1f}/s at {decode_ms:.0f} ms each, the host {speed:.1f}× real time",
            )
            if new_fps < 20 and quality < 12:
                self._suggest(
                    CONF_QUALITY,
                    quality,
                    quality + 3,
                    "TV JPEG quality (higher: smaller pictures)",
                    "smaller pictures decode faster",
                )
        elif self._net_mbit and mbit > 0.6 * self._net_mbit:
            self._suggest(
                CONF_QUALITY,
                quality,
                min(31, quality + 3),
                "TV JPEG quality (higher: smaller pictures)",
                f"{mbit:.1f} of the network's {self._net_mbit:.1f} Mbit/s leaves too little room",
            )

    # --- sound: a quiet tone as the dashboard's sound goes (PCM in the direct stream) ---

    async def _sound(self) -> None:
        reports: list[tuple[float, list[int]]] = []
        link = PanelLink(
            self.panel,
            lambda _tapped: None,
            on_stats=lambda values: reports.append((self._loop.time(), values)),
        )
        await link.open()
        try:
            rate, channels = link.stream_rate(), link.channels
            if rate > 0xFFFF:
                self._find(TEST_SOUND, SKIPPED, f"the panel's rate {rate} Hz does not fit the stream's header")
                return
            writer = link.writer
            writer.write(UDISP_HEADER.pack(0, UDISP_TYPE_STATS, 0, 1, 0, 0, 0, 0))
            samples = int(rate * SOUND_CHUNK_S)
            amplitude = int(32767 * SOUND_LEVEL)
            frames = [
                [amplitude * math.sin(2 * math.pi * 440 * (n + i * samples) / rate) for n in range(samples)]
                for i in range(int(1 / SOUND_CHUNK_S))
            ]
            chunks = [
                struct.pack(f"<{samples * channels}h", *(int(v) for v in frame for _ in range(channels)))
                for frame in frames
            ]
            start = self._loop.time()
            count = int(self._seconds(4, 10) / SOUND_CHUNK_S)
            for i in range(count):
                pcm = chunks[i % len(chunks)]
                writer.write(UDISP_HEADER.pack(0, UDISP_TYPE_PCM, 0, 0, 0, channels, rate, len(pcm) << 10) + pcm)
                await writer.drain()
                await asyncio.sleep(max(0.0, start + (i + 1) * SOUND_CHUNK_S - self._loop.time()))
            end = self._loop.time()
            writer.write(UDISP_HEADER.pack(0, UDISP_TYPE_STATS, 0, 0, 0, 0, 0, 0))
            await writer.drain()
        finally:
            link.close()
        window = _window(reports, start, end)
        ms = _sum(window, MS)
        if not ms:
            self._find(TEST_SOUND, SKIPPED, "no figures from the panel (stream_statistics: not built in)")
            return
        expected = rate * channels * 2 * (ms / 1000)
        share = min(100.0, _sum(window, SOUND_BYTES) / expected * 100)
        self.report.figures[TEST_SOUND] = {"rate": rate, "channels": channels, "arrived_percent": round(share, 1)}
        level = GOOD if share >= 98 else LIMIT if share >= 90 else BAD
        self._find(TEST_SOUND, level, f"{share:.0f}% of the sound ({rate} Hz, {channels} ch) arrived in time")

    # --- input: a page on the panel that shows what arrives ---

    async def _input(self) -> None:
        seen = dict.fromkeys(INPUT_CHECKS, False)
        last_input = self._loop.time()
        done = asyncio.Event()
        touch_start: dict[int, tuple[int, int]] = {}
        moved = False
        dashboard: Dashboard | None = None

        def mark(*names: str, detail: str = "") -> None:
            nonlocal last_input
            last_input = self._loop.time()
            for name in names:
                seen[name] = True
            if dashboard is not None:
                state = json.dumps({"seen": seen, "detail": detail})
                self._hass.async_create_task(dashboard.evaluate(f"window.relayShow && relayShow({state})"))
            if all(seen.values()):
                done.set()

        def observe(kind: str, data: Any) -> None:
            nonlocal moved
            if kind == "touch":
                if len(data) >= 2:
                    mark("two", detail=f"touch: {len(data)} fingers")
                elif data:
                    contact, x, y = data[0]
                    start = touch_start.setdefault(contact, (x, y))
                    moved = moved or abs(x - start[0]) + abs(y - start[1]) > SWIPE_PX
                    mark(detail=f"touch at {x}, {y}")
                else:
                    mark("swipe" if moved else "tap", detail="touch let go")
                    touch_start.clear()
                    moved = False
            elif kind == "key":
                action, page, usage, _mods, pressed = data
                if pressed:
                    mark(*(("key", "back") if action == ACT_BACK else ("key",)), detail=f"key {page:#04x}:{usage:#06x}")
            elif kind == "text":
                mark("text", detail=f"typed {data!r}")
            elif kind == "mouse":
                dx, dy, wheel, buttons = data
                names = ["mouse_move"] if dx or dy or wheel else []
                if buttons:
                    names.append("mouse_click")
                mark(*names, detail=f"mouse {dx:+d} {dy:+d}, buttons {buttons}")

        dashboard = Dashboard(self._hass, self.panel, done.set, url=page_url(INPUT_PAGE), observer=observe, sound=False)
        dashboard.back_navigates = False
        try:
            if not await dashboard.attach():
                self._find(TEST_INPUT, SKIPPED, "the panel takes no stills (direct display output only)")
                return
            while not done.is_set():
                left = last_input + self._seconds(INPUT_IDLE_S, INPUT_IDLE_S * 2) - self._loop.time()
                if left <= 0:
                    break
                try:
                    await asyncio.wait_for(done.wait(), left)
                except TimeoutError:
                    pass
        except RelayError as err:
            self._find(TEST_INPUT, SKIPPED, f"no page shown: {err}")
            return
        finally:
            await dashboard.close()
        self.report.figures[TEST_INPUT] = {INPUT_CHECKS[name]: on for name, on in seen.items()}
        got = [INPUT_CHECKS[name] for name, on in seen.items() if on]
        missing = [INPUT_CHECKS[name] for name, on in seen.items() if not on]
        if not got:
            self._find(TEST_INPUT, SKIPPED, "nothing arrived (nobody at the panel?)")
            return
        touch = seen["tap"] or seen["swipe"]
        level = GOOD if touch and seen["key"] and not missing else LIMIT if touch or seen["key"] else BAD
        text = "arrived: " + ", ".join(got)
        if missing:
            text += "; not tried or not arrived: " + ", ".join(missing)
        self._find(TEST_INPUT, level, text)


INPUT_CHECKS = {
    "tap": "tap",
    "swipe": "swipe",
    "two": "two fingers",
    "key": "a key",
    "back": "Back",
    "text": "typing",
    "mouse_move": "mouse move",
    "mouse_click": "mouse click",
}


def page_url(page: str) -> str:
    return "data:text/html;charset=utf-8," + quote(page)


PAGE_STYLE = """
html, body { margin: 0; height: 100%; background: #10131a; color: #e8eaf0; font: 26px/1.4 sans-serif; }
body { box-sizing: border-box; padding: 32px 40px; overflow: hidden; }
h1 { font-size: 34px; margin: 0 0 12px; }
.hint { color: #9aa3b5; margin-bottom: 18px; }
"""

ANIMATION_PAGE = """<!doctype html><html><head><style>
html, body { margin: 0; height: 100%; overflow: hidden; background: #10131a; }
#b { position: fixed; inset: 0; background: linear-gradient(120deg, #0b3d91, #e94560, #f5a623, #1fab89, #0b3d91);
     background-size: 400% 400%; }
#t { position: fixed; left: 6%; top: 38%; font: bold 9vh sans-serif; color: #fff; }
</style></head><body><div id="b"></div><div id="t">Media Relay dashboard test</div><script>
let n = 0;
function step() {
  n++;
  document.getElementById('b').style.backgroundPosition = (n % 400) / 4 + '% 50%';
  document.getElementById('t').textContent = 'Media Relay dashboard test ' + n;
  requestAnimationFrame(step);
}
step();
</script></body></html>"""

INPUT_PAGE = (
    """<!doctype html><html><head><style>"""
    + PAGE_STYLE
    + """
ul { list-style: none; padding: 0; margin: 0; columns: 2; }
li { padding: 10px 0; }
li::before { content: '○'; display: inline-block; width: 1.4em; color: #6b7385; }
li.on::before { content: '●'; color: #3ddc84; }
#detail { margin-top: 18px; color: #f5a623; min-height: 1.4em; }
</style></head><body>
<h1>Input test</h1>
<div class="hint">Tap, swipe, use two fingers, press keys (Back too), type, move and click a mouse.
Two fingers held, or Back held, end it; so does a while without input.</div>
<ul>"""
    + "".join(f'<li id="{key}">{html.escape(label)}</li>' for key, label in INPUT_CHECKS.items())
    + """</ul><div id="detail"></div><script>
window.relayShow = (state) => {
  for (const [key, on] of Object.entries(state.seen)) document.getElementById(key).classList.toggle('on', on);
  document.getElementById('detail').textContent = state.detail;
};
</script></body></html>"""
)


def result_page(report: TestReport) -> str:
    """The results and the suggestions to approve, for touch, mouse and keys (arrows, Enter)."""
    marks = {GOOD: "#3ddc84", LIMIT: "#f5a623", BAD: "#e94560", SKIPPED: "#6b7385"}
    findings = "".join(
        f'<div class="row"><span class="dot" style="background:{marks[f.level]}"></span>'
        f"<b>{html.escape(TEST_NAMES[f.test])}</b> {html.escape(f.text)}</div>"
        for f in report.findings
    )
    suggestions = "".join(
        f'<label class="item"><input type="checkbox" data-key="{html.escape(s.key)}">'
        f"<span><b>{html.escape(s.label)}</b><br><small>{html.escape(s.reason)}</small></span></label>"
        for s in report.suggestions
    )
    return (
        """<!doctype html><html><head><style>"""
        + PAGE_STYLE
        + """
body { overflow-y: auto; font-size: 22px; }
.row { padding: 6px 0; }
.dot { display: inline-block; width: 14px; height: 14px; border-radius: 50%; margin-right: 10px; }
h2 { font-size: 26px; margin: 20px 0 8px; }
.item { display: flex; gap: 14px; align-items: flex-start; padding: 10px 14px; border-radius: 10px; }
.item input { width: 28px; height: 28px; margin-top: 4px; }
small { color: #9aa3b5; }
.buttons { margin-top: 20px; display: flex; gap: 16px; }
button { font: inherit; padding: 12px 28px; border-radius: 10px; border: 2px solid #3a4152; background: #1b2030;
         color: inherit; }
button.primary { background: #3d6df2; border-color: #3d6df2; }
:focus { outline: 3px solid #f5a623; outline-offset: 2px; }
</style></head><body>
<h1>Test results</h1>"""
        + findings
        + ("<h2>Suggested settings</h2>" + suggestions if report.suggestions else "<h2>Nothing to change</h2>")
        + """<div class="buttons">"""
        + ('<button class="primary" id="apply">Apply</button>' if report.suggestions else "")
        + """<button id="close">Close</button></div><script>
const focusables = () => [...document.querySelectorAll('input, button')];
const send = (message) => window.relayTest(JSON.stringify(message));
const apply = document.getElementById('apply');
if (apply) apply.onclick = () => send({apply: [...document.querySelectorAll('input:checked')].map(i => i.dataset.key)});
document.getElementById('close').onclick = () => send({close: true});
document.addEventListener('keydown', (e) => {
  const list = focusables();
  const at = list.indexOf(document.activeElement);
  const step = {ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1}[e.key];
  if (step) { list[(at + step + list.length) % list.length].focus(); e.preventDefault(); }
  else if (e.key === 'Enter' && document.activeElement) { document.activeElement.click(); e.preventDefault(); }
  if (document.activeElement) document.activeElement.scrollIntoView({block: 'nearest'});
});
document.getElementById('close').focus();
</script></body></html>"""
    )
