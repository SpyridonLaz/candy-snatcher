"""The rules for sharing the archive with Bit Burrow (.agentic/integrations.md)."""

import _winapi
import hashlib
import json
import sqlite3
import sys
import types
from pathlib import Path

import pytest

from candy_hub import burrow, config, files
from candy_hub.downloader import DownloadProblem, GiveUp, Stopped
from candy_hub.library import Library
from helpers import FakeDownload, add, make_worker


@pytest.fixture(autouse=True)
def ready(monkeypatch, free_space):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: "ffmpeg")


def units(path):
    return len(str(path).encode("utf-16-le")) // 2


# helper folders
def test_prepare_creates_two_ignored_folders_and_nothing_at_the_top(tmp_path):
    burrow.prepare(tmp_path)
    found = sorted(p.relative_to(tmp_path).as_posix() for p in tmp_path.rglob("*"))
    assert found == [".burrowlink", ".burrowlink/.burrowignore", ".candy-snatcher", ".candy-snatcher/.burrowignore"]
    assert (tmp_path / ".burrowlink" / ".burrowignore").stat().st_size == 0


def test_prepare_leaves_an_existing_marker_as_it_is(tmp_path):
    burrow.prepare(tmp_path)
    marker = tmp_path / ".candy-snatcher" / ".burrowignore"
    marker.write_text("user text")
    burrow.prepare(tmp_path)
    assert marker.read_text() == "user text"


# which folders are accepted
@pytest.fixture
def short(tmp_path_factory):
    return tmp_path_factory.mktemp("s")


@pytest.mark.parametrize("length, accepted", [(120, True), (121, False)])
def test_archive_path_is_limited_to_120(short, length, accepted):
    folder = short / ("a" * (length - units(short) - 1))
    if accepted:
        assert files.check_archive(str(folder)) == folder
    else:
        with pytest.raises(ValueError, match="too long"):
            files.check_archive(str(folder))
        assert not folder.exists()


