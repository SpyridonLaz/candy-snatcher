"""Instagram Saved on the hub's side: addresses, what the extension sends, and what the library keeps."""

import json
import re
import sqlite3

import pytest

from candy_hub import instagram, service, snatch
from test_web import access, app, client, ext, shown, worker  # noqa: F401  (fixtures)

pytestmark = pytest.mark.usefixtures("free_space")
CDN = "https://scontent.cdninstagram.com/v/{}.jpg?oh=1&oe=2"
CODE, REEL = "Cpost_code-1", "Creel_code-2"
PAGE = "https://www.instagram.com/p/{}/"


def reel(code, title="A reel"):
    return {"id": code, "title": title}


def post(code, title="A photo"):
    return {"id": code, "title": title, "post": True}


def send(ext, items, **more):
    return ext.post("/ext/items", json={"site": "instagram", "items": items, **more})


def pictures_of(ext, code, pictures=(), videos=(), **more):
    data = {"site": "instagram", "key": code, "read": True, "pictures": list(pictures), "videos": list(videos), **more}
    return ext.post("/ext/pictures", json=data)


def pic(number, url=None):
    return {"id": str(3000000000 + number), "url": url or CDN.format(number)}


def rows(library):
    return {row["site_id"]: row for row in library._rows("SELECT * FROM items WHERE site='instagram' ORDER BY id")}


def newest_first(library):
    return [row["site_id"] for row in library._rows(
        "SELECT site_id FROM items WHERE site='instagram' ORDER BY COALESCE(saved_order, added_at) DESC")]


def web_item(library, page, how="page", status="queued"):
    wanted = {"how": how, "url": page, "site": "instagram.com"}
    library.snatch(snatch.SITE, f"web-{abs(hash(page))}", page, "From the page", json.dumps(wanted))
    [row] = library._rows("SELECT * FROM items WHERE site='web'")
    library._write("UPDATE items SET status=? WHERE id=?", (status, row["id"]))
    return row["id"]


# addresses
@pytest.mark.parametrize("address", [
    f"https://www.instagram.com/p/{CODE}/", f"https://instagram.com/reel/{CODE}", f"http://www.instagram.com/reels/{CODE}/?igsh=1",
    f"https://www.instagram.com/tv/{CODE}/", f"https://www.instagram.com/some.name/p/{CODE}/?img_index=2",
])
def test_id_in_reads_the_code_from_every_kind_of_post_address(address):
    assert instagram.id_in(address) == CODE


@pytest.mark.parametrize("address", [
    f"https://evilinstagram.com/p/{CODE}/", f"https://instagram.com.evil.example/p/{CODE}/", f"https://www.instagram.com/stories/{CODE}/",
    f"https://www.instagram.com/share/p/{CODE}/", "https://www.instagram.com/p/abc/", "https://www.instagram.com/", "", None,
])
def test_id_in_refuses_other_addresses(address):
    assert not instagram.id_in(address)


def test_video_url_names_the_place_only_when_given():
    assert instagram.video_url(CODE) == PAGE.format(CODE)
    assert instagram.video_url(CODE, 3) == PAGE.format(CODE) + "?img_index=3"


# /ext/items
def test_items_queue_reels_and_keep_posts_for_the_browser(ext, library):
    answer = send(ext, [reel(REEL), post(CODE)])
    assert answer.status_code == 200
    assert answer.json() == {"added": 1, "known": 0, "unsupported": 1, "ignored": 0}
    assert {code: (row["status"], row["source_url"]) for code, row in rows(library).items()} == {
        REEL: ("queued", PAGE.format(REEL)), CODE: ("unsupported", PAGE.format(CODE))}


@pytest.mark.parametrize("code", ["ab", "x" * 61, "../../etc", "abc def", "abcdé1", None, 12345678])
def test_items_ignore_a_bad_code(ext, library, code):
    assert send(ext, [{"id": code, "title": "x"}]).json()["ignored"] == 1
    assert rows(library) == {}


