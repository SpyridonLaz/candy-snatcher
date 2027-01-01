"""The pictures of saved posts: photos.py, and what the library, the web routes and the worker do with them."""

import io
import json
import socket
import sqlite3
import subprocess
import threading
import urllib.error
import urllib.request
import xml.dom.minidom
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from PySide6.QtGui import QImage

from candy_hub import config, files, photos
from candy_hub.downloader import ConnectionProblem, DownloadProblem, GiveUp, RateLimited, Stopped
from candy_hub.worker import Worker
from helpers import FakeDownload, fake_details
from test_web import access, app, client, ext, shown, worker  # noqa: F401  (fixtures)

pytestmark = pytest.mark.usefixtures("free_space")
FFMPEG = config.find_ffmpeg()  # before any test replaces it
CDN = "https://scontent.fath3-1.fna.fbcdn.net/v/t39/{}.jpg?oh=1&oe=2"
POST = "https://www.facebook.com/groups/1/posts/{}/"


def jpg_bytes(color=0x336699, side=40) -> bytes:
    from PySide6.QtCore import QBuffer

    image = QImage(side, side, QImage.Format.Format_RGB32)
    image.fill(color)
    buffer = QBuffer()
    buffer.open(QBuffer.OpenModeFlag.WriteOnly)
    assert image.save(buffer, "JPG")
    return bytes(buffer.data())


def add_post(library, key="link-aaaa", number=1, title="A post"):
    library.add_item("facebook", key, POST.format(number), title, False)
    return row(library, key)


def row(library, key):
    [found] = library._rows("SELECT * FROM items WHERE site_id=?", (key,))
    return found


def pid(name) -> str:
    """The Facebook photo id of the picture called `name`."""
    return str(100000 + (ord(name) if isinstance(name, str) else name))


def pics(*names):
    return [{"id": pid(n), "url": CDN.format(n)} for n in names]


def request(*names, creator="Ann", creator_url="https://www.facebook.com/42", whole=True):
    return photos.request_for(pics(*names), creator, creator_url, whole)


# usable
@pytest.mark.parametrize("address", [CDN.format("a"), "https://x.fbcdn.net:443/a.jpg", "https://X.FBCDN.NET/a"])
def test_usable_takes_facebooks_picture_servers(address):
    assert photos.usable(address)


@pytest.mark.parametrize("address", [
    "http://x.fbcdn.net/a.jpg", "https://fbcdn.net/a.jpg", "https://evilfbcdn.net/a", "https://x.fbcdn.net.evil.example/a",
    "https://127.0.0.1/a.fbcdn.net", "https://evil.example/?u=x.fbcdn.net", "https://user@x.fbcdn.net/a",
    "https://x.fbcdn.net@127.0.0.1/a", "https://127.0.0.1\\@x.fbcdn.net/a", "https://x.fbcdn.net:8765/a",
    "https://x.fbcdn.net:bad/a", "file:///C:/a.fbcdn.net", "https://x.fbcdn.net/a\r\nHost: b", "https://x.fbcdn.net/é",
    "https://x.fbcdn.net/" + "a" * 4000, "", None, 7, ["https://x.fbcdn.net/a"],
])
def test_usable_refuses_everything_else(address):
    assert not photos.usable(address)


# wanted, tag
def test_wanted_is_the_request_of_a_facebook_post_with_pictures():
    item = {"site": "facebook", "request": request("a")}
    assert photos.wanted(item)["pictures"] == pics("a")


@pytest.mark.parametrize("item", [
    {"site": "facebook", "request": ""}, {"site": "facebook", "request": '{"url": "x"}'},
    {"site": "facebook", "request": '{"pictures": []}'}, {"site": "youtube", "request": '{"pictures": ["x"]}'},
])
def test_wanted_is_none_for_a_video(item):
    assert photos.wanted(item) is None


def test_tag_names_the_post_and_the_photo():
    assert photos.tag({"site_id": "link-0123456789abcdef"}, "555555") == "fb-01234567-555555"


# sort_out, request_for
def test_sort_out_keeps_each_photo_once_in_the_order_found():
    a, b = pics("a", "b")
    assert photos.sort_out([b, a, {**b, "url": CDN.format("again")}, a]) == [b, a]


