"""The user's own lists on the real screens: the sidebar, its boxes, the menu of a tile and what an agent shows."""

import threading

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtTest import QTest

from agent_helpers import ONE
from conftest import pump
from test_app_qml import (clip, filled, items, one, ready, run, settle,  # noqa: F401 (fixtures)
                          warnings, window)
from test_app_sidebar import checked, click, entries, entry, heading, key, screen, titles, type_name

pytestmark = pytest.mark.usefixtures("free_space")

LEFT, RIGHT = Qt.MouseButton.LeftButton, Qt.MouseButton.RightButton
HEAD = "Your lists"


@pytest.fixture
def cooking(library, filled):  # noqa: F811
    """"Cooking" with two of the three videos, and an empty "Later"."""
    made = library.make_list("Cooking", filled[:2])
    library.make_list("Later")
    return made


@pytest.fixture
def desktop(qapp, window, filled):  # noqa: F811
    made = window()
    ready(qapp, made)
    return made


@pytest.fixture
def listed(qapp, window, cooking):  # noqa: F811
    made = window()
    ready(qapp, made)
    return made


@pytest.fixture
def said(listed):
    found = []
    listed.bridge.said.connect(lambda text, bad: found.append((text, bad)))
    return found


def root(desktop):
    return desktop.window.contentItem().childItems()[0]


def named(library):
    return [(one["name"], one["count"]) for one in library.lists()]


def shows(qapp, desktop, names):
    videos = desktop.lists["videos"]
    pump(qapp, lambda: titles(desktop) == names and len(screen(desktop, "Tile")) == videos.count)
    settle(qapp, 0.2)


def presses(desktop, words):
    return [item for item in screen(desktop, "Press") if item.property("text") == words]


def press(qapp, desktop, words):
    [found] = presses(desktop, words)
    click(qapp, desktop, found)


def choose(qapp, desktop, words):
    [found] = [item for item in screen(desktop, "Choice") if item.property("text") == words]
    click(qapp, desktop, found)


def menu_of(qapp, desktop, title):
    [tile] = [item for item in screen(desktop, "Tile") if run(item, "title") == title]
    click(qapp, desktop, tile, button=RIGHT)


def rows_of_box(desktop):
    found, todo = [], [desktop.window.contentItem()]
    while todo:
        item = todo.pop(0)
        if item.property("filed") is not None and isinstance(item.property("filed"), bool) and item.isVisible():
            found.append(item)
        todo += item.childItems()
    return found


def open_box(qapp, desktop, title="Video 0"):
    menu_of(qapp, desktop, title)
    choose(qapp, desktop, "Add to a list…")
    assert run(root(desktop), "filing.visible")


# the sidebar
def test_the_sidebar_has_the_lists_by_name_with_their_counts(listed, warnings):  # noqa: F811
    at = entries(listed).index(HEAD)
    assert entries(listed)[at:at + 3] == [HEAD, "Cooking", "Later"]
    assert (entry(listed, "Cooking").property("count"), entry(listed, "Later").property("count")) == (2, 0)
    assert warnings == []


def test_a_list_made_elsewhere_appears_by_itself(qapp, desktop, library):
    library.make_list("From a phone")
    pump(qapp, lambda: "From a phone" in entries(desktop))


def test_the_plus_makes_a_list(qapp, desktop, library, warnings):  # noqa: F811
    head = entry(desktop, HEAD)
    click(qapp, desktop, head, head.width() - 19)
    type_name(qapp, desktop, "Travel")
    pump(qapp, lambda: "Travel" in entries(desktop))
    assert named(library) == [("Travel", 0)] and warnings == []


@pytest.mark.parametrize("typed", ["", "   "])
def test_a_new_list_without_a_name_is_not_made(qapp, desktop, library, typed):
    head = entry(desktop, HEAD)
    click(qapp, desktop, head, head.width() - 19)
    type_name(qapp, desktop, typed)
    assert library.lists() == []


