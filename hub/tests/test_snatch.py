"""snatch.py: which addresses the hub accepts, what it keeps of a snatched video, and lent logins."""

import json

import pytest

from candy_hub import facebook, snatch


@pytest.mark.parametrize("address, host", [
    ("https://example.com/v", "example.com"),
    ("http://Video.Example.co.uk:8080/a?b=1#c", "video.example.co.uk"),
    ("https://example.com./v", "example.com"),
    ("https://bücher.example.com/v", "xn--bcher-kva.example.com"),
    ("https://παράδειγμα.ελ/v", "xn--hxajbheg2az3al.xn--qxam"),
    ("https://8.8.8.8/v", "8.8.8.8"),
])
def test_outside_host_accepts_a_normal_web_address(address, host):
    assert snatch.outside_host(address) == host


@pytest.mark.parametrize("address", [
    "", "example.com", "//example.com/x", "ftp://example.com/x", "file:///C:/x", "blob:https://example.com/1",
    "data:video/mp4;base64,AAAA", "javascript:alert(1)",
    "http://localhost/", "http://LOCALHOST.:8765/", "http://app.localhost/", "http://nas/", "http://printer.local/",
    "http://box.internal/", "http://router.home.arpa/",
    "http://127.0.0.1:8765/", "http://127.1/", "http://10.0.0.5/", "http://192.168.1.1/", "http://172.16.0.1/",
    "http://169.254.169.254/", "http://0.0.0.0/", "http://100.64.0.1/", "http://[::1]/", "http://[fe80::1]/",
    "http://2130706433/", "http://0x7f.1/", "http://0x7f000001/", "http://0177.0.0.1/", "http://127.0.0.0x1/",
    "http://１２７.０.０.１/",
    "http://user@example.com/", "http://user:pw@example.com/", "http://127.0.0.1\\@example.com/",
    "http://example.com:99999/", "http://example.com:abc/",
    "https://example.com/a\\b", "http://127.0.0.1\\.example.com/", "https://example.com\\x.example.net/",
    "http://exa mple.com/", "http://example.com/\n", "http://a..b.com/", "http://" + "a" * 70 + ".com/",
    "https://example.com/" + "a" * 8000,
])
def test_outside_host_refuses_anything_else(address):
    assert snatch.outside_host(address) == ""


@pytest.mark.parametrize("address", ["http://nas.lan/", "http://router.home/"])
def test_outside_host_refuses_home_router_names(address):
    assert snatch.outside_host(address) == ""


@pytest.mark.parametrize("value", [None, 5, b"https://example.com/", ["https://example.com/"], {}])
def test_outside_host_of_a_non_text_is_empty(value):
    assert snatch.outside_host(value) == ""


def data(**changed):
    return {"how": "stream", "url": "https://cdn.example.net/v/master.m3u8?key=one",
            "page": "https://www.example.com/watch/7", "seconds": 125, "referer": "https://player.example.org/e/7",
            "agent": "Mozilla/5.0"} | changed


def test_read_gives_id_page_and_request():
    site_id, page, request = snatch.read(data())
    assert site_id.startswith("web-") and len(site_id) == 20
    assert page == "https://www.example.com/watch/7"
    assert request == {"how": "stream", "url": "https://cdn.example.net/v/master.m3u8?key=one", "site": "example.com",
                       "referer": "https://player.example.org/e/7", "agent": "Mozilla/5.0", "seconds": 125.0}


def test_read_keeps_the_id_when_only_the_keys_of_the_media_address_change():
    one = snatch.read(data())[0]
    other = snatch.read(data(url="https://cdn2.example.net/v/master.m3u8?key=two&exp=5",
                             page="https://www.example.com/watch/7#t=30"))[0]
    assert one == other


@pytest.mark.parametrize("changed", [{"url": "https://cdn.example.net/v/other.m3u8"},
                                     {"page": "https://www.example.com/watch/8"},
                                     {"page": "https://www.example.com/watch?v=8"}])
def test_read_gives_another_video_another_id(changed):
    assert snatch.read(data(**changed))[0] != snatch.read(data())[0]


def test_read_identifies_a_page_item_by_its_page_alone():
    one = snatch.read(data(how="page", url="https://www.example.com/watch/7"))[0]
    other = snatch.read(data(how="page", url="https://www.example.com/watch/7?utm=1"))[0]
    assert one == other


@pytest.mark.parametrize("name", ["url", "page"])
@pytest.mark.parametrize("address", [None, "", "blob:https://example.com/x", "http://192.168.0.2/v.mp4"])
def test_read_refuses_an_unusable_address(name, address):
    with pytest.raises(ValueError, match="no address the hub can use"):
        snatch.read(data(**{name: address}))


@pytest.mark.parametrize("how", [None, "", "torrent", 1])
def test_read_refuses_an_unknown_kind(how):
    with pytest.raises(ValueError, match="Reload the extension"):
        snatch.read(data(how=how))


@pytest.mark.parametrize("seconds", [-1, -0.5, float("-inf")])
def test_read_refuses_a_live_stream(seconds):
    with pytest.raises(ValueError, match="Live streams"):
        snatch.read(data(seconds=seconds))


@pytest.mark.parametrize("seconds, kept", [(None, 0), ("60", 0), (True, 0), (float("nan"), 0), (0, 0), (90.5, 90.5),
                                           (float("inf"), 1e6), (10**12, 1e6)])
def test_read_keeps_only_a_usable_length(seconds, kept):
    assert snatch.read(data(seconds=seconds))[2]["seconds"] == kept


@pytest.mark.parametrize("referer", [None, "", "http://127.0.0.1:8765/", "not an address"])
def test_read_uses_the_page_when_the_referer_is_unusable(referer):
    assert snatch.read(data(referer=referer))[2]["referer"] == "https://www.example.com/watch/7"


