"""Delete… in the window: the menu, the Delete key, the question, and what happens to the player.

The Recycle Bin is faked by moving the file away, so a file that a preview or the player still holds refuses.
"""

import os
import threading
import time
import types

import pytest
from PySide6.QtCore import QCoreApplication, QEvent, QFile, QPoint, QPointF, Qt
from PySide6.QtGui import QImage, QKeyEvent
from PySide6.QtTest import QTest

import test_app_qml
from candy_hub import files
from conftest import pump
from helpers import finish
from test_app_photos import post, posts  # noqa: F401  (fixture)
from test_app_qml import (FFMPEG, clip, filled, items, media, one, open_player, ready, run, settle,  # noqa: F401
                          warnings, window)
from test_delete import Bin

pytestmark = pytest.mark.usefixtures("free_space")
NONE = Qt.KeyboardModifier.NoModifier


@pytest.fixture(autouse=True)
def trash(tmp_path, monkeypatch):
    made = Bin(tmp_path / "bin")
    monkeypatch.setattr(QFile, "moveToTrash", made)

    def sleep(seconds):
        made.sleeps.append(seconds)  # only after a refusal
        time.sleep(0.02)

    monkeypatch.setattr(files, "time", types.SimpleNamespace(sleep=sleep))
    return made


def whole_grab(video, target, seconds):
    """A fake picture that appears all at once, as the real grab's does: the window may ask while it is being made."""
    image = QImage(90, 160, QImage.Format.Format_RGB32)
    image.fill(0x336699)
    working = target.with_name(f"{target.stem}-{threading.get_ident()}.part.jpg")
    saved = image.save(str(working), "JPG")
    if saved:
        os.replace(working, target)
    return saved


@pytest.fixture(autouse=True)
def pictures_made_whole(monkeypatch):
    monkeypatch.setattr(test_app_qml, "grab", whole_grab)  # the window fixture puts this one in


def content(desktop):
    return desktop.window.contentItem()


def buttons(desktop, words):
    return [b for b in items(content(desktop), "Press") if b.property("text") == words and b.isVisible()]


def asking(desktop):
    return bool(buttons(desktop, "Keep"))


def words(desktop):
    return [label.property("text") for label in items(content(desktop), "Label") if label.isVisible()]


def point(item):
    return item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()


def click(qapp, desktop, item, button=Qt.MouseButton.LeftButton):
    QTest.mouseClick(desktop.window, button, NONE, point(item))
    settle(qapp, 0.3)


def key(qapp, desktop, which):
    QTest.keyClick(desktop.window, which)
    settle(qapp, 0.3)


def gone(qapp, desktop, library, item_id, left):
    pump(qapp, lambda: library.item(item_id)["status"] != "done" and desktop.lists["videos"].count == left)
    settle(qapp, 0.2)


def listed(desktop):
    model = desktop.lists["videos"]
    return [model.at(n)["itemId"] for n in range(model.count)]


def start(qapp, window, count=3):
    desktop = window()
    ready(qapp, desktop, count)
    run(one(desktop, "Library"), "focusGrid()")
    settle(qapp, 0.2)
    return desktop


def right_click_delete(qapp, desktop, n=0):
    click(qapp, desktop, items(content(desktop), "Tile")[n], Qt.MouseButton.RightButton)
    [choice] = [c for c in items(content(desktop), "Choice") if c.property("text") == "Delete…" and c.isVisible()]
    click(qapp, desktop, choice)
    assert asking(desktop)


# the wall
@pytest.mark.parametrize("how", ["keep", "escape"])
def test_saying_no_changes_nothing(qapp, window, warnings, filled, library, trash, how):
    desktop = start(qapp, window)
    right_click_delete(qapp, desktop)
    assert "Delete this video?" in words(desktop) and "Video 2" in words(desktop) and trash.asked == []
    if how == "keep":
        click(qapp, desktop, buttons(desktop, "Keep")[0])
    else:
        key(qapp, desktop, Qt.Key.Key_Escape)
    assert not asking(desktop) and trash.asked == [] and listed(desktop) == filled[::-1]
    assert all(library.item(one_id)["status"] == "done" for one_id in filled) and warnings == []


