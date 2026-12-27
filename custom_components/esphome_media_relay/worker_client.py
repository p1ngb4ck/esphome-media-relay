"""The relay's side of its worker (relay_core/worker.py): Chromium and ffmpeg on another machine that
send straight to the panels, while the relay stays in charge.

What goes to the worker is decided per task -- the dashboard, pictures (videos, TV, cameras), the
sound for the panel's own audio player -- by the worker entry's options: always here, always there,
or on measurements (Auto): the network from the relay to the worker and from both to each panel,
and how fast each encodes a panel's pictures. A worker that is no better at anything is rejected.
Whatever the worker cannot take, or while it cannot be reached, plays here as before.

A source the worker cannot open itself (Home Assistant's own media, a camera only Home Assistant
reaches) is read here and fed to it unchanged (relay_core/avi.py's feed_args), in real time.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Callable
import contextlib
import itertools
import logging
import secrets
from typing import TYPE_CHECKING, Any

import aiohttp

from homeassistant.components.ffmpeg import get_ffmpeg_manager
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, SIGNAL_SESSION
from .dashboard import DashboardSettings
from .link import Picture, RelayError
from .relay_core.avi import FEED, feed_args
from .relay_core.probe import async_probe_encode, async_probe_panel
from .relay_core.protocol import (
    EV_AUDIO_DURATION,
    EV_DASHBOARD_CLOSE,
    EV_DASHBOARD_ENDED,
    EV_SESSION_DURATION,
    EV_SESSION_ENDED,
    EV_SESSION_PICTURE,
    EV_SESSION_SEEK,
    EV_SESSION_STARTED,
    FEED_PATH,
    OP_AUDIO_CREATE,
    OP_AUDIO_DROP,
    OP_DASHBOARD_ATTACH,
    OP_DASHBOARD_CLOSE,
    OP_DASHBOARD_DETACH,
    OP_DASHBOARD_SETTINGS,
    OP_HELLO,
    OP_PROBE_ENCODE,
    OP_PROBE_PANEL,
    OP_PROBE_URL,
    OP_SESSION_START,
    OP_SESSION_STOP,
    PROTOCOL,
    SINK_PATH,
    WS_PATH,
    PanelRef,
)

if TYPE_CHECKING:
    from .relay import NowPlaying, Panel, Playable, Relay

_LOGGER = logging.getLogger(__name__)

TASK_DASHBOARD, TASK_VIDEO, TASK_AUDIO = "dashboard", "video", "audio"
TASKS = (TASK_DASHBOARD, TASK_VIDEO, TASK_AUDIO)
MODE_AUTO, MODE_WORKER, MODE_LOCAL = "auto", "worker", "local"
MODES = {MODE_AUTO: "Auto (measured)", MODE_WORKER: "Always on the worker", MODE_LOCAL: "Always here"}
DEFAULT_MODES = {TASK_DASHBOARD: MODE_AUTO, TASK_VIDEO: MODE_AUTO, TASK_AUDIO: MODE_LOCAL}
REQUEST_TIMEOUT_S = 30
PROBE_TIMEOUT_S = 60
RECONNECT_S = (5, 10, 30, 60)
SINK_S = 3.0
SINK_CHUNK = 256 * 1024
FEED_READ = 65536
STORE_VERSION = 1
# What Auto asks of the worker, per task.
DASHBOARD_SHARE = 0.8  # of the relay's own throughput to the panel, at least
MIN_DASHBOARD_MBIT = 5.0
MIN_VIDEO_MBIT = 10.0
MIN_AUDIO_MBIT = 2.0
MIN_ENCODE_SPEED = 1.2  # times real time
ENCODE_GAIN = 1.1  # over the relay's own
MIN_FEED_MBIT = 5.0  # to the worker, for a source the relay feeds it


class WorkerAuthError(RelayError):
    """The worker refused the token."""


async def async_check_worker(hass: HomeAssistant, host: str, port: int, token: str) -> dict[str, Any]:
    """The worker's hello, for setting it up: WorkerAuthError on a wrong token, RelayError otherwise."""
    session = async_get_clientsession(hass)
    try:
        async with session.ws_connect(
            f"http://{host}:{port}{WS_PATH}",
            headers={"Authorization": f"Bearer {token}"},
        ) as ws:
            await ws.send_json({"id": 1, "op": OP_HELLO})
            msg = await ws.receive(timeout=10)
            if msg.type != aiohttp.WSMsgType.TEXT:
                raise RelayError(f"Worker {host}: no answer")
            reply = msg.json()
    except aiohttp.WSServerHandshakeError as err:
        if err.status == 401:
            raise WorkerAuthError(f"Worker {host}: wrong token") from err
        raise RelayError(f"Worker {host}: {err}") from err
    except (aiohttp.ClientError, OSError, TimeoutError) as err:
        raise RelayError(f"Worker {host}: {err}") from err
    if not reply.get("ok"):
        raise RelayError(f"Worker {host}: {reply.get('error')}")
    return reply


