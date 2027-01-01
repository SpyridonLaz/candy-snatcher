"""The door to /mcp: MCP is loaded once, for whoever comes first, and closed properly."""

import asyncio
import contextlib

import pytest

from candy_hub.agent.door import Door

AGENT = {"id": 1, "name": "Claude Code"}
SCOPE = {"type": "http", "method": "POST", "path": "/mcp", "headers": []}


class Access:
    def agent_of(self, request):
        return AGENT


class Sessions:
    def __init__(self):
        self.closed = False

    @contextlib.asynccontextmanager
    async def run(self):
        yield
        await asyncio.sleep(0.05)
        self.closed = True


@pytest.fixture
def door():
    return Door(agents=None, access=Access())


@pytest.fixture
def sessions():
    return Sessions()


def loads(door, monkeypatch, sessions):
    """Stands in for loading MCP and gives back how often it was loaded and who was let in."""
    loaded, let_in = [], []

    async def inside(scope, receive, send):
        let_in.append(scope["candy_agent"])

    def load():
        loaded.append(1)
        return sessions, inside

    monkeypatch.setattr(door, "_load", load)
    return loaded, let_in


def request(door):
    return asyncio.wait_for(door(dict(SCOPE), None, None), 5)


def test_requests_that_come_together_load_mcp_once(door, sessions, monkeypatch):
    loaded, let_in = loads(door, monkeypatch, sessions)

    async def main():
        async with door.lifespan(None):
            await asyncio.gather(*(request(door) for _ in range(5)))

    asyncio.run(main())
    assert loaded == [1] and let_in == [AGENT] * 5


def test_the_app_waits_until_mcp_has_closed(door, sessions, monkeypatch):
    loads(door, monkeypatch, sessions)

    async def main():
        async with door.lifespan(None):
            await request(door)
        return sessions.closed

    assert asyncio.run(main()) is True


def test_a_failure_to_load_mcp_is_the_requests_error(door, monkeypatch):
    def load():
        raise ImportError("no such package")

    monkeypatch.setattr(door, "_load", load)

    async def main():
        with pytest.raises(ImportError, match="no such package"):
            await request(door)

    asyncio.run(main())
