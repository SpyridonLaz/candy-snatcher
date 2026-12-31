import hashlib
import shutil
import sqlite3
import threading
import types

import pytest

from candy_hub import burrow, config, facebook
from candy_hub.downloader import ConnectionProblem, DownloadProblem, GiveUp, NeedsLogin, RateLimited, Stopped
from candy_hub.library import Library
from candy_hub.worker import Worker
from helpers import FakeDownload, add, make_worker, videos

pytestmark = pytest.mark.usefixtures("free_space", "ffmpeg")


@pytest.fixture
def ffmpeg(monkeypatch):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: "ffmpeg")


def only_item(library):
    for status in ("queued", "downloading", "done", "failed"):
        rows = library.items(status)
        if rows:
            return rows[0]


def test_step_saves_file_and_marks_item_done(library, archive):
    add(library)
    fake = FakeDownload()
    assert make_worker(library, fake).step() is True
    row = only_item(library)
    assert row["status"] == "done" and row["size"] == videos(archive)[0].stat().st_size and row["title"] == "My video"
    assert videos(archive) == [archive / "Facebook" / "Some Creator" / "2026-01-02 My video [fb-123456789].mp4"]
    assert fake.calls[0][0] == "https://www.facebook.com/watch/?v=123456789"
    assert not (archive / ".candy-snatcher" / "incoming" / "1").exists()


def test_step_uses_downloaded_title_and_today_when_missing(library, archive):
    add(library, title="")
    make_worker(library, FakeDownload(title="From site", date="")).step()
    assert only_item(library)["title"] == "From site"
    assert videos(archive)[0].name.split()[0].count("-") == 2


def test_step_does_nothing_on_an_empty_queue(library, archive):
    assert make_worker(library, FakeDownload()).step() is False


def test_nothing_starts_without_archive(library):
    add(library)
    worker = make_worker(library, FakeDownload())
    assert worker.step() is False and worker.waiting_reason()[0] == "no-archive"
    assert only_item(library)["attempts"] == 0


def test_nothing_starts_when_paused(library, archive):
    add(library)
    worker = make_worker(library, FakeDownload())
    worker.set_paused(True)
    assert worker.step() is False and worker.waiting_reason()[0] == "paused"
    worker.set_paused(False)
    assert worker.step() is True


def test_nothing_starts_when_archive_is_unreachable(library, archive):
    add(library)
    shutil.rmtree(archive)
    worker = make_worker(library, FakeDownload())
    assert worker.step() is False and worker.waiting_reason()[0] == "archive-missing"
    assert not archive.exists()


def test_disk_usage_error_counts_as_unreachable(library, archive, monkeypatch):
    def broken(path):
        raise OSError

    monkeypatch.setattr(shutil, "disk_usage", broken)
    assert make_worker(library, FakeDownload()).waiting_reason()[0] == "archive-missing"


@pytest.mark.parametrize("free, waits", [(config.MIN_FREE_BYTES - 1, True), (config.MIN_FREE_BYTES, False)])
def test_disk_limit_is_ten_gigabytes(library, archive, free_space, free, waits):
    free_space["free"] = free
    assert (make_worker(library, FakeDownload()).waiting_reason() is not None) is waits


def test_download_problem_is_tried_three_times_then_fails(library, archive, clock):
    add(library)
    worker = make_worker(library, FakeDownload(raises=DownloadProblem("Connection problem.")))
    assert worker.step() is True
    assert only_item(library)["next_try_at"] == clock.now + 60
    assert worker.step() is False
    clock.now += 60
    worker.step()
    assert only_item(library)["next_try_at"] == clock.now + 600
    clock.now += 600
    worker.step()
    row = only_item(library)
    assert (row["status"], row["attempts"], row["error"]) == ("failed", 3, "Connection problem.")


def test_give_up_fails_at_once(library, archive):
    add(library)
    make_worker(library, FakeDownload(raises=GiveUp("gone"))).step()
    row = only_item(library)
    assert (row["status"], row["attempts"], row["error"]) == ("failed", 1, "gone")


def test_rate_limit_holds_the_queue_without_costing_a_try(library, archive, clock):
    add(library, "11111")
    add(library, "22222")
    fake = FakeDownload(raises=RateLimited("Slow down."))
    worker = make_worker(library, fake)
    worker.step()
    assert worker.waiting_reason() == ("hold", "Slow down. Trying again later.")
    assert worker.step() is False and len(fake.calls) == 1
    assert [r["attempts"] for r in library.items("queued")] == [0, 0]
    clock.now += config.RATE_LIMIT_DELAY
    assert worker.waiting_reason() is None


def test_resume_clears_the_rate_limit_hold(library, archive):
    add(library)
    worker = make_worker(library, FakeDownload(raises=RateLimited("Slow down.")))
    worker.step()
    worker.set_paused(False)
    assert worker.waiting_reason() is None


