"""Deleting a saved item: its files go to the Recycle Bin, the library keeps knowing it.

The Recycle Bin is always faked: no test puts anything into the real one.
"""

import os
import re
import string
import types
from pathlib import Path

import pytest
from PySide6.QtCore import QFile

import candy_hub
from candy_hub import files
from candy_hub.access import Access
from candy_hub.agent.tools import Agents
from candy_hub.app import pictures as pictures_module
from candy_hub.app.bridge import Bridge
from candy_hub.app.videos import VideoList
from candy_hub.library import Library
from candy_hub.service import Hub
from helpers import FakeDownload, Manual, add, finish, make_worker

pytestmark = pytest.mark.usefixtures("free_space")


class Bin:
    """Stands in for QFile.moveToTrash. It moves the file, so an open one refuses, as on Windows."""

    def __init__(self, folder):
        self.folder, self.asked, self.held, self.sleeps = folder, [], {}, []
        folder.mkdir()

    def hold(self, path, times=10**9):
        """This file refuses that many times."""
        self.held[Path(path)] = times

    def __call__(self, name):
        path = Path(name)
        self.asked.append(path)
        if self.held.get(path, 0) > 0:
            self.held[path] -= 1
            return False
        try:
            os.replace(path, self.folder / f"{len(self.asked)}-{path.name}")
        except OSError:
            return False
        return True

    def names(self):
        return sorted(p.name.split("-", 1)[1] for p in self.folder.iterdir())


@pytest.fixture(autouse=True)
def trash(tmp_path, monkeypatch):
    made = Bin(tmp_path / "bin")
    monkeypatch.setattr(QFile, "moveToTrash", made)
    monkeypatch.setattr(files, "time", types.SimpleNamespace(sleep=made.sleeps.append))  # only files.py waits less
    return made


@pytest.fixture
def hub(library):
    return Hub(library, make_worker(library, FakeDownload()), Access(library))


def video(library, archive, key="11111", **more):
    path = archive / f"{key}.mp4"
    path.write_bytes(b"x")
    return finish(library, key, path=path, **more), path


def post(library, archive, key="link-a", count=3):
    library.add_item("facebook", key, f"https://www.facebook.com/groups/1/posts/{key}/", "A post", False)
    [row] = library._rows("SELECT id FROM items WHERE site_id=?", (key,))
    paths = [archive / f"{key}-{n}.jpg" for n in range(1, count + 1)]
    for path in paths:
        path.write_bytes(b"x")
    library.finish_pictures(row["id"], title="A post", creator="Ann", creator_url="",
                            files=[(str(p), 1, f"{key}{n}") for n, p in enumerate(paths)])
    return row["id"], paths


def snapshot(library):
    return library._rows("SELECT * FROM items ORDER BY id"), library._rows("SELECT * FROM pictures ORDER BY item_id, number")


# files.to_trash
def test_to_trash_moves_the_file_to_the_bin(tmp_path, trash):
    (tmp_path / "a.mp4").write_bytes(b"x")
    assert files.to_trash(tmp_path / "a.mp4") is True
    assert not (tmp_path / "a.mp4").exists() and trash.names() == ["a.mp4"] and trash.sleeps == []


def test_to_trash_of_a_missing_file_asks_nothing(tmp_path, trash):
    assert files.to_trash(tmp_path / "never.mp4") is False
    assert trash.asked == [] and trash.sleeps == []


def test_to_trash_tries_again_while_the_file_is_held(tmp_path, trash):
    (tmp_path / "a.mp4").write_bytes(b"x")
    trash.hold(tmp_path / "a.mp4", 3)
    files.to_trash(tmp_path / "a.mp4")
    assert len(trash.asked) == 4 and trash.sleeps == [0.2] * 3 and not (tmp_path / "a.mp4").exists()


@pytest.mark.parametrize("tries", [1, 10])
def test_to_trash_gives_up_with_a_reason_and_never_deletes(tmp_path, trash, tries):
    (tmp_path / "a.mp4").write_bytes(b"x")
    trash.hold(tmp_path / "a.mp4")
    with pytest.raises(ValueError, match="could not be moved to the Recycle Bin"):
        files.to_trash(tmp_path / "a.mp4", tries)
    assert len(trash.asked) == tries and len(trash.sleeps) == tries - 1
    assert (tmp_path / "a.mp4").read_bytes() == b"x"


