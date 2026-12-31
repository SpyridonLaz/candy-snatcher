"""web.py: /ext/snatch, /ext/known, /ext/login and the /ext/link route."""

import json

import pytest
from starlette.testclient import TestClient

from candy_hub import config
from candy_hub.access import Access
from candy_hub.link import Link
from candy_hub.web import create_app
from helpers import FakeDownload, make_worker

BASE = "http://127.0.0.1:8765"
EXTENSION = "chrome-extension://abcdefgh"
PAGE = "https://www.example.com/watch/7"


@pytest.fixture
def access(library, monkeypatch):
    monkeypatch.setattr(config, "PORT", 8765)
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    return Access(library)


@pytest.fixture
def worker(library, monkeypatch):
    worker = make_worker(library, FakeDownload())
    worker.woken = []
    monkeypatch.setattr(worker, "wake", lambda: worker.woken.append(True))
    return worker


@pytest.fixture
def link(library, access):
    return Link(library, access)


@pytest.fixture
def app(library, worker, access, link):
    return create_app(library, worker, access, link=link)


@pytest.fixture
def token(access):
    return access.redeem(access.new_code()["code"], "Chrome")


@pytest.fixture
def ext(app, token):
    client = TestClient(app, base_url=BASE, raise_server_exceptions=False)
    client.headers.update({"origin": EXTENSION, "authorization": f"Bearer {token}"})
    return client


def video(**changed):
    return {"how": "stream", "url": "https://cdn.example.net/m.m3u8?k=1", "page": PAGE, "title": "A film",
            "seconds": 90, "referer": PAGE, "agent": "UA"} | changed


def queued(library):
    return library.items("queued")


@pytest.mark.parametrize("path, body", [("/ext/snatch", video()), ("/ext/known", {"page": PAGE}),
                                        ("/ext/login", {"site": "example.com", "cookies": []})])
@pytest.mark.parametrize("headers", [{"origin": EXTENSION}, {"origin": EXTENSION, "authorization": "Bearer wrong"},
                                     {"origin": "https://example.com"}])
def test_the_new_routes_need_a_token(app, library, path, body, headers):
    response = TestClient(app, base_url=BASE).post(path, json=body, headers=headers)
    assert response.status_code in (401, 403)
    assert queued(library) == []


def test_snatch_queues_a_web_video_and_wakes_the_queue(ext, library, worker):
    assert ext.post("/ext/snatch", json=video()).json() == {"state": "added"}
    [item] = queued(library)
    assert (item["site"], item["title"], item["source_url"]) == ("web", "A film", PAGE)
    assert json.loads(item["request"])["url"] == "https://cdn.example.net/m.m3u8?k=1"
    assert worker.woken


def test_snatch_twice_takes_the_fresh_address(ext, library):
    ext.post("/ext/snatch", json=video())
    assert ext.post("/ext/snatch", json=video(url="https://cdn.example.net/m.m3u8?k=2")).json() == {"state": "again"}
    [item] = queued(library)
    assert json.loads(item["request"])["url"].endswith("k=2")


@pytest.mark.parametrize("changed, reason", [
    ({"seconds": -1}, "Live streams"), ({"how": "torrent"}, "Reload the extension"),
    ({"url": "http://127.0.0.1:8765/ext/ping"}, "no address"), ({"page": "http://192.168.1.1/"}, "no address"),
    ({"page": 5}, "no address"), ({"url": None}, "no address"),
])
def test_snatch_refuses_with_a_reason(ext, library, changed, reason):
    response = ext.post("/ext/snatch", json=video(**changed))
    assert response.status_code == 400 and reason in response.json()["error"]
    assert queued(library) == []


def test_a_facebook_video_page_becomes_a_normal_facebook_item(ext, library):
    body = video(how="page", page="https://www.facebook.com/watch/?v=123456789&ref=x",
                 url="https://www.facebook.com/watch/?v=123456789")
    assert ext.post("/ext/snatch", json=body).json() == {"state": "added"}
    [item] = queued(library)
    assert (item["site"], item["site_id"], item["request"]) == ("facebook", "123456789", "")
    assert ext.post("/ext/snatch", json=body).json() == {"state": "known"}