@pytest.mark.parametrize("agent", [None, 3, "a\r\nCookie: x", "é", "a" * 2001])
def test_read_drops_an_unsafe_browser_name(agent):
    assert snatch.read(data(agent=agent))[2]["agent"] == ""


def item(site_id="web-1", **request):
    return {"site": "web", "site_id": site_id, "source_url": "https://example.com/p",
            "request": json.dumps({"how": "stream", "url": "https://cdn.example.net/a.m3u8", "site": "example.com",
                                   "referer": "https://example.com/p", "agent": "UA", "seconds": 100} | request)}


def test_job_for_a_facebook_item_is_as_before():
    job = snatch.job_for({"site": "facebook", "site_id": "123", "source_url": "https://www.facebook.com/watch/?v=123",
                          "request": ""})
    assert (job.url, job.folder, job.tag, job.name, job.host, job.extractors, job.headers, job.seconds) == (
        "https://www.facebook.com/watch/?v=123", facebook.FOLDER, "fb-123", "Facebook", "facebook.com",
        facebook.EXTRACTORS, {}, 0)


@pytest.mark.parametrize("how", ["stream", "file"])
def test_job_for_a_web_stream_sends_headers_and_uses_the_generic_reader(how):
    job = snatch.job_for(item(how=how))
    assert (job.url, job.folder, job.tag, job.name, job.host, job.extractors, job.seconds) == (
        "https://cdn.example.net/a.m3u8", "example.com", "web-1", "example.com", "example.com", ["generic"], 100)
    assert job.headers == {"Referer": "https://example.com/p", "User-Agent": "UA"}


def test_job_for_a_web_page_leaves_reader_and_headers_to_ytdlp():
    job = snatch.job_for(item(how="page", url="https://example.com/p"))
    assert (job.extractors, job.headers) == (None, {})


def test_job_for_leaves_out_empty_headers():
    assert snatch.job_for(item(referer="", agent="")).headers == {}


@pytest.mark.parametrize("address, name", [("https://www.youtube.com/watch?v=aaaaaaaaaaa", "youtube"),
                                           ("https://vimeo.com/76979871", "vimeo")])
def test_supported_names_a_site_ytdlp_knows(address, name):
    assert snatch.supported(address) == name


@pytest.mark.parametrize("address", ["https://example.com/some/page", "http://127.0.0.1/watch?v=aaaaaaaaaaa", "nonsense"])
def test_supported_is_empty_for_other_pages(address):
    assert snatch.supported(address) == ""


def cookie(domain="example.com", name="sid", value="secret", **more):
    return {"name": name, "value": value, "domain": domain} | more


def test_keep_takes_only_cookies_of_that_site():
    logins = snatch.Logins()
    kept = logins.keep("example.com", [cookie(), cookie(".example.com", "b"), cookie("cdn.example.com", "c"),
                                       cookie("example.org", "d"), cookie("notexample.com", "e"),
                                       cookie("com", "f"), "junk", cookie(value=5), cookie(value="x" * 9000), {}])
    assert kept == 3
    assert [c["name"] for c in logins.find("example.com")] == ["sid", "b", "c"]


def test_keep_fills_in_path_and_secure():
    logins = snatch.Logins()
    logins.keep("example.com", [cookie(path=7), cookie(name="b", path="/v", secure=True)])
    assert [(c["path"], c["secure"]) for c in logins.find("example.com")] == [("/", False), ("/v", True)]


def test_find_serves_subdomains_but_no_other_site():
    logins = snatch.Logins()
    logins.keep("example.com", [cookie()])
    assert logins.find("video.example.com")
    assert logins.find("notexample.com") == [] and logins.find("example.org") == []


def test_keep_with_an_empty_list_forgets_the_site_only():
    logins = snatch.Logins()
    logins.keep("example.com", [cookie()])
    logins.keep("example.org", [cookie("example.org")])
    assert logins.keep("example.com", []) == 0
    assert logins.find("example.com") == [] and logins.find("example.org")


def test_a_login_lasts_24_hours(clock):
    logins = snatch.Logins()
    logins.keep("example.com", [cookie()])
    clock.now += 24 * 3600 - 1
    assert logins.find("example.com")
    clock.now += 2
    assert logins.find("example.com") == []


def test_keep_reads_at_most_500_cookies():
    assert snatch.Logins().keep("example.com", [cookie(name=str(n)) for n in range(600)]) == 500


def same(how="stream", title="Film", seconds=600, old_title="Film", old_seconds=600):
    return snatch.same_video(title, {"how": how, "seconds": seconds}, old_title, {"seconds": old_seconds})


@pytest.mark.parametrize("found", [
    {}, {"seconds": 612}, {"seconds": 588}, {"seconds": 13, "old_seconds": 10}, {"seconds": 0}, {"old_seconds": 0},
    {"title": ""}, {"old_title": ""}, {"title": "(3) Film"}, {"old_title": "(12) Film"}, {"title": "(99+) Film"},
    {"how": "page", "title": "Other", "seconds": 5},
])
def test_same_video_allows_small_differences_and_unknowns(found):
    assert same(**found) is True


@pytest.mark.parametrize("found", [
    {"seconds": 613}, {"seconds": 587}, {"seconds": 14, "old_seconds": 10}, {"title": "Other"},
    {"title": "Film (3)"}, {"title": "(part 2) Film"}, {"how": "file", "title": "Other"},
])
def test_same_video_tells_another_length_or_title_apart(found):
    assert same(**found) is False


def test_same_video_of_an_item_without_a_stored_length_goes_by_the_title():
    assert snatch.same_video("Film", {"how": "stream", "seconds": 600}, "Film", {}) is True