@pytest.mark.parametrize("site", ["youtube", "web", "", None, ["instagram"]])
def test_items_are_refused_for_any_other_site(ext, site):
    assert ext.post("/ext/items", json={"site": site, "items": []}).status_code == 400


def test_items_keep_the_order_of_the_saved_list(ext, library):
    codes = ["AAAAAAAA1", "BBBBBBBB2", "CCCCCCCC3"]
    send(ext, [reel(codes[0]), post(codes[1]), reel(codes[2])], read={"at": 1_800_000_000_000, "list": codes})
    assert newest_first(library) == codes


def test_items_of_facebook_and_instagram_with_one_id_stay_apart(ext, library):
    send(ext, [reel("123456789")])
    ext.post("/ext/items", json={"site": "facebook", "items": [{"id": "123456789", "title": "fb"}]})
    assert sorted(row["site"] for row in library._rows("SELECT site FROM items")) == ["facebook", "instagram"]


# a video that was sent from a page before
@pytest.mark.parametrize("status", ["done", "queued", "failed", "unsupported"])
def test_a_video_snatched_from_its_page_is_adopted_not_saved_twice(ext, library, status):
    old = web_item(library, f"https://www.instagram.com/reel/{REEL}/?igsh=x", status=status)
    answer = send(ext, [reel(REEL)]).json()
    assert (answer["added"], answer["known"]) == (0, 1)
    [row] = library._rows("SELECT * FROM items")
    assert (row["id"], row["site"], row["site_id"], row["status"], row["source_url"], row["request"]) == (
        old, "instagram", REEL, status, PAGE.format(REEL), "")


@pytest.mark.parametrize("page, how", [
    (f"https://www.instagram.com/reel/{REEL.swapcase()}/", "page"),
    (f"https://www.instagram.com/reel/{REEL}xyz/", "page"),
    (f"https://example.com/reel/{REEL}/", "page"),
    (f"https://www.instagram.com/reel/{REEL}/", "file"),
])
def test_only_a_page_video_of_the_same_post_is_adopted(ext, library, page, how):
    web_item(library, page, how=how)
    assert send(ext, [reel(REEL)]).json()["added"] == 1
    assert sorted(row["site"] for row in library._rows("SELECT site FROM items")) == ["instagram", "web"]


def test_a_pasted_link_is_the_same_item_as_in_the_saved_list(library, worker, ext):
    assert service.take(library, worker, {"how": "page", "page": f"https://instagram.com/reel/{REEL}/?igsh=1"}) == "added"
    assert send(ext, [reel(REEL)]).json()["known"] == 1
    assert list(rows(library)) == [REEL] and rows(library)[REEL]["source_url"] == PAGE.format(REEL)


def test_taking_a_failed_instagram_video_again_retries_it(library, worker):
    data = {"how": "page", "page": PAGE.format(REEL)}
    service.take(library, worker, data)
    library.fail(rows(library)[REEL]["id"], "no")
    assert service.take(library, worker, data) == "again"
    assert service.take(library, worker, data) == "known"
    assert rows(library)[REEL]["status"] == "queued"


# /ext/posts, /ext/pictures
def test_posts_to_read_lists_waiting_instagram_posts_only(ext, library):
    send(ext, [reel(REEL), post(CODE)])
    assert ext.get("/ext/posts?site=instagram").json() == {"posts": [{"key": CODE, "url": PAGE.format(CODE)}]}
    assert ext.get("/ext/posts").json() == {"posts": []}
    assert library.waiting_posts() == 1


def test_posts_refuses_an_unknown_site(ext):
    assert ext.get("/ext/posts?site=web").status_code == 400


def test_a_failed_reel_never_counts_as_a_post(ext, library):
    send(ext, [reel(REEL)])
    library.fail(rows(library)[REEL]["id"], "gone")
    assert library.waiting_posts() == 0 and library.posts_to_read(site="instagram") == []


