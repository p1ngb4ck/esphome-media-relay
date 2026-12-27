"""ESPHome Media Relay's worker: Chromium (the panels' dashboards) and ffmpeg (their pictures and, where wanted,
their audio player's sound) on another machine, sending straight to the panels. The relay in Home
Assistant stays in charge (protocol.py): it says what to show and play, and hears how it went.

    python -m relay_core.worker --token SECRET [--port 8765] [--data-dir ~/.media_relay_worker]

Run from the folder that holds relay_core (the relay's custom_components/esphome_media_relay, or the worker's
image); MEDIA_RELAY_WORKER_TOKEN may stand in for --token.
"""

from __future__ import annotations

import argparse
import asyncio
from collections.abc import Awaitable, Callable
import contextlib
from functools import partial
import hmac
import json
import logging
import os
import secrets
import shutil
from typing import Any
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web

from .audioconv import async_serve, audio_args
from .avi import FEED, AviJob, AviSender
from .browser import ALPINE_RELEASE, BrowserPool, _glibc_chromium
from .link import RelayError
from .page import DEFAULT_HOLD_S, HOLD_KEY, PageCaster
from .probe import async_probe_encode, async_probe_panel
from .protocol import (
    AUDIO_PATH,
    DEFAULT_PORT,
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
from .urls import is_playable_url, web_origin

_LOGGER = logging.getLogger("media_relay_worker")

VERSION = "1.0.0"
PLACEHOLDER_TOKEN = "change-me"
FEED_WAIT_S = 15  # a relayed source's bytes come this soon after its session started
URL_CHECK_S = 2.0
ENDED_KEEP_S = 30  # an ended session the relay did not stop goes by itself then
DIRECT_SCHEMES = {"http": 80, "https": 443, "rtsp": 554, "rtsps": 322, "rtmp": 1935, "rtmps": 443, "srt": 0}


async def _run(func: Callable[..., Any], *args: Any) -> Any:
    return await asyncio.get_running_loop().run_in_executor(None, func, *args)


class DeferredFeed:
    """What the relay POSTs to /feed/<sid>: ffmpeg's standard input, once it arrives."""

    def __init__(self) -> None:
        self._source: Any = None
        self._ready = asyncio.Event()
        self.done = asyncio.Event()

    def attach(self, content: Any) -> None:
        self._source = content
        self._ready.set()

    async def read(self, size: int) -> bytes:
        if not self._ready.is_set():
            try:
                await asyncio.wait_for(self._ready.wait(), FEED_WAIT_S)
            except TimeoutError as err:
                raise ConnectionError("The relay sent no source") from err
        if self.done.is_set():
            return b""
        data = await self._source.read(size)
        if not data:
            self.done.set()
        return data

    def close(self) -> None:
        self.done.set()
        self._ready.set()


class WorkerPage(PageCaster):
    """A panel's dashboard, with what the relay says of it."""

    def __init__(self, worker: Worker, panel: PanelRef, settings: dict[str, Any]) -> None:
        super().__init__(worker.pool, panel, partial(worker.event, EV_DASHBOARD_CLOSE, panel_id=panel.id))
        self._worker = worker
        self.settings: dict[str, Any] = {}
        self.update(settings)

    def update(self, settings: dict[str, Any]) -> bool:
        """True: the page's scheme changed."""
        scheme = self.settings.get("scheme")
        self.settings = {**self.settings, **settings}
        self.max_quality = int(self.settings.get("quality", 90))
        self.max_fps = int(self.settings.get("fps", 0))
        return scheme != self.settings.get("scheme")

    def url(self) -> str:
        url = str(self.settings.get("url", ""))
        if not web_origin(url):
            raise RelayError("The dashboard is no http(s) address")
        return url

    def token(self, url: str) -> str:
        same = web_origin(url) == web_origin(str(self.settings.get("url", "")))
        return str(self.settings.get("token", "")) if same else ""

    def scheme(self) -> str:
        return str(self.settings.get("scheme", ""))

    def close_actions(self) -> tuple[int, ...]:
        return tuple(int(a) for a in self.settings.get("close_actions", []))

    def hold_s(self, kind: str) -> float:
        return float(self.settings.get("key_hold" if kind == HOLD_KEY else "touch_hold", DEFAULT_HOLD_S))

    def keep_s(self) -> float:
        return float(self.settings.get("keep", 0))

    def _ended(self, tapped: bool) -> None:
        if self._attached:
            self._worker.event(EV_DASHBOARD_ENDED, panel_id=self.panel.id)
        super()._ended(tapped)


class WorkerSession:
    """A panel's pictures from a source, here."""

    def __init__(self, worker: Worker, sid: str, panel: PanelRef, job: AviJob) -> None:
        self.sid = sid
        self._worker = worker
        self.feed = DeferredFeed() if job.url == FEED else None
        self.sender = AviSender(
            worker.ffmpeg,
            panel,
            job,
            self._end,
            on_started=partial(worker.event, EV_SESSION_STARTED, sid=sid),
            on_duration=lambda seconds: worker.event(EV_SESSION_DURATION, sid=sid, seconds=seconds),
            on_picture=partial(worker.event, EV_SESSION_PICTURE, sid=sid),
            feed=self.feed,
            on_seek=lambda seconds: worker.event(EV_SESSION_SEEK, sid=sid, seconds=seconds),
        )
        self._cleanup: asyncio.TimerHandle | None = None

    def _end(self) -> None:
        sender = self.sender
        self._worker.event(
            EV_SESSION_ENDED,
            sid=self.sid,
            finished=sender.finished,
            stopped_on_panel=sender.stopped_on_panel,
            played_to_end=sender.played_to_end,
            peer=sender.peer,
        )
        self._cleanup = asyncio.get_running_loop().call_later(
            ENDED_KEEP_S, lambda: self._worker.spawn(self._worker.stop_session(self.sid))
        )

    async def stop(self) -> None:
        if self._cleanup is not None:
            self._cleanup.cancel()
        if self.feed is not None:
            self.feed.close()
        await self.sender.stop()


class Worker:
    def __init__(self, token: str, data_dir: str, ffmpeg: str | None) -> None:
        self._token = token
        self.ffmpeg = ffmpeg or ""
        self.pool = BrowserPool(_run, data_dir)
        self.pages: dict[str, WorkerPage] = {}
        self.sessions: dict[str, WorkerSession] = {}
        self.audio: dict[str, dict[str, Any]] = {}
        self._audio_procs: dict[str, asyncio.subprocess.Process] = {}
        self._ws: web.WebSocketResponse | None = None
        self._send_lock = asyncio.Lock()
        self._tasks: set[asyncio.Task] = set()
        self._ops: dict[str, Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]] = {
            OP_HELLO: self._hello,
            OP_PROBE_PANEL: self._probe_panel,
            OP_PROBE_ENCODE: self._probe_encode,
            OP_PROBE_URL: self._probe_url,
            OP_DASHBOARD_ATTACH: self._dashboard_attach,
            OP_DASHBOARD_SETTINGS: self._dashboard_settings,
            OP_DASHBOARD_DETACH: self._dashboard_detach,
            OP_DASHBOARD_CLOSE: self._dashboard_close,
            OP_SESSION_START: self._session_start,
            OP_SESSION_STOP: self._session_stop,
            OP_AUDIO_CREATE: self._audio_create,
            OP_AUDIO_DROP: self._audio_drop,
        }

    def app(self) -> web.Application:
        app = web.Application(client_max_size=1024**2)
        app.router.add_get(WS_PATH, self._ws_handler)
        app.router.add_post(FEED_PATH + "{sid}", self._feed_handler)
        app.router.add_post(SINK_PATH, self._sink_handler)
        app.router.add_get(AUDIO_PATH + "{key}", self._audio_handler)
        app.on_shutdown.append(self._shutdown)
        return app

    def spawn(self, coro: Awaitable[Any]) -> None:
        task = asyncio.get_running_loop().create_task(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _authorized(self, request: web.Request) -> bool:
        given = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        return bool(self._token) and hmac.compare_digest(given.encode("utf-8", "replace"), self._token.encode())

    # --- the relay's websocket -------------------------------------------------------------

    async def _ws_handler(self, request: web.Request) -> web.StreamResponse:
        if not self._authorized(request):
            return web.Response(status=401)
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=0)
        await ws.prepare(request)
        if self._ws is not None and not self._ws.closed:
            await self._ws.close()  # one relay at a time: the newest
        self._ws = ws
        _LOGGER.info("Relay connected from %s", request.remote)
        try:
            async for msg in ws:
                if msg.type != WSMsgType.TEXT:
                    continue
                try:
                    message = json.loads(msg.data)
                except ValueError:
                    continue
                self.spawn(self._handle(message))
        finally:
            if self._ws is ws:
                self._ws = None
                _LOGGER.info("Relay gone: what it started here ends")
                await self._end_all()
        return ws

    async def _handle(self, message: dict[str, Any]) -> None:
        handler = self._ops.get(str(message.get("op")))
        reply: dict[str, Any] = {"id": message.get("id")}
        if handler is None:
            reply.update(ok=False, error=f"unknown op {message.get('op')}")
        else:
            try:
                reply.update(ok=True, **(await handler(message)))
            except (RelayError, OSError, TimeoutError, ValueError, KeyError) as err:
                reply.update(ok=False, error=str(err) or type(err).__name__)
            except Exception as err:  # noqa: BLE001 -- reported to the relay, which goes on locally
                _LOGGER.exception("%s failed", message.get("op"))
                reply.update(ok=False, error=str(err) or type(err).__name__)
        await self._send(reply)

    async def _send(self, message: dict[str, Any]) -> None:
        ws = self._ws
        if ws is None or ws.closed:
            return
        async with self._send_lock:
            with contextlib.suppress(ConnectionError, RuntimeError):
                await ws.send_json(message)

    def event(self, name: str, **data: Any) -> None:
        self.spawn(self._send({"event": name, **data}))

    async def _end_all(self) -> None:
        for sid in list(self.sessions):
            await self.stop_session(sid)
        for page in list(self.pages.values()):
            await page.close()
        self.pages.clear()
        for proc in self._audio_procs.values():
            if proc.returncode is None:
                proc.kill()
        self.audio.clear()

    async def _shutdown(self, _app: web.Application) -> None:
        await self._end_all()
        await self.pool.async_shutdown()

    # --- requests ---------------------------------------------------------------------------

    async def _hello(self, _message: dict[str, Any]) -> dict[str, Any]:
        chromium = os.path.exists(ALPINE_RELEASE) or await _run(_glibc_chromium) is not None
        return {"protocol": PROTOCOL, "version": VERSION, "ffmpeg": bool(self.ffmpeg), "chromium": chromium}

    async def _probe_panel(self, message: dict[str, Any]) -> dict[str, Any]:
        return await async_probe_panel(PanelRef.from_dict(message["panel"]), float(message.get("seconds", 4)))

    async def _probe_encode(self, message: dict[str, Any]) -> dict[str, Any]:
        if not self.ffmpeg:
            return {"speed": 0.0}
        return {"speed": await async_probe_encode(self.ffmpeg, float(message.get("seconds", 4)))}

    async def _probe_url(self, message: dict[str, Any]) -> dict[str, Any]:
        return {"reachable": await _reachable(str(message["url"]))}

    async def _dashboard_attach(self, message: dict[str, Any]) -> dict[str, Any]:
        panel = PanelRef.from_dict(message["panel"])
        page = self.pages.get(panel.id)
        if page is None:
            page = self.pages[panel.id] = WorkerPage(self, panel, message.get("settings", {}))
        else:
            page.panel = panel
            if page.update(message.get("settings", {})):
                page.scheme_changed()
        return {"shown": await page.attach()}

    async def _dashboard_settings(self, message: dict[str, Any]) -> dict[str, Any]:
        page = self.pages.get(str(message["panel_id"]))
        if page is not None and page.update(message.get("settings", {})):
            page.scheme_changed()
        return {}

    async def _dashboard_detach(self, message: dict[str, Any]) -> dict[str, Any]:
        if (page := self.pages.get(str(message["panel_id"]))) is not None:
            await page.detach()
        return {}

    async def _dashboard_close(self, message: dict[str, Any]) -> dict[str, Any]:
        if (page := self.pages.pop(str(message["panel_id"]), None)) is not None:
            await page.close()
        return {}

    async def _session_start(self, message: dict[str, Any]) -> dict[str, Any]:
        if not self.ffmpeg:
            raise RelayError("No ffmpeg on the worker")
        sid = str(message["sid"])
        await self.stop_session(sid)
        job = AviJob.from_dict(message["job"])
        if job.url != FEED and not is_playable_url(job.url):
            raise RelayError("The worker opens network addresses only")
        session = WorkerSession(self, sid, PanelRef.from_dict(message["panel"]), job)
        self.sessions[sid] = session
        try:
            await session.sender.start()
        except BaseException:
            self.sessions.pop(sid, None)
            await session.stop()
            raise
        picture = session.sender.picture
        return {"peer": session.sender.peer, "picture": [picture.width, picture.height, picture.turns]}

    async def _session_stop(self, message: dict[str, Any]) -> dict[str, Any]:
        await self.stop_session(str(message["sid"]))
        return {}

    async def stop_session(self, sid: str) -> None:
        if (session := self.sessions.pop(sid, None)) is not None:
            await session.stop()

    async def _audio_create(self, message: dict[str, Any]) -> dict[str, Any]:
        if not self.ffmpeg:
            raise RelayError("No ffmpeg on the worker")
        if not is_playable_url(str(message["url"])):
            raise RelayError("The worker opens network addresses only")
        panel_id = str(message["panel_id"])
        for key in [key for key, old in self.audio.items() if old["panel_id"] == panel_id]:
            del self.audio[key]
        key = secrets.token_hex(16)
        self.audio[key] = {**message, "panel_id": panel_id}
        return {"path": f"{AUDIO_PATH}{key}.{message['format']}"}

    async def _audio_drop(self, message: dict[str, Any]) -> dict[str, Any]:
        panel_id = str(message["panel_id"])
        for key in [key for key, old in self.audio.items() if old["panel_id"] == panel_id]:
            del self.audio[key]
        if (proc := self._audio_procs.pop(panel_id, None)) is not None and proc.returncode is None:
            proc.kill()
        return {}

    # --- data -------------------------------------------------------------------------------

    async def _feed_handler(self, request: web.Request) -> web.StreamResponse:
        if not self._authorized(request):
            return web.Response(status=401)
        session = self.sessions.get(request.match_info["sid"])
        if session is None or session.feed is None:
            return web.Response(status=404)
        session.feed.attach(request.content)
        await session.feed.done.wait()
        return web.Response(status=204)

    async def _sink_handler(self, request: web.Request) -> web.StreamResponse:
        if not self._authorized(request):
            return web.Response(status=401)
        loop = asyncio.get_running_loop()
        start = loop.time()
        received = 0
        while data := await request.content.read(65536):
            received += len(data)
        return web.json_response({"bytes": received, "seconds": loop.time() - start})

    async def _audio_handler(self, request: web.Request) -> web.StreamResponse:
        stream = self.audio.get(request.match_info["key"].partition(".")[0])
        if stream is None:
            return web.Response(status=404)
        panel_id = stream["panel_id"]

        def started(proc: asyncio.subprocess.Process) -> None:
            old = self._audio_procs.get(panel_id)
            if old is not None and old is not proc and old.returncode is None:
                old.kill()
            self._audio_procs[panel_id] = proc

        def ended(proc: asyncio.subprocess.Process) -> None:
            if self._audio_procs.get(panel_id) is proc:
                del self._audio_procs[panel_id]

        args = audio_args(
            self.ffmpeg,
            str(stream["url"]),
            str(stream["format"]),
            int(stream.get("rate", 0)),
            int(stream.get("channels", 0)),
            int(stream.get("width", 0)),
            float(stream.get("offset", 0)),
        )
        return await async_serve(
            request,
            args,
            str(stream["format"]),
            lambda seconds: self.event(EV_AUDIO_DURATION, panel_id=panel_id, seconds=seconds),
            started,
            ended,
            panel_id,
        )


