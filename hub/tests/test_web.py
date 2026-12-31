import json

import pytest
from starlette.testclient import TestClient

from candy_hub import config
from candy_hub.access import Access
from candy_hub.service import Hub
from candy_hub.web import create_app
from helpers import FakeDownload, make_worker

BASE = "http://127.0.0.1:8765"
EXTENSION = "chrome-extension://abcdefgh"
pytestmark = pytest.mark.usefixtures("free_space")


@pytest.fixture
def access(library, monkeypatch):
    monkeypatch.setattr(config, "PORT", 8765)
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    return Access(library)


@pytest.fixture
def worker(library):
    return make_worker(library, FakeDownload())


@pytest.fixture
def shown():
    """One entry for every time the window was asked to show."""
    return []


@pytest.fixture
def app(library, worker, access, shown):
    return create_app(library, worker, access, lambda: shown.append(True))


@pytest.fixture
def client(app):
    return TestClient(app, base_url=BASE, raise_server_exceptions=False)


@pytest.fixture
def ext(app, access):
    client = TestClient(app, base_url=BASE, raise_server_exceptions=False)
    code = access.new_code()["code"]
    token = client.post("/ext/pair", json={"code": code, "name": "Chrome"}, headers={"origin": EXTENSION}).json()["token"]
    client.headers.update({"origin": EXTENSION, "authorization": f"Bearer {token}"})
    return client


def send(ext, items):
    return ext.post("/ext/items", json={"site": "facebook", "items": items})


# Guard
@pytest.mark.parametrize("host", ["evil.example:8765", "127.0.0.1:80", "127.0.0.1", "[::1]:8765"])
def test_wrong_host_is_refused(client, host):
    assert client.get("/ext/ping", headers={"host": host}).status_code == 421


def test_localhost_is_accepted(ext):
    assert ext.get("/ext/ping", headers={"host": "localhost:8765"}).status_code == 200


def test_security_headers_are_on_every_response(client, ext):
    for response in (ext.get("/ext/ping"), client.get("/ext/ping"), client.get("/nope"),
                     client.get("/ext/ping", headers={"host": "x"})):
        headers = response.headers
        assert [p.strip() for p in headers["content-security-policy"].split(";")] == [
            "default-src 'none'", "frame-ancestors 'none'"]
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["cross-origin-resource-policy"] == "same-origin"


# there is no web page any more
@pytest.mark.parametrize("path", ["/", "/index.html", "/static/app.js", "/api/state", "/api/items?status=done",
                                  "/media/1", "/ext/unknown"])
def test_the_old_page_answers_404_naming_the_window(client, ext, path):
    for one in (client, ext):
        response = one.get(path)
        assert response.status_code == 404
        assert response.headers["content-type"].startswith("text/plain")
        assert response.text.startswith("Candy Snatcher has its own window now.")
        assert "set-cookie" not in response.headers


@pytest.mark.parametrize("path, body", [("/api/paused", {"paused": True}), ("/api/archive", {"folder": "C:\\x"}),
                                        ("/api/pairing", {}), ("/api/retry-all", {})])
def test_the_old_page_actions_are_gone_and_change_nothing(ext, library, path, body):
    assert ext.post(path, json=body).status_code == 404
    assert (library.get("paused"), library.get("archive_dir")) == ("", "")


# /ext/show
def test_show_brings_up_the_window_once_per_call(ext, shown):
    response = ext.post("/ext/show", json={})
    assert (response.status_code, response.json(), len(shown)) == (200, {"ok": True}, 1)
    ext.post("/ext/show", json={})
    assert len(shown) == 2


@pytest.mark.parametrize("headers", [{}, {"origin": EXTENSION}, {"origin": "https://evil.example"}])
def test_show_without_a_token_is_refused(client, shown, headers):
    assert client.post("/ext/show", json={}, headers=headers).status_code == 401
    assert shown == []


@pytest.mark.parametrize("origin", ["https://evil.example", BASE, "null", "http://localhost:8765"])
def test_a_website_cannot_show_the_window_even_with_the_token(ext, shown, origin):
    assert ext.post("/ext/show", json={}, headers={"origin": origin}).status_code == 401
    assert shown == []


@pytest.mark.parametrize("method", ["get", "options", "put"])
def test_show_answers_only_to_post(ext, shown, method):
    response = ext.request(method.upper(), "/ext/show", headers={"origin": "https://evil.example"})
    assert response.status_code == 405 and "access-control-allow-origin" not in response.headers
    assert shown == []


def test_show_under_a_foreign_host_name_is_refused(ext, shown):
    assert ext.post("/ext/show", json={}, headers={"host": "evil.example:8765"}).status_code == 421
    assert shown == []


def test_show_without_a_window_still_answers(library, worker, access):
    client = TestClient(create_app(library, worker, access), base_url=BASE, raise_server_exceptions=False)
    token = access.redeem(access.new_code()["code"], "x")
    assert client.post("/ext/show", headers={"authorization": f"Bearer {token}"}).status_code == 200