def test_a_name_that_is_taken_is_said_and_makes_nothing(qapp, listed, library, said):
    head = entry(listed, HEAD)
    click(qapp, listed, head, head.width() - 19)
    type_name(qapp, listed, "cooking")
    pump(qapp, lambda: said)
    assert said == [("There is a list with that name already.", True)]
    assert named(library) == [("Cooking", 2), ("Later", 0)]


def test_a_click_on_the_head_folds_the_lists_and_chooses_nothing(qapp, listed, warnings):  # noqa: F811
    click(qapp, listed, entry(listed, HEAD))
    assert "Cooking" not in entries(listed) and checked(listed) == [("Everything", "")]
    click(qapp, listed, entry(listed, HEAD))
    assert "Cooking" in entries(listed) and warnings == []


def test_a_click_on_a_list_shows_what_is_in_it(qapp, listed, warnings):  # noqa: F811
    click(qapp, listed, entry(listed, "Cooking"))
    shows(qapp, listed, ["Video 0", "Video 1"])
    assert heading(listed) == ("COOKING", "Cooking")
    assert [text for text, _ in checked(listed)] == ["Cooking"]
    click(qapp, listed, entry(listed, "Everything"))
    shows(qapp, listed, ["Video 0", "Video 1", "Video 2"])
    assert [text for text, _ in checked(listed)] == ["Everything"] and warnings == []


def test_an_empty_list_says_so_and_leads_back(qapp, listed, warnings):  # noqa: F811
    click(qapp, listed, entry(listed, "Later"))
    shows(qapp, listed, [])
    empty = [item.property("title") for item in screen(listed, "Empty")]
    assert empty == ["This list is empty"]
    press(qapp, listed, "Show everything")
    shows(qapp, listed, ["Video 0", "Video 1", "Video 2"])
    assert warnings == []


def test_ctrl_f_keeps_the_list(qapp, listed):
    click(qapp, listed, entry(listed, "Cooking"))
    QTest.keyClick(listed.window, Qt.Key.Key_F, Qt.KeyboardModifier.ControlModifier)
    settle(qapp)
    assert listed.window.property("listId") > 0 and heading(listed)[1] == "Cooking"


# renaming and deleting
def start_renaming(qapp, desktop, name, how):
    place = entry(desktop, name)
    if how == "F2":
        place.forceActiveFocus(Qt.FocusReason.TabFocusReason)
        key(qapp, desktop, Qt.Key.Key_F2)
    elif how == "right click":
        click(qapp, desktop, place, button=RIGHT)
    else:
        click(qapp, desktop, place, place.width() - 19)


@pytest.mark.parametrize("how", ["F2", "right click", "pencil"])
def test_a_list_can_be_renamed(qapp, listed, library, how, warnings):  # noqa: F811
    start_renaming(qapp, listed, "Cooking", how)
    assert presses(listed, "Use original") == [] and len(presses(listed, "Delete list")) == 1
    type_name(qapp, listed, "Food")
    pump(qapp, lambda: "Food" in entries(listed))
    assert named(library) == [("Food", 2), ("Later", 0)] and listed.window.property("listId") == 0
    assert warnings == []


@pytest.mark.parametrize("end", [Qt.Key.Key_Escape, Qt.Key.Key_Backspace], ids=["escape", "emptied"])
def test_a_list_keeps_its_name(qapp, listed, library, said, end):
    start_renaming(qapp, listed, "Cooking", "F2")
    key(qapp, listed, end)
    if end == Qt.Key.Key_Backspace:
        key(qapp, listed, Qt.Key.Key_Return)
    assert named(library) == [("Cooking", 2), ("Later", 0)] and said == []


