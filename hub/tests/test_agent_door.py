"""/mcp over real HTTP: who gets in, and MCP itself from the request to the answer."""

import json
import sys

import pytest
from starlette.routing import Route
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from candy_hub import config
from candy_hub.web import create_app
from agent_helpers import failed, make_hub

pytestmark = pytest.mark.usefixtures("free_space")
BASE = "http://127.0.0.1:8765"
EXTENSION = "chrome-extension://abcdefgh"


@pytest.fixture
def hub(library, monkeypatch):
    monkeypatch.setattr(config, "PORT", 8765)
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    return make_hub(library)


@pytest.fixture
def app(hub):
    return create_app(hub.library, hub.worker, hub.access, link=hub.link, agents=hub.agents)


@pytest.fixture
def key(hub):
    return hub.access.new_agent("Claude Code")


@pytest.fixture
def client(app):
    with TestClient(app, base_url=BASE) as client:
        yield client


def headers(key, **more):
    return {"authorization": f"Bearer {key}", "accept": "application/json, text/event-stream"} | more


def rpc(client, key, method, **params):
    response = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, headers=headers(key))
    assert response.status_code == 200, response.text
    return response.json()["result"]


def call(client, key, tool, **arguments):
    result = rpc(client, key, "tools/call", name=tool, arguments=arguments)
    return result["isError"], result["content"][0]["text"]


def ping(client, key, **more):
    return client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=headers(key, **more)).status_code


def test_tools_are_listed_and_none_can_answer_a_request(client, key):
    names = {tool["name"] for tool in rpc(client, key, "tools/list")["tools"]}
    assert names == {"overview", "search_library", "item_details", "list_downloads", "show_in_window", "play_in_window",
                     "pause_downloads", "add_links", "retry_downloads", "skip_items", "bring_back_items", "check_request"}


def test_a_skip_over_mcp_waits_for_allow_and_can_be_checked(client, key, hub, library):
    item = failed(library, 10000)
    error, text = call(client, key, "skip_items", ids=[item])
    request = json.loads(text)["request"]
    assert not error and not library.item(item)["skipped"]
    hub.agents.answer(request, True)
    assert library.item(item)["skipped"]
    assert json.loads(call(client, key, "check_request", request=request)[1])["state"] == "done"


def test_a_reason_reaches_the_agent_and_the_log(client, key, library):
    error, text = call(client, key, "item_details", id=999)
    assert error and "There is no item with that id." in text
    assert library.agent_log(1)[0]["outcome"] == "failed"


def test_an_unexpected_error_does_not_reach_the_agent(client, key, hub, monkeypatch):
    def crash():
        raise RuntimeError(r"C:\Users\secret\library.db")

    monkeypatch.setattr(hub, "state", crash)
    error, text = call(client, key, "overview")
    assert error and "secret" not in text


@pytest.mark.parametrize("tool, arguments", [
    ("skip_items", {"ids": []}), ("skip_items", {"ids": list(range(501))}), ("add_links", {"links": ["a"] * 21}),
    ("search_library", {"start": -1}), ("list_downloads", {"status": "saved"}), ("no_such_tool", {})])
def test_arguments_outside_the_limits_are_refused(client, key, tool, arguments):
    response = client.post("/mcp", headers=headers(key), json={
        "jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}})
    answer = response.json()
    assert "error" in answer or answer["result"]["isError"]


@pytest.mark.parametrize("origin", [EXTENSION, "https://example.com", BASE, "null", ""])
def test_anything_from_a_web_page_is_refused_even_with_a_good_key(client, key, origin):
    assert ping(client, key, origin=origin) == 403


@pytest.mark.parametrize("host", ["evil.example:8765", "127.0.0.1:80", "localhost"])
def test_another_host_name_is_refused(client, key, host):
    assert ping(client, key, host=host) == 421


@pytest.mark.parametrize("authorization", ["", "Bearer", "Bearer wrong", "Basic abc"])
def test_without_a_key_nothing_gets_in(client, authorization):
    response = client.post("/mcp", json={}, headers={"authorization": authorization})
    assert response.status_code == 401


def test_an_extension_token_does_not_open_mcp(client, hub):
    token = hub.access.redeem(hub.access.new_code()["code"], "Chrome")
    assert ping(client, token) == 401


def test_an_agent_key_opens_no_extension_route(client, app, key):
    routes = [route for route in app.routes if isinstance(route, Route) and route.path.startswith("/ext/") and route.path != "/ext/pair"]
    assert len(routes) >= 8
    for route in routes:
        for method in route.methods - {"HEAD"}:
            for origin in ({"origin": EXTENSION}, {}):
                response = client.request(method, route.path, json={}, headers={"authorization": f"Bearer {key}"} | origin)
                assert response.status_code in (401, 403), (method, route.path, response.status_code)


def test_an_agent_key_cannot_open_the_extensions_line(client, key):
    with client.websocket_connect("ws://127.0.0.1:8765/ext/link", headers={"origin": EXTENSION, "host": "127.0.0.1:8765"}) as socket:
        socket.send_json({"token": key, "version": "1.0"})
        with pytest.raises(WebSocketDisconnect) as closed:
            socket.receive_json()
    assert closed.value.code == 4401


def test_a_disconnected_agent_is_out_at_once(client, key, hub, library):
    assert ping(client, key) == 200
    hub.agents.disconnect(library.agents()[0]["id"])
    assert ping(client, key) == 401


def test_the_app_stops_cleanly_when_no_agent_ever_came(app):
    with TestClient(app, base_url=BASE) as client:
        assert client.get("/mcp").status_code == 401


def test_without_agents_there_is_no_mcp(hub):
    app = create_app(hub.library, hub.worker, hub.access)
    assert TestClient(app, base_url=BASE).post("/mcp", json={}).status_code == 404


def test_mcp_is_not_loaded_before_the_first_agent(tmp_path):
    """In a program of its own: other tests have loaded it here already."""
    import subprocess
    from pathlib import Path

    code = "import sys; import candy_hub.web, candy_hub.service; print('candy_hub.agent.mcp' in sys.modules or 'mcp' in sys.modules)"
    out = subprocess.run([sys.executable, "-c", code], cwd=Path(__file__).parent.parent, capture_output=True, text=True,
                         timeout=60, check=True)
    assert out.stdout.strip() == "False"


def test_an_internal_value_error_does_not_reach_the_agent_or_the_log(client, key, hub, library, monkeypatch):
    """Only the reasons the hub writes itself are plain ValueErrors."""
    def broken(who):
        json.loads("TELLTALE not json")

    monkeypatch.setattr(hub.agents, "overview", broken)
    error, text = call(client, key, "overview")
    assert error and "TELLTALE" not in text and "line 1 column 1" not in text
    assert library.agent_log(10) == []
