"""The library, downloader and queue with videos from other sites and lent logins."""

import json
import logging
import sqlite3
import subprocess
from http.cookiejar import CookieJar

import pytest
import yt_dlp

from candy_hub import config, downloader, library as library_module
from candy_hub.downloader import ConnectionProblem, DownloadProblem, GiveUp, NEEDS_LOGIN, NeedsLogin, RateLimited
from candy_hub.library import Library
from helpers import FakeDownload, add, make_worker, videos

pytestmark = pytest.mark.usefixtures("free_space")
SECRET = "very-secret-cookie-value"
PAGE = "https://www.example.com/watch/7"


@pytest.fixture(autouse=True)
def ffmpeg(monkeypatch):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: "ffmpeg")


def request(**changed):
    return {"how": "stream", "url": "https://cdn.example.net/m.m3u8?key=abc", "site": "example.com",
            "referer": PAGE, "agent": "UA", "seconds": 0} | changed


def snatched(library, site_id="web-aaaa", title="", page=PAGE, **changed):
    return library.snatch("web", site_id, page, title, json.dumps(request(**changed)))


def row(library, site_id):
    [found] = [i for status in ("queued", "downloading", "done", "failed", "unsupported")
               for i in library.items(status) if i["site_id"] == site_id]
    return found


def cookies(domain="example.com"):
    return [{"name": "sid", "value": SECRET, "domain": domain}]


# library
def test_snatch_adds_a_new_video(library):
    assert snatched(library, title="T") == "added"
    item = row(library, "web-aaaa")
    assert (item["status"], item["title"], item["source_url"], json.loads(item["request"])) == ("queued", "T", PAGE, request())


@pytest.mark.parametrize("state", ["queued", "failed"])
def test_snatch_again_gives_a_waiting_or_failed_video_the_fresh_address(library, state):
    snatched(library)
    item = library.take_next()
    if state == "failed":
        library.fail(item["id"], "nope")
    else:
        library.requeue(item["id"], "later", 3600)
    assert snatched(library, url="https://cdn.example.net/m.m3u8?key=new") == "again"
    after = row(library, "web-aaaa")
    assert (after["status"], after["error"], after["attempts"], after["next_try_at"]) == ("queued", "", 0, 0)
    assert json.loads(after["request"])["url"].endswith("key=new")
    assert len(library.items("queued")) == 1


@pytest.mark.parametrize("state", ["downloading", "done"])
def test_snatch_leaves_a_video_we_have_alone(library, state):
    snatched(library)
    item = library.take_next()
    if state == "done":
        library.finish(item["id"], title="t", creator="", file_path="x", size=1, duration=None, sha256="a")
    assert snatched(library, url="https://cdn.example.net/other") == "known"
    after = row(library, "web-aaaa")
    assert after["status"] == state and after["request"] == json.dumps(request())


def test_retry_logins_restarts_only_items_waiting_for_a_login(library):
    for name, error, final in (("web-a", NEEDS_LOGIN + ": x", True), ("web-b", NEEDS_LOGIN, False),
                               ("web-c", "Connection problem.", True)):
        snatched(library, name)
        item = library.take_next()
        if final:
            library.fail(item["id"], error)
        else:
            library.requeue(item["id"], error, 3600)
    assert library.retry_logins(NEEDS_LOGIN) == 2
    assert [(row(library, n)["status"], row(library, n)["next_try_at"]) for n in ("web-a", "web-b", "web-c")][:2] == [
        ("queued", 0), ("queued", 0)]
    assert row(library, "web-c")["status"] == "failed"


def test_client_with_finds_the_browser_of_a_token(library):
    first = library.add_client("Chrome", "hash-one")
    second = library.add_client("Edge", "hash-two")
    assert (library.client_with("hash-one"), library.client_with("hash-two"), library.client_with("none")) == (
        first, second, None)


def test_an_existing_library_without_the_request_column_is_upgraded_without_loss(tmp_path):
    path = tmp_path / "old.db"
    old = sqlite3.connect(path)
    schema = library_module.SCHEMA.replace("    request     TEXT NOT NULL DEFAULT '',\n", "")
    assert "request" not in schema
    old.executescript(schema)
    old.execute("INSERT INTO items (site, site_id, status, source_url, title, added_at) "
                "VALUES ('facebook', '11111', 'done', 'u', 'Kept', 1)")
    old.execute("INSERT INTO settings VALUES ('archive_dir', 'D:\\x')")
    old.commit()
    old.close()
    for _ in range(2):  # opening it again must not fail either
        upgraded = Library(path)
        [item] = upgraded.items("done")
        assert (item["title"], item["request"], upgraded.get("archive_dir")) == ("Kept", "", "D:\\x")
        upgraded.close()


