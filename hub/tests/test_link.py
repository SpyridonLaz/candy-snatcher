"""link.py: the open line to the extension at /ext/link."""

import asyncio
import threading
import time
import types

import pytest
from starlette.applications import Starlette
from starlette.routing import WebSocketRoute
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from candy_hub import config, link as module
from candy_hub.access import Access
from candy_hub.link import Link

ORIGIN = {"origin": "chrome-extension://abcdefgh"}


@pytest.fixture
def access(library, monkeypatch):
    monkeypatch.setattr(config, "PORT", 8765)
    return Access(library)


@pytest.fixture
def link(library, access):
    return Link(library, access)


@pytest.fixture
def ended():
    """One entry per line the server is done with; a real server then closes the connection."""
    return []


@pytest.fixture
def client(link, ended):
    async def serve(socket):
        await link.serve(socket)
        ended.append(True)

    with TestClient(Starlette(routes=[WebSocketRoute("/ext/link", serve)]), base_url="http://127.0.0.1:8765") as one:
        yield one


def pair(access, name="Chrome"):
    return access.redeem(access.new_code()["code"], name)


def open_line(client, headers=ORIGIN):
    return client.websocket_connect("ws://127.0.0.1:8765/ext/link", headers=headers)


def hello(socket, token, version="1.0"):
    socket.send_json({"token": token, "version": version})
    assert socket.receive_json() == {"do": "welcome"}


def until(condition):
    end = time.monotonic() + 5
    while not condition():
        assert time.monotonic() < end
        time.sleep(0.005)


def refused(socket):
    with pytest.raises(WebSocketDisconnect) as caught:
        socket.receive_text()
    return caught.value.code


@pytest.mark.parametrize("headers", [{}, {"origin": "https://example.com"}, {"origin": "http://127.0.0.1:8765"},
                                     {"origin": "moz-extension://x"}, ORIGIN | {"host": "evil.example:8765"}])
def test_only_an_extension_on_this_pc_is_accepted(client, link, headers):
    with pytest.raises(WebSocketDisconnect) as caught:
        with open_line(client, headers):
            pass
    assert caught.value.code == 1008 and link.connected() == []


@pytest.mark.parametrize("first", ['{"token": "wrong"}', '{}', '[]', '"x"', '{"token": null}', '{"token": 5}'])
def test_a_line_without_a_valid_token_is_closed(client, link, first):
    with open_line(client) as socket:
        socket.send_text(first)
        assert refused(socket) == 4401
    assert link.connected() == []


@pytest.mark.parametrize("first", ["not json", '{"token": "' + "a" * 5000 + '"}'])
def test_a_broken_hello_ends_the_line(client, link, ended, first):
    with open_line(client) as socket:
        socket.send_text(first)
        until(lambda: ended)
    assert link.connected() == []


def test_a_silent_line_is_dropped_after_five_seconds(client, link, ended, monkeypatch):
    waited = []

    def wait_for(what, seconds):
        waited.append(seconds)
        return asyncio.wait_for(what, 0.05)

    monkeypatch.setattr(module, "asyncio", types.SimpleNamespace(
        wait_for=wait_for, TimeoutError=asyncio.TimeoutError, get_running_loop=asyncio.get_running_loop))
    with open_line(client):
        until(lambda: ended)
    assert waited == [5] and link.connected() == []


def test_a_paired_browser_is_connected_until_it_leaves(client, link, access, library):
    token = pair(access)
    with open_line(client) as socket:
        hello(socket, token)
        assert link.connected() == [library.clients()[0]["id"]]
        socket.send_text("{}")
        assert socket.receive_json() == {"do": "here"}
    until(lambda: link.connected() == [])
    assert link.send("check") is False


def test_a_line_that_sends_too_much_is_cleaned_up(client, link, access):
    with open_line(client) as socket:
        hello(socket, pair(access))
        socket.send_text("x" * 5000)
        until(lambda: link.connected() == [])


@pytest.mark.parametrize("newest, has, asked", [("2.0", "1.0", True), ("2.0", "2.0", False), ("", "1.0", False),
                                                ("2.0", None, True)])
def test_an_older_extension_is_told_to_update(client, link, access, newest, has, asked):
    link.newest_version = lambda: newest
    with open_line(client) as socket:
        hello(socket, pair(access), has)
        socket.send_text("{}")
        if asked:
            assert socket.receive_json() == {"do": "update", "version": "2.0"}
        assert socket.receive_json() == {"do": "here"}


def test_send_without_a_browser_is_false(link):
    assert link.send("check") is False


def test_send_refuses_an_unknown_command(link):
    with pytest.raises(AssertionError):
        link.send("format")


def test_send_reaches_the_browser_from_another_thread(client, link, access):
    with open_line(client) as socket:
        hello(socket, pair(access))
        results = []
        thread = threading.Thread(target=lambda: results.append(link.send("login", site="example.com")))
        thread.start()
        thread.join(5)
        assert results == [True]
        assert socket.receive_json() == {"do": "login", "site": "example.com"}


def heard(socket):
    """What arrived before the answer to a ping."""
    socket.send_text("{}")
    found = []
    while (message := socket.receive_json()) != {"do": "here"}:
        found.append(message["do"])
    return found


def test_send_prefers_the_browser_that_brought_items_else_the_newest(client, link, access, library):
    first, second = pair(access), pair(access, "Edge")
    with open_line(client) as one, open_line(client) as two:
        hello(one, first)
        hello(two, second)
        assert link.send("check")
        assert heard(one) == [] and heard(two) == ["check"]
        library.set("last_client", str(library.clients()[0]["id"]))
        assert link.send("import")
        assert heard(one) == ["import"] and heard(two) == []


def test_send_never_reaches_a_browser_that_is_no_longer_paired(client, link, access, library):
    token = pair(access)
    with open_line(client) as socket:
        hello(socket, token)
        library.remove_client(library.clients()[0]["id"])
        assert link.send("check") is False
        assert heard(socket) == []


def test_a_second_line_of_one_browser_replaces_the_first(client, link, access):
    token = pair(access)
    with open_line(client) as old:
        hello(old, token)
        with open_line(client) as new:
            hello(new, token)
            old.close()
            time.sleep(0.1)
            assert len(link.connected()) == 1
            assert link.send("stop") and heard(new) == ["stop"]


@pytest.mark.filterwarnings("ignore::RuntimeWarning")
def test_send_is_false_when_the_lines_loop_is_gone(library, access, link):
    pair(access)
    loop = asyncio.new_event_loop()
    loop.close()
    link._open[library.clients()[0]["id"]] = (None, loop)
    assert link.send("check") is False