@pytest.mark.parametrize("bad", [
    None, 7, "https://x.fbcdn.net/a.jpg", [], {}, {"id": "111111"}, {"url": CDN.format("a")},
    {"id": "111111", "url": "https://evil.example/a.jpg"}, {"id": "abcdef", "url": CDN.format("a")},
    {"id": 111111, "url": CDN.format("a")}, {"id": "", "url": CDN.format("a")}, {"id": "../111111", "url": CDN.format("a")},
    {"id": "1" * 26, "url": CDN.format("a")},
])
def test_sort_out_leaves_out_what_is_no_photo(bad):
    assert photos.sort_out([bad, *pics("b")]) == pics("b")


def test_sort_out_keeps_at_most_two_hundred():
    found = photos.sort_out(pics(*range(250)))
    assert found == pics(*range(200))


@pytest.mark.parametrize("whole", [True, False])
def test_request_for_says_whether_these_are_all_the_pictures(whole):
    assert json.loads(photos.request_for(pics("a"), "Ann", "u", whole)) == {
        "pictures": pics("a"), "creator": "Ann", "creator_url": "u", "whole": whole}


def test_request_for_takes_the_pictures_as_all_of_them_by_default():
    assert json.loads(photos.request_for(pics("a"), "", ""))["whole"] is True


# fetch
class Answer(io.BytesIO):
    def __init__(self, data, headers=None):
        super().__init__(data)
        self.headers = headers or {}


def serve(monkeypatch, result, headers=None):
    def opened(address):
        if isinstance(result, BaseException):
            raise result
        return Answer(result, headers)

    monkeypatch.setattr(photos, "_open", opened)


def test_fetch_saves_the_picture_as_it_comes(monkeypatch, tmp_path):
    serve(monkeypatch, b"x" * 600_000)
    photos.fetch(CDN.format("a"), tmp_path / "a", lambda: None)
    assert (tmp_path / "a").read_bytes() == b"x" * 600_000


def test_fetch_never_opens_an_address_elsewhere(monkeypatch, tmp_path):
    monkeypatch.setattr(photos, "_open", lambda address: pytest.fail("opened"))
    with pytest.raises(GiveUp, match="not a picture"):
        photos.fetch("https://127.0.0.1/a.jpg", tmp_path / "a", lambda: None)


def http_error(code):
    return urllib.error.HTTPError("u", code, "no", {}, None)


@pytest.mark.parametrize("error, raised", [
    (http_error(429), RateLimited), (http_error(503), DownloadProblem), (http_error(403), GiveUp),
    (http_error(404), GiveUp), (http_error(302), GiveUp),
    (urllib.error.URLError("down"), ConnectionProblem), (TimeoutError(), ConnectionProblem), (ConnectionResetError(), ConnectionProblem),
])
def test_fetch_says_what_went_wrong(monkeypatch, tmp_path, error, raised):
    serve(monkeypatch, error)
    with pytest.raises(raised) as caught:
        photos.fetch(CDN.format("a"), tmp_path / "a", lambda: None)
    assert type(caught.value) is raised


def test_fetch_follows_no_redirect():
    assert photos._NoRedirect().redirect_request(None, None, 302, "", {}, "http://127.0.0.1/") is None


def test_fetch_refuses_an_empty_picture(monkeypatch, tmp_path):
    serve(monkeypatch, b"")
    with pytest.raises(DownloadProblem, match="empty"):
        photos.fetch(CDN.format("a"), tmp_path / "a", lambda: None)


def test_fetch_stops_at_the_size_limit(monkeypatch, tmp_path):
    monkeypatch.setattr(photos, "MAX_BYTES", 10)
    serve(monkeypatch, b"x" * 11)
    with pytest.raises(photos.BadPicture, match="too large"):
        photos.fetch(CDN.format("a"), tmp_path / "a", lambda: None)


def test_fetch_lets_a_stop_through(monkeypatch, tmp_path):
    serve(monkeypatch, b"x")

    def stop():
        raise Stopped()

    with pytest.raises(Stopped):
        photos.fetch(CDN.format("a"), tmp_path / "a", stop)


@pytest.mark.parametrize("said", ["9", "11"])
def test_fetch_refuses_a_body_of_another_length_than_announced(monkeypatch, tmp_path, said):
    serve(monkeypatch, b"x" * 10, {"Content-Length": said})
    with pytest.raises(ConnectionProblem):
        photos.fetch(CDN.format("a"), tmp_path / "a", lambda: None)


