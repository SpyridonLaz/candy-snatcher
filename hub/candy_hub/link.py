"""The open line to the browser extension, so the window can tell the browser what to do."""

from __future__ import annotations

import asyncio
import json
import logging
import threading
from collections.abc import Callable

from starlette.websockets import WebSocket, WebSocketDisconnect

from .access import Access
from .library import Library

log = logging.getLogger(__name__)

COMMANDS = ("check", "import", "stop", "login", "update", "pictures", "site")


class Link:
    def __init__(self, library: Library, access: Access):
        self._library = library
        self._access = access
        self._lock = threading.Lock()
        self._open: dict[int, tuple[WebSocket, asyncio.AbstractEventLoop]] = {}  # newest last
        self.newest_version: Callable[[], str] = lambda: ""  # of the extension we ship

    def connected(self) -> list[int]:
        with self._lock:
            return list(self._open)

    def send(self, command: str, **more) -> bool:
        """Safe from any thread. False when no browser is connected."""
        assert command in COMMANDS
        paired = {client["id"] for client in self._library.clients()}
        with self._lock:
            open_now = {client: line for client, line in self._open.items() if client in paired}
        if not open_now:
            return False
        last = int(self._library.get("last_client", "0"))  # the browser that brought items before
        socket, loop = open_now[last] if last in open_now else list(open_now.values())[-1]

        async def deliver() -> None:
            try:
                await socket.send_text(json.dumps({"do": command, **more}))
            except (RuntimeError, WebSocketDisconnect):
                pass  # just closed; it connects again by itself

        try:
            asyncio.run_coroutine_threadsafe(deliver(), loop)
        except RuntimeError:
            return False
        return True

    async def serve(self, socket: WebSocket) -> None:
        if not Access.host_ok(socket) or not socket.headers.get("origin", "").startswith("chrome-extension://"):
            await socket.close(1008)
            return
        await socket.accept()
        client = None
        try:
            hello = json.loads(await asyncio.wait_for(self._receive(socket), 5))
            client = self._access.client_of(hello.get("token")) if isinstance(hello, dict) else None
            if client is None:
                await socket.close(4401)
                return
            with self._lock:
                self._open.pop(client, None)
                self._open[client] = (socket, asyncio.get_running_loop())
            wanted = self.newest_version()
            await socket.send_text(json.dumps({"do": "welcome"}))
            if wanted and wanted != hello.get("version"):
                await socket.send_text(json.dumps({"do": "update", "version": wanted}))
            while True:
                await self._receive(socket)  # it only says that it is still there
                await socket.send_text('{"do":"here"}')
        except (WebSocketDisconnect, asyncio.TimeoutError, ValueError, KeyError, RuntimeError):
            pass
        finally:
            with self._lock:
                if client is not None and self._open.get(client, (None,))[0] is socket:
                    del self._open[client]

    @staticmethod
    async def _receive(socket: WebSocket) -> str:
        text = await socket.receive_text()
        if len(text) > 4096:
            raise ValueError("too long")
        return text