# downloader
class FakeYDL:
    made = []
    error = None
    info = {}

    def __init__(self, options):
        self.options, self.cookiejar = options, CookieJar()
        FakeYDL.made.append(self)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download):
        if FakeYDL.error:
            self.options["logger"].error(FakeYDL.error)
            raise yt_dlp.utils.DownloadError(FakeYDL.error)
        path = self.options["outtmpl"]["default"].replace("%%", "%").replace("%(ext)s", "mp4")
        with open(path, "wb") as file:
            file.write(b"v")
        return {"requested_downloads": [{"filepath": path}]} | FakeYDL.info


@pytest.fixture
def ytdlp(monkeypatch):
    FakeYDL.made, FakeYDL.error, FakeYDL.info = [], None, {"duration": 4}
    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    return FakeYDL


def test_download_passes_headers_and_lends_cookies(ytdlp, tmp_path):
    downloader.download("https://example.com/v", tmp_path, ["generic"], lambda p: None, headers={"Referer": PAGE},
                        cookies=[{"name": "sid", "value": "1", "domain": ".example.com", "path": "/", "secure": True}],
                        site="example.com")
    [made] = ytdlp.made
    assert made.options["http_headers"] == {"Referer": PAGE}
    assert made.options["allowed_extractors"] == ["generic"]
    assert made.options["noplaylist"] is True and made.options["playlist_items"] == "1"
    assert "cookiefile" not in made.options and "cookiesfrombrowser" not in made.options
    [cookie] = list(made.cookiejar)
    assert (cookie.name, cookie.value, cookie.domain, cookie.secure) == ("sid", "1", ".example.com", True)


def test_download_without_extractors_lets_ytdlp_choose(ytdlp, tmp_path):
    downloader.download("https://example.com/v", tmp_path, None, lambda p: None)
    assert ytdlp.made[0].options["allowed_extractors"] == ["default"]
    assert ytdlp.made[0].options["http_headers"] == {} and not list(ytdlp.made[0].cookiejar)


def test_download_measures_the_file_when_the_site_states_no_length(ytdlp, tmp_path, monkeypatch):
    ytdlp.info = {}
    monkeypatch.setattr(downloader, "measure", lambda path: 7.5)
    assert downloader.download("https://example.com/v", tmp_path, None, lambda p: None).duration == 7.5


@pytest.mark.parametrize("message, kind, reason", [
    ("HTTP Error 429: Too Many Requests", RateLimited, "example.com asked us to slow down."),
    ("HTTP Error 503", DownloadProblem, "Connection problem at example.com."),
    ("Unsupported URL: x", DownloadProblem, "example.com did not hand over the video."),
    ("This video is private video, log in", NeedsLogin, NEEDS_LOGIN),
])
def test_download_problems_name_the_site(ytdlp, tmp_path, message, kind, reason):
    ytdlp.error = message
    with pytest.raises(kind) as caught:
        downloader.download("https://example.com/v", tmp_path, None, lambda p: None, site="example.com")
    assert str(caught.value).startswith(reason)


def test_download_logs_no_query_of_an_address(ytdlp, tmp_path, caplog):
    ytdlp.error = "HTTP Error 403 at https://cdn.example.net/a.m3u8?token=SECRETKEY&x=1 and http://b.example/c?k=OTHERKEY"
    caplog.set_level(logging.DEBUG)
    with pytest.raises(DownloadProblem):
        downloader.download("https://example.com/v", tmp_path, None, lambda p: None)
    assert "cdn.example.net/a.m3u8" in caplog.text
    assert "SECRETKEY" not in caplog.text and "OTHERKEY" not in caplog.text


@pytest.mark.parametrize("output, seconds", [
    (b"  Duration: 00:01:02.50, start: 0", 62.5), (b"  Duration: 01:00:00.00,", 3600), (b"  Duration: N/A,", None), (b"", None)])
def test_measure_reads_the_length_ffmpeg_reports(monkeypatch, tmp_path, output, seconds):
    monkeypatch.setattr(downloader.subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, 1, stderr=output))
    assert downloader.measure(tmp_path / "v.mp4") == seconds


@pytest.mark.parametrize("error", [OSError("no"), subprocess.TimeoutExpired("ffmpeg", 30)])
def test_measure_gives_nothing_when_ffmpeg_fails(monkeypatch, tmp_path, error):
    def run(*args, **kwargs):
        raise error

    monkeypatch.setattr(downloader.subprocess, "run", run)
    assert downloader.measure(tmp_path / "v.mp4") is None