@pytest.mark.parametrize("error", [OSError(13, "Denied"), ValueError("bug"), DownloadProblem("x")])
def test_partial_files_are_removed_after_failure(library, archive, error):
    add(library)
    make_worker(library, FakeDownload(raises=error)).step()
    assert not (archive / ".candy-snatcher" / "incoming" / "1").exists()
    assert only_item(library)["status"] == "queued"


def test_os_error_reason_is_shown(library, archive):
    add(library)
    make_worker(library, FakeDownload(raises=OSError(13, "Denied"))).step()
    assert only_item(library)["error"] == "Could not save the file: Denied"


def test_stop_during_download_requeues_without_costing_a_try(library, archive):
    add(library)
    worker = None

    def stop_now(progress):
        worker._stop.set()
        progress(50.0)

    worker = make_worker(library, FakeDownload(during=stop_now))
    worker.step()
    row = only_item(library)
    assert (row["status"], row["attempts"]) == ("queued", 0)
    assert videos(archive) == [] and not (archive / ".candy-snatcher" / "incoming" / "1").exists()


def test_current_shows_progress_only_while_downloading(library, archive):
    add(library)
    seen = []
    worker = None

    def look(progress):
        progress(40.0)
        seen.append(worker.current())

    worker = make_worker(library, FakeDownload(during=look))
    worker.step()
    assert seen[0]["percent"] == 40.0 and worker.current() is None


def test_pausing_during_download_lets_it_finish(library, archive):
    add(library)
    worker = None
    worker = make_worker(library, FakeDownload(during=lambda progress: (worker.set_paused(True), progress(1))))
    worker.step()
    assert only_item(library)["status"] == "done"


def test_changing_archive_during_download_keeps_it_in_the_old_folder(library, archive, tmp_path):
    add(library)
    other = tmp_path / "other"
    other.mkdir()
    make_worker(library, FakeDownload(during=lambda p: library.set("archive_dir", str(other)))).step()
    assert len(videos(archive)) == 1 and videos(other) == []
    assert not (archive / ".candy-snatcher" / "incoming" / "1").exists()


class Crash(BaseException):
    """The process dies: no handler runs."""


def test_crash_after_store_does_not_leave_two_copies(tmp_path, library, archive, monkeypatch):
    add(library)

    def die(*args, **kwargs):
        raise Crash

    monkeypatch.setattr(library, "finish", die)
    with pytest.raises(Crash):
        make_worker(library, FakeDownload()).step()
    restarted = Library(tmp_path / "home" / "library.db")
    make_worker(restarted, FakeDownload()).step()
    restarted.close()
    assert len(videos(archive)) == 1, [p.name for p in videos(archive)]


