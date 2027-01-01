"""Sites with own names, their videos and pictures, and the page of who posted a video."""

import json

import pytest
import yt_dlp

from candy_hub import config, downloader
from candy_hub.access import Access
from candy_hub.app import bridge as bridge_module
from candy_hub.app.bridge import Bridge
from candy_hub.app.videos import VideoList
from candy_hub.downloader import DownloadProblem, creator_link
from candy_hub.library import Library
from candy_hub.service import Hub
from helpers import FakeDownload, Manual, add, finish, make_worker
from test_downloader import FakeYDL, produces, run, ydl  # noqa: F401  (fixture)

pytestmark = pytest.mark.usefixtures("free_space")

PAGE = "https://www.facebook.com/100000001"


def web(library, site_id, request, title="w"):
    library.add_item("web", site_id, f"https://example.com/{site_id}", title, True)
    library._write("UPDATE items SET request=? WHERE site_id=?", (request, site_id))
    item = library.take_next()
    library.finish(item["id"], title=title, creator="", file_path="f", size=1, duration=None, sha256=site_id)
    return item["id"]


def asked(site, how="page"):
    return json.dumps({"how": how, "site": site, "url": f"https://{site}/v"})


def post(library, key, title="p", url=None):
    """A saved post with one picture."""
    library.add_item("facebook", key, url or f"https://www.facebook.com/groups/1/posts/{key}/", title, False)
    [row] = library._rows("SELECT id FROM items WHERE site_id=?", (key,))
    library.finish_pictures(row["id"], title=title, creator="", creator_url="",
                            files=[(f"{key}-1.jpg", 1, f"{key}a"), (f"{key}-2.jpg", 1, f"{key}b")])
    return row["id"]


@pytest.fixture
def two_sites(library):
    finish(library, "11111", title="One")
    finish(library, "22222", title="Two")
    web(library, "a", asked("video.example"), "Three")
    post(library, "link-a", "Four")
    library.file_under("facebook", "700001", "Cooking", ["11111", "link-a"])
    return library


def summary(library):
    return [(g["site"], g["name"], g["original"], g["count"], g["videos"], g["pictures"]) for g in library.groups()]


def titles(library, status="done", **more):
    return sorted(row["title"] for row in library.items(status, **more))


# groups
def test_an_empty_library_has_no_groups(library):
    assert library.groups() == []


def test_every_site_counts_its_videos_and_its_posts_with_pictures(two_sites):
    assert summary(two_sites) == [
        ("facebook", "Facebook", "Facebook", 3, 2, 1),  # a post with two pictures counts once
        ("video.example", "video.example", "video.example", 1, 1, 0),
    ]


def test_a_site_with_only_posts_counts_no_videos(library):
    post(library, "link-a")
    assert summary(library) == [("facebook", "Facebook", "Facebook", 1, 0, 1)]


def test_groups_say_nothing_of_collections(two_sites):
    assert all("collections" not in group for group in two_sites.groups())


def test_facebook_comes_first_and_the_others_by_name(two_sites):
    web(two_sites, "b", asked("another.example"))
    two_sites.name_site("facebook", "zzz")
    two_sites.name_site("video.example", "\u00c1aa")
    assert [g["site"] for g in two_sites.groups()] == ["facebook", "video.example", "another.example"]


@pytest.mark.parametrize("request_text", ["", "not json", "{}", "[1]"])
def test_a_web_video_without_a_readable_site_is_under_other_sites(library, request_text):
    web(library, "a", request_text)
    assert summary(library) == [("web", "Other sites", "Other sites", 1, 1, 0)]
    assert len(library.items("done", group="web")) == 1


def test_waiting_videos_make_no_group(library):
    add(library, "11111")
    assert library.groups() == []


# the kind filter
@pytest.mark.parametrize("kind, expected", [
    ("", ["Four", "One", "Three", "Two"]), ("videos", ["One", "Three", "Two"]), ("pictures", ["Four"]),
])
def test_items_can_be_limited_to_a_kind(two_sites, kind, expected):
    assert titles(two_sites, kind=kind) == expected