def test_a_post_whose_picture_download_failed_is_read_again(ext, library):
    send(ext, [post(CODE)])
    pictures_of(ext, CODE, [pic(1)])
    assert library.waiting_posts() == 0
    library.fail(rows(library)[CODE]["id"], "expired")
    assert [row["site_id"] for row in library.posts_to_read(site="instagram")] == [CODE]


def test_pictures_of_a_post_become_the_item_itself(ext, library):
    send(ext, [post(CODE)])
    answer = pictures_of(ext, CODE, [pic(1), pic(2)], creator="Ann", creator_url="https://www.instagram.com/ann/", title="Caption")
    assert answer.json() == {"state": "added"}
    [row] = rows(library).values()
    wanted = json.loads(row["request"])
    assert (row["status"], row["title"], wanted["pictures"], wanted["creator"], wanted["creator_url"]) == (
        "queued", "Caption", [pic(1), pic(2)], "Ann", "https://www.instagram.com/ann/")


def test_every_video_of_a_mixed_post_is_an_item_of_its_own(ext, library):
    send(ext, [post(CODE)])
    pictures_of(ext, CODE, [pic(1)], [2, 4, 2], title="Caption")
    found = rows(library)
    assert list(found) == [CODE, f"{CODE}.2", f"{CODE}.4"]
    assert [(json.loads(found[f"{CODE}.{n}"]["request"]), found[f"{CODE}.{n}"]["source_url"], found[f"{CODE}.{n}"]["title"])
            for n in (2, 4)] == [({"part": n}, PAGE.format(CODE) + f"?img_index={n}", "Caption") for n in (2, 4)]


def test_without_pictures_the_first_video_is_the_post_itself(ext, library):
    send(ext, [post(CODE)])
    pictures_of(ext, CODE, [], [1, 3])
    found = rows(library)
    assert list(found) == [CODE, f"{CODE}.3"]
    assert json.loads(found[CODE]["request"]) == {"part": 1} and found[CODE]["status"] == "queued"


def test_the_videos_of_a_post_stay_next_to_it_in_the_save_order(ext, library):
    codes = ["AAAAAAAA1", "BBBBBBBB2", "CCCCCCCC3"]
    send(ext, [reel(codes[0]), post(codes[1]), reel(codes[2])], read={"at": 1_800_000_000_000, "list": codes})
    pictures_of(ext, codes[1], [pic(1)], [2, 3])
    assert newest_first(library) == [codes[0], codes[1], f"{codes[1]}.2", f"{codes[1]}.3", codes[2]]


def test_sending_the_same_post_twice_adds_nothing(ext, library):
    send(ext, [post(CODE)])
    pictures_of(ext, CODE, [pic(1)], [2])
    before = rows(library)
    assert pictures_of(ext, CODE, [pic(9)], [2, 5]).json() == {"state": "known"}
    assert rows(library) == before


def test_pictures_of_an_unknown_post_add_nothing(ext, library):
    assert pictures_of(ext, CODE, [pic(1)], [2]).json() == {"state": "known"}
    assert rows(library) == {}


def test_an_empty_title_keeps_the_one_from_the_list(ext, library):
    send(ext, [post(CODE, "From the list")])
    pictures_of(ext, CODE, [pic(1)], title="")
    assert rows(library)[CODE]["title"] == "From the list"


@pytest.mark.parametrize("url", [
    "https://evil.example/a.jpg", "http://scontent.cdninstagram.com/a.jpg", "https://cdninstagram.com.evil.example/a.jpg",
    "https://evilcdninstagram.com/a.jpg",
])
def test_pictures_from_elsewhere_are_not_taken(ext, library, url):
    send(ext, [post(CODE)])
    assert pictures_of(ext, CODE, [pic(1, url)]).json() == {"state": "none"}
    assert rows(library)[CODE]["status"] == "unsupported"


def test_pictures_on_facebooks_servers_are_taken_too(ext, library):
    send(ext, [post(CODE)])
    assert pictures_of(ext, CODE, [pic(1, "https://scontent.xx.fbcdn.net/a.jpg")]).json() == {"state": "added"}