def test_right_click_delete_removes_the_video(qapp, window, warnings, filled, library, archive, trash):
    desktop = start(qapp, window)
    right_click_delete(qapp, desktop, 1)
    click(qapp, desktop, buttons(desktop, "Delete")[0])
    gone(qapp, desktop, library, filled[1], 2)
    assert listed(desktop) == [filled[2], filled[0]] and not (archive / "22222.mp4").exists()
    assert trash.names() == ["22222.mp4"] and warnings == []


def test_the_delete_key_in_the_wall_asks_and_return_deletes(qapp, window, warnings, filled, library, trash):
    desktop = start(qapp, window)
    key(qapp, desktop, Qt.Key.Key_Right)
    key(qapp, desktop, Qt.Key.Key_Delete)
    assert asking(desktop) and "Video 1" in words(desktop) and trash.asked == []
    key(qapp, desktop, Qt.Key.Key_Return)
    gone(qapp, desktop, library, filled[1], 2)
    assert trash.names() == ["22222.mp4"] and warnings == []


def test_the_delete_key_works_again_after_a_delete(qapp, window, warnings, filled, library, trash):
    desktop = start(qapp, window)
    for left in (2, 1, 0):
        key(qapp, desktop, Qt.Key.Key_Home)
        first = listed(desktop)[0]
        key(qapp, desktop, Qt.Key.Key_Delete)
        assert asking(desktop)
        key(qapp, desktop, Qt.Key.Key_Return)
        pump(qapp, lambda: desktop.lists["videos"].count == left)
        assert first not in listed(desktop)
        settle(qapp, 0.2)
    key(qapp, desktop, Qt.Key.Key_Delete)
    assert not asking(desktop) and warnings == []


def test_after_deleting_the_last_tile_the_keys_still_have_a_video(qapp, window, warnings, filled, library, trash):
    desktop = start(qapp, window)
    key(qapp, desktop, Qt.Key.Key_End)
    key(qapp, desktop, Qt.Key.Key_Delete)
    key(qapp, desktop, Qt.Key.Key_Return)
    gone(qapp, desktop, library, filled[0], 2)
    key(qapp, desktop, Qt.Key.Key_Delete)  # the one that is last now
    assert asking(desktop), "no tile is chosen any more: Delete, Return and Right do nothing"
    assert "Video 1" in words(desktop) and warnings == []


def test_a_post_asks_about_its_pictures_and_deletes_them_all(qapp, window, warnings, posts, library, archive, trash):
    desktop = start(qapp, window)
    key(qapp, desktop, Qt.Key.Key_Delete)
    assert "Delete these 3 pictures?" in words(desktop)
    key(qapp, desktop, Qt.Key.Key_Return)
    gone(qapp, desktop, library, posts[2], 2)
    assert trash.names() == [f"link-three-{n}.jpg" for n in (1, 2, 3)]
    key(qapp, desktop, Qt.Key.Key_Home)
    key(qapp, desktop, Qt.Key.Key_Delete)
    assert "Delete this picture?" in words(desktop) and warnings == []


@pytest.mark.skipif(FFMPEG is None, reason="needs ffmpeg for a real video")
@pytest.mark.parametrize("how", ["keys", "menu"])
def test_a_preview_under_the_pointer_lets_go_of_the_file(qapp, window, warnings, filled, library, archive, trash, how):
    desktop = start(qapp, window)
    tile = items(content(desktop), "Tile")[0]
    QTest.mouseMove(desktop.window, QPoint(5, 5))
    QTest.mouseMove(desktop.window, point(tile))
    pump(qapp, lambda: items(tile, "QQuickVideoOutput"))
    settle(qapp, 0.5)
    with pytest.raises(OSError):  # the preview really holds it
        os.replace(archive / "33333.mp4", archive / "moved.mp4")
    if how == "keys":
        key(qapp, desktop, Qt.Key.Key_Delete)
        assert asking(desktop)
        key(qapp, desktop, Qt.Key.Key_Return)
    else:
        right_click_delete(qapp, desktop, 0)
        click(qapp, desktop, buttons(desktop, "Delete")[0])
    pump(qapp, lambda: library.item(filled[2])["status"] != "done", 5)
    settle(qapp, 0.3)
    assert not (archive / "33333.mp4").exists() and warnings == []