@pytest.mark.parametrize("group, kind, expected", [
    ("facebook", "", ["Four", "One", "Two"]),
    ("facebook", "videos", ["One", "Two"]),
    ("facebook", "pictures", ["Four"]),
    ("video.example", "videos", ["Three"]),
    ("video.example", "pictures", []),
    ("nowhere", "", []),
])
def test_a_kind_can_be_limited_to_a_site(two_sites, group, kind, expected):
    assert titles(two_sites, group=group, kind=kind) == expected


def test_a_kind_can_be_searched(two_sites):
    assert titles(two_sites, kind="videos", search="o") == ["One", "Two"]
    assert titles(two_sites, kind="pictures", search="o") == ["Four"]
    assert titles(two_sites, kind="pictures", search="one") == []
    assert titles(two_sites, group="facebook", kind="videos", search="two") == ["Two"]


def test_a_kind_can_be_limited_to_a_collection(two_sites):
    number = two_sites.collections()[0]["id"]
    assert titles(two_sites, collection=number, kind="videos") == ["One"]
    assert titles(two_sites, collection=number, kind="pictures") == ["Four"]


def test_the_video_list_shows_one_site_and_kind(qapp, two_sites):
    model = VideoList(two_sites, Manual(auto=True))
    listed = lambda: sorted(model.at(n)["title"] for n in range(model.rowCount()))
    model.show("", "", "newest", "video.example")
    assert listed() == ["Three"]
    model.show("", "videos", "newest", "facebook")
    assert listed() == ["One", "Two"]
    model.show("", "pictures", "newest", "facebook")
    assert listed() == ["Four"]
    model.show("", "", "newest")
    assert model.rowCount() == 4


# own names
def test_an_own_site_name_is_kept_over_a_restart(tmp_path):
    first = Library(tmp_path / "a.db")
    finish(first, "11111")
    first.name_site("facebook", "\u03a6\u03b1\u03b3\u03b7\u03c4\u03ac")
    first.close()
    again = Library(tmp_path / "a.db")
    [group] = again.groups()
    assert (group["name"], group["original"]) == ("\u03a6\u03b1\u03b3\u03b7\u03c4\u03ac", "Facebook")
    again.close()


@pytest.mark.parametrize("back", ["", "Facebook"])
def test_a_site_gets_its_name_back(two_sites, back):
    two_sites.name_site("facebook", "FB")
    two_sites.name_site("facebook", back)
    assert two_sites.groups()[0]["name"] == "Facebook"
    assert two_sites._rows("SELECT * FROM site_labels") == []


def test_a_new_site_name_changes_the_version(two_sites):
    before = two_sites.version()
    two_sites.name_site("facebook", "FB")
    assert two_sites.version() != before


@pytest.fixture
def hub(library, monkeypatch):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    return Hub(library, make_worker(library, FakeDownload()), Access(library))


@pytest.mark.parametrize("typed, kept", [
    ("  My \n\t food  ", "My food"), ("x" * 300, "x" * 200), ("   ", "Facebook"), ("a\x00b\ud83c", None),
])
def test_a_typed_site_name_is_tidied_and_cut(hub, two_sites, typed, kept):
    hub.name_site("facebook", typed)
    name = two_sites.groups()[0]["name"]
    name.encode()  # can be stored and shown
    assert kept is None or name == kept


def test_the_state_holds_the_groups(hub, two_sites):
    assert [group["site"] for group in hub.state()["groups"]] == ["facebook", "video.example"]


def test_the_window_hears_of_groups_only_when_they_change(qapp, hub, two_sites):
    bridge = Bridge(hub, Manual(auto=True))
    heard = []
    bridge.groupsChanged.connect(lambda: heard.append([g["name"] for g in bridge.groups]))
    bridge.look()
    hub.worker.set_paused(True)
    bridge.look()
    assert heard == []
    bridge.nameSite("facebook", "FB")
    post(two_sites, "link-b")
    bridge.look()
    assert len(heard) == 2 and heard[-1][0] == "FB"
    assert (bridge.groups[0]["videos"], bridge.groups[0]["pictures"]) == (2, 2)


