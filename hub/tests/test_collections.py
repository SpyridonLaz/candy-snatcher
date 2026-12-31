"""Collections: the two tables, the extension API and the library copy."""

import sqlite3

import pytest

from candy_hub import config
from candy_hub.library import Library
from helpers import FakeDownload, add, make_worker
from test_web import access, app, client, ext, send, shown, worker  # noqa: F401  (fixtures)

pytestmark = pytest.mark.usefixtures("free_space")

# The library as it was before collections existed. Made-up data only.
OLD_SCHEMA = """
CREATE TABLE settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE clients (id INTEGER PRIMARY KEY, name TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE, created_at REAL NOT NULL);
CREATE TABLE items (
    id INTEGER PRIMARY KEY, site TEXT NOT NULL, site_id TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued','downloading','done','failed','unsupported')),
    source_url TEXT NOT NULL, title TEXT NOT NULL DEFAULT '', creator TEXT NOT NULL DEFAULT '',
    error TEXT NOT NULL DEFAULT '', attempts INTEGER NOT NULL DEFAULT 0, next_try_at REAL NOT NULL DEFAULT 0,
    file_path TEXT, size INTEGER, duration REAL, sha256 TEXT, added_at REAL NOT NULL, finished_at REAL,
    UNIQUE (site, site_id));
CREATE INDEX items_by_status ON items (status, next_try_at, id);
INSERT INTO settings VALUES ('library_id', 'abcd1234'), ('archive_dir', 'X:\\nowhere');
INSERT INTO clients VALUES (1, 'Chrome', 'made-up-hash', 1.0);
INSERT INTO items (site, site_id, status, source_url, title, added_at)
VALUES ('facebook', '11111', 'done', 'u', 'First', 1.0), ('facebook', '22222', 'queued', 'u', 'Second', 2.0);
"""


def ids(library):
    return {row["site_id"]: row["id"] for status in ("queued", "done", "failed", "unsupported")
            for row in library.items(status)}


def names(library, site_id):
    item_id = ids(library)[site_id]
    return library.collections_of([item_id])[item_id]


def count(library, table):
    return library._rows(f"SELECT COUNT(*) AS n FROM {table}")[0]["n"]


# library
def test_file_under_puts_the_given_items_in_the_collection(library):
    add(library, "11111")
    add(library, "22222")
    library.file_under("facebook", "700001", "Cooking", ["11111"])
    assert (names(library, "11111"), names(library, "22222")) == (["Cooking"], [])


def test_an_item_can_be_in_several_collections_listed_by_name(library):
    add(library, "11111")
    library.file_under("facebook", "700002", "Travel", ["11111"])
    library.file_under("facebook", "700001", "Cooking", ["11111"])
    assert names(library, "11111") == ["Cooking", "Travel"]


def test_filing_twice_changes_nothing(library):
    add(library, "11111")
    for _ in range(2):
        library.file_under("facebook", "700001", "Cooking", ["11111", "11111"])
    assert names(library, "11111") == ["Cooking"]
    assert (count(library, "collections"), count(library, "item_collections")) == (1, 1)


def test_a_renamed_collection_takes_the_new_name_for_all_its_items(library):
    add(library, "11111")
    add(library, "22222")
    library.file_under("facebook", "700001", "Cooking", ["11111"])
    library.file_under("facebook", "700001", "Food", ["22222"])
    assert (names(library, "11111"), names(library, "22222")) == (["Food"], ["Food"])


def test_items_are_never_taken_out_of_a_collection(library):
    add(library, "11111")
    library.file_under("facebook", "700001", "Cooking", ["11111"])
    library.file_under("facebook", "700001", "Cooking", [])
    assert names(library, "11111") == ["Cooking"]


def test_file_under_ignores_items_the_library_does_not_have_and_other_sites(library):
    add(library, "11111")
    library.add_item("other", "22222", "u", "", True)
    library.file_under("facebook", "700001", "Cooking", ["22222", "99999"])
    assert count(library, "item_collections") == 0


def test_two_collections_with_the_same_name_stay_apart(library):
    add(library, "11111")
    library.file_under("facebook", "700001", "Same", ["11111"])
    library.file_under("facebook", "700002", "Same", ["11111"])
    assert count(library, "collections") == 2


def test_collections_of_nothing_is_empty(library):
    assert library.collections_of([]) == {}


def test_collections_survive_reopening(tmp_path):
    first = Library(tmp_path / "a.db")
    add(first, "11111")
    first.file_under("facebook", "700001", "Cooking", ["11111"])
    first.close()
    second = Library(tmp_path / "a.db")
    assert names(second, "11111") == ["Cooking"]
    second.close()


def test_a_library_from_before_collections_opens_keeps_everything_and_can_file(tmp_path):
    path = tmp_path / "old.db"
    database = sqlite3.connect(path)
    database.executescript(OLD_SCHEMA)
    database.close()
    library = Library(path)
    assert library.id == "abcd1234" and library.get("archive_dir") == "X:\\nowhere"
    assert library.client_hashes() == ["made-up-hash"]
    assert [(r["site_id"], r["title"]) for r in library.items("done") + library.items("queued")] == [
        ("11111", "First"), ("22222", "Second")]
    assert names(library, "11111") == []
    library.file_under("facebook", "700001", "Cooking", ["11111"])
    library.close()
    again = Library(path)
    assert names(again, "11111") == ["Cooking"]
    again.close()


