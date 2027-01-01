"""Skipping and removing items from the download lists, and bringing them back."""

import sqlite3

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest
from starlette.testclient import TestClient

from candy_hub import config
from candy_hub.access import Access
from candy_hub.library import Library
from candy_hub.service import Hub
from candy_hub.web import create_app
from helpers import FakeDownload, add, finish, make_worker
from test_app_qml import (clip, filled, items, one, ready, run, settle,  # noqa: F401
                          warnings, window)

pytestmark = pytest.mark.usefixtures("free_space")

URL = "https://www.facebook.com/watch/?v="
LISTS = ("queued", "downloading", "done", "failed", "unsupported", "skipped")


def row(library, video_id):
    return library._rows("SELECT * FROM items WHERE site_id=?", (video_id,))[0]


def ids(library, status):
    return [item["site_id"] for item in library.items(status)]


def queued(library, video_id="11111"):
    add(library, video_id)
    return row(library, video_id)["id"]


def failed(library, video_id="11111", reason="It is private"):
    item_id = queued(library, video_id)
    assert library.take_next()["id"] == item_id
    library.fail(item_id, reason)
    return item_id


def unsupported(library, video_id="11111"):
    library.add_item("facebook", video_id, "https://example.com/p", "A post", False)
    return row(library, video_id)["id"]


MAKE = {"queued": queued, "failed": failed, "unsupported": unsupported}


# skip
@pytest.mark.parametrize("kind, status", [("queued", "failed"), ("failed", "failed"), ("unsupported", "unsupported")])
def test_a_skipped_item_is_only_in_the_skipped_list_and_count(library, clock, kind, status):
    item_id = MAKE[kind](library)
    assert library.skip(item_id) is True
    assert row(library, "11111")["status"] == status
    assert {name: ids(library, name) for name in LISTS} == dict.fromkeys(LISTS, []) | {"skipped": ["11111"]}
    assert library.counts() == dict.fromkeys(LISTS, 0) | {"skipped": 1}


@pytest.mark.parametrize("kind", ["downloading", "done"])
def test_skip_refuses_a_video_that_is_downloading_or_saved(library, kind):
    if kind == "done":
        item_id = finish(library, "11111")
    else:
        item_id = queued(library)
        library.take_next()
    hub = Hub(library, make_worker(library, FakeDownload()), Access(library))
    with pytest.raises(ValueError, match="being downloaded right now, or is already gone"):
        hub.skip(item_id)
    assert row(library, "11111")["status"] == kind and row(library, "11111")["skipped"] == 0


def test_skip_refuses_an_unknown_item_and_a_second_skip(library):
    assert library.skip(999) is False
    item_id = queued(library)
    assert library.skip(item_id) is True
    assert library.skip(item_id) is False


def test_the_skipped_list_has_the_latest_removed_first(library, clock):
    first, second = queued(library, "11111"), queued(library, "22222")
    for item_id in (second, first):
        clock.now += 10
        library.skip(item_id)
    assert ids(library, "skipped") == ["11111", "22222"]


# remove all failed
def test_skip_failed_takes_every_failed_item_and_nothing_else(library):
    failed(library, "11111")
    failed(library, "22222")
    queued(library, "33333")
    unsupported(library, "44444")
    assert library.skip_failed() == 2
    assert sorted(ids(library, "skipped")) == ["11111", "22222"]
    assert (ids(library, "failed"), ids(library, "queued"), ids(library, "unsupported")) == ([], ["33333"], ["44444"])
    assert library.skip_failed() == 0


# never downloaded, and nothing brings it back by itself
@pytest.mark.parametrize("kind", ["queued", "failed"])
def test_the_worker_never_downloads_a_skipped_video(library, archive, kind):
    library.skip(MAKE[kind](library))
    download = FakeDownload()
    assert make_worker(library, download).step() is False
    assert download.calls == [] and library.take_next() is None


def test_retry_all_leaves_skipped_videos_alone(library):
    library.skip(failed(library, "11111"))
    failed(library, "22222")
    assert library.retry_all() == 1
    assert (ids(library, "queued"), ids(library, "skipped")) == (["22222"], ["11111"])