def test_removed_client_can_no_longer_call(ext, library, shown):
    assert library.remove_client(library.clients()[0]["id"]) is True
    assert ext.get("/ext/ping").status_code == 401
    assert ext.post("/ext/show").status_code == 401 and shown == []


# body limits
@pytest.mark.parametrize("body, status", [(b"{", 400), (b"[]", 400), (b'{"a":"' + b"x" * (1024 * 1024) + b'"}', 413)])
@pytest.mark.parametrize("path", ["/ext/items", "/ext/report"])
def test_bad_bodies_are_refused(ext, path, body, status):
    assert ext.post(path, content=body).status_code == status


# pairing
def pair(client, code, origin=EXTENSION):
    return client.post("/ext/pair", json={"code": code}, headers={"origin": origin} if origin else {})


def test_new_code_is_six_digits(access):
    body = access.new_code()
    assert len(body["code"]) == 6 and body["code"].isdigit() and body["seconds"] == 300


@pytest.mark.parametrize("origin", [None, "https://evil.example", BASE])
def test_pairing_needs_an_extension_origin(client, access, origin):
    code = access.new_code()["code"]
    assert pair(client, code, origin).status_code == 403
    assert pair(client, code).status_code == 200


def test_code_works_once(client, access):
    code = access.new_code()["code"]
    assert pair(client, code).status_code == 200
    assert pair(client, code).status_code == 403


def test_the_refusal_says_where_to_make_a_new_code(client):
    assert pair(client, "000000").json()["error"].endswith("Make a new one in Candy Snatcher, under Settings.")


@pytest.mark.parametrize("wrong_tries, status", [(4, 200), (5, 403)])
def test_code_dies_after_five_wrong_tries(client, access, wrong_tries, status):
    code = access.new_code()["code"]
    wrong = "000000" if code != "000000" else "111111"
    for _ in range(wrong_tries):
        assert pair(client, wrong).status_code == 403
    assert pair(client, code).status_code == status


@pytest.mark.parametrize("age, works", [(300, True), (301, False)])
def test_code_expires_after_five_minutes(access, clock, age, works):
    code = access.new_code()["code"]
    clock.now += age
    assert (access.redeem(code, "x") is not None) is works


def test_redeem_without_a_code_fails(access):
    assert access.redeem("", "x") is None


def test_token_is_stored_only_as_hash(access, library):
    token = access.redeem(access.new_code()["code"], "x")
    assert token not in library.client_hashes()


def test_token_from_a_web_origin_is_refused(ext):
    assert ext.get("/ext/ping", headers={"origin": "https://evil.example"}).status_code == 401


@pytest.mark.parametrize("value", ["", "Bearer", "Bearer wrong", "Basic abc"])
def test_bad_authorization_is_refused(ext, value):
    assert ext.get("/ext/ping", headers={"authorization": value}).status_code == 401


# items
def test_add_items_counts_each_kind(ext, library):
    result = send(ext, [
        {"id": "12345", "title": "  a \n b  "},
        {"id": "12345"},
        {"url": "https://example.com/p", "title": "post"},
        {"url": "javascript:x"},
        {"id": "abc"},
        "junk",
        None,
    ]).json()
    assert result == {"added": 1, "known": 1, "unsupported": 1, "ignored": 4}
    assert library.items("queued")[0]["title"] == "a b"


def test_add_items_builds_the_download_url_itself(ext, library):
    send(ext, [{"id": "12345", "url": "https://evil.example/x"}])
    assert library.items("queued")[0]["source_url"] == "https://www.facebook.com/watch/?v=12345"


def test_add_items_truncates_long_titles(ext, library):
    send(ext, [{"id": "12345", "title": "x" * 1000}])
    assert len(library.items("queued")[0]["title"]) == 300


@pytest.mark.parametrize("count, status", [(0, 200), (500, 200), (501, 400)])
def test_add_items_limit_is_500(ext, count, status):
    assert send(ext, [{"id": str(10000 + n)} for n in range(count)]).status_code == status


@pytest.mark.parametrize("body", [{"site": "youtube", "items": []}, {"site": "facebook", "items": "x"},
                                  {"site": "facebook"}])
def test_add_items_rejects_bad_requests(ext, body):
    assert ext.post("/ext/items", json=body).status_code == 400


def test_title_cut_inside_an_emoji_does_not_break_the_batch(ext, library):
    # What JSON.stringify sends after String.slice splits a surrogate pair.
    body = '{"site":"facebook","items":[{"id":"11111","title":"ok"},{"id":"22222","title":"cut \\ud83c"}]}'
    response = ext.post("/ext/items", content=body)
    assert response.status_code == 200, response.text
    assert library.counts()["queued"] == 2


# report
def test_report_reaches_the_window(ext, library, worker, access, clock):
    assert ext.post("/ext/report", json={"kind": "check", "text": "  o \n k "}).status_code == 200
    assert Hub(library, worker, access).state()["report"] == {"kind": "check", "text": "o k", "at": clock.now}


def test_report_rejects_unknown_kind(ext, library):
    assert ext.post("/ext/report", json={"kind": "x"}).status_code == 400
    assert library.get("report", "null") == "null"