# fetch against a real web server on this PC
PICTURE = b"\xff\xd8\xff" + b"p" * 5000


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.asked.append((self.path, self.headers.get("User-Agent")))
        if self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "/picture")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(200)
        if self.path == "/chunked-cut":
            self.protocol_version = "HTTP/1.1"
            self.send_header("Transfer-Encoding", "chunked")
            self.end_headers()
            self.wfile.write(b"100\r\nhalf")
        else:
            self.send_header("Content-Length", str(len(PICTURE) + (100 if self.path == "/short" else 0)))
            self.end_headers()
            self.wfile.write(PICTURE)
        self.close_connection = True

    def log_message(self, *args):
        pass


@pytest.fixture
def server(monkeypatch):
    """Serves pictures on 127.0.0.1; photos.usable takes its addresses instead of Facebook's."""
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.asked = []
    httpd.base = f"http://127.0.0.1:{httpd.server_address[1]}"
    thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    monkeypatch.setattr(photos, "usable", lambda address: address.startswith(httpd.base + "/"))
    yield httpd
    httpd.shutdown()
    httpd.server_close()


def test_fetch_gets_a_picture_from_a_server_and_says_who_asks(server, tmp_path):
    photos.fetch(server.base + "/picture", tmp_path / "a", lambda: None)
    assert (tmp_path / "a").read_bytes() == PICTURE
    assert server.asked == [("/picture", photos.AGENT)]


@pytest.mark.parametrize("path", ["/short", "/chunked-cut"])
def test_fetch_says_connection_problem_when_the_line_is_cut(server, tmp_path, path):
    with pytest.raises(ConnectionProblem):
        photos.fetch(server.base + path, tmp_path / "a", lambda: None)


def test_fetch_does_not_go_where_a_redirect_points(server, tmp_path):
    with pytest.raises(GiveUp):
        photos.fetch(server.base + "/redirect", tmp_path / "a", lambda: None)
    assert [path for path, _ in server.asked] == ["/redirect"]


def test_fetch_waits_for_a_server_no_longer_than_a_minute(server, tmp_path, monkeypatch):
    waits, real = [], urllib.request.OpenerDirector.open

    def opened(self, address, data=None, timeout=socket._GLOBAL_DEFAULT_TIMEOUT):
        waits.append(timeout)
        return real(self, address, data, timeout)

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", opened)
    photos.fetch(server.base + "/picture", tmp_path / "a", lambda: None)
    assert len(waits) == 1 and isinstance(waits[0], (int, float)) and 0 < waits[0] <= 60, waits


# is_jpg, to_jpg
def test_is_jpg_looks_at_the_first_bytes(tmp_path):
    (tmp_path / "a").write_bytes(jpg_bytes())
    (tmp_path / "b").write_bytes(b"\x89PNG\r\n")
    assert photos.is_jpg(tmp_path / "a") and not photos.is_jpg(tmp_path / "b")


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
@pytest.mark.parametrize("kind", ["PNG", "WEBP"])
def test_to_jpg_converts_what_facebook_sends(tmp_path, kind):
    image = QImage(30, 20, QImage.Format.Format_RGB32)
    image.fill(0x112233)
    assert image.save(str(tmp_path / "raw"), kind)
    photos.to_jpg(tmp_path / "raw", tmp_path / "out.jpg")
    assert photos.is_jpg(tmp_path / "out.jpg")
    assert QImage(str(tmp_path / "out.jpg")).size().width() == 30


@pytest.mark.skipif(FFMPEG is None, reason="no ffmpeg")
def test_to_jpg_gives_up_on_something_that_is_no_picture(tmp_path):
    (tmp_path / "raw").write_bytes(b"<html>no</html>")
    with pytest.raises(photos.BadPicture):
        photos.to_jpg(tmp_path / "raw", tmp_path / "out.jpg")


def test_to_jpg_waits_when_ffmpeg_is_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    with pytest.raises(DownloadProblem, match="ffmpeg"):
        photos.to_jpg(tmp_path / "raw", tmp_path / "out.jpg")