# the player
def play(qapp, window, item_id, count=3):
    desktop = start(qapp, window, count)
    player = open_player(qapp, desktop, item_id)
    return desktop, player


def delete_in_player(qapp, desktop):
    key(qapp, desktop, Qt.Key.Key_Delete)
    assert asking(desktop)
    key(qapp, desktop, Qt.Key.Key_Return)


def test_deleting_in_the_player_goes_on_to_the_next_one(qapp, window, warnings, filled, library, archive, trash):
    oldest, middle, newest = filled
    desktop, player = play(qapp, window, middle)
    delete_in_player(qapp, desktop)
    gone(qapp, desktop, library, middle, 2)
    assert player.isVisible() and player.property("itemId") == oldest
    assert media(player).property("source").toLocalFile() == (archive / "11111.mp4").as_posix()
    assert trash.names() == ["22222.mp4"] and trash.sleeps == [] and warnings == []


def test_deleting_the_last_in_the_list_goes_to_the_one_before(qapp, window, warnings, filled, library, trash):
    oldest, middle, newest = filled
    desktop, player = play(qapp, window, oldest)
    delete_in_player(qapp, desktop)
    gone(qapp, desktop, library, oldest, 2)
    assert player.isVisible() and player.property("itemId") == middle
    assert trash.names() == ["11111.mp4"] and warnings == []


def test_deleting_the_only_one_closes_the_player(qapp, window, warnings, filled, library, archive, trash):
    oldest, middle, newest = filled
    for item_id in (middle, newest):
        library.delete(item_id)
    desktop, player = play(qapp, window, oldest, 1)
    delete_in_player(qapp, desktop)
    gone(qapp, desktop, library, oldest, 0)
    assert not player.isVisible() and media(player).property("source").isEmpty()
    assert not (archive / "11111.mp4").exists() and warnings == []


def test_the_delete_button_in_the_info_panel_asks_first(qapp, window, warnings, filled, library, trash):
    desktop, player = play(qapp, window, filled[2])
    player.setProperty("info", True)
    settle(qapp)
    click(qapp, desktop, buttons(desktop, "Delete…")[0])
    assert asking(desktop) and trash.asked == []
    click(qapp, desktop, buttons(desktop, "Delete")[0])
    gone(qapp, desktop, library, filled[2], 2)
    assert player.property("itemId") == filled[1] and warnings == []


def test_escape_closes_the_question_and_not_the_player(qapp, window, warnings, filled, library, trash):
    desktop, player = play(qapp, window, filled[1])
    key(qapp, desktop, Qt.Key.Key_Delete)
    key(qapp, desktop, Qt.Key.Key_Escape)
    assert not asking(desktop) and player.isVisible() and player.property("itemId") == filled[1]
    assert trash.asked == [] and library.item(filled[1])["status"] == "done"
    key(qapp, desktop, Qt.Key.Key_Escape)  # the keys are back with the player
    assert not player.isVisible() and warnings == []


def test_the_one_asked_about_is_deleted_when_the_player_has_moved_on(qapp, window, warnings, filled, library, trash):
    oldest, middle, newest = filled
    desktop, player = play(qapp, window, middle)
    key(qapp, desktop, Qt.Key.Key_Delete)
    run(player, "step(1)")  # as at the end of a video that does not repeat
    settle(qapp)
    assert player.property("itemId") == oldest and asking(desktop)
    click(qapp, desktop, buttons(desktop, "Delete")[0])
    gone(qapp, desktop, library, middle, 2)
    assert trash.names() == ["22222.mp4"] and player.isVisible() and player.property("itemId") == oldest
    assert warnings == []


def test_deleting_a_post_in_the_player_goes_on(qapp, window, warnings, posts, library, trash):
    desktop, player = play(qapp, window, posts[2])
    delete_in_player(qapp, desktop)
    gone(qapp, desktop, library, posts[2], 2)
    assert player.isVisible() and player.property("itemId") == posts[1]
    assert len(trash.names()) == 3 and warnings == []