class WorkerClient:
    """The connection to one worker, its measurements and what it is given."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry_id: str,
        host: str,
        port: int,
        token: str,
        modes: dict[str, str],
        relay: Relay,
    ) -> None:
        self.hass = hass
        self.relay = relay
        self.entry_id = entry_id
        self.host = host
        self.port = port
        self.base = f"http://{host}:{port}"
        self._token = token
        self.modes = {task: modes.get(task, DEFAULT_MODES[task]) for task in TASKS}
        self.info: dict[str, Any] = {}
        self.assessment: dict[str, Any] = {}
        self._store: Store = Store(hass, STORE_VERSION, f"{DOMAIN}.worker.{entry_id}")
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._ids = itertools.count(1)
        self._pending: dict[int, asyncio.Future] = {}
        self._handlers: dict[tuple[str, str], Callable[[dict[str, Any]], None]] = {}
        self._lost: dict[str, Callable[[], None]] = {}
        self._task: asyncio.Task | None = None
        self._connected = asyncio.Event()
        self._stopping = False

    @property
    def connected(self) -> bool:
        return self._ws is not None and not self._ws.closed and self._connected.is_set()

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"}

    async def async_start(self) -> None:
        self.assessment = await self._store.async_load() or {}
        self._task = self.hass.async_create_background_task(self._run(), f"esphome_media_relay worker {self.host}")

    async def async_stop(self) -> None:
        self._stopping = True
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        if self._ws is not None:
            await self._ws.close()
        self._went_away()

    async def _run(self) -> None:
        session = async_get_clientsession(self.hass)
        failures = 0
        while not self._stopping:
            try:
                async with session.ws_connect(
                    self.base + WS_PATH, headers=self._headers(), heartbeat=20, max_msg_size=0
                ) as ws:
                    self._ws = ws
                    reader = asyncio.create_task(self._read(ws))
                    try:
                        self.info = await self._request_on(ws, OP_HELLO, {})
                        if self.info.get("protocol") != PROTOCOL:
                            _LOGGER.warning("Worker %s speaks another protocol: update it", self.host)
                        self._connected.set()
                        failures = 0
                        if not self.assessment.get("panels"):
                            self.hass.async_create_task(self._first_assessment())
                        else:
                            self.relay.worker_ready()
                        _LOGGER.info(
                            "Worker %s connected (Chromium: %s, ffmpeg: %s)",
                            self.host,
                            "yes" if self.info.get("chromium") else "no",
                            "yes" if self.info.get("ffmpeg") else "no",
                        )
                        await reader
                    finally:
                        reader.cancel()
            except (aiohttp.ClientError, OSError, TimeoutError, RelayError) as err:
                if failures == 0:
                    _LOGGER.warning("Worker %s not reached: %s (everything plays here meanwhile)", self.host, err)
            self._connected.clear()
            self._ws = None
            self._went_away()
            failures += 1
            await asyncio.sleep(RECONNECT_S[min(failures - 1, len(RECONNECT_S) - 1)])

    async def _first_assessment(self) -> None:
        try:
            await self.async_assess(self.relay)
        except (RelayError, OSError, TimeoutError, aiohttp.ClientError) as err:
            _LOGGER.warning("Measuring for worker %s: %s", self.host, err)

    async def _read(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        async for msg in ws:
            if msg.type != aiohttp.WSMsgType.TEXT:
                continue
            data = msg.json()
            if (msg_id := data.get("id")) is not None:
                if (future := self._pending.pop(msg_id, None)) is not None and not future.done():
                    future.set_result(data)
                continue
            event = str(data.get("event"))
            key = str(data.get("sid") or data.get("panel_id") or "")
            if (handler := self._handlers.get((event, key))) is not None:
                handler(data)

    def _went_away(self) -> None:
        for future in self._pending.values():
            if not future.done():
                future.set_exception(RelayError(f"Worker {self.host} went away"))
        self._pending.clear()
        lost, self._lost = self._lost, {}
        for callback in lost.values():
            callback()

    async def _request_on(
        self, ws: aiohttp.ClientWebSocketResponse, op: str, data: dict[str, Any], timeout: float = REQUEST_TIMEOUT_S
    ) -> dict[str, Any]:
        msg_id = next(self._ids)
        future = asyncio.get_running_loop().create_future()
        self._pending[msg_id] = future
        await ws.send_json({"id": msg_id, "op": op, **data})
        try:
            reply = await asyncio.wait_for(future, timeout)
        finally:
            self._pending.pop(msg_id, None)
        if not reply.get("ok"):
            raise RelayError(f"Worker {self.host}: {reply.get('error')}")
        return reply

    async def request(self, op: str, timeout: float = REQUEST_TIMEOUT_S, **data: Any) -> dict[str, Any]:
        ws = self._ws
        if ws is None or ws.closed or not self._connected.is_set():
            raise RelayError(f"Worker {self.host} is not connected")
        return await self._request_on(ws, op, data, timeout)

    def on(self, event: str, key: str, handler: Callable[[dict[str, Any]], None] | None) -> None:
        if handler is None:
            self._handlers.pop((event, key), None)
        else:
            self._handlers[(event, key)] = handler

    def on_lost(self, key: str, callback: Callable[[], None] | None) -> None:
        """callback: the worker went away, with what it had of `key` (a session, a dashboard)."""
        if callback is None:
            self._lost.pop(key, None)
        else:
            self._lost[key] = callback

    # --- measurements, and what they decide ----------------------------------------------

    async def async_sink(self) -> float:
        """The network from here to the worker, Mbit/s."""
        session = async_get_clientsession(self.hass)
        loop = asyncio.get_running_loop()
        chunk = bytes(SINK_CHUNK)

        async def body() -> AsyncIterator[bytes]:
            end = loop.time() + SINK_S
            while loop.time() < end:
                yield chunk

        start = loop.time()
        async with session.post(
            self.base + SINK_PATH, data=body(), headers=self._headers(), timeout=aiohttp.ClientTimeout(total=30)
        ) as response:
            result = await response.json()
        seconds = max(float(result.get("seconds") or 0), loop.time() - start, 0.001)
        return round(int(result.get("bytes", 0)) * 8 / 1e6 / seconds, 2)

    async def async_assess(self, relay: Relay) -> dict[str, Any]:
        """Measure everything Auto decides on: here and on the worker, to each panel not in use."""
        if not self.connected:
            raise RelayError(f"Worker {self.host} is not connected")
        local_ffmpeg = get_ffmpeg_manager(self.hass).binary
        relay_worker, worker_encode, local_encode = await asyncio.gather(
            self.async_sink(),
            self.request(OP_PROBE_ENCODE, PROBE_TIMEOUT_S),
            async_probe_encode(local_ffmpeg),
        )
        panels = dict(self.assessment.get("panels", {}))
        for panel in list(relay.panels.values()):
            async with relay.measuring(panel) as free:
                if not free:
                    continue
                try:
                    here = await async_probe_panel(panel)
                    there = await self.request(OP_PROBE_PANEL, PROBE_TIMEOUT_S, panel=PanelRef.of(panel).as_dict())
                except (RelayError, OSError, TimeoutError) as err:
                    _LOGGER.warning("Measuring %s for the worker: %s", panel.name, err)
                    continue
                panels[panel.id] = {
                    "name": panel.name,
                    "relay_mbit": here["mbit"],
                    "relay_echo_ms": here["echo_ms"],
                    "worker_mbit": there["mbit"],
                    "worker_echo_ms": there["echo_ms"],
                }
        self.assessment = {
            "time": dt_util.utcnow().isoformat(timespec="seconds"),
            "relay_worker_mbit": relay_worker,
            "worker_encode": worker_encode.get("speed", 0.0),
            "local_encode": local_encode,
            "chromium": bool(self.info.get("chromium")),
            "ffmpeg": bool(self.info.get("ffmpeg")),
            "panels": panels,
        }
        await self._store.async_save(self.assessment)
        if self.rejected():
            _LOGGER.warning("Worker %s takes nothing over: %s", self.host, self.summary())
        relay.worker_ready()
        return self.assessment

    def verdict(self, task: str, panel_id: str) -> tuple[bool, str]:
        """Whether Auto gives the task on this panel to the worker, and why."""
        a = self.assessment
        p = a.get("panels", {}).get(panel_id)
        if p is None:
            return False, "not measured"
        if task == TASK_DASHBOARD:
            if not a.get("chromium"):
                return False, "no Chromium on the worker"
            needed = max(MIN_DASHBOARD_MBIT, DASHBOARD_SHARE * (p.get("relay_mbit") or 0))
            ok = (p.get("worker_mbit") or 0) >= needed
            return ok, f"{p.get('worker_mbit')} Mbit/s to the panel (needs {needed:.1f})"
        if not a.get("ffmpeg"):
            return False, "no ffmpeg on the worker"
        if task == TASK_VIDEO:
            needed = max(MIN_ENCODE_SPEED, ENCODE_GAIN * (a.get("local_encode") or 0))
            speed = a.get("worker_encode") or 0
            mbit = p.get("worker_mbit") or 0
            ok = speed >= needed and mbit >= MIN_VIDEO_MBIT
            return (
                ok,
                f"encodes {speed}x real time (needs {needed:.1f}), {mbit} Mbit/s to the panel (needs {MIN_VIDEO_MBIT:.0f})",
            )
        mbit = p.get("worker_mbit") or 0
        return mbit >= MIN_AUDIO_MBIT, f"{mbit} Mbit/s to the panel (needs {MIN_AUDIO_MBIT:.0f})"

    def rejected(self) -> bool:
        """Auto for every task, and none of them better on the worker for any panel."""
        panels = self.assessment.get("panels", {})
        if any(mode != MODE_AUTO for mode in self.modes.values()) or not panels:
            return False
        return not any(self.verdict(task, panel_id)[0] for task in TASKS for panel_id in panels)

    def wants(self, task: str, panel: Panel) -> bool:
        """Whether the task on this panel goes to the worker now."""
        mode = self.modes.get(task, DEFAULT_MODES[task])
        if mode == MODE_LOCAL or not self.connected:
            return False
        if mode == MODE_WORKER:
            return bool(self.info.get("chromium" if task == TASK_DASHBOARD else "ffmpeg"))
        return self.verdict(task, panel.id)[0]

    def feed_ok(self) -> bool:
        return (self.assessment.get("relay_worker_mbit") or 0) >= MIN_FEED_MBIT

    def summary(self) -> str:
        a = self.assessment
        if not a:
            return "Not measured yet."
        lines = [
            f"Measured {a.get('time', '?')}: relay to worker {a.get('relay_worker_mbit')} Mbit/s; "
            f"encoding {a.get('worker_encode')}x real time on the worker, {a.get('local_encode')}x here; "
            f"Chromium {'yes' if a.get('chromium') else 'no'}, ffmpeg {'yes' if a.get('ffmpeg') else 'no'} on the worker."
        ]
        for panel_id, p in a.get("panels", {}).items():
            lines.append(
                f"{p.get('name', panel_id)}: here {p.get('relay_mbit')} Mbit/s ({p.get('relay_echo_ms')} ms), "
                f"worker {p.get('worker_mbit')} Mbit/s ({p.get('worker_echo_ms')} ms)"
            )
            for task in TASKS:
                ok, why = self.verdict(task, panel_id)
                lines.append(f"  {task}: {'worker' if ok else 'here'} -- {why}")
        if self.rejected():
            lines.append("Rejected: the worker is no better at anything here.")
        return "\n".join(lines)

    def audio_url(self, path: str) -> str:
        return self.base + path


class WorkerDashboard:
    """The panel's dashboard on the worker -- the relay's Dashboard's interface for it."""

    def __init__(
        self,
        hass: HomeAssistant,
        worker: WorkerClient,
        panel: Panel,
        on_close: Callable[[], None],
        on_lost: Callable[[], None],
    ) -> None:
        """on_close: held closed on the panel. on_lost: the worker went away while it showed."""
        self._hass = hass
        self._worker = worker
        self.panel = panel
        self._on_close = on_close
        self._on_lost = on_lost
        self.settings = DashboardSettings(hass, panel)
        self.settings.on_scheme = self._scheme_changed
        self._attached = False
        self._lock = asyncio.Lock()
        worker.on(EV_DASHBOARD_CLOSE, panel.id, lambda _data: on_close())
        worker.on(EV_DASHBOARD_ENDED, panel.id, self._ended)

    def _ended(self, _data: dict[str, Any]) -> None:
        self._attached = False

    def _scheme_changed(self) -> None:
        self._hass.async_create_task(self._send_settings())

    async def _send_settings(self) -> None:
        with contextlib.suppress(RelayError):
            await self._worker.request(OP_DASHBOARD_SETTINGS, panel_id=self.panel.id, settings=self.settings.as_dict())

    async def attach(self) -> bool:
        async with self._lock:
            if self._attached:
                return True
            self.settings.follow()
            reply = await self._worker.request(
                OP_DASHBOARD_ATTACH,
                PROBE_TIMEOUT_S,
                panel=PanelRef.of(self.panel).as_dict(),
                settings=self.settings.as_dict(),
            )
            self._attached = bool(reply.get("shown"))
            self._worker.on_lost(f"dashboard:{self.panel.id}", self._lost)
            return self._attached

    def _lost(self) -> None:
        was = self._attached
        self._attached = False
        if was:
            self._on_lost()

    async def detach(self) -> None:
        async with self._lock:
            self._attached = False
            with contextlib.suppress(RelayError):
                await self._worker.request(OP_DASHBOARD_DETACH, panel_id=self.panel.id)

    async def close(self) -> None:
        async with self._lock:
            self._attached = False
            self.settings.unfollow()
            self._worker.on(EV_DASHBOARD_CLOSE, self.panel.id, None)
            self._worker.on(EV_DASHBOARD_ENDED, self.panel.id, None)
            self._worker.on_lost(f"dashboard:{self.panel.id}", None)
            with contextlib.suppress(RelayError):
                await self._worker.request(OP_DASHBOARD_CLOSE, panel_id=self.panel.id)