def test_to_jpg_gives_up_when_ffmpeg_hangs(monkeypatch, tmp_path):
    def hang(command, **more):
        raise subprocess.TimeoutExpired(command, 60)

    monkeypatch.setattr(config, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(subprocess, "run", hang)
    with pytest.raises(photos.BadPicture):
        photos.to_jpg(tmp_path / "raw", tmp_path / "out.jpg")


# write_details
def details(tmp_path, data, **changed):
    (tmp_path / "in.jpg").write_bytes(data)
    values = {"title": "A <b> & title", "creator": "Ann", "link": POST.format(1), "photo": "222222", **changed}
    photos.write_details(tmp_path / "in.jpg", tmp_path / "out.jpg", **values)
    return (tmp_path / "out.jpg").read_bytes()


def split_xmp(data):
    start = data.index(b"\xff\xe1")
    length = int.from_bytes(data[start + 2:start + 4], "big")
    segment = data[start + 4:start + 2 + length]
    prefix = b"http://ns.adobe.com/xap/1.0/\x00"
    assert segment.startswith(prefix)
    return data[:start], segment[len(prefix):].decode(), data[start + 2 + length:]


def test_write_details_adds_xmp_and_leaves_the_picture_untouched(tmp_path):
    original = jpg_bytes()
    before, xmp, after = split_xmp(details(tmp_path, original))
    assert before + after == original
    assert before[2:4] == b"\xff\xe0"  # JFIF stays first
    parsed = xml.dom.minidom.parseString(xmp[xmp.index("<x:xmpmeta"):xmp.index("<?xpacket end")])
    text = lambda name: "".join(n.data for e in parsed.getElementsByTagName(name) for n in _texts(e))
    assert text("dc:title") == "A <b> & title"
    assert text("dc:creator") == "Ann"
    assert text("dc:source") == POST.format(1)
    assert text("dc:identifier") == "222222"
    assert not QImage.fromData((tmp_path / "out.jpg").read_bytes()).isNull()


def _texts(node):
    if node.nodeType == node.TEXT_NODE:
        yield node
    for child in node.childNodes:
        yield from _texts(child)


def test_write_details_without_a_jfif_header_puts_xmp_after_the_start(tmp_path):
    before, _, after = split_xmp(details(tmp_path, b"\xff\xd8\xff\xdbrest"))
    assert before == b"\xff\xd8" and after == b"\xff\xdbrest"


def test_write_details_keeps_valid_xml_for_strange_and_very_long_words(tmp_path):
    _, xmp, _ = split_xmp(details(tmp_path, jpg_bytes(), title="a\x01b\ufffe" + "<" * 100_000, creator=""))
    xml.dom.minidom.parseString(xmp[xmp.index("<x:xmpmeta"):xmp.index("<?xpacket end")])


def test_two_equal_pictures_of_a_post_give_different_files(tmp_path):
    data = jpg_bytes()
    assert details(tmp_path, data, photo="111111") != details(tmp_path, data, photo="222222")


# library
def test_posts_to_read_gives_the_posts_nobody_looked_at_newest_first(library, clock):
    for n, key in enumerate(("link-old", "link-new", "link-read"), 1):
        clock.now += 10
        add_post(library, key, n)
    library.no_pictures("link-read", "No pictures.")
    assert [r["site_id"] for r in library.posts_to_read()] == ["link-new", "link-old"]
    assert [r["site_id"] for r in library.posts_to_read(most=1)] == ["link-new"]


def test_posts_to_read_goes_back_to_the_ones_without_a_result_when_none_is_new(library):
    add_post(library, "link-a")
    library.no_pictures("link-a", "No pictures.")
    assert [r["site_id"] for r in library.posts_to_read()] == ["link-a"]


def test_posts_to_read_lists_only_saved_facebook_posts(library):
    library.add_item("facebook", "link-video", POST.format(1), "queued", True)
    library.add_item("facebook", "12345", POST.format(2), "a number id", False)
    library.add_item("facebook", "link-else", "https://example.com/p", "elsewhere", False)
    library.add_item("youtube", "link-yt", POST.format(3), "other site", False)
    assert library.posts_to_read() == []


def test_a_skipped_post_is_never_listed_nor_queued(library):
    item = add_post(library)
    assert library.skip(item["id"])
    assert library.posts_to_read() == []
    assert not library.want_pictures("link-aaaa", request("a"))
    assert row(library, "link-aaaa")["status"] != "queued"


def test_want_pictures_queues_a_post_once(library):
    add_post(library)
    library.no_pictures("link-aaaa", "Before.")
    assert library.want_pictures("link-aaaa", request("a"))
    found = row(library, "link-aaaa")
    assert (found["status"], found["error"], found["attempts"]) == ("queued", "", 0)
    assert not library.want_pictures("link-aaaa", request("b"))
    assert not library.want_pictures("link-unknown", request("b"))


def test_finish_pictures_stores_every_file_in_order(library):
    item = add_post(library)
    library.finish_pictures(item["id"], title="T", creator="Ann", creator_url="u", files=[("one", 3, "h1"), ("two", 4, "h2")])
    found = row(library, "link-aaaa")
    assert (found["status"], found["file_path"], found["size"], found["sha256"], found["duration"]) == ("done", "one", 7, "h1", None)
    assert library.picture_files() == {item["id"]: ["one", "two"]}
    library.finish_pictures(item["id"], title="T", creator="Ann", creator_url="u", files=[("three", 1, "h3")])
    assert library.picture_files() == {item["id"]: ["three"]}


@pytest.mark.parametrize("path", [
    "groups/1/posts/2/", "some.page/posts/pfbid0abc", "groups/1/permalink/2/", "permalink.php?story_fbid=2&id=3",
    "story.php?story_fbid=2&id=3", "photo/?fbid=111111&set=a.1", "photo.php?fbid=111111",
    "photo?fbid=111111", "some.page/photos/a.1/111111/",
])
def test_posts_to_read_takes_posts_and_photos(library, path):
    library.add_item("facebook", "link-a", "https://www.facebook.com/" + path, "x", False)
    assert [r["site_id"] for r in library.posts_to_read()] == ["link-a"]


@pytest.mark.parametrize("path", ["groups/1/", "some.page", "events/123/", "marketplace/item/123/", "profile.php?id=5",
                                  "photography.club", "groups/photographers/", "permalinkers"])
def test_posts_to_read_leaves_out_saved_groups_pages_events_and_offers(library, path):
    library.add_item("facebook", "link-a", "https://www.facebook.com/" + path, "x", False)
    assert library.posts_to_read() == []


def test_no_pictures_turns_a_failed_post_into_a_kept_link_with_the_reason(library):
    add_post(library)
    assert library.want_pictures("link-aaaa", request("a"))
    library.fail(library.take_next()["id"], photos.EXPIRED)
    library.no_pictures("link-aaaa", "Gone now.")
    found = row(library, "link-aaaa")
    assert (found["status"], found["error"]) == ("unsupported", "Gone now.")
    assert library.stale_posts() == 0


def test_no_pictures_leaves_a_waiting_post_alone(library):
    add_post(library)
    library.want_pictures("link-aaaa", request("a"))
    library.no_pictures("link-aaaa", "Gone now.")
    assert (row(library, "link-aaaa")["status"], row(library, "link-aaaa")["error"]) == ("queued", "")


@pytest.mark.parametrize("status", ["unsupported", "failed"])
def test_the_picture_routes_only_change_saved_links(library, status):
    library.add_item("facebook", "123456", POST.format(1), "a video", False)
    library._write("UPDATE items SET status=?, error='as it was' WHERE site_id='123456'", (status,))
    assert not library.want_pictures("123456", request("a"))
    library.no_pictures("123456", "Gone.")
    found = row(library, "123456")
    assert (found["status"], found["error"], found["request"] or "") == (status, "as it was", "")


def test_stale_posts_counts_the_failed_posts_not_skipped(library):
    for n, key in enumerate(("link-a", "link-b", "link-c"), 1):
        add_post(library, key, n)
    library.add_item("facebook", "123456", POST.format(9), "a video", False)
    library._write("UPDATE items SET status='failed' WHERE site_id IN ('link-a', 'link-b', '123456')")
    library.skip(row(library, "link-b")["id"])
    assert library.stale_posts() == 1


def test_finish_pictures_changes_nothing_when_it_cannot_finish(library, monkeypatch):
    item = add_post(library)
    library.finish_pictures(item["id"], title="T", creator="Ann", creator_url="u", files=[("one", 3, "h1"), ("two", 4, "h2")])

    def broken(*args, **more):
        raise sqlite3.OperationalError("disk full")

    monkeypatch.setattr(library, "finish", broken)
    with pytest.raises(sqlite3.OperationalError):
        library.finish_pictures(item["id"], title="T", creator="Ann", creator_url="u", files=[("three", 1, "h3")])
    assert library.picture_files() == {item["id"]: ["one", "two"]}


@pytest.mark.parametrize("note", ["", photos.INCOMPLETE])
def test_finish_pictures_keeps_the_note_for_the_user(library, note):
    item = add_post(library)
    library.finish_pictures(item["id"], title="T", creator="", creator_url="", files=[("one", 3, "h1")], note=note)
    assert row(library, "link-aaaa")["error"] == note


def test_the_first_list_holds_the_new_and_the_failed_posts(library, clock):
    for n, key in enumerate(("link-failed", "link-read", "link-new"), 1):
        clock.now += 10
        add_post(library, key, n)
    library.want_pictures("link-failed", request("a"))
    library.fail(library.take_next()["id"], photos.EXPIRED)
    library.no_pictures("link-read", "No pictures.")
    assert [r["site_id"] for r in library.posts_to_read()] == ["link-new", "link-failed"]


def test_without_new_posts_the_one_looked_at_longest_ago_comes_first(library, clock):
    keys = ("link-a", "link-b", "link-c")
    for n, key in enumerate(keys, 1):
        add_post(library, key, n)
    for key in ("link-b", "link-c", "link-a"):
        clock.now += 10
        library.no_pictures(key, "No pictures.")
    assert [r["site_id"] for r in library.posts_to_read()] == ["link-b", "link-c", "link-a"]
    clock.now += 10
    library.no_pictures("link-b", "Still none.")
    assert [r["site_id"] for r in library.posts_to_read(most=2)] == ["link-c", "link-a"]


# web
def send_pictures(ext, **body):
    return ext.post("/ext/pictures", json={"key": "link-aaaa", "read": True, "pictures": [], "creator": "", "creator_url": "", **body})


def test_ext_posts_lists_what_to_read(ext, library):
    add_post(library)
    assert ext.get("/ext/posts").json() == {"posts": [{"key": "link-aaaa", "url": POST.format(1)}]}


@pytest.mark.parametrize("method, path", [("get", "/ext/posts"), ("post", "/ext/pictures")])
def test_the_picture_routes_need_the_paired_extension(client, library, method, path):
    add_post(library)
    response = client.request(method.upper(), path, json={"key": "link-aaaa", "read": True, "pictures": pics("a")})
    assert response.status_code in (401, 403)
    assert row(library, "link-aaaa")["status"] == "unsupported"


def test_ext_pictures_queues_the_post_with_only_usable_addresses(ext, library, worker, monkeypatch):
    woken = []
    monkeypatch.setattr(worker, "wake", lambda: woken.append(True))
    add_post(library)
    a, b = pics("a", "b")
    response = send_pictures(ext, pictures=[a, {"id": "111111", "url": "https://evil.example/x.jpg"}, 5, None, a["url"], a, b], creator="Ann",
                             creator_url="https://www.facebook.com/42")
    assert response.json() == {"state": "added"} and woken == [True]
    assert json.loads(row(library, "link-aaaa")["request"]) == {
        "pictures": [a, b], "creator": "Ann", "creator_url": "https://www.facebook.com/42", "whole": True}
    assert send_pictures(ext, pictures=[a]).json() == {"state": "known"}


def test_ext_pictures_keeps_at_most_two_hundred(ext, library):
    add_post(library)
    send_pictures(ext, pictures=pics(*range(250)))
    assert len(json.loads(row(library, "link-aaaa")["request"])["pictures"]) == 200


@pytest.mark.parametrize("url", ["https://evil.example/a", "javascript:alert(1)", "https://www.facebook.com/a?x=<s>", 5, None])
def test_ext_pictures_drops_a_creator_address_that_is_not_facebook(ext, library, url):
    add_post(library)
    send_pictures(ext, pictures=pics("a"), creator_url=url)
    assert json.loads(row(library, "link-aaaa")["request"])["creator_url"] == ""


@pytest.mark.parametrize("body, state, said", [
    ({"read": False, "pictures": pics("a")}, "unreadable", "could not be read"),
    ({"read": "yes", "pictures": pics("a")}, "unreadable", "could not be read"),
    ({"pictures": []}, "none", "No pictures"),
    ({"pictures": [{"id": "111111", "url": "https://evil.example/a.jpg"}]}, "none", "No pictures"),
    ({"pictures": [CDN.format("a")]}, "none", "No pictures"),
])
def test_ext_pictures_notes_why_a_post_has_none(ext, library, body, state, said):
    add_post(library)
    assert send_pictures(ext, **body).json() == {"state": state}
    found = row(library, "link-aaaa")
    assert found["status"] == "unsupported" and said in found["error"]


@pytest.mark.parametrize("body", [{"key": 5}, {"key": None}, {"pictures": "x"}, {"pictures": None}])
def test_ext_pictures_refuses_a_malformed_body(ext, library, body):
    add_post(library)
    assert send_pictures(ext, **body).status_code == 400


@pytest.mark.parametrize("sent, kept", [({"whole": False}, False), ({"whole": True}, True), ({}, True), ({"whole": 0}, True)])
def test_ext_pictures_passes_on_that_some_pictures_are_missing(ext, library, sent, kept):
    add_post(library)
    send_pictures(ext, pictures=pics("a"), **sent)
    assert json.loads(row(library, "link-aaaa")["request"])["whole"] is kept


# worker
@pytest.fixture
def ffmpeg_present(monkeypatch):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: "ffmpeg")