def test_a_file_that_stays_open_is_kept_and_the_window_says_why(qapp, window, filled, library, archive, trash):
    desktop = start(qapp, window)
    trash.hold(archive / "33333.mp4")
    said = []
    desktop.bridge.said.connect(lambda text, bad: said.append((text, bad)))
    key(qapp, desktop, Qt.Key.Key_Delete)
    key(qapp, desktop, Qt.Key.Key_Return)
    pump(qapp, lambda: said)
    [(text, bad)] = said
    assert bad and "Recycle Bin" in text and library.item(filled[2])["status"] == "done"
    assert listed(desktop) == filled[::-1] and (archive / "33333.mp4").exists()


# quick keys, sent through the event loop
def post_key(desktop, which, repeat=False):
    for kind in (QEvent.Type.KeyPress, QEvent.Type.KeyRelease):
        QCoreApplication.postEvent(desktop.window, QKeyEvent(kind, which, NONE, "", repeat))


def slow_bin(monkeypatch, trash, seconds):
    def move(name):
        time.sleep(seconds)
        return trash(name)

    monkeypatch.setattr(QFile, "moveToTrash", move)


@pytest.mark.parametrize("pause", [0, 0.1])
@pytest.mark.parametrize("delay", [0, 0.5])
def test_two_quick_deletes_at_the_end_of_the_list_in_the_player(qapp, window, warnings, filled, library, trash, monkeypatch, delay, pause):
    oldest, middle, newest = filled
    desktop, player = play(qapp, window, oldest)
    slow_bin(monkeypatch, trash, delay)
    for _ in range(2):
        for which in (Qt.Key.Key_Delete, Qt.Key.Key_Return):
            post_key(desktop, which)
            qapp.processEvents()
        settle(qapp, pause)
    pump(qapp, lambda: all(library.item(one_id)["status"] != "done" for one_id in (oldest, middle)), 5)
    settle(qapp, 0.4)
    assert listed(desktop) == [newest] and trash.names() == ["11111.mp4", "22222.mp4"]
    assert not player.isVisible() or (player.property("itemId") == newest and player.property("place") == 0)
    # The player may be told to stop a video it is still opening, when it moves on twice in a row.
    stopped = "None:0 Could not open media. FFmpeg error description: Immediate exit requested"
    assert [warning for warning in warnings if warning != stopped] == []


@pytest.mark.parametrize("which", [Qt.Key.Key_Return, Qt.Key.Key_Enter])
@pytest.mark.parametrize("tile", ["first", "last"])
def test_a_second_enter_at_once_opens_nothing(qapp, window, warnings, filled, library, trash, which, tile):
    desktop = start(qapp, window)
    if tile == "last":
        key(qapp, desktop, Qt.Key.Key_End)
    key(qapp, desktop, Qt.Key.Key_Delete)
    post_key(desktop, which)
    post_key(desktop, which)
    settle(qapp, 0.3)
    assert not one(desktop, "Player").isVisible()
    pump(qapp, lambda: desktop.lists["videos"].count == 2)
    assert len(trash.names()) == 1 and warnings == []


def test_enter_opens_a_video_again_after_the_pause(qapp, window, warnings, filled, library, trash):
    desktop = start(qapp, window)
    key(qapp, desktop, Qt.Key.Key_Delete)
    key(qapp, desktop, Qt.Key.Key_Return)
    gone(qapp, desktop, library, filled[2], 2)
    settle(qapp, 0.5)
    key(qapp, desktop, Qt.Key.Key_Return)
    player = one(desktop, "Player")
    assert player.isVisible() and player.property("itemId") == filled[1] and warnings == []


def test_a_held_down_enter_opens_nothing(qapp, window, warnings, filled):
    desktop = start(qapp, window)
    post_key(desktop, Qt.Key.Key_Return, repeat=True)
    settle(qapp, 0.3)
    assert not one(desktop, "Player").isVisible() and warnings == []