# the creator's page
@pytest.mark.parametrize("info, link", [
    ({"uploader_url": "https://a.example/u", "channel_url": "https://b.example/c"}, "https://a.example/u"),
    ({"channel_url": "http://b.example/c"}, "http://b.example/c"),
    ({"uploader_url": "javascript:alert(1)", "channel_url": "https://b.example/c"}, "https://b.example/c"),
    ({"uploader_url": "file:///C:/x"}, ""),
    ({"uploader_url": "https://"}, ""),
    ({"uploader_url": "https://a.example/" + "x" * 2000}, ""),
    ({"uploader_url": 5}, ""),
    ({"extractor_key": "Facebook", "uploader_id": "100000001"}, PAGE),
    ({"extractor_key": "FacebookReel", "uploader_id": 100000001}, PAGE),
    ({"extractor_key": "Facebook", "uploader_id": "pfbid02abcDEF123"}, "https://www.facebook.com/pfbid02abcDEF123"),
    ({"extractor_key": "Facebook", "uploader_id": "../login"}, ""),
    ({"extractor_key": "Facebook", "uploader_id": "1234"}, ""),
    ({"extractor_key": "Youtube", "uploader_id": "100000001"}, ""),
    ({}, ""),
])
def test_creator_link(info, link):
    assert creator_link(info) == link


def test_a_download_brings_the_creator_page(tmp_path, ydl):  # noqa: F811
    ydl.behaviour = produces(tmp_path, uploader_url="https://a.example/u")
    assert run(tmp_path).creator_url == "https://a.example/u"


@pytest.mark.parametrize("info, link", [
    ({"uploader_url": "https://a.example/u"}, "https://a.example/u"),
    ({"entries": [None, {"uploader_url": "https://a.example/e"}]}, "https://a.example/e"),
    ({"entries": [None]}, ""),
    (None, ""),
])
def test_find_creator_asks_the_site(ydl, info, link):  # noqa: F811
    ydl.behaviour = lambda options: info
    assert downloader.find_creator("u", ["facebook.*"]) == link
    assert ydl.options["ignore_no_formats_error"] is True and ydl.options["noplaylist"] is True


def test_find_creator_never_downloads(monkeypatch):
    seen = []

    class Watching(FakeYDL):
        def extract_info(self, url, download):
            seen.append(download)
            return {}

    monkeypatch.setattr(yt_dlp, "YoutubeDL", Watching)
    downloader.find_creator("u", None)
    assert seen == [False]


def test_find_creator_explains_a_refusal(ydl):  # noqa: F811
    def refuse(options):
        raise yt_dlp.utils.DownloadError("HTTP Error 404: Not Found")

    ydl.behaviour = refuse
    with pytest.raises(DownloadProblem, match="no longer available"):
        downloader.find_creator("u", None)


def test_the_worker_keeps_the_creator_page(library, archive):
    class WithPage(FakeDownload):
        def __call__(self, *args, **more):
            result = super().__call__(*args, **more)
            result.creator_url = PAGE
            return result

    add(library, "11111")
    assert make_worker(library, WithPage()).step() is True
    assert library.items("done")[0]["creator_url"] == PAGE