async def _reachable(url: str) -> bool:
    """Whether ffmpeg here can open the source itself: its host answers on its port."""
    split = urlsplit(url)
    default = DIRECT_SCHEMES.get(split.scheme)
    if default is None or not split.hostname:
        return False
    port = split.port or default
    if not port:
        return False
    try:
        _, writer = await asyncio.wait_for(asyncio.open_connection(split.hostname, port), URL_CHECK_S)
    except (OSError, TimeoutError):
        return False
    writer.close()
    with contextlib.suppress(OSError):
        await writer.wait_closed()
    return True


def main() -> None:
    parser = argparse.ArgumentParser(description="ESPHome Media Relay's worker: Chromium and ffmpeg for the panels")
    parser.add_argument("--host", default="0.0.0.0")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--token", default=os.environ.get("MEDIA_RELAY_WORKER_TOKEN", ""))
    parser.add_argument("--data-dir", default=os.path.expanduser("~/.media_relay_worker"))
    parser.add_argument("--ffmpeg", default=shutil.which("ffmpeg"))
    parser.add_argument("--debug", action="store_true")
    args = parser.parse_args()
    logging.basicConfig(level=logging.DEBUG if args.debug else logging.INFO, format="%(asctime)s %(name)s %(message)s")
    args.token = args.token.strip()
    if args.token in ("", PLACEHOLDER_TOKEN):
        parser.error(
            "a token of your own is needed (--token or MEDIA_RELAY_WORKER_TOKEN): the relay's worker entry takes the same"
        )
    os.makedirs(args.data_dir, exist_ok=True)
    if not args.ffmpeg:
        _LOGGER.warning("No ffmpeg found: pictures and sound stay with the relay")
    worker = Worker(args.token, args.data_dir, args.ffmpeg)
    web.run_app(worker.app(), host=args.host, port=args.port, print=None)


if __name__ == "__main__":
    main()
