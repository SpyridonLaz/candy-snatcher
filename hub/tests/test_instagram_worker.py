"""Downloading from Instagram: the queue, its rests, pictures of posts, and what yt-dlp is asked."""

import json

import pytest

from candy_hub import config, downloader, instagram, photos, snatch
from candy_hub.downloader import ConnectionProblem, DownloadProblem, GiveUp, NeedsLogin, NoVideo, RateLimited
from candy_hub.worker import Worker
from helpers import FakeDownload, add, fake_details, make_worker, videos
from test_downloader import produces, ydl  # noqa: F401  (fixtures)
from test_photos import jpg_bytes

pytestmark = pytest.mark.usefixtures("free_space")
CODE = "Creel_code-1"


def add_reel(library, code=CODE, title="A reel", **request):
    library.add_item("instagram", code, instagram.video_url(code), title, True)
    if request:
        library._write("UPDATE items SET request=? WHERE site='instagram' AND site_id=?", (json.dumps(request), code))


def item(library, code=CODE, site="instagram"):
    [row] = library._rows("SELECT * FROM items WHERE site=? AND site_id=?", (site, code))
    return row


def failing(error):
    return FakeDownload(raises=error)


class PerSite(FakeDownload):
    """Instagram raises `error`, everything else works."""

    def __init__(self, error):
        super().__init__()
        self.error = error

    def __call__(self, url, folder, extractors, on_progress, **more):
        self.raises = self.error if "instagram.com" in url else None
        return super().__call__(url, folder, extractors, on_progress, **more)


def instagram_calls(download):
    return [url for url, *_ in download.calls if "instagram.com" in url]


# a video
def test_a_reel_is_saved_under_instagram_with_its_code(library, archive):
    add_reel(library)
    download = FakeDownload()
    make_worker(library, download).step()
    [path] = videos(archive)
    assert path.relative_to(archive).parts[:2] == ("Instagram", "Some Creator")
    assert path.name.endswith(f"[ig-{CODE}].mp4")
    assert download.calls == [(instagram.video_url(CODE), download.calls[0][1], instagram.EXTRACTORS)]
    assert download.more == [{"site": "Instagram", "part": 0}]


def test_a_video_of_a_post_asks_for_its_place(library, archive):
    add_reel(library, f"{CODE}.3", part=3)
    download = FakeDownload()
    make_worker(library, download).step()
    assert download.more[0]["part"] == 3
    assert videos(archive)[0].name.endswith(f"[ig-{CODE}.3].mp4")


def test_the_login_is_lent_only_after_a_public_try_was_refused(library, archive, clock):
    add_reel(library)
    download = FakeDownload(raises=NeedsLogin("login"))
    worker = make_worker(library, download)
    worker.use_login("instagram.com", [{"name": "sessionid", "value": "v", "domain": ".instagram.com"}])
    worker.step()
    clock.now += 24 * 3600 - 60
    download.raises = None
    worker.step()
    assert "cookies" not in download.more[0]
    assert [cookie["name"] for cookie in download.more[1]["cookies"]] == ["sessionid"]
    assert item(library)["status"] == "done"


# no video after all
def test_a_reel_without_a_video_joins_the_posts_without_an_error(library, archive):
    add_reel(library)
    worker = make_worker(library, failing(NoVideo("There is no video in this post.")))
    assert worker.step()
    assert (item(library)["status"], item(library)["error"]) == ("unsupported", "")
    assert [row["site_id"] for row in library.posts_to_read(site="instagram")] == [CODE]


def test_a_video_of_a_post_without_a_video_fails(library, archive):
    add_reel(library, f"{CODE}.2", part=2)
    make_worker(library, failing(NoVideo("There is no video in this post."))).step()
    assert item(library, f"{CODE}.2")["status"] == "failed"
    assert library.waiting_posts() == 0


# rests
def test_a_rate_limit_rests_instagram_only(library, archive, clock):
    add_reel(library, "AAAAAAAA1")
    add_reel(library, "BBBBBBBB2")
    add(library)
    download = PerSite(RateLimited("Instagram asked us to slow down."))
    worker = make_worker(library, download)
    assert worker.step() and worker.step()
    assert item(library, "123456789", "facebook")["status"] == "done"
    assert not worker.step()
    assert instagram_calls(download) == [instagram.video_url("AAAAAAAA1")]
    assert (item(library, "AAAAAAAA1")["status"], item(library, "AAAAAAAA1")["attempts"]) == ("queued", 0)
    assert worker.waiting_reason()[0] == "hold" and "slow down" in worker.waiting_reason()[1]