@pytest.mark.parametrize("kind", ["queued", "failed"])
def test_a_new_login_leaves_skipped_videos_alone(library, kind):
    item_id = queued(library)
    library.take_next()
    if kind == "failed":
        library.fail(item_id, "Needs a login: sign in")
    else:
        library.requeue(item_id, "Needs a login: sign in")
    library.skip(item_id)
    assert library.retry_logins("Needs a login") == 0
    assert ids(library, "skipped") == ["11111"] and library.take_next() is None


@pytest.mark.parametrize("supported", [True, False])
def test_an_import_does_not_add_a_skipped_item_again(library, supported):
    library.skip(queued(library) if supported else unsupported(library))
    assert library.add_item("facebook", "11111", URL + "11111", "Again", supported) is False
    assert ids(library, "skipped") == ["11111"] and library.counts()["queued"] == 0


def test_filing_into_a_collection_does_not_bring_a_skipped_video_back(library):
    library.skip(queued(library))
    library.file_under("facebook", "700001", "Cooking", ["11111"])
    library.order_saves("facebook", ["11111"], 100.0)
    assert ids(library, "skipped") == ["11111"] and library.take_next() is None


# bring back
@pytest.mark.parametrize("kind, back", [("queued", "queued"), ("failed", "queued"), ("unsupported", "unsupported")])
def test_bring_back_returns_the_item_to_its_list(library, kind, back):
    item_id = MAKE[kind](library)
    library.skip(item_id)
    assert library.bring_back(item_id) is True
    assert ids(library, back) == ["11111"] and ids(library, "skipped") == []
    now = row(library, "11111")
    assert (now["error"], now["attempts"], now["next_try_at"]) == ("", 0, 0)


def test_a_video_brought_back_is_downloaded(library, archive):
    item_id = failed(library)
    library.skip(item_id)
    assert library.bring_back(item_id)
    assert make_worker(library, FakeDownload()).step() is True
    assert ids(library, "done") == ["11111"]


def test_bring_back_does_nothing_to_an_item_that_was_not_skipped(library):
    item_id = failed(library)
    assert library.bring_back(item_id) is False and library.bring_back(999) is False
    assert ids(library, "failed") == ["11111"]


# asking for a video explicitly
@pytest.mark.parametrize("kind", ["queued", "failed"])
def test_retrying_a_skipped_video_brings_it_back(library, kind):
    item_id = MAKE[kind](library)
    library.skip(item_id)
    assert library.retry(item_id) is True
    assert ids(library, "queued") == ["11111"] and ids(library, "skipped") == []


@pytest.mark.parametrize("kind", ["queued", "failed"])
def test_snatching_a_skipped_video_brings_it_back(library, kind):
    library.skip(MAKE[kind](library))
    assert library.snatch("facebook", "11111", URL + "11111", "My video", "{}") == "again"
    assert ids(library, "queued") == ["11111"] and ids(library, "skipped") == []


@pytest.fixture
def ext(library):
    access = Access(library)
    app = create_app(library, make_worker(library, FakeDownload()), access, lambda: None)
    client = TestClient(app, base_url=f"http://127.0.0.1:{config.PORT}")
    origin = {"origin": "chrome-extension://abcdefgh"}
    token = client.post("/ext/pair", json={"code": access.new_code()["code"], "name": "Chrome"}, headers=origin).json()["token"]
    client.headers.update(origin | {"authorization": f"Bearer {token}"})
    return client


def test_downloading_a_skipped_video_from_its_page_brings_it_back(library, ext):
    library.skip(failed(library))
    answer = ext.post("/ext/snatch", json={"page": URL + "11111", "how": "page", "title": "My video"})
    assert answer.json() == {"state": "again"}
    assert ids(library, "queued") == ["11111"] and ids(library, "skipped") == []


def test_items_sent_by_the_extension_stay_skipped(library, ext):
    library.skip(queued(library))
    answer = ext.post("/ext/items", json={"site": "facebook", "items": [
        {"video_id": "11111", "link": URL + "11111", "title": "My video"}]})
    assert answer.status_code == 200, answer.text
    assert ids(library, "skipped") == ["11111"] and library.counts()["queued"] == 0


# the library on disk
def test_an_older_library_gets_the_column_when_it_is_opened(tmp_path):
    path = tmp_path / "old.db"
    first = Library(path)
    failed(first, "11111")
    queued(first, "22222")
    first.close()
    old = sqlite3.connect(path)
    with old:
        old.execute("ALTER TABLE items DROP COLUMN skipped")
    old.close()
    again = Library(path)
    try:
        assert (ids(again, "failed"), ids(again, "queued"), ids(again, "skipped")) == (["11111"], ["22222"], [])
        assert again.skip(row(again, "11111")["id"]) is True
    finally:
        again.close()