@pytest.mark.parametrize("page, name", [("https://www.facebook.com/watch/?v=123456789", "Facebook"),
                                        ("https://vimeo.com/76979871", "vimeo"), (PAGE, ""), ("", ""), (None, ""),
                                        (7, ""), ("http://127.0.0.1/", "")])
def test_known_names_the_site_when_the_address_is_enough(ext, page, name):
    assert ext.post("/ext/known", json={"page": page}).json() == {"name": name}


def test_login_lends_and_takes_back_cookies(ext, worker):
    cookie = {"name": "sid", "value": "v", "domain": ".example.com"}
    assert ext.post("/ext/login", json={"site": "example.com", "cookies": [cookie]}).json() == {"kept": 1}
    assert worker.logins.find("www.example.com")
    assert ext.post("/ext/login", json={"site": "example.com", "cookies": []}).json() == {"kept": 0}
    assert worker.logins.find("www.example.com") == []


@pytest.mark.parametrize("body", [
    {"cookies": []}, {"site": 5, "cookies": []}, {"site": "", "cookies": []}, {"site": "com", "cookies": []},
    {"site": "127.0.0.1", "cookies": []}, {"site": "example.com/x", "cookies": []},
    {"site": "a@example.com", "cookies": []}, {"site": "example.com"}, {"site": "example.com", "cookies": {}},
])
def test_login_refuses_a_broken_request(ext, body):
    assert ext.post("/ext/login", json=body).status_code == 400


def test_bringing_items_remembers_that_browser(ext, library):
    ext.post("/ext/items", json={"site": "facebook", "items": []})
    assert library.get("last_client") == str(library.clients()[0]["id"])


def test_the_link_route_is_served(app, link, token):
    with TestClient(app, base_url=BASE) as client:
        with client.websocket_connect("ws://127.0.0.1:8765/ext/link", headers={"origin": EXTENSION}) as socket:
            socket.send_json({"token": token, "version": "1"})
            assert socket.receive_json() == {"do": "welcome"}
            assert len(link.connected()) == 1


def ids(library):
    return {item["site_id"]: item for item in queued(library)}


@pytest.mark.parametrize("changed", [{"seconds": 300}, {"title": "Another film"}])
def test_snatch_keeps_a_second_video_behind_the_same_path_as_its_own_item(ext, library, changed):
    other = video(url="https://cdn.example.net/m.m3u8?k=2", **changed)
    assert ext.post("/ext/snatch", json=video()).json() == {"state": "added"}
    assert ext.post("/ext/snatch", json=other).json() == {"state": "added"}
    first, second = sorted(ids(library))
    assert second == f"{first}-2"

    fresh = other | {"url": "https://cdn.example.net/m.m3u8?k=3"}
    assert ext.post("/ext/snatch", json=fresh).json() == {"state": "again"}
    urls = {site_id: json.loads(item["request"])["url"][-3:] for site_id, item in ids(library).items()}
    assert urls == {first: "k=1", second: "k=3"}

    for _ in range(2):
        item = library.take_next()
        library.finish(item["id"], title=item["title"], creator="", file_path="x", size=1, duration=None, sha256=item["site_id"])
    assert ext.post("/ext/snatch", json=video()).json() == {"state": "known"}
    assert ext.post("/ext/snatch", json=other).json() == {"state": "known"}
    assert sum(library.counts().values()) == 2


def test_snatch_takes_the_same_video_with_a_message_count_and_unknown_length(ext, library):
    ext.post("/ext/snatch", json=video())
    assert ext.post("/ext/snatch", json=video(title="(3) A film", seconds=0)).json() == {"state": "again"}
    assert len(queued(library)) == 1


def test_snatch_by_page_address_is_one_video_whatever_it_is_called(ext, library):
    ext.post("/ext/snatch", json=video(how="page"))
    assert ext.post("/ext/snatch", json=video(how="page", title="Other", seconds=4000)).json() == {"state": "again"}
    assert len(queued(library)) == 1