def test_one_being_deleted_is_hidden_before_the_deletion_ends(qapp, window, warnings, filled, library, trash, monkeypatch):
    desktop = start(qapp, window)
    slow_bin(monkeypatch, trash, 0.8)
    key(qapp, desktop, Qt.Key.Key_Delete)
    key(qapp, desktop, Qt.Key.Key_Return)
    assert listed(desktop) == [filled[1], filled[0]] and library.item(filled[2])["status"] == "done"
    gone(qapp, desktop, library, filled[2], 2)
    assert warnings == []


def test_a_failed_delete_brings_the_item_back_to_a_scrolled_wall(qapp, window, warnings, filled, library, archive, trash, clock):
    library.fail(library.take_next()["id"], "x")  # finish() needs an empty queue
    for n in range(40):
        clock.now += 10
        path = archive / f"9{n:04}.mp4"
        path.write_bytes(b"x")
        finish(library, f"9{n:04}", title=f"More {n}", path=path)
    desktop = window()
    videos = desktop.lists["videos"]
    pump(qapp, lambda: videos.count == 43)
    settle(qapp)
    run(one(desktop, "Library"), "focusGrid()")
    key(qapp, desktop, Qt.Key.Key_End)
    assert not one(desktop, "Library").property("atTop"), "the wall must be scrolled for this test"
    before = listed(desktop)
    trash.hold(archive / "11111.mp4")
    key(qapp, desktop, Qt.Key.Key_Delete)
    key(qapp, desktop, Qt.Key.Key_Return)
    pump(qapp, lambda: trash.held[archive / "11111.mp4"] <= 10**9 - 10 and listed(desktop) == before)
    assert library.item(filled[0])["status"] == "done" and warnings == []


# what keeps the files free, and the question from outliving its screen
@pytest.mark.skipif(FFMPEG is None, reason="needs ffmpeg for a real video")
def test_no_preview_runs_behind_the_question(qapp, window, warnings, filled):
    desktop = start(qapp, window)
    tile = items(content(desktop), "Tile")[0]
    QTest.mouseMove(desktop.window, QPoint(5, 5))
    QTest.mouseMove(desktop.window, point(tile))
    pump(qapp, lambda: items(tile, "QQuickVideoOutput"))
    settle(qapp, 0.5)
    post_key(desktop, Qt.Key.Key_Delete)  # QTest.keyClick can hang while a preview is torn down
    settle(qapp, 0.3)
    assert asking(desktop) and not items(tile, "QQuickVideoOutput")
    # The modal question takes the pointer away by itself, so only the property shows that the tile is told too.
    assert tile.property("still") is True
    post_key(desktop, Qt.Key.Key_Escape)
    settle(qapp, 0.3)
    assert tile.property("still") is False and warnings == []


def test_closing_the_player_closes_its_question(qapp, window, warnings, filled, library, trash):
    desktop, player = play(qapp, window, filled[1])
    key(qapp, desktop, Qt.Key.Key_Delete)
    assert asking(desktop)
    run(player, "hide()")  # e.g. the window goes to the tray
    settle(qapp, 0.3)
    assert not asking(desktop) and trash.asked == [] and warnings == []


def test_deleting_one_that_left_the_list_closes_the_player(qapp, window, warnings, filled, library, trash):
    desktop, player = play(qapp, window, filled[1])
    desktop.lists["videos"].show("Video 0", "", "newest")  # the list under the player changes
    pump(qapp, lambda: listed(desktop) == [filled[0]])
    assert player.isVisible() and player.property("place") == -1
    delete_in_player(qapp, desktop)
    pump(qapp, lambda: library.item(filled[1])["status"] != "done")
    settle(qapp, 0.3)
    assert not player.isVisible() and trash.names() == ["22222.mp4"] and warnings == []


def test_the_keys_still_have_a_video_when_the_last_tile_goes_another_way(qapp, window, warnings, filled, library):
    desktop = start(qapp, window)
    key(qapp, desktop, Qt.Key.Key_End)
    library.delete(filled[0])  # not through the window: the list at the top is replaced
    desktop.bridge.look()
    pump(qapp, lambda: desktop.lists["videos"].count == 2)
    settle(qapp, 0.2)
    key(qapp, desktop, Qt.Key.Key_Delete)
    assert asking(desktop) and "Video 1" in words(desktop) and warnings == []