def test_database_error_after_store_does_not_leave_two_copies(library, archive, clock, monkeypatch):
    add(library)
    real = library.finish
    calls = []

    def flaky(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("database is locked")
        real(*args, **kwargs)

    monkeypatch.setattr(library, "finish", flaky)
    worker = make_worker(library, FakeDownload())
    worker.step()
    clock.now += 60
    worker.step()
    assert len(videos(archive)) == 1, [p.name for p in videos(archive)]


def test_start_downloads_in_background_and_stop_ends_the_thread(library, archive, monkeypatch):
    add(library)
    monkeypatch.setattr(config, "PAUSE_BETWEEN_DOWNLOADS", 0)
    done = threading.Event()
    real = library.finish

    def finish(*args, **kwargs):
        real(*args, **kwargs)
        done.set()

    monkeypatch.setattr(library, "finish", finish)
    worker = make_worker(library, FakeDownload())
    worker.start()
    try:
        assert done.wait(5)
    finally:
        worker.stop(5)
    assert not worker._thread.is_alive()


# what goes into the file and the library
def test_details_are_written_before_hashing(library, archive):
    add(library)
    make_worker(library, FakeDownload(creator="Ann", date="2026-01-02")).step()
    row = only_item(library)
    data = videos(archive)[0].read_bytes()
    assert data.endswith(b"|My video|Ann|2026-01-02|https://www.facebook.com/watch/?v=123456789")
    assert row["sha256"] == hashlib.sha256(data).hexdigest()


def test_download_happens_inside_the_ignored_work_folder(library, archive):
    add(library)
    fake = FakeDownload()
    make_worker(library, fake).step()
    assert fake.calls[0][1] == archive / ".candy-snatcher" / "incoming" / "1"
    assert (archive / ".candy-snatcher" / ".burrowignore").is_file()
    assert not (archive / ".burrowignore").exists()


def test_two_saves_of_the_same_video_bytes_are_not_identical_files(library, archive):
    add(library, "11111", "Same")
    add(library, "22222", "Same")
    worker = make_worker(library, FakeDownload())
    worker.step()
    worker.step()
    assert len({row["sha256"] for row in library.items("done")}) == 2


def test_file_already_in_the_archive_is_recorded_with_its_hash(library, archive):
    add(library, "55555", "")
    stored = archive / "Facebook" / "Ann" / "2026-01-02 Old [fb-55555].mp4"
    stored.parent.mkdir(parents=True)
    stored.write_bytes(b"already here")
    fake = FakeDownload()
    make_worker(library, fake).step()
    row = only_item(library)
    assert fake.calls == [] and row["status"] == "done"
    assert (row["creator"], row["sha256"]) == ("Ann", hashlib.sha256(b"already here").hexdigest())


def test_missing_file_of_a_done_item_is_not_downloaded_again(library, archive):
    add(library)
    fake = FakeDownload()
    worker = make_worker(library, fake)
    worker.step()
    videos(archive)[0].unlink()
    add(library)
    assert library.retry_all() == 0 and worker.step() is False and len(fake.calls) == 1


# problems that hit every item
def test_nothing_starts_without_ffmpeg(library, archive, monkeypatch):
    add(library)
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    fake = FakeDownload()
    worker = make_worker(library, fake)
    assert worker.step() is False and worker.waiting_reason()[0] == "no-ffmpeg"
    assert fake.calls == [] and only_item(library)["attempts"] == 0


def test_offline_holds_five_minutes_without_using_a_try(library, archive, clock):
    add(library)
    worker = make_worker(library, FakeDownload(raises=ConnectionProblem("Connection problem.")), online_fn=lambda: False)
    worker.step()
    row = only_item(library)
    assert (row["status"], row["attempts"], row["error"]) == ("queued", 0, "Connection problem.")
    assert worker.waiting_reason()[0] == "hold"
    clock.now += config.OFFLINE_DELAY - 1
    assert worker.step() is False
    clock.now += 1
    assert worker.waiting_reason() is None


def test_connection_problem_while_online_uses_a_try(library, archive):
    add(library)
    make_worker(library, FakeDownload(raises=ConnectionProblem("Connection problem."))).step()
    assert only_item(library)["attempts"] == 1


def test_login_page_is_retried_after_one_and_six_hours(library, archive, clock):
    add(library)
    worker = make_worker(library, FakeDownload(raises=NeedsLogin("login")))
    worker.step()
    assert only_item(library)["next_try_at"] == clock.now + 3600
    clock.now += 3600
    worker.step()
    assert only_item(library)["next_try_at"] == clock.now + 6 * 3600
    clock.now += 6 * 3600
    worker.step()
    assert (only_item(library)["status"], only_item(library)["attempts"]) == ("failed", 3)


@pytest.mark.parametrize("failures, held", [(2, False), (3, True)])
def test_three_failures_in_a_row_hold_the_queue_for_an_hour(library, archive, clock, failures, held):
    for n in range(5):
        add(library, f"1000{n}")
    worker = make_worker(library, FakeDownload(raises=DownloadProblem("x")), answers_fn=lambda *args: False)
    for _ in range(failures):
        worker.step()
    assert (worker.waiting_reason() is not None) is held
    if held:
        clock.now += config.TROUBLE_DELAY - 1
        assert worker.step() is False
        clock.now += 1
        assert worker.step() is True
        assert worker.step() is False, "after the hold only one item tests the site"


@pytest.mark.parametrize("third", [None, GiveUp("gone")])
def test_success_or_give_up_resets_the_failure_count(library, archive, third):
    for n in range(5):
        add(library, f"1000{n}")
    outcomes = [DownloadProblem("x"), DownloadProblem("x"), third, DownloadProblem("x"), DownloadProblem("x")]
    good = FakeDownload()

    def download(*args):
        outcome = outcomes.pop(0)
        if outcome:
            raise outcome
        return good(*args)

    worker = make_worker(library, download, answers_fn=lambda *args: False)
    for _ in range(5):
        assert worker.step() is True
    assert worker.waiting_reason() is None


def test_drive_removed_during_download_requeues_without_using_a_try(library, archive):
    add(library)

    def unplug(*args):
        shutil.rmtree(archive)
        raise OSError(22, "Device not ready")

    worker = make_worker(library, unplug)
    worker.step()
    row = only_item(library)
    assert (row["status"], row["attempts"]) == ("queued", 0) and "can't be reached" in row["error"]
    assert not archive.exists() and worker.waiting_reason()[0] == "archive-missing"


@pytest.mark.parametrize("method", ["finish", "fail", "requeue"])
def test_row_left_running_by_a_failed_write_is_released(library, archive, monkeypatch, method):
    add(library)
    error = {"finish": None, "fail": GiveUp("gone"), "requeue": Stopped()}[method]
    real = getattr(library, method)

    def broken(*args, **kwargs):
        monkeypatch.setattr(library, method, real)
        raise sqlite3.OperationalError("disk is full")

    monkeypatch.setattr(library, method, broken)
    if method == "finish":
        monkeypatch.setattr(library, "requeue", broken_once(library.requeue))
    worker = make_worker(library, FakeDownload(raises=error))
    with pytest.raises(sqlite3.OperationalError):
        worker.step()
    assert only_item(library)["status"] == "downloading" and worker.current() is None
    worker._download = FakeDownload()
    assert worker.step() is True and only_item(library)["status"] == "done"


def broken_once(real):
    calls = []

    def method(*args, **kwargs):
        calls.append(1)
        if len(calls) == 1:
            raise sqlite3.OperationalError("disk is full")
        return real(*args, **kwargs)

    return method


def test_unwritable_archive_holds_the_queue(library, archive, monkeypatch):
    add(library)

    def refuse(folder):
        raise PermissionError(13, "Denied")

    monkeypatch.setattr(burrow, "prepare", refuse)
    worker = make_worker(library, FakeDownload())
    assert worker.step() is False
    assert worker.waiting_reason() == ("hold", "Can't write to the archive folder: Denied")


def test_queue_thread_pauses_ten_seconds_between_downloads(library, archive, monkeypatch):
    add(library, "11111")
    add(library, "22222")
    worker = make_worker(library, FakeDownload())
    pauses = []

    def pause(seconds):
        pauses.append(("between", seconds, library.counts()["done"]))
        if len(pauses) == 2:
            worker._stop.set()

    def idle(seconds):
        pauses.append(("idle", seconds, library.counts()["done"]))
        worker._stop.set()

    monkeypatch.setattr(worker._stop, "wait", pause)
    monkeypatch.setattr(worker._wake, "wait", idle)
    worker._run()
    assert pauses == [("between", 10, 1), ("between", 10, 2)]


@pytest.mark.parametrize("alive, ended", [(False, True), (True, False)])
def test_stop_says_whether_the_download_thread_ended(library, alive, ended):
    worker = make_worker(library, FakeDownload())
    worker._thread = types.SimpleNamespace(join=lambda timeout: None, is_alive=lambda: alive)
    assert worker.stop(0) is ended


# is it Facebook, or these posts?
def failing_queue(library, answers, items=8):
    for n in range(items):
        add(library, f"1000{n}")
    asked = []

    def ask(url, extractors):
        asked.append((url, extractors))
        return answers

    return make_worker(library, FakeDownload(raises=DownloadProblem("x")), answers_fn=ask), asked


def test_third_failure_asks_for_the_public_video(library, archive):
    worker, asked = failing_queue(library, True)
    worker.step()
    worker.step()
    assert asked == []
    worker.step()
    assert asked == [(facebook.video_url(facebook.PUBLIC_VIDEO), facebook.EXTRACTORS)]


def test_answering_public_video_holds_nothing_and_resets_the_count(library, archive):
    worker, asked = failing_queue(library, True)
    for _ in range(6):
        assert worker.step() is True
    assert worker.waiting_reason() is None and len(asked) == 2


def test_hold_shows_the_last_reason(library, archive):
    worker, _ = failing_queue(library, False)
    for _ in range(3):
        worker.step()
    assert worker.waiting_reason() == (
        "hold", "Several downloads in a row failed, so the queue waits an hour. Last reason: x")


@pytest.mark.parametrize("problem, online, delay", [
    (RateLimited("Slow down."), True, config.RATE_LIMIT_DELAY),
    (ConnectionProblem("Connection problem."), False, config.OFFLINE_DELAY),
], ids=["rate-limit", "offline"])
def test_requeued_item_goes_behind_fresh_items_without_using_a_try(library, archive, clock, problem, online, delay):
    add(library, "11111")
    add(library, "22222")
    fake = FakeDownload(raises=problem)
    worker = make_worker(library, fake, online_fn=lambda: online)
    worker.step()
    first = next(row for row in library.items("queued") if row["site_id"] == "11111")
    assert (first["next_try_at"], first["attempts"]) == (clock.now + delay, 0)
    clock.now += delay
    fake.raises = None
    worker.step()
    assert fake.calls[-1][0].endswith("22222")


def test_item_that_is_always_rate_limited_does_not_block_the_others(library, archive, clock):
    for n in range(5):
        add(library, f"1000{n}")
    good = FakeDownload()

    def download(url, *args):
        if url.endswith("10000"):
            raise RateLimited("Slow down.")
        return good(url, *args)

    worker = make_worker(library, download)
    for _ in range(10):
        worker.step()
        clock.now += config.RATE_LIMIT_DELAY
    assert library.counts()["done"] == 4