def test_a_skipped_item_is_still_skipped_after_opening_again(tmp_path):
    path = tmp_path / "kept.db"
    first = Library(path)
    first.skip(queued(first))
    first.close()
    again = Library(path)
    try:
        assert ids(again, "skipped") == ["11111"] and again.take_next() is None
    finally:
        again.close()


def test_the_version_changes_on_skip_and_on_bring_back(library, clock):
    item_id = queued(library)
    seen = [library.version()]
    library.skip(item_id)
    seen.append(library.version())
    library.bring_back(item_id)
    seen.append(library.version())
    assert seen[0] != seen[1] != seen[2]


# the Downloads screen
@pytest.fixture
def desktop(qapp, window, filled):  # noqa: F811
    """One each: 55555 waiting, 44444 failed, 66666 not a video."""
    made = window()
    ready(qapp, made)
    made.said = []
    made.bridge.said.connect(lambda text, bad: made.said.append((text, bad)))
    run(one(made, "Sidebar"), "window.go('downloads')")
    settle(qapp)
    return made


def visible(desktop, kind, **wanted):
    return [item for item in items(desktop.window.contentItem(), kind)
            if item.isVisible() and all(item.property(k) == v for k, v in wanted.items())]


def click(qapp, desktop, item, button=Qt.MouseButton.LeftButton, x=None):
    point = item.mapToScene(QPointF(item.width() / 2 if x is None else x, item.height() / 2)).toPoint()
    QTest.mouseMove(desktop.window, point)
    settle(qapp, 0.1)
    QTest.mouseClick(desktop.window, button, Qt.KeyboardModifier.NoModifier, point)
    settle(qapp)


def show(qapp, desktop, name):
    run(one(desktop, "Downloads"), f"list = '{name}'")
    settle(qapp)


def the_row(desktop):
    [found] = visible(desktop, "DownloadRow")
    return found


def choices(desktop):
    return [item.property("text") for item in visible(desktop, "Choice")]


def choose(qapp, desktop, text):
    [found] = visible(desktop, "Choice", text=text)
    click(qapp, desktop, found)


def tab(desktop, text):
    return [item for item in visible(desktop, "Label", text=text)]


def test_there_is_no_skipped_tab_while_nothing_is_skipped(desktop, warnings):  # noqa: F811
    assert tab(desktop, "Waiting") and not tab(desktop, "Skipped")
    assert warnings == []


@pytest.mark.parametrize("name, expected", [
    ("queued", ["Open the original", "Copy link", "Skip this one"]),
    ("failed", ["Try again", "Open the original", "Copy link", "Remove from the list"]),
    ("unsupported", ["Open the original", "Copy link", "Remove from the list"]),
])
def test_a_right_click_on_a_row_offers_what_fits_its_list(qapp, desktop, warnings, name, expected):  # noqa: F811
    show(qapp, desktop, name)
    click(qapp, desktop, the_row(desktop), Qt.MouseButton.RightButton, x=30)
    assert choices(desktop) == expected
    assert warnings == []


def test_the_more_button_opens_the_same_menu(qapp, desktop):
    [more] = visible(desktop, "IconButton", text="More")
    click(qapp, desktop, more)
    assert choices(desktop) == ["Open the original", "Copy link", "Skip this one"]


@pytest.mark.parametrize("name, site_id, text", [
    ("queued", "55555", "Skip this one"), ("failed", "44444", "Remove from the list"),
    ("unsupported", "66666", "Remove from the list")])
def test_removing_from_the_menu_moves_the_item_to_the_skipped_tab(qapp, desktop, library, warnings, name, site_id, text):  # noqa: F811
    show(qapp, desktop, name)
    click(qapp, desktop, the_row(desktop), Qt.MouseButton.RightButton, x=30)
    choose(qapp, desktop, text)
    assert ids(library, "skipped") == [site_id]
    assert visible(desktop, "DownloadRow") == [] and tab(desktop, "Skipped")
    assert desktop.said == [("Removed. It is under Skipped if you want it back.", False)]
    assert warnings == []