@pytest.mark.skipif(os.name != "nt", reason="Windows file locks")
def test_to_trash_fails_for_a_file_that_is_really_open(tmp_path, trash):
    (tmp_path / "a.mp4").write_bytes(b"x")
    with open(tmp_path / "a.mp4", "rb"), pytest.raises(ValueError):
        files.to_trash(tmp_path / "a.mp4")
    assert (tmp_path / "a.mp4").exists()


# Hub.delete
def test_delete_moves_the_video_away_and_lists_it_as_skipped(hub, library, archive, trash):
    item_id, path = video(library, archive)
    hub.delete(item_id)
    item = library.item(item_id)
    assert not path.exists() and trash.names() == ["11111.mp4"]
    assert (item["status"], item["skipped"], item["error"]) == ("failed", 1, "Deleted from the library")
    assert (item["file_path"], item["size"], item["sha256"]) == (None, None, None)
    assert library.items("done") == [] and library.items("failed") == []
    assert [one["id"] for one in library.items("skipped")] == [item_id]
    assert library.counts()["done"] == 0 and library.counts()["skipped"] == 1 and library.groups() == []


def test_delete_leaves_other_items_and_their_files_alone(hub, library, archive, trash):
    item_id, _ = video(library, archive, "11111")
    other, other_path = video(library, archive, "22222")
    third, third_paths = post(library, archive)
    before = library.item(other)
    hub.delete(item_id)
    assert library.item(other) == before and other_path.exists()
    assert library.picture_files()[third] == [str(p) for p in third_paths] and all(p.exists() for p in third_paths)
    assert trash.names() == ["11111.mp4"]


def test_delete_of_a_post_removes_every_picture_and_its_rows(hub, library, archive, trash):
    item_id, paths = post(library, archive)
    hub.delete(item_id)
    assert trash.names() == [p.name for p in paths] and not any(p.exists() for p in paths)
    assert library.picture_files() == {} and library.files_of(item_id) == []
    assert len(trash.asked) == 3  # the first picture is also file_path: asked for once


def test_files_of_gives_the_video_or_each_picture_once(library, archive):
    item_id, path = video(library, archive)
    third, paths = post(library, archive)
    add(library, "99999")
    assert library.files_of(item_id) == [str(path)]
    assert sorted(library.files_of(third)) == [str(p) for p in paths]
    assert library.files_of(library.items("queued")[0]["id"]) == [] and library.files_of(999) == []


def test_delete_changes_the_library_version(hub, library, archive):
    item_id, _ = video(library, archive)
    before = library.version()
    hub.delete(item_id)
    assert library.version() != before


def queued(library):
    add(library)
    return library.items("queued")[0]["id"]


def downloading(library):
    add(library)
    return library.take_next()["id"]


def failed(library):
    item_id = downloading(library)
    library.fail(item_id, "It is private")
    return item_id


def unsupported(library):
    library.add_item("facebook", "link-x", "https://example.com/p", "", False)
    return library.items("unsupported")[0]["id"]


def skipped(library):
    item_id = queued(library)
    library.skip(item_id)
    return item_id


@pytest.mark.parametrize("make", [queued, downloading, failed, unsupported, skipped, lambda library: 999, lambda library: 0])
def test_only_a_saved_item_can_be_deleted(hub, library, archive, trash, make):
    item_id = make(library)
    before = snapshot(library)
    with pytest.raises(ValueError, match="no longer in the library"):
        hub.delete(item_id)
    assert library.delete(item_id) is False
    assert snapshot(library) == before and trash.asked == []


def test_deleting_twice_says_it_is_gone(hub, library, archive):
    item_id, _ = video(library, archive)
    hub.delete(item_id)
    with pytest.raises(ValueError):
        hub.delete(item_id)


