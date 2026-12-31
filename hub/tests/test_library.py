import pytest

from candy_hub.library import Library, plain
from helpers import add, finish


def test_add_item_stores_supported_item_as_queued(library):
    assert library.add_item("facebook", "11111", "u", "T", True) is True
    assert library.items("queued")[0]["title"] == "T"


def test_add_item_stores_unsupported_item_separately(library):
    library.add_item("facebook", "link-1", "u", "T", False)
    assert library.counts()["unsupported"] == 1 and library.counts()["queued"] == 0


def test_add_item_refuses_duplicate_site_and_id(library):
    add(library)
    assert library.add_item("facebook", "123456789", "other", "other", True) is False
    assert library.counts()["queued"] == 1


def test_add_item_same_id_on_another_site_is_new(library):
    add(library)
    assert library.add_item("other", "123456789", "u", "", True) is True


def test_take_next_returns_none_when_empty(library):
    assert library.take_next() is None


def test_take_next_claims_oldest_and_counts_attempt(library):
    add(library, "11111")
    add(library, "22222")
    item = library.take_next()
    assert (item["site_id"], item["attempts"]) == ("11111", 1)
    assert library.item(item["id"])["status"] == "downloading"
    assert library.take_next()["site_id"] == "22222"


def test_take_next_skips_items_not_due_yet(library, clock):
    add(library)
    item = library.take_next()
    library.requeue(item["id"], "why", 60)
    assert library.take_next() is None
    clock.now += 61
    assert library.take_next()["attempts"] == 2


def test_requeue_without_counting_gives_try_back(library):
    add(library)
    item = library.take_next()
    library.requeue(item["id"], count_attempt=False)
    assert library.item(item["id"])["attempts"] == 0


def test_reopen_requeues_item_left_downloading(tmp_path):
    first = Library(tmp_path / "a.db")
    add(first)
    first.take_next()
    first.close()
    second = Library(tmp_path / "a.db")
    assert second.counts()["queued"] == 1 and second.counts()["downloading"] == 0
    second.close()


def test_retry_resets_failed_item(library):
    add(library)
    item = library.take_next()
    library.fail(item["id"], "bad")
    assert library.retry(item["id"]) is True
    row = library.item(item["id"])
    assert (row["status"], row["attempts"], row["error"]) == ("queued", 0, "")


def test_retry_refuses_item_that_is_not_failed(library):
    add(library)
    assert library.retry(library.items("queued")[0]["id"]) is False
    assert library.retry(999) is False


def test_finish_records_file_details(library):
    add(library)
    item = library.take_next()
    library.finish(item["id"], title="t", creator="c", file_path="f", size=5, duration=None, sha256="abc")
    row = library.items("done")[0]
    assert (row["title"], row["creator"], row["file_path"], row["size"], row["sha256"]) == ("t", "c", "f", 5, "abc")


def test_items_returns_every_row_of_a_status(library):
    for number in range(250):
        add(library, str(10000 + number))
    assert len(library.items("queued")) == 250 and library.items("done") == []


def test_settings_get_default_and_overwrite(library):
    assert library.get("x", "d") == "d"
    library.set("x", "1")
    library.set("x", "2")
    assert library.get("x") == "2"


def test_clients_can_be_added_listed_and_removed(library):
    number = library.add_client("Chrome", "hash")
    assert library.clients()[0]["name"] == "Chrome" and "token_hash" not in library.clients()[0]
    assert library.remove_client(number) is True
    assert library.remove_client(number) is False and library.client_hashes() == []


def test_retry_all_requeues_only_failed_items(library):
    for number in range(3):
        add(library, f"1000{number}")
    first, second = library.take_next(), library.take_next()
    library.fail(first["id"], "x")
    library.fail(second["id"], "y")
    assert library.retry_all() == 2
    assert [(r["status"], r["attempts"], r["error"]) for r in library.items("queued")] == [("queued", 0, "")] * 3


def test_copy_to_replaces_an_old_copy(library, tmp_path):
    add(library)
    target = tmp_path / "copy.db"
    target.write_bytes(b"old junk")
    library.copy_to(target)
    assert target.read_bytes().startswith(b"SQLite format 3")


def test_library_id_is_made_once_and_kept(tmp_path):
    first = Library(tmp_path / "a.db")
    made = first.id
    first.close()
    again = Library(tmp_path / "a.db")
    assert again.id == made and len(made) == 8 and int(made, 16) >= 0
    again.close()


def test_each_library_has_its_own_id(tmp_path):
    one, two = Library(tmp_path / "a.db"), Library(tmp_path / "b.db")
    assert one.id != two.id
    one.close()
    two.close()


def found(library, search, status="done", **more):
    return sorted(row["title"] for row in library.items(status, search=search, **more))


@pytest.fixture
def named(library):
    """Made-up videos to search in."""
    finish(library, "11111", title="Lemon Cake", creator="Baker Street")
    finish(library, "22222", title="Cr\u00e8me br\u00fbl\u00e9e", creator="Chef")
    finish(library, "33333", title="\u039a\u03b1\u03c6\u03ad\u03c2 \u03a3\u03a4\u039f \u0394\u03a1\u039f\u039c\u039f", creator="")
    finish(library, "44444", title="100% fun_day", creator="x")
    finish(library, "55555", title="100 fundays", creator="y")
    return library


