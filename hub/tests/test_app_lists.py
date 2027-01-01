"""app.background.Background and app.videos.VideoList."""

import threading

import pytest
from PySide6.QtCore import QModelIndex, Qt, QUrl

from candy_hub.app.background import Background
from candy_hub.app.videos import FIELDS, VideoList, entry
from conftest import pump
from helpers import Manual, add, finish


# Background
@pytest.fixture
def background(qapp):
    background = Background()
    yield background
    background.stop()


def test_the_result_comes_back_in_the_window_thread(qapp, background):
    got, threads = [], []

    def work():
        threads.append(threading.current_thread())
        return 42

    background.run(work, lambda result: got.append((result, threading.current_thread())))
    pump(qapp, lambda: got)
    assert got == [(42, threading.main_thread())] and threads[0] is not threading.main_thread()


@pytest.mark.parametrize("error, logged", [(ValueError("choose another"), 0), (KeyError("boom"), 1)])
def test_an_error_goes_to_failed_and_only_surprises_are_logged(qapp, background, caplog, error, logged):
    got, results = [], []

    def work():
        raise error

    background.run(work, results.append, lambda e: got.append((e, threading.current_thread())))
    pump(qapp, lambda: got)
    assert got == [(error, threading.main_thread())] and results == []
    assert len([r for r in caplog.records if r.name == "candy_hub.app.background"]) == logged


def test_nothing_new_is_accepted_after_stop(qapp, background):
    background.stop()
    with pytest.raises(RuntimeError):
        background.run(lambda: 1)


# VideoList
@pytest.fixture
def work():
    return Manual(auto=True)


@pytest.fixture
def saved(library, clock):
    """Three saved videos; 'c' is the newest."""
    for video_id, title, creator, duration in (
        ("11111", "\u00c9clair", "zoe", 30), ("22222", "apple", "Bob", None), ("33333", "Zebra", "bob", 90),
    ):
        clock.now += 10
        finish(library, video_id, title=title, creator=creator, duration=duration, path=f"C:\\made-up\\{video_id}.mp4")
    return library


@pytest.fixture
def videos(qapp, saved, work):
    model = VideoList(saved, work)
    model.show("", "", "newest")
    return model


def titles(model):
    return [model.at(n)["title"] for n in range(model.rowCount())]


def watch(model):
    events = []
    model.rowsInserted.connect(lambda parent, first, last: events.append(("inserted", first, last)))
    model.modelReset.connect(lambda: events.append("reset"))
    model.countChanged.connect(lambda: events.append("count"))
    model.newerChanged.connect(lambda: events.append("newer"))
    model.loadedChanged.connect(lambda: events.append("loaded"))
    return events


def newer_video(library, clock, video_id="44444", title="New"):
    clock.now += 10
    return finish(library, video_id, title=title)


def test_a_new_list_is_empty_and_not_loaded(qapp, library, work):
    model = VideoList(library, work)
    assert (model.rowCount(), model.count, model.loaded, model.newer, model.at(0)) == (0, 0, False, 0, {})


def test_an_empty_library_still_counts_as_loaded(qapp, library, work):
    model = VideoList(library, work)
    events = watch(model)
    model.show("", "", "newest")
    model.show("", "", "newest")
    assert model.loaded and model.count == 0 and events.count("loaded") == 1


def test_a_list_holds_only_its_status(qapp, saved, work):
    add(saved, "99999", "Waiting one")
    model = VideoList(saved, work, "queued")
    model.show("", "", "newest")
    assert titles(model) == ["Waiting one"]


@pytest.mark.parametrize("sort, expected", [
    ("newest", ["Zebra", "apple", "\u00c9clair"]),
    ("oldest", ["\u00c9clair", "apple", "Zebra"]),
    ("longest", ["Zebra", "\u00c9clair", "apple"]),     # no duration: last
    ("shortest", ["\u00c9clair", "Zebra", "apple"]),    # no duration: last
    ("title", ["apple", "\u00c9clair", "Zebra"]),
    ("creator", ["apple", "Zebra", "\u00c9clair"]),     # capitals don't matter, then by title
    ("nonsense", ["Zebra", "apple", "\u00c9clair"]),
])
def test_show_orders_the_videos(videos, sort, expected):
    videos.show("", "", sort)
    assert titles(videos) == expected


def post(library, clock, key, title):
    """A saved post with one picture, newer than what is there."""
    clock.now += 10
    library.add_item("facebook", key, f"https://www.facebook.com/groups/1/posts/{key}/", title, False)
    [row] = library._rows("SELECT id FROM items WHERE site_id=?", (key,))
    library.finish_pictures(row["id"], title=title, creator="", creator_url="", files=[(f"{key}.jpg", 1, key)])