def test_a_file_that_is_already_missing_leaves_the_library(hub, library, archive, trash):
    item_id, path = video(library, archive)
    path.unlink()
    hub.delete(item_id)
    assert library.item(item_id)["skipped"] == 1 and trash.asked == []


def test_a_post_with_one_picture_already_missing_is_deleted(hub, library, archive, trash):
    item_id, paths = post(library, archive)
    paths[1].unlink()
    hub.delete(item_id)
    assert library.picture_files() == {} and trash.names() == [paths[0].name, paths[2].name]


def test_nothing_changes_when_the_archive_folder_is_gone(hub, library, archive, trash, tmp_path):
    item_id, _ = video(library, archive)
    archive.rename(tmp_path / "moved-away")
    before = snapshot(library)
    with pytest.raises(ValueError, match="folder this was saved in can't be found"):
        hub.delete(item_id)
    assert snapshot(library) == before and trash.asked == []
    assert (tmp_path / "moved-away" / "11111.mp4").exists()


def missing_drive() -> str:
    for letter in reversed(string.ascii_uppercase):
        if not Path(f"{letter}:\\").exists():
            return f"{letter}:\\"
    pytest.skip("every drive letter is taken")


@pytest.mark.skipif(os.name != "nt", reason="drive letters")
def test_nothing_changes_when_the_drive_is_not_there(hub, library, archive, trash):
    item_id = finish(library, "11111", path=missing_drive() + "saved\\11111.mp4")
    before = snapshot(library)
    with pytest.raises(ValueError, match="folder this was saved in can't be found"):
        hub.delete(item_id)
    assert snapshot(library) == before and trash.asked == []


@pytest.mark.skipif(os.name != "nt", reason="drive letters")
def test_no_picture_of_a_post_goes_when_a_later_one_is_out_of_reach(hub, library, archive, trash):
    item_id, paths = post(library, archive)
    library._write("UPDATE pictures SET path=? WHERE item_id=? AND number=3", (missing_drive() + "c.jpg", item_id))
    before = snapshot(library)
    with pytest.raises(ValueError, match="folder this was saved in can't be found"):
        hub.delete(item_id)
    assert snapshot(library) == before and trash.asked == [] and paths[0].exists() and paths[1].exists()


def test_a_video_that_stays_open_stays_fully_in_the_library(hub, library, archive, trash):
    item_id, path = video(library, archive)
    trash.hold(path)
    before = snapshot(library)
    with pytest.raises(ValueError, match="could not be moved"):
        hub.delete(item_id)
    assert snapshot(library) == before and path.exists() and len(trash.asked) == 10


@pytest.mark.parametrize("stuck", [0, 1, 2])
def test_a_post_with_a_stuck_picture_stays_and_can_be_deleted_again(hub, library, archive, trash, stuck):
    item_id, paths = post(library, archive)
    trash.hold(paths[stuck])
    before = snapshot(library)
    with pytest.raises(ValueError):
        hub.delete(item_id)
    assert snapshot(library) == before and paths[stuck].exists()
    assert library.item(item_id)["status"] == "done"
    trash.held.clear()
    hub.delete(item_id)
    assert not any(p.exists() for p in paths) and library.picture_files() == {}
    assert trash.names() == [p.name for p in paths]


# it stays known
def test_a_deleted_item_is_not_imported_or_downloaded_again(hub, library, archive, clock, tmp_path):
    item_id, _ = video(library, archive)
    hub.delete(item_id)
    assert library.add_item("facebook", "11111", "https://www.facebook.com/watch/?v=11111", "", True) is False
    clock.now += 10**6
    assert library.take_next() is None
    library.release_interrupted()
    library.retry_all()
    library.retry_logins("Deleted")
    library.skip_failed()
    assert library.take_next() is None and library.item(item_id)["skipped"] == 1
    again = Library(tmp_path / "home" / "library.db")  # the next start
    try:
        assert again.take_next() is None and again.item(item_id)["skipped"] == 1
    finally:
        again.close()