def test_a_resting_instagram_gives_no_reason_while_other_work_waits(library, archive, clock):
    add_reel(library, "AAAAAAAA1")
    worker = make_worker(library, PerSite(RateLimited("slow")))
    worker.step()
    add(library)
    assert worker.waiting_reason() is None


def test_the_rest_after_a_rate_limit_ends_by_itself(library, archive, clock):
    add_reel(library)
    download = FakeDownload(raises=RateLimited("slow"))
    worker = make_worker(library, download)
    worker.step()
    download.raises = None
    clock.now += config.RATE_LIMIT_DELAY + 1
    assert worker.step() and item(library)["status"] == "done"


def test_resume_ends_the_rest(library, archive, clock):
    add_reel(library, "AAAAAAAA1")
    add_reel(library, "BBBBBBBB2")
    download = FakeDownload(raises=RateLimited("slow"))
    worker = make_worker(library, download)
    worker.step()
    download.raises = None
    worker.set_paused(False)
    assert worker.waiting_reason() is None and worker.step()
    assert item(library, "BBBBBBBB2")["status"] == "done"


def reels(library, count):
    for n in range(count):
        add_reel(library, f"CODE-number-{n}")


def test_three_failures_rest_instagram_when_the_public_video_is_refused_too(library, archive, clock):
    reels(library, 4)
    add(library)
    asked = []
    download = PerSite(DownloadProblem("refused"))
    worker = make_worker(library, download, answers_fn=lambda url, extractors: asked.append((url, extractors)) or False)
    for _ in range(4):
        worker.step()
    assert asked == [(instagram.video_url(instagram.PUBLIC_VIDEO), instagram.EXTRACTORS)]
    assert len(instagram_calls(download)) == 3
    assert item(library, "123456789", "facebook")["status"] == "done"
    assert not worker.step()
    assert "Instagram refused several downloads in a row" in worker.waiting_reason()[1]


def test_instagram_goes_on_when_the_public_video_still_answers(library, archive, clock):
    reels(library, 4)
    download = FakeDownload(raises=DownloadProblem("private"))
    worker = make_worker(library, download)
    assert [worker.step() for _ in range(4)] == [True] * 4


@pytest.mark.parametrize("between", [None, GiveUp("gone")])
def test_an_answer_from_instagram_resets_its_failure_count(library, archive, clock, between):
    reels(library, 5)
    download = FakeDownload()
    worker = make_worker(library, download, answers_fn=lambda *a: False)
    for error in (DownloadProblem("x"), DownloadProblem("x"), between, DownloadProblem("x"), DownloadProblem("x")):
        download.raises = error
        assert worker.step()
    assert worker.waiting_reason() is None


def test_instagram_failures_do_not_count_against_facebook(library, archive, clock):
    reels(library, 2)
    add(library, "111111")
    add(library, "222222")
    download = FakeDownload(raises=DownloadProblem("x"))
    asked = []
    worker = make_worker(library, download, answers_fn=lambda url, e: asked.append(url) or False)
    assert [worker.step() for _ in range(4)] == [True] * 4
    assert asked == [] and worker.waiting_reason() is None


def test_a_facebook_success_does_not_reset_instagrams_count(library, archive, clock):
    add_reel(library, "AAAAAAAA1")
    add_reel(library, "BBBBBBBB2")
    add(library)
    add_reel(library, "CCCCCCCC3")
    add_reel(library, "DDDDDDDD4")
    worker = make_worker(library, PerSite(DownloadProblem("x")), answers_fn=lambda *a: False)
    assert [worker.step() for _ in range(4)] == [True] * 4
    assert not worker.step()


# pictures
def pictures_worker(library, fetched, data=None, error=None):
    def fetch(address, target, keep_going, **more):
        fetched.append((address, more))
        if error:
            raise error
        target.write_bytes(data or jpg_bytes())

    return Worker(library, FakeDownload(), fake_details, lambda: True, lambda *a: True, fetch)