@pytest.mark.parametrize("kind, expected", [
    ("", ["Apple pie", "Zebra", "apple", "\u00c9clair"]),
    ("videos", ["Zebra", "apple", "\u00c9clair"]),
    ("pictures", ["Apple pie"]),
])
def test_show_picks_a_kind(videos, saved, clock, kind, expected):
    post(saved, clock, "link-a", "Apple pie")
    videos.refresh(True)
    videos.show("", kind, "newest")
    assert titles(videos) == expected


def test_show_searches_within_the_kind(videos, saved, clock):
    post(saved, clock, "link-a", "Apple pie")
    videos.show("apple", "videos", "newest")
    assert titles(videos) == ["apple"]
    videos.show("apple", "pictures", "newest")
    assert titles(videos) == ["Apple pie"] and len(videos.at(0)["pictures"]) == 1
    videos.show("", "", "newest")
    assert len(titles(videos)) == 4


def test_a_post_saved_later_stays_out_of_the_videos(videos, saved, clock):
    videos.show("", "videos", "newest")
    post(saved, clock, "link-a", "Apple pie")
    videos.refresh(True)
    assert titles(videos) == ["Zebra", "apple", "\u00c9clair"] and videos.newer == 0


def test_asking_for_the_same_again_does_nothing(videos, work):
    work.auto = False
    videos.show("", "", "newest")
    videos.show("", "", "bad-sort-means-newest")
    assert work.jobs == []


def test_new_videos_appear_on_top_without_a_reset(videos, saved, clock):
    newer_video(saved, clock, "44444", "New 1")
    newer_video(saved, clock, "55555", "New 2")
    events = watch(videos)
    videos.refresh(True)
    assert events == [("inserted", 0, 1), "count", "newer"] and titles(videos)[:3] == ["New 2", "New 1", "Zebra"]


def test_a_change_elsewhere_in_the_list_resets_it(videos, saved):
    saved._write("UPDATE items SET title='Renamed' WHERE site_id='11111'")
    events = watch(videos)
    videos.refresh(True)
    assert "reset" in events and videos.at(2)["title"] == "Renamed"


def test_refresh_with_nothing_changed_touches_no_row(videos):
    events = watch(videos)
    videos.refresh(True)
    assert events == ["newer"]


def test_a_still_list_only_counts_what_is_new_until_asked(videos, saved, clock):
    newer_video(saved, clock)
    events = watch(videos)
    videos.refresh(False)
    assert (videos.count, videos.newer, events) == (3, 1, ["newer"])
    videos.showNewer()
    assert (videos.count, videos.newer, titles(videos)[0]) == (4, 0, "New")
    events.clear()
    videos.showNewer()
    assert events == []


def test_a_still_list_is_filled_when_it_was_never_loaded(qapp, saved, work):
    model = VideoList(saved, work)
    model.refresh(False)
    assert model.count == 3 and model.loaded and model.newer == 0


def test_another_order_forgets_the_waiting_videos(videos, saved, clock):
    newer_video(saved, clock)
    videos.refresh(False)
    videos.show("", "", "oldest")
    assert (videos.count, videos.newer) == (4, 0)


def test_a_late_answer_never_replaces_a_newer_one(videos, work):
    work.auto = False
    videos.show("apple", "", "newest")
    videos.show("zebra", "", "newest")
    work.finish(1)
    work.finish(0)
    assert titles(videos) == ["Zebra"]


def test_an_answer_overtaken_by_a_later_question_is_dropped(videos, work):
    work.auto = False
    videos.show("apple", "", "newest")
    videos.show("zebra", "", "newest")
    work.finish(0)
    assert videos.count == 3


def test_index_of_and_at(videos):
    second = videos.at(1)["itemId"]
    assert videos.indexOf(second) == 1 and videos.indexOf(999) == -1
    assert videos.at(-1) == {} and videos.at(3) == {}


def test_at_returns_a_copy(videos):
    videos.at(0)["title"] = "changed"
    assert videos.at(0)["title"] == "Zebra"


def test_the_model_serves_its_fields_by_role(videos):
    roles = {bytes(name.data()).decode(): role for role, name in videos.roleNames().items()}
    assert tuple(roles) == FIELDS
    index = videos.index(0, 0)
    assert videos.data(index, roles["title"]) == "Zebra" and videos.data(index, roles["duration"]) == 90
    assert videos.data(index, Qt.ItemDataRole.DisplayRole) is None
    assert videos.data(QModelIndex(), roles["title"]) is None
    assert videos.rowCount(index) == 0


def test_a_row_with_nothing_known_still_has_every_field():
    row = {"id": 1, "title": "", "creator": "", "duration": None, "file_path": None, "source_url": "u",
           "error": "", "next_try_at": None}
    made = entry(row, [])
    assert (made["title"], made["duration"], made["nextTry"], made["source"]) == ("Untitled video", 0, 0, QUrl())


def test_a_file_path_becomes_a_file_url(videos):
    assert videos.at(0)["source"].toLocalFile() == "C:/made-up/33333.mp4"
