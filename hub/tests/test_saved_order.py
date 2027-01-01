"""Newest and oldest go by when a video was saved on the site, not by when it was downloaded."""

import sqlite3

import pytest

from candy_hub.library import Library
from helpers import add, finish
from test_collections import OLD_SCHEMA
from test_web import access, app, client, ext, shown, worker  # noqa: F401  (fixtures)

pytestmark = pytest.mark.usefixtures("free_space", "clock")  # AT is in the past of the test clock

AT = 1_800_000_000.0  # when a list was read; the test clock stands at 1_900_000_000


def ids(*numbers):
    return [str(10000 + n) for n in numbers]


def downloaded(library, clock, *numbers):
    """Saved videos, downloaded in the given order."""
    for site_id in ids(*numbers):
        clock.now += 10
        finish(library, site_id)


def shown_order(library, **more):
    return [int(row["site_id"]) - 10000 for row in library.items("done", **more)]


def values(library):
    return {int(row["site_id"]) - 10000: row["saved_order"]
            for status in ("queued", "done") for row in library.items(status) if row["site"] == "facebook"}


def by_save(library, status="done"):
    rows = sorted(library.items(status), key=lambda row: -row["saved_order"])
    return [int(row["site_id"]) - 10000 for row in rows]


def falling(numbers, found):
    return all(found[a] > found[b] for a, b in zip(numbers, numbers[1:]))


def place(library, number, value):
    library._write("UPDATE items SET saved_order=? WHERE site_id=?", (value, ids(number)[0]))


def web_video(library, clock, name, saved):
    clock.now = saved
    library.add_item("web", name, f"https://example.com/{name}", name, True)
    item = library.take_next()
    library.finish(item["id"], title=name, creator="", file_path="f", size=1, duration=None, sha256=name)


def everything(library):
    return [row["title"] if row["site"] == "web" else int(row["site_id"]) - 10000 for row in library.items("done")]


# the list itself
def test_videos_come_in_the_order_of_the_list_not_of_the_downloads(library, clock):
    downloaded(library, clock, 1, 2, 3)  # downloaded newest save first, as the queue does
    library.order_saves("facebook", ids(1, 2, 3), AT)
    assert shown_order(library) == [1, 2, 3]
    assert values(library)[1] == pytest.approx(AT, abs=0.1)


def test_a_longer_part_of_the_same_list_puts_older_saves_below(library, clock):
    downloaded(library, clock, 3, 4, 1, 2)
    library.order_saves("facebook", ids(1, 2), AT)
    first = values(library)
    library.order_saves("facebook", ids(1, 2, 3, 4), AT)
    assert shown_order(library) == [1, 2, 3, 4]
    assert [values(library)[n] for n in (1, 2)] == [first[1], first[2]]


def test_a_new_save_goes_on_top_and_nothing_else_moves(library, clock):
    downloaded(library, clock, 1, 2)
    library.order_saves("facebook", ids(1, 2), AT)
    first = values(library)
    downloaded(library, clock, 3)
    library.order_saves("facebook", ids(3, 1, 2), AT + 3600)
    assert shown_order(library) == [3, 1, 2]
    assert values(library)[3] == pytest.approx(AT + 3600, abs=0.1)
    assert [values(library)[n] for n in (1, 2)] == [first[1], first[2]]


def test_a_video_saved_again_moves_to_the_top_alone(library, clock):
    downloaded(library, clock, 1, 2, 3)
    library.order_saves("facebook", ids(1, 2, 3), AT)
    first = values(library)
    library.order_saves("facebook", ids(3, 1, 2), AT + 3600)
    assert shown_order(library) == [3, 1, 2]
    assert [values(library)[n] for n in (1, 2)] == [first[1], first[2]]


def test_of_two_swapped_videos_the_later_one_in_the_list_stays(library, clock):
    downloaded(library, clock, 1, 2)
    library.order_saves("facebook", ids(1, 2), AT)
    first = values(library)
    library.order_saves("facebook", ids(2, 1), AT + 3600)
    assert values(library)[1] == first[1] and shown_order(library) == [2, 1]


def test_order_touches_only_the_asked_site_and_known_videos(library, clock):
    downloaded(library, clock, 1, 2)
    library.order_saves("web", ids(1, 2), AT)
    assert [row["saved_order"] for row in library.items("done")] == [None, None]
    library.order_saves("facebook", ids(7, 2, 8, 1), AT)
    assert shown_order(library) == [2, 1]


def test_a_video_without_a_known_save_time_goes_by_when_it_was_added(library, clock):
    downloaded(library, clock, 1, 2)
    library.order_saves("facebook", ids(1), clock.now + 100)
    downloaded(library, clock, 3)
    assert shown_order(library) == [1, 3, 2]