def add_photo_post(library, *photo_ids, whole=True):
    pictures = [{"id": one, "url": f"https://scontent.cdninstagram.com/{one}.jpg"} for one in photo_ids]
    library.add_item("instagram", CODE, instagram.video_url(CODE), "A photo", False)
    assert library.want_post(CODE, photos.request_for(pictures, "ann.b", "https://www.instagram.com/ann.b/", whole))


def test_pictures_are_saved_under_instagram_with_post_and_photo(library, archive):
    add_photo_post(library, "3000001", "3000002")
    fetched = []
    pictures_worker(library, fetched).step()
    names = sorted(p.relative_to(archive).as_posix() for p in (archive / "Instagram").rglob("*.jpg"))
    assert [name.split("/")[1] for name in names] == ["ann.b", "ann.b"]
    assert [name.split("[")[1] for name in names] == [f"ig-{CODE[:11]}-3000001].jpg", f"ig-{CODE[:11]}-3000002].jpg"]
    assert [more for _, more in fetched] == [{"name": "Instagram"}] * 2
    assert item(library)["status"] == "done"
    assert library.picture_files()[item(library)["id"]] and library.waiting_posts() == 0


def test_a_post_whose_pictures_are_all_bad_goes_back_to_the_posts_with_the_reason(library, archive):
    add_photo_post(library, "3000001")
    pictures_worker(library, [], error=photos.BadPicture("A picture is too large.")).step()
    assert (item(library)["status"], item(library)["error"]) == ("unsupported", "A picture is too large.")


def test_a_picture_download_that_fails_leaves_the_post_to_be_read_again(library, archive, clock):
    add_photo_post(library, "3000001")
    pictures_worker(library, [], error=GiveUp(photos.EXPIRED)).step()
    assert item(library)["status"] == "failed"
    assert [row["site_id"] for row in library.posts_to_read(site="instagram")] == [CODE]


def test_a_saved_instagram_post_is_shown_in_the_instagram_group(library, archive):
    add_photo_post(library, "3000001")
    pictures_worker(library, []).step()
    add_reel(library, "AAAAAAAA1")
    make_worker(library, FakeDownload()).step()
    assert [(g["site"], g["name"], g["videos"], g["pictures"]) for g in library.groups()] == [("instagram", "Instagram", 1, 1)]


def test_a_job_for_instagram_names_the_site(library):
    add_reel(library, f"{CODE}.2", part=2)
    job = snatch.job_for(item(library, f"{CODE}.2"))
    assert (job.folder, job.name, job.host, job.tag, job.part) == ("Instagram", "Instagram", "instagram.com", f"ig-{CODE}.2", 2)


# yt-dlp
def fetch(folder, **more):
    return downloader.download("u", folder, instagram.EXTRACTORS, lambda percent: None, **more)


@pytest.mark.parametrize("part, asked", [(0, "1"), (1, "1"), (4, "4")])
def test_download_asks_yt_dlp_for_the_wanted_place(tmp_path, ydl, part, asked):
    ydl.behaviour = produces(tmp_path)
    fetch(tmp_path, part=part, site="Instagram")
    assert ydl.options["playlist_items"] == asked


@pytest.mark.parametrize("info, link", [
    ({"extractor_key": "Instagram", "channel": "ann.b_1"}, "https://www.instagram.com/ann.b_1/"),
    ({"extractor_key": "Instagram", "channel": "a/../b"}, ""),
    ({"extractor_key": "Instagram"}, ""),
    ({"extractor_key": "Youtube", "channel": "ann"}, ""),
])
def test_creator_link_of_an_instagram_video(info, link):
    assert downloader.creator_link(info) == link


@pytest.mark.parametrize("message", [
    "ERROR: [Instagram] Cx: There is no video in this post", "ERROR: [Instagram] Cx: No video formats found!; please report",
])
def test_instagram_without_a_video_is_told_apart(message):
    assert type(downloader.explain(message, "Instagram")) is NoVideo


def test_facebook_without_a_video_is_as_before():
    assert type(downloader.explain("ERROR: There is no video in this post", "Facebook")) is not NoVideo