def test_deleting_takes_a_second_click_and_keeps_the_videos(qapp, listed, library, said):
    click(qapp, listed, entry(listed, "Cooking"))
    shows(qapp, listed, ["Video 0", "Video 1"])
    start_renaming(qapp, listed, "Cooking", "right click")
    press(qapp, listed, "Delete list")
    assert named(library) == [("Cooking", 2), ("Later", 0)] and len(presses(listed, "Yes, delete it")) == 1
    press(qapp, listed, "Yes, delete it")
    pump(qapp, lambda: "Cooking" not in entries(listed))
    shows(qapp, listed, ["Video 0", "Video 1", "Video 2"])  # it was in sight: back to everything
    assert named(library) == [("Later", 0)] and listed.window.property("listId") == 0
    assert said == [("The list is gone. What was in it is still in your library.", False)]


def test_deleting_the_list_in_sight_warns_of_nothing(qapp, listed, warnings):  # noqa: F811
    click(qapp, listed, entry(listed, "Cooking"))
    shows(qapp, listed, ["Video 0", "Video 1"])
    start_renaming(qapp, listed, "Cooking", "right click")
    press(qapp, listed, "Delete list")
    press(qapp, listed, "Yes, delete it")
    pump(qapp, lambda: "Cooking" not in entries(listed))
    settle(qapp)
    assert warnings == []


def test_opening_the_box_again_asks_twice_again(qapp, listed, library):
    start_renaming(qapp, listed, "Cooking", "right click")
    press(qapp, listed, "Delete list")
    key(qapp, listed, Qt.Key.Key_Escape)
    start_renaming(qapp, listed, "Cooking", "right click")
    assert len(presses(listed, "Delete list")) == 1 and presses(listed, "Yes, delete it") == []
    assert len(library.lists()) == 2


def test_the_rename_box_of_the_last_list_stays_inside_the_smallest_window(qapp, window, library, filled):  # noqa: F811
    for n in range(20):
        library.make_list(f"List {n:02}")
    made = window()
    ready(qapp, made)
    made.window.resize(820, 560)
    settle(qapp)
    for item in items(one(made, "Sidebar"), "NavItem"):
        view = item.parentItem().parentItem()
        if view.property("contentHeight"):
            view.setProperty("contentY", view.property("contentHeight") - view.height())
            break
    settle(qapp)
    start_renaming(qapp, made, "List 19", "F2")
    press(qapp, made, "Delete list")
    [yes] = presses(made, "Yes, delete it")
    assert yes.mapToScene(QPointF(0, yes.height())).y() <= made.window.height()


# the menu of a tile
def test_a_video_is_filed_by_a_tick_and_taken_out_by_another(qapp, listed, library, warnings):  # noqa: F811
    open_box(qapp, listed, "Video 2")
    pump(qapp, lambda: len(rows_of_box(listed)) == 2)
    for want in (3, 2):
        click(qapp, listed, rows_of_box(listed)[0])
        pump(qapp, lambda: named(library)[0][1] == want)
        pump(qapp, lambda: rows_of_box(listed)[0].property("filed") is (want == 3))
        pump(qapp, lambda: entry(listed, "Cooking").property("count") == want)
    press(qapp, listed, "Done")
    assert not run(root(listed), "filing.visible") and warnings == []


def test_the_box_opens_with_the_ticks_of_that_video(qapp, listed):
    open_box(qapp, listed, "Video 0")
    pump(qapp, lambda: [row.property("filed") for row in rows_of_box(listed)] == [True, False])
    press(qapp, listed, "Done")
    open_box(qapp, listed, "Video 2")
    assert [row.property("filed") for row in rows_of_box(listed)] == [False, False]


def test_space_ticks_the_first_list_as_soon_as_the_box_is_open(qapp, listed, library):
    open_box(qapp, listed, "Video 2")
    key(qapp, listed, Qt.Key.Key_Space)
    settle(qapp, 1)
    assert named(library) == [("Cooking", 3), ("Later", 0)]