class WorkerSession:
    """A picture source on a panel through the worker -- the relay's RelaySession's interface."""

    def __init__(
        self,
        relay: Relay,
        worker: WorkerClient,
        panel: Panel,
        playable: Playable,
        now: NowPlaying,
        offset: float,
    ) -> None:
        from .relay import avi_job  # noqa: PLC0415 -- relay.py imports this module

        self._relay = relay
        self._worker = worker
        self.panel = panel
        self.playable = playable
        self.now = now
        self._offset = offset
        self._job = avi_job(panel, playable, offset)
        self.sid = secrets.token_hex(8)
        self.finished = False
        self.stopped_on_panel = False
        self.peer: str | None = None
        self.played_to_end: bool | None = None
        self.picture = Picture(0, 0, 0)
        self._feed_task: asyncio.Task | None = None
        self._feed_proc: asyncio.subprocess.Process | None = None
        self._closing = False

    async def start(self) -> None:
        worker = self._worker
        fed = not (await worker.request(OP_PROBE_URL, url=self.playable.url)).get("reachable")
        if fed and not worker.feed_ok():
            raise RelayError(
                f"The worker cannot open {self.playable.title}, and the network to it is too slow to feed it"
            )
        job = dict(vars(self._job))
        if fed:
            job.update(url=FEED, offset=0.0)
        for event, handler in (
            (EV_SESSION_STARTED, self._started),
            (EV_SESSION_DURATION, self._duration),
            (EV_SESSION_PICTURE, self._picture_changed),
            (EV_SESSION_SEEK, self._seek),
            (EV_SESSION_ENDED, self._ended),
        ):
            worker.on(event, self.sid, handler)
        worker.on_lost(f"session:{self.sid}", self._lost)
        try:
            if fed:
                self._feed_task = self._relay.hass.async_create_background_task(
                    self._feed(), f"esphome_media_relay feed {self.sid}"
                )
            reply = await worker.request(
                OP_SESSION_START, PROBE_TIMEOUT_S, sid=self.sid, panel=PanelRef.of(self.panel).as_dict(), job=job
            )
        except BaseException:
            await self._stop_feed()
            self._forget()
            raise
        self.peer = reply.get("peer")
        self.picture = Picture(*reply.get("picture", (0, 0, 0)))
        _LOGGER.info(
            "Playing %s on %s through worker %s%s",
            self.playable.title,
            self.panel.name,
            worker.host,
            " (fed from here)" if fed else "",
        )

    async def _feed(self) -> None:
        """The source as it is, read here and posted to the worker in real time."""
        ffmpeg = get_ffmpeg_manager(self._relay.hass).binary
        self._feed_proc = await asyncio.create_subprocess_exec(
            *feed_args(ffmpeg, self.playable.url, self.playable.live, self._offset),
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        stdout = self._feed_proc.stdout

        async def body() -> AsyncIterator[bytes]:
            while data := await stdout.read(FEED_READ):
                yield data

        session = async_get_clientsession(self._relay.hass)
        try:
            async with session.post(
                self._worker.base + FEED_PATH + self.sid,
                data=body(),
                headers=self._worker._headers(),  # noqa: SLF001
                timeout=aiohttp.ClientTimeout(total=None, sock_connect=10),
            ) as response:
                await response.read()
        except (aiohttp.ClientError, OSError) as err:
            if not self._closing:
                _LOGGER.warning("Feeding %s to the worker: %s", self.playable.title, err)

    async def _stop_feed(self) -> None:
        if self._feed_task is not None:
            self._feed_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._feed_task
        if self._feed_proc is not None and self._feed_proc.returncode is None:
            self._feed_proc.kill()
            with contextlib.suppress(Exception):
                await self._feed_proc.communicate()

    def _started(self, _data: dict[str, Any]) -> None:
        self.now.run(True)
        async_dispatcher_send(self._relay.hass, SIGNAL_SESSION, self.panel.id)

    def _duration(self, data: dict[str, Any]) -> None:
        if self.now.duration is None and data.get("seconds"):
            self.now.duration = float(data["seconds"])
            async_dispatcher_send(self._relay.hass, SIGNAL_SESSION, self.panel.id)

    def _picture_changed(self, _data: dict[str, Any]) -> None:
        if not self._closing:
            self._relay.hass.async_create_task(self._relay.async_replay(self))

    def _seek(self, data: dict[str, Any]) -> None:
        if not self._closing:
            self._relay.hass.async_create_task(self._relay.async_panel_seek(self, float(data.get("seconds") or 0.0)))

    def _ended(self, data: dict[str, Any]) -> None:
        self.finished = bool(data.get("finished"))
        self.stopped_on_panel = bool(data.get("stopped_on_panel"))
        self.played_to_end = data.get("played_to_end")
        self.peer = data.get("peer") or self.peer
        self._end()

    def _lost(self) -> None:
        _LOGGER.warning("%s on %s: the worker went away", self.playable.title, self.panel.name)
        self._end()

    def _end(self) -> None:
        if not self._closing:
            self._closing = True
            self._relay.hass.async_create_task(self._relay.async_session_ended(self))

    def _forget(self) -> None:
        for event in (EV_SESSION_STARTED, EV_SESSION_DURATION, EV_SESSION_PICTURE, EV_SESSION_SEEK, EV_SESSION_ENDED):
            self._worker.on(event, self.sid, None)
        self._worker.on_lost(f"session:{self.sid}", None)

    async def stop(self) -> None:
        self._closing = True
        self._forget()
        with contextlib.suppress(RelayError):
            await self._worker.request(OP_SESSION_STOP, sid=self.sid)
        await self._stop_feed()


async def async_worker_audio(
    worker: WorkerClient,
    panel: Panel,
    url: str,
    media_format: str,
    rate: int,
    channels: int,
    width: int,
    offset: float,
    on_duration: Callable[[float], None],
) -> str | None:
    """The URL of the sound converted on the worker for the panel's audio player; None when the
    worker cannot open the source itself (it plays here then)."""
    if not (await worker.request(OP_PROBE_URL, url=url)).get("reachable"):
        return None
    worker.on(EV_AUDIO_DURATION, panel.id, lambda data: on_duration(float(data.get("seconds") or 0)))
    reply = await worker.request(
        OP_AUDIO_CREATE,
        panel_id=panel.id,
        url=url,
        format=media_format,
        rate=rate,
        channels=channels,
        width=width,
        offset=offset,
    )
    return worker.audio_url(str(reply["path"]))


async def async_worker_audio_drop(worker: WorkerClient, panel: Panel) -> None:
    worker.on(EV_AUDIO_DURATION, panel.id, None)
    with contextlib.suppress(RelayError):
        await worker.request(OP_AUDIO_DROP, panel_id=panel.id)