class Pictures:
    """Stands in for photos.fetch: writes a JPG per address; `fail` maps an address to an error."""

    def __init__(self, fail=None):
        self.fail, self.asked = fail or {}, []

    def __call__(self, address, target, keep_going):
        self.asked.append(address)
        if address in self.fail:
            raise self.fail[address]
        target.write_bytes(jpg_bytes(color=len(self.asked) * 1000))


def queued(library, *names, **more):
    add_post(library, **more)
    assert library.want_pictures(more.get("key", "link-aaaa"), request(*names))


def run_worker(library, pictures):
    download = FakeDownload()
    worker = Worker(library, download, fake_details, lambda: True, lambda url, extractors: True, picture_fn=pictures)
    worker.step()
    assert download.calls == []  # a post is never given to yt-dlp
    return worker


def stored(archive):
    return sorted(p for p in archive.rglob("*.jpg") if ".candy-snatcher" not in p.parts)


def test_the_worker_saves_every_picture_of_a_post(library, archive, ffmpeg_present):
    queued(library, "a", "b")
    run_worker(library, Pictures())
    found = row(library, "link-aaaa")
    assert found["status"] == "done", found["error"]
    assert (found["creator"], found["creator_url"], found["title"]) == ("Ann", "https://www.facebook.com/42", "A post")
    paths = stored(archive)
    assert [p.parent.parent.name for p in paths] == ["Facebook", "Facebook"]
    assert library.picture_files()[found["id"]] == [str(p) for p in paths]
    assert found["size"] == sum(p.stat().st_size for p in paths)
    assert all(POST.format(1).encode() in p.read_bytes() for p in paths)
    assert not list((archive / ".candy-snatcher").rglob("*.raw"))