def test_the_keyboard_stays_on_the_list_it_has_ticked(qapp, listed, library):
    open_box(qapp, listed, "Video 2")
    key(qapp, listed, Qt.Key.Key_Down)
    key(qapp, listed, Qt.Key.Key_Down)
    key(qapp, listed, Qt.Key.Key_Space)
    pump(qapp, lambda: named(library) == [("Cooking", 2), ("Later", 1)])
    settle(qapp)
    key(qapp, listed, Qt.Key.Key_Return)  # still on the same one
    pump(qapp, lambda: named(library) == [("Cooking", 2), ("Later", 0)])


def test_a_first_list_can_be_made_in_the_box_with_the_video_in_it(qapp, desktop, library, warnings):  # noqa: F811
    open_box(qapp, desktop, "Video 1")
    type_name(qapp, desktop, "Soups")  # the field has the keyboard
    pump(qapp, lambda: [row.property("filed") for row in rows_of_box(desktop)] == [True])
    assert named(library) == [("Soups", 1)] and warnings == []


def test_take_out_of_this_list_is_only_offered_inside_a_list(qapp, listed, library, warnings):  # noqa: F811
    menu_of(qapp, listed, "Video 0")
    assert "Take out of this list" not in [item.property("text") for item in screen(listed, "Choice")]
    key(qapp, listed, Qt.Key.Key_Escape)
    click(qapp, listed, entry(listed, "Cooking"))
    shows(qapp, listed, ["Video 0", "Video 1"])
    menu_of(qapp, listed, "Video 0")
    choose(qapp, listed, "Take out of this list")
    shows(qapp, listed, ["Video 1"])
    assert named(library) == [("Cooking", 1), ("Later", 0)] and len(library.items("done")) == 3
    assert warnings == []


# what an agent does, as it comes from another thread
def agent(qapp, desktop, action, *args):
    got = {}

    def go():
        got["answer"] = getattr(desktop.bridge._hub.agents, action)(ONE, *args)

    thread = threading.Thread(target=go)
    thread.start()
    pump(qapp, lambda: not thread.is_alive())
    return got["answer"]


def test_an_agent_shows_a_list_in_the_window(qapp, listed, cooking, warnings):  # noqa: F811
    run(root(listed), "window.go('settings')")
    agent(qapp, listed, "show", [], "", "", "all", "", cooking)
    shows(qapp, listed, ["Video 0", "Video 1"])
    assert listed.window.property("place") == "library" and heading(listed) == ("COOKING", "Cooking")
    assert warnings == []


@pytest.mark.parametrize("before", ["Everything", "Cooking"])
def test_an_agent_shows_the_list_it_has_just_made(qapp, listed, filled, before, warnings):  # noqa: F811
    """make_list and then show_in_window follow each other faster than the window looks at the library."""
    click(qapp, listed, entry(listed, before))
    listed.bridge.look()
    settle(qapp)
    made = agent(qapp, listed, "make_list", "Fresh", filled[2:])["list"]
    agent(qapp, listed, "show", [], "", "", "all", "", made)
    settle(qapp, 2)
    assert listed.window.property("listId") == made
    assert titles(listed) == ["Video 2"] and heading(listed) == ("FRESH", "Fresh")
    assert warnings == []


@pytest.mark.parametrize("downs, marked", [(0, "Cooking"), (2, "Later")])
def test_a_list_an_agent_makes_meanwhile_does_not_move_the_mark(qapp, listed, library, downs, marked, warnings):  # noqa: F811
    open_box(qapp, listed, "Video 2")
    pump(qapp, lambda: len(rows_of_box(listed)) == 2)
    for _ in range(downs):
        key(qapp, listed, Qt.Key.Key_Down)
    settle(qapp)
    agent(qapp, listed, "make_list", "Aaa", [])  # comes first, so the others move down
    listed.bridge.look()
    pump(qapp, lambda: len(rows_of_box(listed)) == 3)
    settle(qapp)
    key(qapp, listed, Qt.Key.Key_Space)
    before = {"Aaa": 0, "Cooking": 2, "Later": 0}
    pump(qapp, lambda: dict(named(library)) != before)
    assert dict(named(library)) == before | {marked: before[marked] + 1}
    assert warnings == []