def test_a_row_that_started_downloading_says_why_it_cannot_be_skipped(qapp, desktop, library):
    click(qapp, desktop, the_row(desktop), Qt.MouseButton.RightButton, x=30)
    library.take_next()
    choose(qapp, desktop, "Skip this one")
    assert desktop.said == [("That one is being downloaded right now, or is already gone from the list.", True)]
    assert library.counts()["skipped"] == 0


def test_the_skipped_tab_brings_an_item_back(qapp, desktop, library, warnings):  # noqa: F811
    show(qapp, desktop, "failed")
    click(qapp, desktop, the_row(desktop), Qt.MouseButton.RightButton, x=30)
    choose(qapp, desktop, "Remove from the list")
    click(qapp, desktop, tab(desktop, "Skipped")[0])
    assert one(desktop, "Downloads").property("list") == "skipped"
    click(qapp, desktop, the_row(desktop), Qt.MouseButton.RightButton, x=30)
    assert choices(desktop) == ["Bring back", "Open the original", "Copy link"]
    QTest.keyClick(desktop.window, Qt.Key.Key_Escape)
    settle(qapp)
    [button] = visible(desktop, "Press", text="Bring back")
    click(qapp, desktop, button)
    assert ids(library, "queued") == ["44444", "55555"] and ids(library, "skipped") == []
    assert visible(desktop, "DownloadRow") == []
    assert warnings == []


def test_bring_back_from_the_menu(qapp, desktop, library):
    library.skip(row(library, "66666")["id"])
    desktop.bridge.look()
    show(qapp, desktop, "skipped")
    desktop.lists["skipped"].refresh(True)
    settle(qapp)
    click(qapp, desktop, the_row(desktop), Qt.MouseButton.RightButton, x=30)
    choose(qapp, desktop, "Bring back")
    assert ids(library, "unsupported") == ["66666"] and ids(library, "skipped") == []


def test_remove_all_clears_the_failed_list_only(qapp, desktop, library, warnings):  # noqa: F811
    show(qapp, desktop, "failed")
    [button] = visible(desktop, "Press", text="Remove all")
    click(qapp, desktop, button)
    assert ids(library, "skipped") == ["44444"] and ids(library, "queued") == ["55555"]
    assert visible(desktop, "DownloadRow") == [] and visible(desktop, "Press", text="Remove all") == []
    assert desktop.said == [("1 removed. They are under Skipped if you want them back.", False)]
    assert warnings == []


@pytest.mark.parametrize("name", ["queued", "unsupported"])
def test_remove_all_is_only_on_the_failed_tab(qapp, desktop, name):
    show(qapp, desktop, name)
    assert visible(desktop, "Press", text="Remove all") == []


# what an older version of the app can leave behind
def test_a_skipped_item_is_not_taken_even_when_it_says_queued(library):
    item_id = queued(library)
    library.skip(item_id)
    library._write("UPDATE items SET status='queued' WHERE id=?", (item_id,))
    queued(library, "22222")
    assert library.take_next()["site_id"] == "22222"
    assert library.take_next() is None


def test_finishing_a_download_clears_skipped(library):
    item_id = queued(library)
    library._write("UPDATE items SET skipped=1 WHERE id=?", (item_id,))
    library.finish(item_id, title="t", creator="", file_path="f", size=1, duration=None, sha256="a")
    assert ids(library, "done") == ["11111"] and ids(library, "skipped") == []


def test_opening_clears_skipped_on_saved_videos_only(tmp_path):
    path = tmp_path / "older.db"
    first = Library(path)
    finish(first, "11111")
    first.skip(queued(first, "22222"))
    first._write("UPDATE items SET skipped=1 WHERE site_id='11111'")
    first.close()
    again = Library(path)
    try:
        assert (ids(again, "done"), ids(again, "skipped")) == (["11111"], ["22222"])
    finally:
        again.close()


@pytest.mark.parametrize("kind", ["queued", "unsupported"])
def test_bring_back_wakes_the_worker(library, monkeypatch, kind):
    worker = make_worker(library, FakeDownload())
    hub = Hub(library, worker, Access(library))
    item_id = MAKE[kind](library)
    hub.skip(item_id)
    woken = []
    monkeypatch.setattr(worker, "wake", lambda: woken.append(library.counts()["skipped"]))
    hub.bring_back(item_id)
    assert woken == [0]