def test_a_deleted_post_is_not_offered_to_the_browser_again(hub, library, archive):
    item_id, _ = post(library, archive)
    hub.delete(item_id)
    assert library.posts_to_read() == [] and library.stale_posts() == 0
    assert library.want_pictures("link-a", "{}") is False


def test_bring_back_queues_a_deleted_item_again(hub, library, archive):
    item_id, _ = video(library, archive)
    hub.delete(item_id)
    hub.bring_back(item_id)
    item = library.take_next()
    assert item["id"] == item_id and item["error"] == "" and library.item(item_id)["skipped"] == 0


# the window's bridge
def heard(library, hub):
    bridge = Bridge(hub, Manual(auto=True))
    said = []
    bridge.said.connect(lambda text, bad: said.append((text, bad)))
    return bridge, said


def test_the_bridge_deletes_and_says_where_it_went(qapp, hub, library, archive):
    item_id, path = video(library, archive)
    bridge, said = heard(library, hub)
    bridge.deleteItem(item_id)
    assert not path.exists() and said == [("Moved to the Recycle Bin. Downloads, Skipped can bring it back.", False)]


def test_the_bridge_gives_the_reason_when_deleting_fails(qapp, hub, library, archive, trash):
    item_id, path = video(library, archive)
    trash.hold(path)
    bridge, said = heard(library, hub)
    bridge.deleteItem(item_id)
    [(text, bad)] = said
    assert bad and "could not be moved to the Recycle Bin" in text and library.item(item_id)["status"] == "done"


# the list
@pytest.fixture
def shown(qapp, library, archive, clock):
    """A still list of three, oldest 11111; on screen newest first."""
    ids = []
    for key in ("11111", "22222", "33333"):
        clock.now += 10
        ids.append(video(library, archive, key)[0])
    model = VideoList(library, Manual(auto=True))
    model.show("", "", "newest")
    events = []
    model.rowsAboutToBeRemoved.connect(lambda parent, first, last: events.append(("removed", first, last)))
    model.modelAboutToBeReset.connect(lambda: events.append("reset"))
    model.countChanged.connect(lambda: events.append("count"))
    return model, ids, events


def listed(model):
    return [model.at(n)["itemId"] for n in range(model.rowCount())]


def test_a_deleted_one_leaves_a_still_list_while_new_ones_wait(hub, library, archive, clock, shown):
    model, (first, second, third), events = shown
    clock.now += 10
    new = video(library, archive, "44444")[0]
    model.refresh(False)
    events.clear()
    hub.delete(second)
    model.refresh(False)
    assert listed(model) == [third, first] and events == [("removed", 1, 1), "count"] and model.newer == 1
    model.showNewer()
    assert listed(model) == [new, third, first] and model.newer == 0


def test_several_deleted_ones_leave_a_still_list(hub, shown):
    model, (first, second, third), events = shown
    hub.delete(first)
    hub.delete(third)
    model.refresh(False)
    assert listed(model) == [second] and model.count == 1 and model.newer == 0
    hub.delete(second)
    model.refresh(False)
    assert listed(model) == [] and model.count == 0 and "reset" not in events


# thumbnails
def test_the_thumbnails_of_items_that_are_not_saved_are_removed(hub, library, archive, monkeypatch):
    item_id, _ = video(library, archive, "11111")
    other, _ = video(library, archive, "22222")
    monkeypatch.setattr(pictures_module.threading.Thread, "start", lambda self: None)  # _fill runs here
    made = pictures_module.Pictures(library)
    for name in (f"{item_id}.jpg", f"{other}.jpg", "999.jpg", "notes.txt", "abc.jpg", "5-77.part.jpg"):
        (made._folder / name).write_bytes(b"x")
    hub.delete(item_id)

    waits = []

    def wait():
        waits.append(1)
        if len(waits) > 1:
            made._stop.set()

    monkeypatch.setattr(made._wake, "wait", wait)
    made._fill()  # one round, then it stops
    assert sorted(p.name for p in made._folder.iterdir()) == sorted([f"{other}.jpg", "notes.txt", "abc.jpg", "5-77.part.jpg"])
    assert made.path(item_id) is None


