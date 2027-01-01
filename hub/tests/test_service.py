"""service.Hub: everything the window can see and do, without Qt."""

import json

import pytest

from candy_hub import autostart, config
from candy_hub.access import Access
from candy_hub.service import Hub
from helpers import FakeDownload, add, finish, make_worker

pytestmark = pytest.mark.usefixtures("free_space")


@pytest.fixture
def hub(library, monkeypatch):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    return Hub(library, make_worker(library, FakeDownload()), Access(library))


def woken(hub, monkeypatch):
    calls = []
    monkeypatch.setattr(hub.worker, "wake", lambda: calls.append(True))
    return calls


def test_state_of_a_new_library(hub):
    state = hub.state()
    assert (state["archive"], state["free"], state["paused"]) == ("", None, False)
    assert state["waiting"]["code"] == "no-archive" and state["waiting"]["text"]
    assert (state["current"], state["report"], state["backup_reported"]) == (None, None, None)
    assert (state["groups"], state["clients"], state["autostart"]) == ([], [], False)
    assert state["counts"]["queued"] == 0 and state["version"] is not None


def test_state_reports_the_archive_and_its_free_space(hub, archive, free_space):
    free_space["free"] = 123
    state = hub.state()
    assert (state["archive"], state["free"]) == (str(archive), 123)


def test_state_has_no_free_space_when_the_drive_is_gone(hub, archive, monkeypatch):
    def gone(path):
        raise FileNotFoundError(path)

    monkeypatch.setattr("shutil.disk_usage", gone)
    assert hub.state()["free"] is None


def test_state_reports_pause_report_groups_clients_and_autostart(hub, library):
    hub.worker.set_paused(True)
    autostart.set_enabled(True)
    library.set("report", json.dumps({"kind": "check", "text": "ok", "at": 1}))
    library.add_client("Chrome", "made-up-hash")
    finish(library, "11111")
    library.file_under("facebook", "700001", "Cooking", ["11111"])
    state = hub.state()
    assert state["paused"] is True and library.get("paused") == "1"
    assert state["report"]["text"] == "ok"
    assert [c["name"] for c in state["clients"]] == ["Chrome"] and "token_hash" not in state["clients"][0]
    assert [(g["site"], g["count"], g["videos"], g["pictures"]) for g in state["groups"]] == [("facebook", 1, 1, 0)]
    assert "collections" not in state and "collections" not in state["groups"][0]
    assert state["autostart"] is (__import__("sys").platform == "win32")


def test_details_of_a_missing_item_is_none(hub):
    assert hub.details(999) is None


def test_details_leaves_out_collections_and_says_whether_the_file_is_there(hub, library, archive):
    video = archive / "a.mp4"
    video.write_bytes(b"x")
    number = finish(library, "11111", title="T", path=video)
    library.file_under("facebook", "700001", "Cooking", ["11111"])
    details = hub.details(number)
    assert (details["title"], details["present"]) == ("T", True) and "collections" not in details
    video.unlink()
    assert hub.details(number)["present"] is False


def test_details_of_a_waiting_item_has_no_file(hub, library):
    add(library)
    assert hub.details(library.items("queued")[0]["id"])["present"] is False


def test_details_says_what_bit_burrow_last_reported(hub, library, archive):
    backed = finish(library, "11111", digest="aaa")
    unknown = finish(library, "22222", digest="bbb")
    assert hub.details(backed)["backup"] == ""  # never reported
    (archive / ".burrowlink").mkdir()
    (archive / ".burrowlink" / "status-1.json").write_text('{"version":1,"written":123,"files":{"aaa":"backed_up"}}')
    assert (hub.details(backed)["backup"], hub.details(unknown)["backup"]) == ("Backed up", "Unknown")
    assert hub.state()["backup_reported"] == 123


def test_set_archive_stores_the_folder_and_wakes_the_queue(hub, library, tmp_path, monkeypatch):
    calls = woken(hub, monkeypatch)
    path = hub.set_archive(f"  {tmp_path / 'arch'}  ")
    assert path == tmp_path / "arch" and library.get("archive_dir") == str(path) and calls == [True]


@pytest.mark.parametrize("folder", ["", "relative", "   "])
def test_set_archive_rejects_a_bad_folder_with_a_reason(hub, library, folder, monkeypatch):
    calls = woken(hub, monkeypatch)
    with pytest.raises(ValueError) as error:
        hub.set_archive(folder)
    assert str(error.value) and library.get("archive_dir") == "" and calls == []


def fail_two(library):
    for video_id in ("11111", "22222"):
        add(library, video_id)
    ids = []
    for _ in range(2):
        item = library.take_next()
        library.fail(item["id"], "bad")
        ids.append(item["id"])
    return ids


def test_retry_requeues_only_the_given_failed_items_and_wakes(hub, library, monkeypatch):
    first, second = fail_two(library)
    calls = woken(hub, monkeypatch)
    assert hub.retry([first, 999]) == 1 and calls == [True]
    assert library.item(first)["status"] == "queued" and library.item(second)["status"] == "failed"
    assert hub.retry([first]) == 0


def test_retry_of_nothing_counts_zero(hub):
    assert hub.retry([]) == 0


def test_retry_all_requeues_every_failed_item_and_wakes(hub, library, monkeypatch):
    fail_two(library)
    calls = woken(hub, monkeypatch)
    assert (hub.retry_all(), hub.retry_all()) == (2, 0)
    assert library.counts()["queued"] == 2 and calls == [True, True]