@pytest.mark.parametrize("videos", [[0], [-1], [201], ["2"], [True], [1.5], "12", None, {"1": 2}])
def test_impossible_video_places_are_ignored(ext, library, videos):
    send(ext, [post(CODE)])
    answer = ext.post("/ext/pictures", json={"site": "instagram", "key": CODE, "read": True, "pictures": [], "videos": videos})
    assert answer.json() == {"state": "none"}
    assert list(rows(library)) == [CODE]


def test_a_creator_address_of_another_site_is_dropped(ext, library):
    send(ext, [post(CODE)])
    pictures_of(ext, CODE, [pic(1)], creator_url="https://evil.example/ann/")
    assert json.loads(rows(library)[CODE]["request"])["creator_url"] == ""


def test_an_unreadable_post_waits_with_the_reason_behind_the_new_ones(ext, library, clock):
    codes = ["AAAAAAAA1", "BBBBBBBB2"]
    send(ext, [post(codes[0]), post(codes[1])])
    assert pictures_of(ext, codes[0], read=False).json() == {"state": "unreadable"}
    row = rows(library)[codes[0]]
    assert row["status"] == "unsupported" and "could not be read" in row["error"]
    assert [row["site_id"] for row in library.posts_to_read(site="instagram")] == [codes[1]]


def test_a_report_without_a_result_never_touches_a_reel(ext, library):
    send(ext, [reel(REEL)])
    pictures_of(ext, REEL, read=False)
    assert (rows(library)[REEL]["status"], rows(library)[REEL]["error"]) == ("queued", "")


def test_pictures_without_a_site_mean_facebook(ext, library):
    send(ext, [post(CODE)])
    ext.post("/ext/pictures", json={"key": CODE, "read": True, "pictures": [pic(1)], "videos": [2]})
    assert list(rows(library)) == [CODE] and rows(library)[CODE]["status"] == "unsupported"


# /ext/report
def test_instagram_and_facebook_reports_are_kept_apart(ext, library):
    ext.post("/ext/report", json={"kind": "check", "text": "fb"})
    ext.post("/ext/report", json={"kind": "problem", "text": "ig", "site": "instagram"})
    assert json.loads(library.get("report"))["text"] == "fb"
    assert json.loads(library.get("report_instagram"))["text"] == "ig"


def test_a_report_for_an_unknown_site_is_refused(ext):
    assert ext.post("/ext/report", json={"kind": "check", "text": "x", "site": "web"}).status_code == 400


# an item that was already known turns out to be a post
def known(library, status, request="", skipped=False):
    library.add_item("instagram", CODE, PAGE.format(CODE), "Known", True)
    library._write("UPDATE items SET status=?, error='old', skipped=?, request=? WHERE site_id=?", (status, int(skipped), request, CODE))


def state_of(library):
    row = rows(library)[CODE]
    return row["status"], row["error"], row["request"]


@pytest.mark.parametrize("status", ["queued", "failed"])
def test_a_waiting_or_failed_video_that_is_a_post_joins_the_posts(ext, library, status):
    known(library, status)
    assert send(ext, [post(CODE)]).json()["known"] == 1
    assert state_of(library) == ("unsupported", "", "")
    assert [row["site_id"] for row in library.posts_to_read(site="instagram")] == [CODE]


@pytest.mark.parametrize("status, request_, skipped", [
    ("done", "", False), ("downloading", "", False), ("queued", "", True), ("failed", "", True),
    ("queued", '{"part": 2}', False), ("failed", '{"pictures": []}', False),
])
def test_other_known_items_stay_as_they_are(ext, library, status, request_, skipped):
    known(library, status, request_, skipped)
    send(ext, [post(CODE)])
    assert state_of(library) == (status, "old", request_)


@pytest.mark.parametrize("status", ["queued", "failed"])
def test_a_known_reel_is_not_moved_to_the_posts(ext, library, status):
    known(library, status)
    send(ext, [reel(CODE)])
    assert state_of(library) == (status, "old", "")