def test_failed_videos_still_go_by_when_they_failed(library, clock):
    for site_id in ids(1, 2):
        add(library, site_id)
    first, second = library.take_next(), library.take_next()
    library.fail(first["id"], "x")
    clock.now += 10
    library.fail(second["id"], "y")
    library.order_saves("facebook", ids(1, 2), AT)
    assert [row["site_id"] for row in library.items("failed")] == ids(2, 1)


def test_the_version_changes_when_the_order_changes(library, clock):
    downloaded(library, clock, 1, 2)
    before = library.version()
    library.order_saves("facebook", ids(1, 2), AT)
    assert library.version() != before


def test_reading_the_same_list_again_changes_nothing(library, clock):
    downloaded(library, clock, 1, 2, 3)
    library.order_saves("facebook", ids(1, 2, 3), AT)
    before = library.version(), values(library)
    library.order_saves("facebook", ids(1, 2, 3), AT + 3600)
    library.order_saves("facebook", ids(1, 2), AT + 7200)
    assert (library.version(), values(library)) == before


def test_thousands_of_new_videos_in_one_gap_stay_in_order(library, clock):
    new = list(range(100, 3100))
    for site_id in ids(1, 2, *new):
        library.add_item("facebook", site_id, "u", "t", True)
    library.order_saves("facebook", ids(1, 2), AT)
    library.order_saves("facebook", ids(1, *new, 2), AT + 1)
    assert falling([1, *new, 2], values(library))


def test_many_insertions_in_the_same_place_stay_in_order(library, clock):
    listed = [1, 2]
    for site_id in ids(*listed):
        add(library, site_id)
    library.order_saves("facebook", ids(*listed), AT)
    for number in range(100, 140):
        add(library, ids(number)[0])
        listed.insert(1, number)
        library.order_saves("facebook", ids(*listed), AT + number)
        assert falling(listed, values(library)), number


# collections: what the full list left out
def full_list(library, clock, listed, others):
    downloaded(library, clock, *listed, *others)
    library.order_saves("facebook", ids(*listed), AT)


@pytest.mark.parametrize("whole", [True, False])
@pytest.mark.parametrize("collection, expected", [
    ((1, 9, 3), [1, 9, 2, 3, 4]),        # below the neighbour above it
    ((3, 9), [1, 2, 3, 9, 4]),           # at the end of the collection
    ((9, 2), [1, 9, 2, 3, 4]),           # at its top: just above the first one that stays
    ((8, 9, 2), [1, 8, 9, 2, 3, 4]),     # several, keeping their order
    ((2, 8, 9), [1, 2, 8, 9, 3, 4]),
])
def test_a_left_out_item_goes_next_to_its_neighbours(library, clock, whole, collection, expected):
    full_list(library, clock, (1, 2, 3, 4), (8, 9))
    library.slot_in("facebook", ids(*collection), set(ids(1, 2, 3, 4)) if whole else None)
    assert [n for n in shown_order(library) if n in expected] == expected


@pytest.mark.parametrize("whole", [True, False])
@pytest.mark.parametrize("collection", [(3, 1, 2), (2, 1), (3, 2, 1)])
def test_a_collection_in_another_order_does_not_move_the_videos_of_the_full_list(library, clock, whole, collection):
    """A collection need not be in the order the videos were saved in."""
    full_list(library, clock, (1, 2, 3), ())
    first = values(library)
    library.slot_in("facebook", ids(*collection), set(ids(1, 2, 3)) if whole else None)
    assert values(library) == first


def test_a_left_out_item_in_a_collection_of_another_order_moves_alone(library, clock):
    full_list(library, clock, (1, 2, 3), (9,))
    first = values(library)
    library.slot_in("facebook", ids(3, 9, 1), set(ids(1, 2, 3)))
    assert {n: v for n, v in values(library).items() if n != 9} == {n: v for n, v in first.items() if n != 9}


def test_a_wrong_place_is_made_new_only_when_the_full_list_is_known(library, clock):
    full_list(library, clock, (1, 2), (9,))
    place(library, 9, AT - 3600)
    library.slot_in("facebook", ids(1, 9, 2))
    assert values(library)[9] == AT - 3600
    library.slot_in("facebook", ids(1, 9, 2), set(ids(1, 2)))
    assert shown_order(library) == [1, 9, 2]