def test_archive_length_counts_emoji_as_two(short):
    folder = short / ("🎉" * ((121 - units(short)) // 2 + 1))
    with pytest.raises(ValueError, match="too long"):
        files.check_archive(str(folder))


def test_network_share_is_refused():
    with pytest.raises(ValueError, match="network drive"):
        files.check_archive(r"\\server\share\videos")


@pytest.mark.parametrize("drive_type, refused", [(4, True), (3, False), (2, False)], ids=["mapped", "fixed", "usb"])
def test_mapped_network_drive_is_refused(short, monkeypatch, drive_type, refused):
    kernel32 = types.SimpleNamespace(GetDriveTypeW=lambda root: drive_type)
    monkeypatch.setattr(files, "ctypes", types.SimpleNamespace(windll=types.SimpleNamespace(kernel32=kernel32)))
    monkeypatch.setattr(sys, "platform", "win32")
    if refused:
        with pytest.raises(ValueError, match="network drive"):
            files.check_archive(str(short / "a"))
        assert not (short / "a").exists()
    else:
        files.check_archive(str(short / "a"))


@pytest.mark.parametrize("variable", ["OneDrive", "OneDriveConsumer", "OneDriveCommercial"])
@pytest.mark.parametrize("inside", ["", "Videos", "a/b"])
def test_onedrive_folders_are_refused(short, monkeypatch, variable, inside):
    monkeypatch.setenv(variable, str(short / "OneDrive"))
    with pytest.raises(ValueError, match="cloud"):
        files.check_archive(str(short / "onedrive" / inside))
    assert not (short / "OneDrive").exists()


def test_folder_beside_onedrive_is_accepted(short, monkeypatch):
    monkeypatch.setenv("OneDrive", str(short / "OneDrive"))
    assert files.check_archive(str(short / "OneDrive2")).is_dir()


@pytest.mark.parametrize("inside", [".bitburrow", ".BitBurrow/videos"])
def test_folder_inside_bitburrow_is_refused(short, inside):
    with pytest.raises(ValueError, match="Bit Burrow"):
        files.check_archive(str(short / inside))


@pytest.mark.skipif(sys.platform != "win32", reason="junctions are a Windows feature")
@pytest.mark.parametrize("inside", ["", "below"])
def test_linked_folder_anywhere_in_the_path_is_refused(short, inside):
    (short / "real").mkdir()
    _winapi.CreateJunction(str(short / "real"), str(short / "link"))
    try:
        with pytest.raises(ValueError, match="linked"):
            files.check_archive(str(short / "link" / inside))
        assert list((short / "real").iterdir()) == []
    finally:
        (short / "link").rmdir()


# what counts as an already stored video
def stored(archive, name, data=b"x"):
    path = archive / "Facebook" / "Ann" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return path


@pytest.mark.parametrize("name", ["d T [fb-55555].mp4", "d T [fb-55555] (2).mkv", "d [x] [fb-55555].WEBM"])
def test_find_stored_accepts_our_video_names(tmp_path, name):
    path = stored(tmp_path, name)
    assert files.find_stored(tmp_path, "Facebook", "fb-55555") == path


@pytest.mark.parametrize("name", [
    "Notes [fb-55555].txt", "d T [55555].mp4", "d T [fb-555550].mp4", "d T [fb-55555].mp4.part",
    "d T [fb-55555] copy.mp4",
])
def test_find_stored_ignores_other_files(tmp_path, name):
    stored(tmp_path, name)
    assert files.find_stored(tmp_path, "Facebook", "fb-55555") is None


def test_find_stored_ignores_an_empty_file(tmp_path):
    stored(tmp_path, "d T [fb-55555].mp4", b"")
    assert files.find_stored(tmp_path, "Facebook", "fb-55555") is None


def test_store_reuses_an_empty_file_with_our_exact_name(tmp_path):
    empty = stored(tmp_path, "2026-01-02 T [fb-55555].mp4", b"")
    source = tmp_path / "video.mp4"
    source.write_bytes(b"new")
    assert files.store(source, tmp_path, "Facebook", "Ann", "2026-01-02", "T", "fb-55555") == empty
    assert empty.read_bytes() == b"new"


def test_sha256_can_be_stopped(tmp_path):
    (tmp_path / "f").write_bytes(b"x")

    def stop():
        raise Stopped

    with pytest.raises(Stopped):
        files.sha256(tmp_path / "f", stop)


# nothing of the user's is deleted or replaced
def snapshot(folder):
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_queue_never_deletes_or_replaces_files_it_did_not_make(library, archive, clock):
    for name in ("holiday.mp4", ".burrowlink/status-1.json", "Facebook/Ann/notes.txt",
                 "Facebook/Ann/2026-01-02 My video [fb-123456789].mp4.bak",
                 "Facebook/Some Creator/2026-01-02 My video [fb-22222].txt",
                 "Candy Snatcher library/mine.txt", ".candy-snatcher/mine.txt", ".candy-snatcher/incoming/99/keep.txt"):
        path = archive / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(name.encode())
    before = snapshot(archive)

    for video_id in ("123456789", "22222", "44444", "55555", "66666"):
        add(library, video_id)
    good = FakeDownload()
    outcomes = [None, None, GiveUp("gone"), DownloadProblem("x"), Stopped()]

    def download(*args):
        outcome = outcomes.pop(0) if outcomes else None
        if outcome:
            raise outcome
        return good(*args)

    worker = make_worker(library, download)
    for _ in range(5):
        worker.step()
    worker.step()  # the item that was stopped
    worker.step()  # nothing left, so the library copy is made
    after = snapshot(archive)
    assert {name: after.get(name) for name in before} == before
    assert library.counts()["done"] == 3 and copy_of(archive, library).is_file()
    assert not (archive / ".burrowignore").exists()


# library copy
def copy_of(archive, library):
    return archive / "Candy Snatcher library" / f"library-{library.id}.db"


def saved_ids(path):
    database = sqlite3.connect(path)
    try:
        return [row[0] for row in database.execute("SELECT site_id FROM items ORDER BY id")]
    finally:
        database.close()


def save(library, worker, video_id):
    add(library, video_id)
    assert worker.step() is True


@pytest.fixture
def worker(library):
    return make_worker(library, FakeDownload())


def test_library_copy_holds_items_but_no_settings_or_paired_browsers(library, archive, worker, clock):
    library.add_client("Chrome", "secret-token-hash")
    library.set("report", "secret-setting")
    save(library, worker, "11111")
    worker.step()
    database = sqlite3.connect(copy_of(archive, library))
    assert database.execute("SELECT COUNT(*) FROM clients").fetchone()[0] == 0
    assert database.execute("SELECT COUNT(*) FROM settings").fetchone()[0] == 0
    database.close()
    data = copy_of(archive, library).read_bytes()
    assert b"secret" not in data and str(archive).encode() + b"\x00" not in data
    assert saved_ids(copy_of(archive, library)) == ["11111"]
    assert [p.name for p in copy_of(archive, library).parent.iterdir()] == [f"library-{library.id}.db"]
    assert library.client_hashes() == ["secret-token-hash"], "the real library keeps them"


def test_no_library_copy_before_anything_is_saved(library, archive, worker, clock):
    add(library)
    make_worker(library, FakeDownload(raises=GiveUp("gone"))).step()
    worker.step()
    assert not copy_of(archive, library).exists()


def test_library_copy_is_made_at_most_once_a_week(library, archive, worker, clock):
    save(library, worker, "11111")
    worker.step()
    save(library, worker, "22222")
    clock.now += config.LIBRARY_COPY_EVERY - 60
    worker.step()
    assert saved_ids(copy_of(archive, library)) == ["11111"]
    clock.now += 60
    worker.step()
    assert saved_ids(copy_of(archive, library)) == ["11111", "22222"]


def test_unchanged_library_is_not_copied_again(library, archive, worker, clock):
    save(library, worker, "11111")
    worker.step()
    copy_of(archive, library).write_bytes(b"marker")
    clock.now += 3 * config.LIBRARY_COPY_EVERY
    worker.step()
    assert copy_of(archive, library).read_bytes() == b"marker"


def test_failed_library_copy_is_retried_after_an_hour_and_keeps_the_old_one(library, archive, worker, clock, monkeypatch):
    save(library, worker, "11111")
    worker.step()
    save(library, worker, "22222")
    clock.now += config.LIBRARY_COPY_EVERY
    calls = []
    real = library.copy_to

    def flaky(path):
        calls.append(path)
        if len(calls) == 1:
            path.write_bytes(b"half")
            raise sqlite3.OperationalError("disk is full")
        real(path)

    monkeypatch.setattr(library, "copy_to", flaky)
    worker.step()
    assert saved_ids(copy_of(archive, library)) == ["11111"] and not calls[0].exists()
    clock.now += 3599
    worker.step()
    assert len(calls) == 1
    clock.now += 1
    worker.step()
    assert saved_ids(copy_of(archive, library)) == ["11111", "22222"]


# backup status
def report(archive, name, files_, written=100, version=1):
    folder = archive / ".burrowlink"
    folder.mkdir(exist_ok=True)
    path = folder / f"status-{name}.json"
    path.write_text(json.dumps({"version": version, "written": written, "files": files_}))
    return path


@pytest.mark.parametrize("first, second, best", [
    ("attention", "ready", "ready"), ("ready", "backup_only", "backup_only"),
    ("backup_only", "backed_up", "backed_up"), ("backed_up", "attention", "backed_up"),
])
def test_status_takes_the_best_state_of_all_locations(tmp_path, first, second, best):
    report(tmp_path, "a", {"h": first}, 100)
    report(tmp_path, "b", {"h": second}, 200)
    assert burrow.BackupStatus().read(str(tmp_path)) == ({"h": best}, 200)


@pytest.mark.parametrize("content", [
    b"", b"{", b"[]", b"\xff\xfe", b'{"version":2,"written":9,"files":{"h":"backed_up"}}', b'{"version":1,"files":[]}',
])
def test_status_skips_files_it_cannot_use(tmp_path, content):
    report(tmp_path, "good", {"h": "ready"}, 5)
    (tmp_path / ".burrowlink" / "status-bad.json").write_bytes(content)
    assert burrow.BackupStatus().read(str(tmp_path)) == ({"h": "ready"}, 5)


def test_status_ignores_unknown_states_and_temporary_files(tmp_path):
    report(tmp_path, "a", {"h": "lost", "i": "ready"})
    (tmp_path / ".burrowlink" / "status-b.json.tmp").write_text('{"version":1,"files":{"h":"backed_up"}}')
    assert burrow.BackupStatus().read(str(tmp_path))[0] == {"i": "ready"}


@pytest.mark.parametrize("archive", ["", "nowhere"])
def test_status_without_a_report_is_empty(tmp_path, archive):
    assert burrow.BackupStatus().read(str(tmp_path / archive) if archive else "") == ({}, None)


def test_status_is_reread_only_when_a_file_changes(tmp_path, monkeypatch):
    path = report(tmp_path, "a", {"h": "ready"})
    reads = []
    real = Path.read_bytes
    monkeypatch.setattr(Path, "read_bytes", lambda self: (reads.append(self), real(self))[1])
    status = burrow.BackupStatus()
    status.read(str(tmp_path))
    status.read(str(tmp_path))
    assert len(reads) == 1
    report(tmp_path, "a", {"h": "backed_up"}, 1000)
    assert status.read(str(tmp_path)) == ({"h": "backed_up"}, 1000)
    path.unlink()
    assert status.read(str(tmp_path)) == ({}, None)


def test_no_library_copy_while_items_are_due(library, archive, worker, clock):
    add(library, "11111")
    add(library, "22222")
    worker.step()
    worker.step()
    assert not copy_of(archive, library).exists()
    worker.step()
    assert saved_ids(copy_of(archive, library)) == ["11111", "22222"]


def test_items_waiting_for_a_later_try_do_not_put_off_the_copy(library, archive, worker, clock):
    save(library, worker, "11111")
    add(library, "22222")
    make_worker(library, FakeDownload(raises=DownloadProblem("x"))).step()
    worker.step()
    assert saved_ids(copy_of(archive, library)) == ["11111", "22222"]


def test_another_archive_folder_gets_its_own_copy_at_once(library, archive, worker, clock, tmp_path):
    save(library, worker, "11111")
    worker.step()
    other = tmp_path / "other"
    other.mkdir()
    library.set("archive_dir", str(other))
    worker.step()
    assert saved_ids(copy_of(other, library)) == ["11111"]
    assert saved_ids(copy_of(archive, library)) == ["11111"]


def test_new_library_does_not_replace_the_copy_of_a_lost_one(library, archive, worker, clock, tmp_path):
    save(library, worker, "11111")
    worker.step()
    fresh = Library(tmp_path / "new-home" / "library.db")
    fresh.set("archive_dir", str(archive))
    newer = make_worker(fresh, FakeDownload())
    save(fresh, newer, "22222")
    newer.step()
    assert saved_ids(copy_of(archive, library)) == ["11111"]
    assert saved_ids(copy_of(archive, fresh)) == ["22222"]
    fresh.close()


def test_locked_working_file_does_not_stop_the_queue(library, archive, worker, clock, monkeypatch):
    save(library, worker, "11111")
    working = burrow.incoming(archive) / "library.db"
    real = Path.unlink

    def unlink(path, *args, **kwargs):
        if path == working:
            raise PermissionError(32, "in use")
        return real(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)
    worker.step()
    save(library, worker, "22222")


@pytest.mark.parametrize("state", [["x"], {"a": 1}, 3, None, True], ids=["list", "object", "number", "null", "bool"])
def test_status_ignores_a_state_that_is_not_text(tmp_path, state):
    report(tmp_path, "a", {"h": state, "i": "ready"})
    assert burrow.BackupStatus().read(str(tmp_path))[0] == {"i": "ready"}


def test_status_skips_a_file_nested_too_deeply(tmp_path):
    report(tmp_path, "good", {"h": "ready"}, 5)
    (tmp_path / ".burrowlink" / "status-bad.json").write_bytes(b"[" * 200_000 + b"]" * 200_000)
    assert burrow.BackupStatus().read(str(tmp_path)) == ({"h": "ready"}, 5)