def test_a_cut_off_post_is_resumed_without_fetching_what_is_there(library, archive, ffmpeg_present, clock):
    queued(library, "a", "b", "c")
    run_worker(library, Pictures({CDN.format("b"): DownloadProblem("broke")}))
    assert row(library, "link-aaaa")["status"] == "queued" and len(stored(archive)) == 1
    clock.now += 100_000
    again = Pictures()
    run_worker(library, again)
    assert again.asked == [CDN.format("b"), CDN.format("c")]
    assert row(library, "link-aaaa")["status"] == "done" and len(stored(archive)) == 3


def test_expired_addresses_fail_the_post_and_it_can_be_read_again(library, archive, ffmpeg_present):
    queued(library, "a")
    run_worker(library, Pictures({CDN.format("a"): GiveUp(photos.EXPIRED)}))
    found = row(library, "link-aaaa")
    assert (found["status"], found["error"]) == ("failed", photos.EXPIRED)
    assert [r["site_id"] for r in library.posts_to_read()] == ["link-aaaa"]
    assert library.want_pictures("link-aaaa", request("b"))


def test_the_worker_converts_a_picture_that_is_no_jpg(library, archive, ffmpeg_present, monkeypatch):
    converted = []

    def to_jpg(source, target):
        converted.append(source.name)
        target.write_bytes(jpg_bytes())

    monkeypatch.setattr(photos, "to_jpg", to_jpg)
    queued(library, "a")
    run_worker(library, lambda address, target, keep_going: target.write_bytes(b"\x89PNG"))
    assert converted == ["1.raw"] and row(library, "link-aaaa")["status"] == "done"


