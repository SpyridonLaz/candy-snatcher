"""/mcp over real HTTP: who gets in, and MCP itself from the request to the answer."""

import json
import sys

import pytest
from starlette.routing import Route
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from candy_hub import config
from candy_hub.agent import approval, gemini
from candy_hub.web import create_app
from agent_helpers import NotingWindow, failed, make_hub
from helpers import finish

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
                     "pause_downloads", "add_links", "retry_downloads", "skip_items", "bring_back_items", "check_request",
                     "make_list", "rename_list", "add_to_list", "remove_from_list"}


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


# how long an answer can get, as the server sends it: every tool, with the most it takes
MOST = gemini.ROOM + 1000  # Gemini is handed a longer answer as the path of a file
LONG = 'Ω "Щ" \\ ' * 100
HUGE = 'ж"' * 10_000
LINK = "https://www.facebook.com/watch/?v=1&x=" + "ж" * 20_000


def gemini_key(hub):
    key, who = hub.access.lend("Gemini")
    who["room"] = gemini.ROOM
    return key


@pytest.fixture
def full(hub, library, archive, monkeypatch):
    """Many saved items, sites, lists and failed downloads, all with the longest texts."""
    monkeypatch.setattr(approval, "MOST_OPEN", 100)  # each tool is tried, and nobody answers the questions
    hub.agents.window = NotingWindow()
    video = archive / "v.mp4"
    video.write_bytes(b"x")
    long = [finish(library, str(10000 + n), title=f"{n} {LONG}", creator=LONG, path=video) for n in range(50)]
    short = [finish(library, str(20000 + n), title="a", path=video) for n in range(50)]
    for n in range(100):
        library.add_item(f"site{n}" + 'я"' * 100, "1", f"https://example.com/{n}", "a", True)
        library.finish(library.take_next()["id"], title="a", creator="", file_path=str(video), size=1, duration=1, sha256=f"site{n}")
    lists = [library.make_list(f'{n:03} ' + 'Щ"' * 28, long[:1]) for n in range(199)]
    failures = [failed(library, 30000 + n, title=LONG, reason=LONG) for n in range(60)]
    library.add_item("facebook", "40000", LINK, LONG, True)
    item = library.take_next()
    library.finish(item["id"], title=LONG, creator=LONG, file_path=str(video), size=1, duration=1, sha256="linked")
    hub.worker._hold_until, hub.worker._hold_reason = 2**40, LONG * 20
    return {"long": long, "short": short, "lists": lists, "failed": failures, "linked": item["id"]}


def calls(full):
    """(tool, arguments, whether it works)"""
    saved, bad = (full["long"] + full["short"] * 20)[:500], (full["failed"] * 20)[:500]
    first, fresh = full["lists"][0], full["lists"][1]
    return [
        ("overview", {}, True), ("overview", {"lists_start": 10}, True), ("overview", {"lists_start": 10**30}, True),
        ("search_library", {}, True), ("search_library", {"words": "Щ", "sort": "title"}, True),
        ("search_library", {"words": HUGE, "site": HUGE}, True), ("search_library", {"in_list": first}, True),
        ("item_details", {"id": full["long"][0], "with_link": True}, True), ("item_details", {"id": full["linked"], "with_link": True}, True),
        *[("list_downloads", {"status": status}, True) for status in ("waiting", "failed", "not a video", "skipped")],
        ("show_in_window", {"ids": saved, "heading": HUGE}, True), ("show_in_window", {"words": HUGE, "heading": HUGE}, False),
        ("play_in_window", {"id": full["long"][0]}, True),
        ("make_list", {"name": 'Ж"' * 30, "ids": full["long"][:5]}, True), ("make_list", {"name": 'Ю"' * 30, "ids": saved}, True),
        ("make_list", {"name": HUGE, "ids": saved}, False),
        ("rename_list", {"list": fresh, "name": 'Э"' * 30}, True), ("rename_list", {"list": fresh, "name": HUGE}, False),
        ("add_to_list", {"list": fresh, "ids": saved}, True), ("remove_from_list", {"list": first, "ids": saved}, True),
        ("pause_downloads", {"paused": True}, True),
        ("add_links", {"links": ["https://www.facebook.com/reel/123456", *[f"{n}{LINK}" for n in range(19)]]}, True),
        ("add_links", {"links": [f"https://www.facebook.com/watch/?v={n}&x=" + "a" * 1900 for n in range(20)]}, True),
        ("add_links", {"links": [HUGE] * 20}, False),
        ("retry_downloads", {"ids": bad}, True), ("skip_items", {"ids": bad}, True), ("bring_back_items", {"ids": bad}, False),
        ("check_request", {"request": HUGE}, False),
    ]


def test_every_answer_gemini_gets_is_short_or_an_error(client, hub, full):
    key, wrong, sizes = gemini_key(hub), [], []
    for tool, arguments, works in calls(full):
        error, text = call(client, key, tool, **arguments)
        sizes.append((tool, error, len(text.encode())))
        if error == works or (not error and len(text.encode()) >= MOST):
            wrong.append((tool, error, len(text.encode()), text[:200]))
    print(*sizes, sep="\n")
    assert wrong == []
    assert {tool for tool, _, _ in calls(full)} == {one["name"] for one in rpc(client, key, "tools/list")["tools"]}


def test_an_agent_without_a_limit_gets_all_of_every_answer(client, key, full):
    answers = {}
    for tool, arguments, works in calls(full):
        error, text = call(client, key, tool, **arguments)
        assert error is not works, (tool, arguments, text[:300])
        answers.setdefault(tool, []).append(text)
    seen = json.loads(answers["overview"][0])
    assert (len(seen["lists"]), len(seen["saved"])) == (199, 101)
    assert "lists_next_start" not in seen and "sites_left_out" not in seen
    assert len(json.loads(answers["search_library"][0])["items"]) == 50
    assert len(answers["search_library"][0].encode()) > MOST
    assert len(json.loads(answers["item_details"][0])["lists"]) == 199


def test_the_overview_tells_gemini_how_many_sites_it_left_out(client, hub, full):
    seen = json.loads(call(client, gemini_key(hub), "overview")[1])
    assert 0 < len(seen["saved"]) < 101 and seen["sites_left_out"] == 101 - len(seen["saved"])


def test_a_bad_link_is_told_back_cut_to_300_characters(client, hub):
    given = "ж" * 20_000
    error, text = call(client, gemini_key(hub), "add_links", links=["https://www.facebook.com/reel/123456", *[given] * 19])
    assert not error and json.loads(text)["left_out"][0]["link"] == given[:300]


@pytest.mark.parametrize("over, held", [(0, False), (1, True)])
def test_an_answer_too_long_for_its_agent_is_held_back(client, key, hub, monkeypatch, over, held):
    """The last guard, whatever the tool: the room for items and 1000 bytes beside them."""
    filler = "x" * (MOST - len('{"x": ""}') + over)
    monkeypatch.setattr(hub.agents, "overview", lambda who, start=0: {"x": filler})
    error, text = call(client, gemini_key(hub), "overview")
    assert error is held and ("It is done, but the answer is too long" in text) is held
    assert call(client, key, "overview")[0] is False
