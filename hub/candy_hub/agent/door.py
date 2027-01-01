"""Who gets in at /mcp. Light on purpose: MCP itself takes a second or two to load, so that waits for the first agent."""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import AsyncIterator

from starlette.concurrency import run_in_threadpool
from starlette.requests import Request
from starlette.responses import Response

from ..access import Access
from .tools import Agents


class Door:
    """Lets in only connected agents, by their key. Anything a web page sends is refused, whatever key it has."""

    def __init__(self, agents: Agents, access: Access):
        self._agents = agents
        self._access = access
        self._lock = asyncio.Lock()
        self._closing = asyncio.Event()
        self._running: asyncio.Task | None = None
        self._inside = None

    async def _open(self) -> None:
        async with self._lock:
            if self._inside is None:
                opened = asyncio.get_running_loop().create_future()
                self._running = asyncio.create_task(self._serve(opened))
                self._inside = await opened

    async def _serve(self, opened: asyncio.Future) -> None:
        """One task starts and ends it, as the MCP package wants."""
        try:
            sessions, inside = await run_in_threadpool(self._load)
            async with sessions.run():
                opened.set_result(inside)
                await self._closing.wait()
        except Exception as error:
            if opened.done():
                raise
            opened.set_exception(error)

    def _load(self):
        from . import mcp

        return mcp.build(self._agents)

    @contextlib.asynccontextmanager
    async def lifespan(self, app: object) -> AsyncIterator[None]:
        try:
            yield
        finally:
            self._closing.set()
            if self._running:
                await self._running

    async def __call__(self, scope, receive, send) -> None:
        request = Request(scope)
        if "origin" in request.headers:
            await Response("Not from a web page.", 403)(scope, receive, send)
        elif (who := self._access.agent_of(request)) is None:
            await Response("This agent is not connected. Connect it in Candy Snatcher, under Settings.", 401)(scope, receive, send)
        else:
            if self._inside is None:
                await self._open()
            await self._inside({**scope, "candy_agent": who}, receive, send)