@pytest.fixture
def lookups(monkeypatch):
    """Stands in for downloader.find_creator: answers in turn, the last one for ever."""
    calls, answers = [], [PAGE]

    def find(url, extractors, **more):
        calls.append((url, extractors, more))
        answer = answers.pop(0) if len(answers) > 1 else answers[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    monkeypatch.setattr(downloader, "find_creator", find)
    return calls, answers


def test_a_stored_creator_page_needs_no_lookup(hub, library, lookups):
    number = finish(library, "11111")
    library.set_creator_url(number, "https://a.example/u")
    assert hub.creator_page(number) == "https://a.example/u" and lookups[0] == []


def test_an_older_video_is_looked_up_once(hub, library, lookups):
    number = finish(library, "11111")
    assert [hub.creator_page(number), hub.creator_page(number)] == [PAGE, PAGE]
    assert [(url, more) for url, _, more in lookups[0]] == [("https://www.facebook.com/watch/?v=11111", {})]


def test_a_web_video_is_looked_up_with_its_site_and_login(hub, library, lookups):
    number = web(library, "a", asked("video.example"))
    hub.worker.logins.keep("video.example", [{"name": "s", "value": "1", "domain": "video.example", "path": "/"}])
    hub.creator_page(number)
    [(url, extractors, more)] = lookups[0]
    assert url == "https://video.example/v" and extractors is None
    assert more["site"] == "video.example" and more["cookies"] == hub.worker.logins.find("video.example") != []


@pytest.mark.parametrize("answer, reason", [
    ("", "does not say where the creator's page is"),
    (DownloadProblem("Needs a login."), "could not be looked up. Needs a login"),
])
def test_a_missing_creator_page_has_a_reason_and_is_asked_again(hub, library, lookups, answer, reason):
    number = finish(library, "11111")
    lookups[1][:] = [answer, PAGE]
    with pytest.raises(ValueError, match=reason):
        hub.creator_page(number)
    assert hub.creator_page(number) == PAGE


def test_the_creator_of_a_video_that_is_gone(hub, lookups):
    with pytest.raises(ValueError, match="no longer in the library"):
        hub.creator_page(999)


@pytest.fixture
def opened(monkeypatch):
    found = []
    monkeypatch.setattr(bridge_module.QDesktopServices, "openUrl", lambda url: found.append(url.toString()))
    return found


@pytest.fixture
def clicking(qapp, hub):
    work = Manual()
    bridge = Bridge(hub, work)
    said = []
    bridge.said.connect(lambda text, bad: said.append((text, bad)))
    return bridge, work, said


def test_the_creator_page_opens_in_the_browser(clicking, library, lookups, opened):
    bridge, work, said = clicking
    bridge.openCreator(finish(library, "11111"))
    assert opened == []
    work.finish()
    assert opened == [PAGE] and [bad for _, bad in said] == [False]


def test_more_clicks_while_looking_up_do_nothing(clicking, library, lookups, opened):
    bridge, work, said = clicking
    number = finish(library, "11111")
    for _ in range(3):
        bridge.openCreator(number)
    assert len(work.jobs) == 1 and len(said) == 1
    work.finish()
    bridge.openCreator(number)  # done: a click works again
    work.finish()
    assert opened == [PAGE, PAGE]


def test_a_failed_lookup_says_why_and_can_be_tried_again(clicking, library, lookups, opened):
    bridge, work, said = clicking
    lookups[1][:] = ["", PAGE]
    number = finish(library, "11111")
    bridge.openCreator(number)
    work.finish()
    assert opened == [] and said[-1][1] is True and "does not say" in said[-1][0]
    bridge.openCreator(number)
    work.finish()
    assert opened == [PAGE]


def test_a_third_lookup_waits_until_one_of_two_has_ended(clicking, library, lookups, opened):
    bridge, work, said = clicking
    first, second, third = (finish(library, video_id) for video_id in ("11111", "22222", "33333"))
    for number in (first, second, third):
        bridge.openCreator(number)
    assert len(work.jobs) == 2
    assert said[-1] == ("Two creators are still being looked up. Try again in a moment.", True)
    work.finish()
    bridge.openCreator(third)
    assert len(work.jobs) == 2 and said[-1][1] is False


def test_a_lookup_that_fails_makes_room_too(clicking, library, lookups, opened):
    bridge, work, said = clicking
    first, second, third = (finish(library, video_id) for video_id in ("11111", "22222", "33333"))
    lookups[1][:] = [DownloadProblem("Needs a login."), PAGE]
    bridge.openCreator(first)
    bridge.openCreator(second)
    work.finish()
    bridge.openCreator(third)
    assert len(work.jobs) == 2


def test_find_creator_gives_up_quickly(ydl):  # noqa: F811
    ydl.behaviour = lambda options: {}
    downloader.find_creator("u", None)
    assert 0 < ydl.options["socket_timeout"] <= 10
    assert ydl.options["retries"] == 0 and ydl.options["extractor_retries"] == 0