def test_left_out_items_never_seen_before_do_not_count_as_newest_across_batches(library, clock):
    """The first batch of a collection may hold only items the full list left out."""
    full_list(library, clock, (1, 2, 3), (9,))
    library.slot_in("facebook", ids(9), set(ids(1, 2, 3)))
    library.slot_in("facebook", ids(9, 2, 3), set(ids(1, 2, 3)))
    assert shown_order(library) == [1, 9, 2, 3]


def test_many_left_out_items_do_not_pass_the_next_item_of_the_full_list(library, clock):
    extra = list(range(100, 3100))
    downloaded(library, clock, 1, 2, 3)
    for site_id in ids(*extra):
        library.add_item("facebook", site_id, "u", "t", True)
    library.order_saves("facebook", ids(1, 2, 3), AT)
    library.slot_in("facebook", ids(1, *extra, 2), set(ids(1, 2, 3)))
    assert falling([1, *extra, 2, 3], values(library))


# a collection with nothing of the full list in it
def test_a_collection_without_any_item_of_the_full_list_goes_below_everything(library, clock):
    full_list(library, clock, (1, 2, 3), (8, 9))
    first = values(library)
    library.slot_in("facebook", ids(8, 9), set(ids(1, 2, 3)))
    assert shown_order(library) == [1, 2, 3, 8, 9]
    assert {n: values(library)[n] for n in (1, 2, 3)} == {n: first[n] for n in (1, 2, 3)}


def test_such_a_collection_stays_below_across_batches_and_a_later_check(library, clock):
    full_list(library, clock, (1, 2, 3), (7, 8, 9))
    full = set(ids(1, 2, 3))
    for batch in ((7,), (7, 8), (7, 8, 9)):
        library.slot_in("facebook", ids(*batch), full)
        found = values(library)  # those not seen yet have no place and are left aside
        assert falling([1, 2, 3, *batch], found)
    assert shown_order(library) == [1, 2, 3, 7, 8, 9]
    downloaded(library, clock, 4)
    library.order_saves("facebook", ids(4, 1, 2, 3), AT + 3600)
    assert shown_order(library) == [4, 1, 2, 3, 7, 8, 9]


def test_such_a_collection_goes_below_a_video_that_has_no_place_yet(library, clock):
    clock.now = AT - 90_000
    finish(library, ids(5)[0])  # added long ago, never seen in a list
    clock.now = AT
    full_list(library, clock, (1, 2), (9,))
    library.slot_in("facebook", ids(9), set(ids(1, 2)))
    assert shown_order(library) == [1, 2, 5, 9]


def test_without_the_whole_full_list_such_a_collection_moves_nothing(library, clock):
    full_list(library, clock, (1, 2), (8, 9))
    first = values(library)
    library.slot_in("facebook", ids(8, 9))
    assert values(library) == first and first[8] is None


@pytest.mark.parametrize("whole", [True, False])
@pytest.mark.parametrize("many", [1, 100])
def test_a_left_out_item_on_top_stays_close_to_its_neighbour(library, clock, whole, many):
    """It must not jump over a video from another site that was saved in between."""
    extra = list(range(100, 100 + many))
    downloaded(library, clock, 1, 2, 3)
    for site_id in ids(*extra):
        library.add_item("facebook", site_id, "u", "t", True)
    library.order_saves("facebook", ids(1, 2), AT)
    library.order_saves("facebook", ids(3, 1, 2), AT + 3600)
    neighbour = values(library)[1]
    library.slot_in("facebook", ids(*extra, 1), set(ids(1, 2, 3)) if whole else None)
    found = values(library)
    assert falling([3, *extra, 1, 2], found)
    assert found[extra[0]] <= neighbour + (many + 1) * 0.01 + 1e-6


def test_new_saves_go_above_an_item_that_was_saved_just_before_the_reading(library, clock):
    downloaded(library, clock, 5)
    library.order_saves("facebook", ids(5), AT - 0.005)
    first = values(library)[5]
    downloaded(library, clock, 1, 2, 3)
    library.order_saves("facebook", ids(1, 2, 3, 5), AT)
    assert values(library)[5] == first
    assert shown_order(library) == [1, 2, 3, 5]


# the extension's requests
def post(ext, numbers, read=None, **entry):
    body = {"site": "facebook", "items": [{"id": site_id, "title": "t", **entry} for site_id in ids(*numbers)]}
    if read is not None:
        body["read"] = read
    response = ext.post("/ext/items", json=body)
    assert response.status_code == 200, response.text
    return response.json()


def reading(listed, at=AT, **more):
    return {"at": at * 1000, "list": ids(*listed), **more}


def test_the_full_list_orders_new_and_known_items(ext, library, clock):
    post(ext, (2,))
    post(ext, (1, 2, 3), reading((1, 2, 3)))
    post(ext, (4, 5), reading((1, 2, 3, 4, 5)))
    assert by_save(library, "queued") == [1, 2, 3, 4, 5]