# agents
def test_agents_have_no_tool_that_deletes():
    source = (Path(candy_hub.__file__).parent / "agent" / "mcp.py").read_text(encoding="utf-8")
    names = re.findall(r"def (\w+)\(ctx: Context", source) + [name for name in dir(Agents) if not name.startswith("_")]
    assert "bring_back_items" in names
    assert not [name for name in names if any(word in name for word in ("delete", "trash", "erase"))]


# what was moved, and files that are not where they were
def stored(library, archive, key="11111"):
    """A video where downloads really go: <archive>/<site>/<creator>/<file>."""
    path = archive / "facebook" / "Ann" / f"{key}.mp4"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return finish(library, key, path=path), path


def test_delete_says_that_a_file_was_moved(hub, library, archive):
    item_id, _ = stored(library, archive)
    assert hub.delete(item_id) is True


def test_a_missing_file_in_its_folder_leaves_and_nothing_was_moved(hub, library, archive, trash):
    item_id, path = stored(library, archive)
    path.unlink()
    assert hub.delete(item_id) is False
    assert library.item(item_id)["skipped"] == 1 and trash.asked == []


def test_a_post_with_one_picture_left_says_it_was_moved(hub, library, archive):
    item_id, paths = post(library, archive)
    paths[0].unlink()
    paths[2].unlink()
    assert hub.delete(item_id) is True


def test_a_moved_archive_with_the_setting_pointed_at_it_keeps_the_item(hub, library, archive, trash, tmp_path):
    item_id, path = stored(library, archive)
    new = tmp_path / "renamed"
    archive.rename(new)
    library.set("archive_dir", str(new))
    before = snapshot(library)
    with pytest.raises(ValueError, match="folder this was saved in can't be found"):
        hub.delete(item_id)
    assert snapshot(library) == before and trash.asked == []
    assert (new / "facebook" / "Ann" / "11111.mp4").read_bytes() == b"x"


def test_a_missing_file_of_an_earlier_archive_that_is_still_there_leaves(hub, library, archive, tmp_path):
    item_id, path = stored(library, archive)
    path.unlink()
    (tmp_path / "another").mkdir()
    library.set("archive_dir", str(tmp_path / "another"))
    assert hub.delete(item_id) is False and library.item(item_id)["skipped"] == 1


def test_a_folder_that_disappears_at_the_first_try_keeps_the_item(hub, library, archive, monkeypatch, tmp_path):
    item_id, _ = stored(library, archive)

    def goes_away(name):
        archive.rename(tmp_path / "away")
        return False

    monkeypatch.setattr(QFile, "moveToTrash", goes_away)
    before = snapshot(library)
    with pytest.raises(ValueError, match="folder this was saved in can't be found"):
        hub.delete(item_id)
    assert snapshot(library) == before and (tmp_path / "away" / "facebook" / "Ann" / "11111.mp4").exists()


def test_a_folder_that_disappears_during_a_post_keeps_the_post(hub, library, archive, monkeypatch, trash, tmp_path):
    item_id, paths = post(library, archive)

    def first_goes_then_the_folder(name):
        if not trash.asked:
            return trash(name)
        archive.rename(tmp_path / "away")
        return False

    monkeypatch.setattr(QFile, "moveToTrash", first_goes_then_the_folder)
    before = snapshot(library)
    with pytest.raises(ValueError, match="folder this was saved in can't be found"):
        hub.delete(item_id)
    assert snapshot(library) == before and sorted(p.name for p in (tmp_path / "away").iterdir()) == [p.name for p in paths[1:]]


def ended(bridge):
    said = []
    bridge.deleteEnded.connect(lambda item_id, gone: said.append((item_id, gone)))
    return said


def test_the_bridge_says_the_file_was_already_gone(qapp, hub, library, archive):
    item_id, path = stored(library, archive)
    path.unlink()
    bridge, said = heard(library, hub)
    done = ended(bridge)
    bridge.deleteItem(item_id)
    assert said == [("The file was already gone, so it only left the library. Downloads, Skipped can bring it back.", False)]
    assert done == [(item_id, True)]