def test_measure_without_ffmpeg_gives_nothing(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    assert downloader.measure(tmp_path / "v.mp4") is None


# worker
def test_a_web_item_uses_its_own_folder_tag_and_headers(library, archive):
    snatched(library)
    download = FakeDownload(creator="")
    assert make_worker(library, download).step()
    assert download.calls[0][0] == "https://cdn.example.net/m.m3u8?key=abc" and download.calls[0][2] == ["generic"]
    assert download.more[0] == {"headers": {"Referer": PAGE, "User-Agent": "UA"}, "site": "example.com", "cookies": []}
    [path] = videos(archive)
    assert path.relative_to(archive).parts[:2] == ("example.com", "Videos") and "web-aaaa" in path.name
    assert row(library, "web-aaaa")["status"] == "done"


def test_a_web_item_already_in_the_archive_is_not_downloaded_again(library, archive):
    snatched(library)
    make_worker(library, FakeDownload()).step()
    library._write("DELETE FROM items")
    snatched(library)
    download = FakeDownload()
    make_worker(library, download).step()
    assert download.calls == [] and row(library, "web-aaaa")["status"] == "done"


def test_a_web_item_gets_the_lent_login_of_its_own_site_only(library, archive):
    snatched(library)
    download = FakeDownload()
    worker = make_worker(library, download)
    worker.use_login("example.com", cookies())
    worker.use_login("example.org", cookies("example.org"))
    worker.step()
    assert [c["domain"] for c in download.more[0]["cookies"]] == ["example.com"]


def test_facebook_is_tried_without_a_login_first_then_with_it(library, archive, clock):
    add(library, "11111")
    download = FakeDownload(raises=NeedsLogin(NEEDS_LOGIN))
    worker = make_worker(library, download)
    asked = []
    worker.ask_login = asked.append
    worker.use_login("facebook.com", cookies("facebook.com"))
    worker.step()
    assert not download.more[0].get("cookies") and asked == ["facebook.com"]
    download.raises = None
    clock.now += 7 * 24 * 3600
    worker.use_login("facebook.com", cookies(".facebook.com"))
    worker.step()
    assert [c["value"] for c in download.more[1]["cookies"]] == [SECRET]
    assert row(library, "11111")["status"] == "done"


def test_a_login_from_the_browser_restarts_what_waited_for_it(library, archive):
    add(library, "11111")
    download = FakeDownload(raises=NeedsLogin(NEEDS_LOGIN))
    worker = make_worker(library, download)
    worker.step()
    assert not worker.step()  # waiting for its retry time
    assert worker.use_login("facebook.com", cookies("facebook.com")) == 1
    download.raises = None
    assert worker.step() and row(library, "11111")["status"] == "done"


def test_taking_a_login_back_restarts_nothing(library, archive):
    add(library, "11111")
    worker = make_worker(library, FakeDownload(raises=NeedsLogin(NEEDS_LOGIN)))
    worker.step()
    assert worker.use_login("facebook.com", []) == 0
    assert not worker.step()


def test_a_web_login_failure_asks_for_that_site(library, archive):
    snatched(library)
    worker = make_worker(library, FakeDownload(raises=NeedsLogin(NEEDS_LOGIN)))
    asked = []
    worker.ask_login = asked.append
    worker.step()
    assert asked == ["example.com"]


@pytest.mark.parametrize("problem", [RateLimited("slow"), DownloadProblem("bad"), NeedsLogin(NEEDS_LOGIN),
                                     ConnectionProblem("Connection problem.")])
def test_another_sites_trouble_never_holds_the_queue_or_probes_facebook(library, archive, problem):
    for n in range(config.FAILURES_BEFORE_HOLD + 1):
        snatched(library, f"web-{n}")
    probes = []
    worker = make_worker(library, FakeDownload(raises=problem), answers_fn=lambda *a: probes.append(a) or False)
    for _ in range(config.FAILURES_BEFORE_HOLD + 1):
        assert worker.step()
    assert probes == [] and worker.waiting_reason() is None


def test_a_facebook_rate_limit_still_holds_the_queue(library, archive):
    add(library, "11111")
    worker = make_worker(library, FakeDownload(raises=RateLimited("slow")))
    worker.step()
    assert worker.waiting_reason()[0] == "hold"


@pytest.mark.parametrize("expected, got, failed", [
    (600, 30, True), (31, 15, True), (600, 299, True), (600, 300, False), (600, 601, False), (30, 5, False),
    (0, 5, False), (600, None, False),
])
def test_a_result_shorter_than_half_the_expected_length_fails_as_an_ad(library, archive, expected, got, failed):
    snatched(library, seconds=expected)
    make_worker(library, FakeDownload(duration=got)).step()
    item = row(library, "web-aaaa")
    assert item["status"] == ("failed" if failed else "done")
    assert ("probably an ad" in item["error"]) == failed
    assert bool(videos(archive)) != failed


def test_no_cookie_reaches_the_library_the_log_or_any_file(library, archive, tmp_path, caplog):
    caplog.set_level(logging.DEBUG)
    for n, problem in enumerate((None, NeedsLogin(NEEDS_LOGIN), GiveUp("gone"), RuntimeError("boom"), OSError("disk"))):
        worker = make_worker(library, FakeDownload(raises=problem))
        worker.use_login("example.com", cookies())
        snatched(library, f"web-{n}")
        assert worker.step()
    library.copy_to(tmp_path / "copy.db")
    assert SECRET not in caplog.text
    holding = [p for p in tmp_path.rglob("*") if p.is_file() and SECRET.encode() in p.read_bytes()]
    assert holding == []