@pytest.mark.parametrize("whole, at, moved", [(True, AT, True), (False, AT, False), (True, AT + 1, False)])
def test_a_placed_item_left_out_moves_only_after_the_whole_list_of_this_import(ext, library, whole, at, moved):
    post(ext, (1, 2, 9), reading((1, 2)))
    place(library, 9, AT - 3600)
    post(ext, (1, 9, 2), reading((1, 9, 2), at, collection=True, whole=whole))
    assert by_save(library, "queued") == ([1, 9, 2] if moved else [1, 2, 9])


def test_a_collection_request_slots_in_a_new_item(ext, library):
    post(ext, (1, 2, 3), reading((1, 2, 3)))
    post(ext, (1, 9), reading((1, 9), collection=True, whole=True))
    assert by_save(library, "queued") == [1, 9, 2, 3]


def test_links_in_the_list_count_and_garbage_is_skipped(ext, library):
    link = "https://example.com/p"
    body = {"site": "facebook", "items": [{"id": "10001"}, {"url": link}, {"id": "10003"}],
            "read": {"at": AT * 1000, "list": [5, None, {}, "10001", "x", link, "10003", ["y"]]}}
    assert ext.post("/ext/items", json=body).status_code == 200
    middle = library.items("unsupported")[0]["saved_order"]
    assert values(library)[1] > middle > values(library)[3]


def test_a_reading_moment_in_the_future_counts_as_now(ext, library, clock):
    post(ext, (1,), reading((1,), clock.now + 10**6))
    assert values(library)[1] == pytest.approx(clock.now, abs=0.1)


def test_a_list_of_the_longest_allowed_length_is_used(ext, library):
    post(ext, (1,), {"at": AT * 1000, "list": ids(1) + ["x"] * 4999})
    assert values(library)[1] == pytest.approx(AT, abs=0.1)


@pytest.mark.parametrize("read", [
    None, "x", 5, [], {}, {"list": ids(2, 1, 3)}, {"at": AT * 1000}, {"at": "1", "list": []}, {"at": True, "list": []},
    {"at": 0, "list": []}, {"at": -5, "list": []}, {"at": 1e14, "list": []}, {"at": AT * 1000, "list": "10001"},
    {"at": AT * 1000, "list": ["x"] * 5001}, {"at": AT * 1000, "from": 0},
])
def test_without_a_usable_reading_only_new_items_get_a_place_now(ext, library, clock, read):
    post(ext, (1,), reading((1,)))
    first = values(library)[1]
    assert post(ext, (2, 1, 3), read) == {"added": 2, "known": 1, "unsupported": 0, "ignored": 0}
    found = values(library)
    assert found[1] == first
    assert found[2] == pytest.approx(clock.now, abs=0.1) and found[2] > found[3] > found[1]


def test_checking_again_keeps_a_video_from_another_site_in_its_place(ext, library, clock):
    """Saved in this order: a Facebook video, then one from a web page. A later check must not swap them."""
    downloaded(library, clock, 1)
    library.order_saves("facebook", ids(1), clock.now)
    web_video(library, clock, "w1", clock.now + 3600)
    assert everything(library) == ["w1", 1]
    clock.now += 3600
    post(ext, (1,), reading((1,), clock.now))  # the regular check: nothing new on Facebook
    assert everything(library) == ["w1", 1]


def test_an_import_in_batches_over_an_existing_library(ext, library, clock):
    base = AT - 5000
    downloaded(library, clock, 2, 3, 4, 5, 6, 8)
    for number, saved in ((2, 1000), (3, 990), (4, 900), (5, 1200), (6, 800), (8, 700)):  # 5 was guessed wrong
        place(library, number, base + saved)
    web_video(library, clock, "older", base + 850)
    web_video(library, clock, "newer", base + 950)
    web_video(library, clock, "newest", AT + 100)
    expected = ["newest", 1, 2, 3, "newer", 4, 5, "older", 6, 7, 8]

    def run_import():
        sent = []
        for batch in ((1, 2, 3), (4, 5, 6), (7, 8)):
            sent += batch
            post(ext, batch, reading(sent))

    clock.now = AT + 200
    run_import()
    for number in (1, 7):  # the new ones finish downloading
        item = library.take_next()
        library.finish(item["id"], title="t", creator="", file_path="f", size=1, duration=None, sha256=str(number))
    assert everything(library) == expected
    before = values(library)
    run_import()
    assert values(library) == before and everything(library) == expected