def identifiers(paths):
    return [p.read_bytes().split(b"<dc:identifier>")[1].split(b"<")[0].decode() for p in paths]


def saved_paths(library):
    [paths] = library.picture_files().values()
    return [Path(p) for p in paths]


def test_every_picture_carries_its_own_photo_id_in_the_file_and_the_name(library, archive, ffmpeg_present):
    queued(library, "a", "b")
    run_worker(library, lambda address, target, keep_going: target.write_bytes(jpg_bytes()))
    paths = saved_paths(library)
    assert identifiers(paths) == [pid("a"), pid("b")]
    assert [p.stem.endswith(f"[fb-aaaa-{pid(n)}]") for p, n in zip(paths, "ab")] == [True, True]
    assert paths[0].read_bytes() != paths[1].read_bytes()


@pytest.mark.parametrize("names, fetched", [
    (("b", "a", "c"), ["c"]),       # another order
    (("d", "a", "b", "c"), ["d", "c"]),  # one more, in front
    (("b",), []),                  # fewer
])
def test_a_post_read_again_ends_with_exactly_the_new_list(library, archive, ffmpeg_present, names, fetched):
    queued(library, "a", "b", "c")
    run_worker(library, Pictures({CDN.format("c"): GiveUp(photos.EXPIRED)}))
    assert row(library, "link-aaaa")["status"] == "failed"
    assert library.want_pictures("link-aaaa", request(*names))
    again = Pictures()
    run_worker(library, again)
    assert again.asked == [CDN.format(n) for n in fetched]
    assert identifiers(saved_paths(library)) == [pid(n) for n in names]
    assert len(identifiers(stored(archive))) == len(set(identifiers(stored(archive))))
    assert row(library, "link-aaaa")["size"] == sum(p.stat().st_size for p in saved_paths(library))