@pytest.mark.parametrize("message, kind", [
    ("ERROR: [Instagram] Cx: Instagram sent an empty media response. Check if this post is accessible in your browser "
     "without being logged-in.", NeedsLogin),
    ("ERROR: [Instagram] Cx: The webpage request was redirected to the login page. You have exceeded the rate-limit for "
     "accessing posts anonymously", RateLimited),
    ("ERROR: [Instagram] Cx: This content is only available for registered users who follow this account", NeedsLogin),
    ("ERROR: Unable to download webpage: HTTP Error 429: Too Many Requests", RateLimited),
])
def test_what_instagram_says_through_yt_dlp_is_understood(message, kind):
    assert type(downloader.explain(message, "Instagram")) is kind


def test_fetching_a_picture_from_elsewhere_names_instagram(tmp_path):
    with pytest.raises(GiveUp, match="not a picture on Instagram"):
        photos.fetch("https://evil.example/a.jpg", tmp_path / "a", lambda: None, name="Instagram")


# Bit Burrow's limit on paths
LONG_CODE = "Abcdefghij" * 6


@pytest.fixture
def deep_archive(tmp_path_factory, library):
    """An archive folder with the longest path the app allows."""
    base = tmp_path_factory.mktemp("a")
    folder = base / ("x" * (120 - len(str(base)) - 1))
    folder.mkdir()
    assert len(str(folder)) == 120
    library.set("archive_dir", str(folder))
    return folder


def test_a_video_of_a_long_post_stays_under_200_characters(library, deep_archive):
    add_reel(library, f"{LONG_CODE}.200", "A very long title " * 20, part=200)
    make_worker(library, FakeDownload()).step()
    [path] = videos(deep_archive)
    assert path.name.endswith(f"[{instagram.file_tag(LONG_CODE)}.200].mp4")
    assert len(str(path)) < 200


def test_pictures_of_a_long_post_stay_under_200_characters(library, deep_archive):
    photo = "3" * 19
    library.add_item("instagram", LONG_CODE, instagram.video_url(LONG_CODE), "A very long title " * 20, False)
    assert library.want_post(LONG_CODE, photos.request_for(
        [{"id": photo, "url": "https://scontent.cdninstagram.com/a.jpg"}], "A very long name " * 10, "", True))
    pictures_worker(library, []).step()
    [path] = (deep_archive / "Instagram").rglob("*.jpg")
    assert path.name.endswith(f"[ig-{LONG_CODE[:11]}-{photo[-12:]}].jpg")
    assert len(str(path)) < 200


@pytest.mark.parametrize("length", [11, 12, 16])
def test_a_picture_is_named_after_the_first_11_characters_of_the_code(length):
    assert photos.tag({"site": "instagram", "site_id": LONG_CODE[:length]}, "7") == f"ig-{LONG_CODE[:11]}-7"


@pytest.mark.parametrize("photo, kept", [("123456789012", "123456789012"), ("1234567890123456789", "890123456789")])
def test_a_picture_is_named_after_the_last_12_digits_of_its_id(photo, kept):
    assert photos.tag({"site": "instagram", "site_id": LONG_CODE[:11]}, photo) == f"ig-{LONG_CODE[:11]}-{kept}"


# a reel that only some signed-in people are shown
AUDIENCE = ("ERROR: [Instagram] Cx: This content isn't available to everyone: It can't be seen by certain audiences.")


def test_content_for_certain_audiences_needs_a_login():
    problem = downloader.explain(AUDIENCE, "Instagram")
    assert type(problem) is NeedsLogin
    assert str(problem).startswith(downloader.NEEDS_LOGIN) and "Instagram" in str(problem)


def test_a_reel_for_certain_audiences_asks_for_the_login_and_is_retried_with_it(library, archive):
    add_reel(library)
    download = FakeDownload(raises=downloader.explain(AUDIENCE, "Instagram"))
    worker = make_worker(library, download)
    asked = []
    worker.ask_login = asked.append
    worker.step()
    assert asked == ["instagram.com"]
    assert item(library)["error"].startswith(downloader.NEEDS_LOGIN)
    download.raises = None
    worker.use_login("instagram.com", [{"name": "sessionid", "value": "v", "domain": ".instagram.com"}])
    assert worker.step()
    assert [cookie["name"] for cookie in download.more[-1]["cookies"]] == ["sessionid"]
    assert item(library)["status"] == "done"
