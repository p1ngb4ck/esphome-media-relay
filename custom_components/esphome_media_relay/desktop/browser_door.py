"""The way for the panel's own VNC client to its Browser's VNC server here (POST /desktop "vnc", panel_api.py).

The VNC server listens on 127.0.0.1 only. This opens a port for one connection, from the panel that asked, and passes it
on. The connection's end is the session's end, whichever side it comes from.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import contextlib
import logging
import socket
from typing import TYPE_CHECKING

from .browser_host import BrowserHost
from .caster import KIND_BROWSER
from .session import DesktopError

if TYPE_CHECKING:
    from ..relay import Panel

_LOGGER = logging.getLogger(__name__)

START_WAIT_S = 10
ACCEPT_TIMEOUT_S = 30
KEEPALIVE = {"TCP_KEEPIDLE": 30, "TCP_KEEPINTVL": 10, "TCP_KEEPCNT": 3}
READ_BYTES = 65536


_late: set[asyncio.Task] = set()


class BrowserStarting(DesktopError):
    """Not up within START_WAIT_S (installed first, the first time): it goes on, the panel asks again."""


class BrowserDoor:
    """One panel's connection to its Browser; the relay keeps it where it keeps a desktop."""

    kind = KIND_BROWSER

    def __init__(
        self,
        panel: Panel,
        address: str,
        host: BrowserHost,
        on_end: Callable[[BrowserDoor, str | None], None],
        on_late: Callable[[], None],
    ) -> None:
        """on_late: the Browser came up after start() had given up on it."""
        self.panel = panel
        self._address = address
        self._host = host
        self._on_end = on_end
        self._on_late = on_late
        self._target = 0
        self._server: asyncio.AbstractServer | None = None
        self._timer: asyncio.TimerHandle | None = None
        self._writers: list[asyncio.StreamWriter] = []
        self._taken = False
        self._ended = False
        self.port = 0
        self.password = ""

    async def start(self, size: tuple[int, int]) -> None:
        """The Browser running at this size, and a port the panel may connect to once."""
        up = asyncio.create_task(self._host.ensure(size))
        _late.add(up)
        up.add_done_callback(_late.discard)
        done, _ = await asyncio.wait({up}, timeout=START_WAIT_S)
        if not done:
            up.add_done_callback(self._up_late)
            raise BrowserStarting("The Browser still starts")
        _, self._target, self.password = up.result()
        server = await asyncio.start_server(self._client, host="0.0.0.0", port=0)
        if self._ended:
            server.close()
            raise DesktopError("The Browser was stopped while it started")
        self._server = server
        self.port = server.sockets[0].getsockname()[1]
        self._timer = asyncio.get_running_loop().call_later(ACCEPT_TIMEOUT_S, self._not_taken)

    def _up_late(self, up: asyncio.Task) -> None:
        if not up.cancelled() and (err := up.exception()) is not None:
            _LOGGER.warning("%s: no Browser: %s", self.panel.name, err)
        self._on_late()

    def _not_taken(self) -> None:
        if not self._taken:
            _LOGGER.warning("%s: its connection to the Browser did not come", self.panel.name)
            self._end(None)

    def _close_server(self) -> None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        if self._server is not None:
            self._server.close()
            self._server = None

    async def _client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        peer = writer.get_extra_info("peername")
        if self._taken or self._ended or peer is None or peer[0] != self._address:
            writer.close()
            return
        self._taken = True
        self._writers.append(writer)
        self._close_server()
        sock = writer.get_extra_info("socket")
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        for name, value in KEEPALIVE.items():
            if hasattr(socket, name):
                sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, name), value)
        try:
            server_reader, server_writer = await asyncio.open_connection("127.0.0.1", self._target)
        except OSError as err:
            _LOGGER.warning("%s: the Browser's VNC server is gone: %s", self.panel.name, err)
            self._end(str(err))
            return
        if self._ended:
            server_writer.close()
            return
        self._writers.append(server_writer)
        _LOGGER.info("%s: the Browser is on the panel", self.panel.name)
        ways = [
            asyncio.create_task(self._pass_on(reader, server_writer)),
            asyncio.create_task(self._pass_on(server_reader, writer)),
        ]
        await asyncio.wait(ways, return_when=asyncio.FIRST_COMPLETED)
        for way in ways:
            way.cancel()
        self._end(None)

    @staticmethod
    async def _pass_on(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        with contextlib.suppress(OSError):
            while data := await reader.read(READ_BYTES):
                writer.write(data)
                await writer.drain()

    async def stop(self) -> None:
        self._end(None)

    def _end(self, reason: str | None) -> None:
        if self._ended:
            return
        self._ended = True
        self._close_server()
        for writer in self._writers:
            writer.close()
        self._on_end(self, reason)