@pytest.mark.parametrize("bad", ["a", "b"])
def test_one_picture_that_cannot_be_kept_is_left_out_and_said(library, archive, ffmpeg_present, bad):
    queued(library, "a", "b")
    pictures = Pictures({CDN.format(bad): photos.BadPicture("A picture is too large.")})
    run_worker(library, pictures)
    found = row(library, "link-aaaa")
    assert (found["status"], found["error"]) == ("done", photos.INCOMPLETE)
    assert identifiers(saved_paths(library)) == [pid(n) for n in "ab" if n != bad]
    assert len(pictures.asked) == 2


def test_a_picture_that_cannot_be_converted_is_left_out(library, archive, ffmpeg_present, monkeypatch):
    def to_jpg(source, target):
        raise photos.BadPicture("A picture could not be made a JPG.")

    monkeypatch.setattr(photos, "to_jpg", to_jpg)
    queued(library, "a", "b")
    run_worker(library, lambda address, target, keep_going: target.write_bytes(jpg_bytes() if "/b." in address else b"\x89PNG"))
    assert (row(library, "link-aaaa")["status"], row(library, "link-aaaa")["error"]) == ("done", photos.INCOMPLETE)
    assert identifiers(saved_paths(library)) == [pid("b")]


def test_a_post_of_which_no_picture_can_be_kept_goes_back_with_the_reason(library, archive, ffmpeg_present, clock):
    queued(library, "a", "b")
    run_worker(library, Pictures({CDN.format(n): photos.BadPicture("A picture is too large.") for n in "ab"}))
    found = row(library, "link-aaaa")
    assert (found["status"], found["error"]) == ("unsupported", "A picture is too large.")
    assert found["finished_at"] == clock.now
    assert library.picture_files() == {} and stored(archive) == [] and library.stale_posts() == 0
    add_post(library, "link-new", 2)
    assert [r["site_id"] for r in library.posts_to_read()] == ["link-new"]


def test_one_expired_address_still_fails_the_whole_post(library, archive, ffmpeg_present):
    queued(library, "a", "b", "c")
    pictures = Pictures({CDN.format("b"): GiveUp(photos.EXPIRED)})
    run_worker(library, pictures)
    assert (row(library, "link-aaaa")["status"], row(library, "link-aaaa")["error"]) == ("failed", photos.EXPIRED)
    assert pictures.asked == [CDN.format("a"), CDN.format("b")] and library.picture_files() == {}


@pytest.mark.parametrize("whole, note", [(True, ""), (False, photos.INCOMPLETE)])
def test_a_post_known_to_be_short_of_pictures_is_done_with_a_note(library, archive, ffmpeg_present, whole, note):
    add_post(library)
    library.want_pictures("link-aaaa", request("a", whole=whole))
    run_worker(library, Pictures())
    assert (row(library, "link-aaaa")["status"], row(library, "link-aaaa")["error"]) == ("done", note)


def test_a_picture_cut_off_on_the_way_is_not_stored_and_the_post_is_tried_again(library, archive, ffmpeg_present, server, clock):
    add_post(library)
    library.want_pictures("link-aaaa", photos.request_for([{"id": pid("a"), "url": server.base + "/short"}], "Ann", ""))
    run_worker(library, photos.fetch)
    assert row(library, "link-aaaa")["status"] == "queued"
    assert library.picture_files() == {} and stored(archive) == []


# the order to the browser
def test_the_hub_may_order_the_browser_to_get_pictures():
    from candy_hub import link

    assert "pictures" in link.COMMANDS