@pytest.mark.parametrize("search, titles", [
    ("lemon", ["Lemon Cake"]),
    ("LEMON CAKE", ["Lemon Cake"]),
    ("cake lem", ["Lemon Cake"]),
    ("street lemon", ["Lemon Cake"]),  # words may be split between title and creator
    ("lemon chef", []),                # every word has to be there
    ("creme brulee", ["Cr\u00e8me br\u00fbl\u00e9e"]),
    ("CR\u00c8ME", ["Cr\u00e8me br\u00fbl\u00e9e"]),
    ("%", ["100% fun_day"]),
    ("_", ["100% fun_day"]),
    ("n_d", ["100% fun_day"]),
    ("'; DROP TABLE items; --", []),
    ("\\", []),
    ("zzz", []),
])
def test_search_wants_every_word_in_title_or_creator(named, search, titles):
    assert found(named, search) == sorted(titles)


@pytest.mark.parametrize("search", ["\u03ba\u03b1\u03c6\u03b5\u03c2", "\u039a\u0391\u03a6\u0388\u03a3", "\u03ba\u03b1\u03c6\u03ad\u03c3",
                                    "\u03c3\u03c4\u03bf \u03b4\u03c1\u03cc\u03bc\u03bf", "\u03b4\u03c1\u03cc\u03bc"])
def test_search_in_greek_ignores_accents_capitals_and_the_final_sigma(named, search):
    assert len(found(named, search)) == 1


@pytest.mark.parametrize("search", ["", "   ", "\n\t"])
def test_an_empty_search_finds_everything(named, search):
    assert len(found(named, search)) == 5


def test_search_looks_only_at_the_asked_status(named):
    add(named, "66666", "Lemon tart")
    assert found(named, "lemon") == ["Lemon Cake"]
    assert found(named, "lemon", "queued") == ["Lemon tart"]


def test_items_can_be_limited_to_a_collection_and_searched_in_it(named):
    named.file_under("facebook", "700001", "Sweet", ["11111", "22222"])
    number = named.collections()[0]["id"]
    assert found(named, "", collection=number) == ["Cr\u00e8me br\u00fbl\u00e9e", "Lemon Cake"]
    assert found(named, "lemon", collection=number) == ["Lemon Cake"]
    assert found(named, "", collection=number + 99) == []


def test_saved_videos_come_newest_first(library, clock):
    for video_id in ("11111", "22222", "33333"):
        clock.now += 10
        finish(library, video_id)
    assert [r["site_id"] for r in library.items("done")] == ["33333", "22222", "11111"]


def test_videos_saved_in_the_same_moment_come_newest_id_first(library, clock):
    finish(library, "11111")
    finish(library, "22222")
    assert [r["site_id"] for r in library.items("done")] == ["22222", "11111"]


def test_waiting_items_are_listed_in_the_order_the_queue_takes_them(library, clock):
    for video_id in ("11111", "22222", "33333", "44444"):
        add(library, video_id)
    first, second = library.take_next(), library.take_next()
    library.requeue(first["id"], "later", 600)
    library.requeue(second["id"], "soon", 60)
    listed = [r["site_id"] for r in library.items("queued")]
    assert listed == ["33333", "44444", "11111", "22222"]  # never tried first, then by age
    clock.now += 601
    assert [library.take_next()["site_id"] for _ in range(4)] == listed


def test_collections_lists_only_those_with_a_saved_video_with_counts_by_name(library):
    finish(library, "11111")
    finish(library, "22222")
    add(library, "33333")
    library.file_under("facebook", "700001", "zebra", ["11111", "33333"])
    library.file_under("facebook", "700002", "\u00c9clair", ["11111", "22222"])
    library.file_under("facebook", "700003", "Only waiting", ["33333"])
    assert [(c["name"], c["count"]) for c in library.collections()] == [("\u00c9clair", 2), ("zebra", 1)]


def test_an_empty_library_has_no_collections_and_no_filing(library):
    assert library.collections() == [] and library.filing() == {}


def test_filing_maps_each_item_to_its_collection_ids(library):
    first = finish(library, "11111")
    finish(library, "22222")
    library.file_under("facebook", "700001", "A", ["11111"])
    library.file_under("facebook", "700002", "B", ["11111"])
    assert {key: sorted(value) for key, value in library.filing().items()} == {
        first: sorted(c["id"] for c in library.collections())}


@pytest.mark.parametrize("given, expected", [
    ("\u00c9l\u00e8ve", "eleve"), ("\u039f\u0394\u039f\u03a3", "\u03bf\u03b4\u03bf\u03c3"), ("\u03bf\u03b4\u03cc\u03c2", "\u03bf\u03b4\u03bf\u03c3"), ("STRA\u00dfE", "strasse"), ("", ""),
])
def test_plain_drops_accents_and_capitals(given, expected):
    assert plain(given) == expected


def test_snatch_numbers_each_further_video_with_the_same_id(library):
    def put(title):
        return library.snatch("web", "web-a", "u", title, "{}", same=lambda old_title, old: old_title == title)

    assert [put("one"), put("two"), put("three")] == ["added"] * 3
    assert [put("two"), put("three")] == ["again"] * 2
    assert sorted((item["site_id"], item["title"]) for item in library.items("queued")) == [
        ("web-a", "one"), ("web-a-2", "two"), ("web-a-3", "three")]


def test_snatch_without_a_comparison_takes_the_id_as_the_video(library):
    library.snatch("web", "web-a", "u", "one", "{}")
    assert library.snatch("web", "web-a", "u", "two", "{}") == "again"
    assert len(library.items("queued")) == 1
