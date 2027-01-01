"""Clicking a creator's name, and the sites and collections of the sidebar, on the real screens."""

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from candy_hub import downloader
from candy_hub.app import bridge as bridge_module
from conftest import pump
from test_app_qml import (clip, filled, items, one, open_player, ready, run, settle,  # noqa: F401
                          warnings, window)

pytestmark = pytest.mark.usefixtures("free_space")

PAGE = "https://www.facebook.com/100000001"
NONE = Qt.KeyboardModifier.NoModifier


@pytest.fixture
def opened(monkeypatch):
    found = []
    monkeypatch.setattr(bridge_module.QDesktopServices, "openUrl", lambda url: found.append(url.toString()))
    monkeypatch.setattr(downloader, "find_creator", lambda *args, **more: PAGE)
    return found


@pytest.fixture
def desktop(qapp, window, filled):  # noqa: F811
    made = window()
    ready(qapp, made)
    return made


def click(qapp, desktop, item, x=None, button=Qt.MouseButton.LeftButton):
    point = item.mapToScene(QPointF(item.width() / 2 if x is None else x, item.height() / 2)).toPoint()
    QTest.mouseMove(desktop.window, point)
    settle(qapp, 0.1)
    QTest.mouseClick(desktop.window, button, NONE, point)
    settle(qapp)


def key(qapp, desktop, code):
    QTest.keyClick(desktop.window, code)
    settle(qapp)


def screen(desktop, kind):
    return [item for item in items(desktop.window.contentItem(), kind) if item.isVisible()]


def names_in(root):
    return [item for item in items(root, "CreatorName") if item.isVisible()]


def entry(desktop, text):
    [found] = [item for item in screen(desktop, "NavItem") if item.property("text") == text]
    return found


def entries(desktop):
    found = sorted(screen(desktop, "NavItem"), key=lambda item: item.mapToScene(QPointF(0, 0)).y())
    return [item.property("text") for item in found]


# the creator's name
def test_a_click_on_the_name_on_a_tile_opens_the_page_and_not_the_video(qapp, desktop, opened, warnings):  # noqa: F811
    [name] = names_in(screen(desktop, "Tile")[0])
    click(qapp, desktop, name, 4)
    assert opened == [PAGE]
    assert not one(desktop, "Player").isVisible()
    assert warnings == []


def test_a_click_beside_the_name_on_a_tile_opens_the_video(qapp, desktop, opened):
    [name] = names_in(screen(desktop, "Tile")[0])
    assert name.width() > name.property("contentWidth") + 20
    click(qapp, desktop, name, name.width() - 4)
    assert one(desktop, "Player").isVisible() and opened == []


def playing_player(qapp, desktop, filled):  # noqa: F811
    player = open_player(qapp, desktop, filled[0])
    pump(qapp, lambda: player.property("playing"))
    return player


@pytest.mark.parametrize("info", [False, True], ids=["top bar", "about panel"])
def test_a_click_on_the_name_in_the_player_does_not_pause(qapp, desktop, filled, opened, warnings, info):  # noqa: F811
    player = playing_player(qapp, desktop, filled)
    player.setProperty("info", info)
    settle(qapp)
    found = names_in(player)
    assert len(found) == (2 if info else 1)
    name = max(found, key=lambda item: item.mapToScene(QPointF(0, 0)).x()) if info else found[0]
    click(qapp, desktop, name, 4)
    assert opened == [PAGE]
    assert player.property("playing") is True
    assert warnings == []


# the sidebar
def test_the_sidebar_lists_the_site_with_its_collection(desktop):
    assert entries(desktop)[:3] == ["Everything", "Facebook", "Cooking"]


def test_a_click_on_a_site_shows_its_videos(qapp, desktop):
    click(qapp, desktop, entry(desktop, "Facebook"))
    assert desktop.window.property("site") == "facebook" and desktop.window.property("collection") == 0
    assert entry(desktop, "Facebook").property("checked") and not entry(desktop, "Everything").property("checked")


def test_the_chevron_folds_and_unfolds_without_choosing_the_site(qapp, desktop):
    click(qapp, desktop, entry(desktop, "Facebook"), 19)
    assert "Cooking" not in entries(desktop)
    assert desktop.window.property("site") == ""
    click(qapp, desktop, entry(desktop, "Facebook"), 19)
    assert "Cooking" in entries(desktop)


def test_left_folds_and_right_unfolds_from_the_keyboard(qapp, desktop):
    entry(desktop, "Facebook").forceActiveFocus(Qt.FocusReason.TabFocusReason)
    key(qapp, desktop, Qt.Key.Key_Left)
    assert "Cooking" not in entries(desktop)
    key(qapp, desktop, Qt.Key.Key_Right)
    assert "Cooking" in entries(desktop)


def test_a_folded_site_stays_folded_when_the_app_opens_again(qapp, window, filled):  # noqa: F811
    first = window()
    ready(qapp, first)
    run(one(first, "Sidebar"), "sidebar.fold('facebook', true)")
    settle(qapp)
    first.window.hide()
    first.engine.deleteLater()
    first._server.close()
    settle(qapp, 1)
    second = window()
    ready(qapp, second)
    assert "Cooking" not in entries(second)


def type_name(qapp, desktop, text):
    for character in text:
        QTest.keyClick(desktop.window, character)
    key(qapp, desktop, Qt.Key.Key_Return)


@pytest.mark.parametrize("how", ["F2", "right click", "pencil"])
def test_a_collection_can_be_renamed(qapp, desktop, library, how, warnings):  # noqa: F811
    cooking = entry(desktop, "Cooking")
    if how == "F2":
        cooking.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        key(qapp, desktop, Qt.Key.Key_F2)
    elif how == "right click":
        click(qapp, desktop, cooking, button=Qt.MouseButton.RightButton)
    else:
        click(qapp, desktop, cooking, cooking.width() - 19)
    type_name(qapp, desktop, "Food")
    assert [c["name"] for c in library.collections()] == ["Food"]
    assert "Food" in entries(desktop)
    assert desktop.window.property("collection") == 0  # renaming does not choose it
    assert warnings == []


def test_a_site_can_be_renamed_and_given_its_name_back(qapp, desktop, library):
    for name, typed in (("Facebook", "FB"), ("FB", "")):
        click(qapp, desktop, entry(desktop, name), button=Qt.MouseButton.RightButton)
        if typed:
            type_name(qapp, desktop, typed)
        else:
            key(qapp, desktop, Qt.Key.Key_Backspace)
            key(qapp, desktop, Qt.Key.Key_Return)
    assert library.groups()[0]["name"] == "Facebook" and "Facebook" in entries(desktop)


def test_escape_keeps_the_name(qapp, desktop, library):
    click(qapp, desktop, entry(desktop, "Cooking"), button=Qt.MouseButton.RightButton)
    QTest.keyClick(desktop.window, "x")
    key(qapp, desktop, Qt.Key.Key_Escape)
    assert [c["name"] for c in library.collections()] == ["Cooking"]


def test_the_sort_choices_say_saved():
    from pathlib import Path

    text = (Path(bridge_module.__file__).parent / "qml" / "Candy" / "Library.qml").read_text(encoding="utf-8")
    assert "Newest saved" in text and "Oldest saved" in text