def test_a_pasted_post_joins_the_posts_when_the_saved_list_has_it(ext, library, worker):
    service.take(library, worker, {"how": "page", "page": PAGE.format(CODE)})
    send(ext, [post(CODE)])
    assert [row["site_id"] for row in library.posts_to_read(site="instagram")] == [CODE]


def test_a_failed_video_from_a_page_is_adopted_and_joins_the_posts(ext, library):
    old = web_item(library, PAGE.format(CODE), status="failed")
    send(ext, [post(CODE)])
    assert (rows(library)[CODE]["id"], state_of(library)) == (old, ("unsupported", "", ""))


# a post and its further videos are stored together
def test_an_error_while_adding_a_video_leaves_the_post_untouched(ext, library):
    send(ext, [post(CODE)])
    before = rows(library)
    library._write("CREATE TRIGGER broken BEFORE INSERT ON items WHEN NEW.site_id LIKE '%.3' BEGIN SELECT RAISE(ABORT, 'broken'); END")
    with pytest.raises(sqlite3.Error):
        service.take_post(library, CODE, '{"pictures": []}', [2, 3])
    assert rows(library) == before
    library._write("DROP TRIGGER broken")
    assert service.take_post(library, CODE, '{"pictures": []}', [2, 3])
    assert list(rows(library)) == [CODE, f"{CODE}.2", f"{CODE}.3"]


def test_a_video_named_twice_without_pictures_is_only_the_post_itself(ext, library):
    send(ext, [post(CODE)])
    pictures_of(ext, CODE, [], [2, 2])
    assert list(rows(library)) == [CODE]


def test_a_skipped_post_is_not_opened_again(ext, library):
    send(ext, [post(CODE)])
    assert library.skip(rows(library)[CODE]["id"])
    assert library.posts_to_read(site="instagram") == [] and library.waiting_posts() == 0


def test_a_pasted_link_of_a_video_sent_from_its_page_before_is_not_a_second_item(library, worker):
    old = web_item(library, PAGE.format(REEL), status="done")
    assert service.take(library, worker, {"how": "page", "page": PAGE.format(REEL)}) == "known"
    [row] = library._rows("SELECT * FROM items")
    assert (row["id"], row["site"], row["site_id"]) == (old, "instagram", REEL)


def test_of_two_page_videos_of_a_post_the_finished_one_is_adopted(ext, library):
    for number, status in enumerate(["failed", "done"]):
        page = PAGE.format(REEL) + f"?try={number}"
        library.snatch(snatch.SITE, f"web-{number}", page, "From the page", json.dumps({"how": "page", "url": page}))
        library._write("UPDATE items SET status=? WHERE site='web' AND site_id=?", (status, f"web-{number}"))
    send(ext, [reel(REEL)])
    assert rows(library)[REEL]["status"] == "done"
    assert [row["status"] for row in library._rows("SELECT status FROM items WHERE site='web'")] == ["failed"]


# short names for long codes
LONG = "Abcdefghij" * 6  # 60 characters, as private posts have


def test_a_code_of_15_characters_keeps_its_name():
    assert instagram.file_tag(LONG[:15]) == f"ig-{LONG[:15]}"
    assert instagram.file_tag(f"{LONG[:15]}.12") == f"ig-{LONG[:15]}.12"


@pytest.mark.parametrize("length", [16, 60])
def test_a_longer_code_is_11_characters_and_a_hash(length):
    tag = instagram.file_tag(LONG[:length])
    assert re.fullmatch(rf"ig-{LONG[:11]}-[0-9a-f]{{8}}", tag)
    assert tag == instagram.file_tag(LONG[:length])


def test_long_codes_with_the_same_beginning_get_different_names():
    assert instagram.file_tag(LONG[:16]) != instagram.file_tag(LONG[:17])


def test_a_video_of_a_long_post_keeps_its_place_in_the_name():
    assert instagram.file_tag(f"{LONG}.3") == f"{instagram.file_tag(LONG)}.3"