def test_the_bridge_ends_a_deletion_with_gone(qapp, hub, library, archive):
    item_id, _ = stored(library, archive)
    bridge, _ = heard(library, hub)
    done = ended(bridge)
    bridge.deleteItem(item_id)
    assert done == [(item_id, True)]


def test_the_bridge_ends_a_failed_deletion_with_not_gone(qapp, hub, library, archive, trash):
    item_id, path = stored(library, archive)
    trash.hold(path)
    bridge, _ = heard(library, hub)
    done = ended(bridge)
    bridge.deleteItem(item_id)
    assert done == [(item_id, False)]


# the list while one is being deleted
def test_one_being_deleted_leaves_the_list_at_once(shown):
    model, (first, second, third), events = shown
    model.leave(second)
    assert listed(model) == [third, first] and events == [("removed", 1, 1), "count"]


@pytest.mark.parametrize("at_once", [True, False])
def test_a_refresh_does_not_bring_back_one_being_deleted(shown, at_once):
    model, (first, second, third), events = shown
    model.leave(second)
    model.refresh(at_once)
    model.showNewer()
    assert listed(model) == [third, first] and model.newer == 0


def test_a_failed_deletion_puts_the_item_back_in_its_place(shown):
    model, (first, second, third), events = shown
    model.leave(second)
    model.left(second, False)
    assert listed(model) == [third, second, first] and model.count == 3


def test_a_failed_deletion_puts_the_item_back_in_a_still_list_with_new_ones(library, archive, clock, shown):
    model, (first, second, third), events = shown
    clock.now += 10
    new = video(library, archive, "44444")[0]
    model.refresh(False)
    model.leave(second)
    model.left(second, False)
    assert listed(model) == [new, third, second, first] and model.newer == 0


def test_a_finished_deletion_keeps_a_still_list_still(hub, library, archive, clock, shown):
    model, (first, second, third), events = shown
    clock.now += 10
    new = video(library, archive, "44444")[0]
    model.refresh(False)
    model.leave(second)
    hub.delete(second)
    model.left(second, True)
    assert listed(model) == [third, first] and model.newer == 1


def test_showing_the_new_ones_does_not_bring_back_one_being_deleted(library, archive, clock, shown):
    model, (first, second, third), events = shown
    clock.now += 10
    new = video(library, archive, "44444")[0]
    model.refresh(False)  # "1 new" waits
    model.leave(second)
    model.showNewer()  # the deletion has not ended yet
    assert listed(model) == [new, third, first]


def test_a_change_right_after_a_failed_deletion_does_not_keep_the_item_hidden(shown):
    model, (first, second, third), events = shown
    model.leave(second)
    model._background.auto = False  # the answers come later, as with the real background
    model.left(second, False)
    model.refresh(False)  # e.g. a download finished just now; the list is scrolled
    while model._background.jobs:
        model._background.finish()
    assert listed(model) == [third, second, first]


# thumbnails
def test_a_thumbnail_that_cannot_be_removed_does_not_stop_the_missing_ones(library, archive, monkeypatch):
    item_id, _ = video(library, archive, "11111")
    other, _ = video(library, archive, "22222")
    monkeypatch.setattr(pictures_module.threading.Thread, "start", lambda self: None)
    monkeypatch.setattr(pictures_module, "grab", lambda video, target, seconds: target.write_bytes(b"new") > 0)
    made = pictures_module.Pictures(library)
    for name in ("998.jpg", "999.jpg"):
        (made._folder / name).write_bytes(b"x")
    unlink, refused = Path.unlink, []

    def locked(path, missing_ok=False):
        if path.name in ("998.jpg", "999.jpg") and not refused:  # whichever comes first
            refused.append(path.name)
            raise PermissionError(13, "in use", str(path))
        unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", locked)
    waits = []

    def wait():
        waits.append(1)
        if len(waits) > 1:
            made._stop.set()

    monkeypatch.setattr(made._wake, "wait", wait)
    made._fill()
    assert len(refused) == 1
    assert sorted(p.name for p in made._folder.iterdir()) == sorted([*refused, f"{item_id}.jpg", f"{other}.jpg"])