def test_copy_holds_the_collections_and_still_no_clients_or_settings(library, tmp_path):
    add(library, "11111")
    library.add_client("Chrome", "made-up-hash")
    library.set("report", "made-up-setting")
    library.file_under("facebook", "700001", "Cooking", ["11111"])
    library.copy_to(tmp_path / "copy.db")
    copy = sqlite3.connect(tmp_path / "copy.db")
    filed = copy.execute(
        "SELECT i.site_id, c.site_id, c.name FROM item_collections ic JOIN items i ON i.id=ic.item_id "
        "JOIN collections c ON c.id=ic.collection_id").fetchall()
    assert filed == [("11111", "700001", "Cooking")]
    assert copy.execute("SELECT (SELECT COUNT(*) FROM clients) + (SELECT COUNT(*) FROM settings)").fetchone()[0] == 0
    copy.close()


def copied_names(archive, library):
    path = archive / "Candy Snatcher library" / f"library-{library.id}.db"
    database = sqlite3.connect(path)
    try:
        return [row[0] for row in database.execute("SELECT name FROM collections")]
    finally:
        database.close()


@pytest.mark.parametrize("change", ["first filing", "rename"])
def test_the_weekly_copy_follows_changes_that_only_touch_collections(library, archive, clock, change):
    worker = make_worker(library, FakeDownload())
    add(library, "11111")
    if change == "rename":
        library.file_under("facebook", "700001", "Old name", ["11111"])
    assert worker.step() is True
    worker.step()  # the queue is done: first copy
    library.file_under("facebook", "700001", "Cooking", ["11111"])  # an import that found nothing new
    clock.now += config.LIBRARY_COPY_EVERY
    worker.step()
    assert copied_names(archive, library) == ["Cooking"]


def test_version_changes_with_filing_and_renaming_but_not_when_nothing_changes(library):
    add(library, "11111")
    versions = [library.version()]
    library.file_under("facebook", "700001", "Old name", ["11111"])
    versions.append(library.version())
    library.file_under("facebook", "700001", "New name", ["11111"])
    versions.append(library.version())
    library.file_under("facebook", "700001", "New name", ["11111"])  # the next import of the same things
    assert len(set(versions)) == 3
    assert library.version() == versions[-1]


def test_version_changes_when_another_item_joins_a_known_collection(library):
    add(library, "11111")
    add(library, "22222")
    library.file_under("facebook", "700001", "Cooking", ["11111"])
    before = library.version()
    library.file_under("facebook", "700001", "Cooking", ["22222"])
    assert library.version() != before


# /ext/items
def item(site_id, collection=None):
    return {"id": site_id, "title": "t"} | ({} if collection is None else {"collection": collection})


COOKING = {"id": "700001", "name": "Cooking"}


def test_new_items_are_filed(ext, library):
    assert send(ext, [item("11111", COOKING), item("22222")]).json()["added"] == 2
    assert (names(library, "11111"), names(library, "22222")) == (["Cooking"], [])


def test_known_items_are_filed_too(ext, library):
    send(ext, [item("11111")])
    assert send(ext, [item("11111", COOKING)]).json() == {"added": 0, "known": 1, "unsupported": 0, "ignored": 0}
    assert names(library, "11111") == ["Cooking"]


def test_an_item_that_is_not_a_video_is_filed(ext, library):
    send(ext, [{"url": "https://example.com/p", "title": "post", "collection": COOKING}])
    row = library.items("unsupported")[0]
    assert library.collections_of([row["id"]]) == {row["id"]: ["Cooking"]}


@pytest.mark.parametrize("collection", [
    "Cooking", 5, [], [COOKING], {}, {"id": "700001"}, {"name": "Cooking"}, {"id": 700001, "name": "x"},
    {"id": "1234", "name": "x"}, {"id": "1" * 26, "name": "x"}, {"id": "abcde", "name": "x"},
    {"id": "700001", "name": ""}, {"id": "700001", "name": "  \n "}, {"id": "700001", "name": 7},
    {"id": "700001", "name": None},
])
def test_a_bad_collection_is_ignored_without_refusing_the_item(ext, library, collection):
    response = send(ext, [item("11111", collection)])
    assert response.status_code == 200 and response.json()["added"] == 1
    assert count(library, "collections") == 0


def test_unusable_items_create_no_collection(ext, library):
    result = send(ext, [{"id": "abc", "collection": COOKING}, {"url": "javascript:x", "collection": COOKING}]).json()
    assert result["ignored"] == 2
    assert count(library, "collections") == 0


def test_collection_names_are_tidied_and_cut_to_200_characters(ext, library):
    send(ext, [item("11111", {"id": "700001", "name": "  My \n  list "}),
               item("22222", {"id": "700002", "name": "x" * 900})])
    assert names(library, "11111") == ["My list"]
    assert names(library, "22222") == ["x" * 200]


def test_a_name_cut_inside_an_emoji_does_not_break_the_batch(ext, library):
    body = ('{"site":"facebook","items":[{"id":"11111","title":"t",'
            '"collection":{"id":"700001","name":"cut \\ud83c"}}]}')
    response = ext.post("/ext/items", content=body)
    assert response.status_code == 200, response.text
    assert library.counts()["queued"] == 1


def test_a_full_batch_files_every_item(ext, library):
    send(ext, [item(str(10000 + n), COOKING) for n in range(500)])
    assert count(library, "item_collections") == 500