# a library from before the order was kept
def old_library(path, rows):
    database = sqlite3.connect(path)
    database.executescript(OLD_SCHEMA)
    database.execute("DELETE FROM items")
    database.executemany(
        "INSERT INTO items (site, site_id, status, source_url, added_at, finished_at) VALUES (?, ?, 'done', 'u', ?, ?)",
        [(site, str(10000 + n), added, added + 5) for site, n, added in rows],
    )
    database.commit()
    database.close()
    return Library(path)


def pages(*starts, size=3):
    """Items as imports added them: pages of three, a few milliseconds apart, numbered in the order added."""
    return [("facebook", page * size + n + 1, start + n * 0.01) for page, start in enumerate(starts) for n in range(size)]


@pytest.mark.parametrize("starts, expected", [
    ((1000,), [1, 2, 3]),                                        # one page: as listed
    ((1000, 1010, 1020), [1, 2, 3, 4, 5, 6, 7, 8, 9]),           # one import: later pages are older saves
    ((1000, 90_000), [4, 5, 6, 1, 2, 3]),                        # a check a day later: newer saves
    ((1000, 1010, 90_000, 90_010), [7, 8, 9, 1, 2, 3, 4, 5, 6, 10, 11, 12]),
])
def test_an_old_library_guesses_the_order_from_how_the_items_arrived(tmp_path, starts, expected):
    library = old_library(tmp_path / "old.db", pages(*starts))
    assert shown_order(library) == expected
    library.close()


@pytest.mark.parametrize("pause, expected", [(1800, [1, 2]), (1801, [2, 1])])
def test_half_an_hour_separates_one_import_from_the_next(tmp_path, pause, expected):
    library = old_library(tmp_path / "old.db", [("facebook", 1, 1000), ("facebook", 2, 1000 + pause)])
    assert shown_order(library) == expected
    library.close()


def test_the_guess_leaves_other_sites_alone(tmp_path):
    library = old_library(tmp_path / "old.db", [("facebook", 1, 1000), ("web", 2, 1010), ("facebook", 3, 1020)])
    assert shown_order(library) == [2, 1, 3]
    assert [row["saved_order"] for row in library.items("done") if row["site"] == "web"] == [None]
    library.close()


def test_the_guess_is_made_once_and_the_real_order_stays(tmp_path):
    library = old_library(tmp_path / "old.db", pages(1000, 1010))
    library.order_saves("facebook", ids(6, 5, 4, 3, 2, 1), AT)
    library.close()
    again = Library(tmp_path / "old.db")
    assert shown_order(again) == [6, 5, 4, 3, 2, 1]
    again.close()


def test_an_old_library_keeps_its_items_and_gets_the_new_columns(tmp_path):
    library = old_library(tmp_path / "old.db", pages(1000))
    library.file_under("facebook", "700001", "Cooking", ids(1))
    number = library.collections()[0]["id"]
    library._write("UPDATE collections SET label=? WHERE id=?", ("Mine", number))
    library.set_creator_url(library.items("done")[0]["id"], "https://example.com/me")
    assert library.id == "abcd1234" and library.collections()[0]["name"] == "Mine"
    assert library.items("done")[0]["creator_url"] == "https://example.com/me"
    assert library.items("done")[1]["creator_url"] == ""
    library.close()


def test_an_upgrade_that_is_cut_off_changes_nothing_and_is_done_next_time(tmp_path, monkeypatch):
    path = tmp_path / "old.db"
    db = sqlite3.connect(path)
    db.executescript(OLD_SCHEMA)
    db.execute("CREATE TABLE collections (id INTEGER PRIMARY KEY, site TEXT NOT NULL, site_id TEXT NOT NULL,"
               " name TEXT NOT NULL, UNIQUE (site, site_id))")  # from before groups had own names
    db.close()

    def columns():
        db = sqlite3.connect(path)
        try:
            return {(table, row[1]) for table in ("items", "collections") for row in db.execute(f"PRAGMA table_info({table})")}
        finally:
            db.close()

    before = {name for name in columns() if name[0] == "items"}

    def cut_off(self):
        raise RuntimeError("cut off")

    with monkeypatch.context() as patched:
        patched.setattr(Library, "_guess_order", cut_off)
        with pytest.raises(RuntimeError, match="cut off"):
            Library(path)
    assert {name for name in columns() if name[0] == "items"} == before
    assert ("collections", "label") not in columns()

    library = Library(path)
    try:
        assert {("items", name) for name in ("request", "creator_url", "skipped", "saved_order")} <= columns()
        assert ("collections", "label") in columns()
        assert all(row["saved_order"] is not None for row in library.items("done"))
    finally:
        library.close()
