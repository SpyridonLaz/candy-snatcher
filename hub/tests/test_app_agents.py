"""The window and AI agents: showing, playing, the question card and connecting."""

import re
import threading

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from candy_hub.app import desktop as module
from conftest import pump
from helpers import finish
from test_app_qml import clip, filled, items, one, ready, run, settle, warnings, window  # noqa: F401 (fixtures)

pytestmark = pytest.mark.usefixtures("free_space")
WHO = {"id": 1, "name": "Claude Code"}


def shown(desktop):
    videos = desktop.lists["videos"]
    return [videos.at(n)["itemId"] for n in range(videos.count)]


def from_web_thread(work):
    thread = threading.Thread(target=work)
    thread.start()
    thread.join(10)


def show(qapp, desktop, ids, heading="Cooking", words=""):
    from_web_thread(lambda: desktop.hub.agents.show(WHO, ids, words, "", "all", heading))


def test_showing_brings_the_picked_items_under_their_heading(qapp, window, warnings, filled):
    desktop = window()
    ready(qapp, desktop)
    run(one(desktop, "Sidebar"), "window.go('settings')")
    show(qapp, desktop, [filled[0], filled[2]])
    pump(qapp, lambda: shown(desktop) == [filled[2], filled[0]])
    library = one(desktop, "Library")
    assert desktop.window.property("place") == "library" and library.property("heading") == "Cooking"
    assert warnings == []


@pytest.mark.parametrize("reset", ["window.go('library')", "library.everythingWanted()"])
def test_the_picked_items_give_way_to_everything(qapp, window, warnings, filled, reset):
    desktop = window()
    ready(qapp, desktop)
    show(qapp, desktop, [filled[0]])
    pump(qapp, lambda: shown(desktop) == [filled[0]])
    library = one(desktop, "Library")
    run(library if "library." in reset else one(desktop, "Sidebar"), reset.replace("library.every", "every"))
    pump(qapp, lambda: len(shown(desktop)) == 3)
    assert run(library, "picked.length") == 0 and warnings == []


def test_showing_by_words_fills_the_search_field(qapp, window, warnings, filled):
    desktop = window()
    ready(qapp, desktop)
    show(qapp, desktop, [], words="Video 1")
    pump(qapp, lambda: shown(desktop) == [filled[1]])
    assert warnings == []


def test_playing_a_listed_video_opens_the_player(qapp, window, warnings, filled):
    desktop = window()
    ready(qapp, desktop)
    from_web_thread(lambda: desktop.hub.agents.play(WHO, filled[1]))
    player = one(desktop, "Player")
    pump(qapp, lambda: player.isVisible())
    settle(qapp)  # let the video load before the window is taken down
    assert player.property("itemId") == filled[1] and warnings == []


def test_playing_outside_the_current_list_waits_for_the_list(qapp, window, warnings, filled):
    desktop = window()
    ready(qapp, desktop)
    show(qapp, desktop, [filled[0]])
    pump(qapp, lambda: shown(desktop) == [filled[0]])
    from_web_thread(lambda: desktop.hub.agents.play(WHO, filled[2]))
    player = one(desktop, "Player")
    pump(qapp, lambda: player.isVisible())
    settle(qapp)  # let the video load before the window is taken down
    assert player.property("itemId") == filled[2] and desktop.window.property("wantedVideo") == 0
    assert warnings == []


def test_playing_a_video_that_the_list_has_not_taken_up_yet_opens_it(qapp, window, warnings, filled, library, archive, clock):
    """The wall holds a new video back while the user is further down."""
    desktop = window()
    ready(qapp, desktop)
    desktop.bridge.watch(False)  # only the refresh below, as for someone scrolled down
    clock.now += 10
    path = archive / "77777.mp4"
    path.write_bytes((archive / "11111.mp4").read_bytes())
    library.add_item("facebook", "77777", "https://www.facebook.com/watch/?v=77777", "New", True)
    while (item := library.take_next())["site_id"] != "77777":
        library.requeue(item["id"], delay=1000)
    library.finish(item["id"], title="New", creator="", file_path=str(path), size=1, duration=2, sha256="n")
    desktop.lists["videos"].refresh(False)
    pump(qapp, lambda: desktop.lists["videos"].newer == 1)
    settle(qapp)
    assert desktop.lists["videos"].indexOf(item["id"]) == -1 and desktop.lists["videos"].newer == 1
    from_web_thread(lambda: desktop.hub.agents.play(WHO, item["id"]))
    settle(qapp, 1.0)
    player = one(desktop, "Player")
    assert player.isVisible() and player.property("itemId") == item["id"]


def card(desktop):
    return one(desktop, "ApprovalCard")


def ask(qapp, desktop, title, done):
    from_web_thread(lambda: desktop.hub.agents._ask(WHO, title, ["<b>line</b>"], lambda: done.append(title) or "Done."))
    pump(qapp, lambda: card(desktop).isVisible())


def press(desktop, text):
    def find(item):
        if item.metaObject().className().startswith("Press") and item.property("text") == text:
            return item
        return next((found for child in item.childItems() if (found := find(child))), None)

    button = find(card(desktop))
    point = button.mapToScene(QPointF(button.width() / 2, button.height() / 2)).toPoint()
    QTest.mouseClick(desktop.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)


def test_the_card_answers_only_after_it_settled_and_again_for_the_next(qapp, window, warnings, filled):
    desktop = window()
    ready(qapp, desktop)
    done = []
    ask(qapp, desktop, "First", done)
    ask(qapp, desktop, "Second", done)
    settle(qapp, 0.1)
    press(desktop, "Allow")
    settle(qapp, 0.2)
    assert done == [] and len(desktop.hub.agents.requests.waiting()) == 2
    pump(qapp, lambda: card(desktop).property("ready"))
    press(desktop, "Allow")
    pump(qapp, lambda: done == ["First"] and card(desktop).property("asked") == desktop.hub.agents.requests.waiting()[0]["id"])
    assert card(desktop).property("ready") is False
    press(desktop, "Allow")
    settle(qapp, 0.1)
    assert done == ["First"] and len(desktop.hub.agents.requests.waiting()) == 1
    pump(qapp, lambda: card(desktop).property("ready"))
    press(desktop, "No")
    pump(qapp, lambda: not card(desktop).isVisible())
    assert done == ["First"] and warnings == []


def test_a_card_that_moved_up_or_down_settles_again(qapp, window, warnings, filled):
    desktop = window()
    ready(qapp, desktop)
    ask(qapp, desktop, "Skip 1 item", [])
    pump(qapp, lambda: card(desktop).property("ready"))
    across = card(desktop).x()
    desktop.window.setHeight(desktop.window.height() - 60)
    pump(qapp, lambda: not card(desktop).property("ready"), 2)
    assert card(desktop).x() == across and warnings == []


def test_a_question_is_told_by_the_tray_when_the_window_is_not_in_front(qapp, window, filled, monkeypatch):
    told = []
    desktop = window(show=False)
    monkeypatch.setattr(desktop.tray, "showMessage", lambda *args: told.append(args[:2]))
    from_web_thread(lambda: desktop.hub.agents._ask(WHO, "Skip 1 item", ["x"], lambda: ""))
    pump(qapp, lambda: told)
    assert told == [("Claude Code asks", "Skip 1 item? Click to answer.")]


@pytest.mark.parametrize("kind, name", [("claude", "Claude Code"), ("codex", "Codex"), ("other", "Another agent")])
def test_connecting_copies_a_setup_with_a_key_that_works(qapp, window, library, kind, name):
    desktop = window(show=False)
    assert desktop.bridge.connectAgent(kind)
    text = QGuiApplication.clipboard().text()
    assert "http://127.0.0.1:" in text and "/mcp" in text
    [key] = re.findall(r"Bearer ([\w-]+)", text)

    class Request:
        headers = {"authorization": f"Bearer {key}"}

    assert desktop.hub.access.agent_of(Request())["name"] == name


def test_the_settings_list_connected_agents_and_what_they_did(qapp, window, warnings, library):
    desktop = window()
    ready(qapp, desktop, 0)
    run(one(desktop, "Sidebar"), "window.go('settings')")
    desktop.bridge.connectAgent("codex")
    library.log_agent("Codex", "Looked at the overview", "done")
    pump(qapp, lambda: len(desktop.bridge.state["agents"]["connected"]) == 1 and desktop.bridge.state["agents"]["log"])
    settle(qapp)
    desktop.bridge.disconnectAgent(desktop.bridge.state["agents"]["connected"][0]["id"])
    pump(qapp, lambda: desktop.bridge.state["agents"]["connected"] == [])
    assert library.agents() == [] and warnings == []


@pytest.mark.parametrize("call", [lambda agents, item: agents.show(WHO, [item], "", "", "all", ""),
                                  lambda agents, item: agents.play(WHO, item)], ids=["show", "play"])
def test_showing_or_playing_raises_a_hidden_window(qapp, window, warnings, filled, call):
    desktop = window(show=False)
    pump(qapp, lambda: desktop.lists["videos"].loaded)
    assert not desktop.window.isVisible()
    from_web_thread(lambda: call(desktop.hub.agents, filled[1]))
    pump(qapp, lambda: desktop.window.isVisible())
    settle(qapp, 1.0)  # let a video load before the window is taken down
    assert warnings == []


def test_clicking_the_tray_message_opens_the_window(qapp, window):
    desktop = window(show=False)
    desktop.tray.messageClicked.emit()
    pump(qapp, lambda: desktop.window.isVisible())


def test_the_tray_says_nothing_while_the_window_is_in_front(qapp, window, warnings, filled, monkeypatch):
    told = []
    desktop = window()
    ready(qapp, desktop)
    monkeypatch.setattr(desktop.tray, "showMessage", lambda *args: told.append(args[:2]))
    desktop.window.requestActivate()
    pump(qapp, lambda: desktop.window.isActive())
    ask(qapp, desktop, "Skip 1 item", [])
    settle(qapp)
    assert told == []


def test_the_tray_names_the_question_that_was_just_asked(qapp, window, filled, monkeypatch):
    told = []
    desktop = window(show=False)
    monkeypatch.setattr(desktop.tray, "showMessage", lambda *args: told.append(args[1]))
    for title in ("First", "Second"):
        from_web_thread(lambda: desktop.hub.agents._ask(WHO, title, [title], lambda: ""))
        pump(qapp, lambda: told and told[-1] == f"{title}? Click to answer.")
    assert told == ["First? Click to answer.", "Second? Click to answer."]


def test_going_elsewhere_forgets_the_video_that_was_waiting_for_the_list(qapp, window, warnings, filled, library, archive, clock):
    desktop = window()
    ready(qapp, desktop)
    desktop.bridge.watch(False)
    clock.now += 10
    path = archive / "77777.mp4"
    path.write_bytes((archive / "11111.mp4").read_bytes())
    library.add_item("facebook", "77777", "https://www.facebook.com/watch/?v=77777", "New", True)
    while (taken := library.take_next())["site_id"] != "77777":
        library.requeue(taken["id"], delay=1000)
    library.finish(taken["id"], title="New", creator="", file_path=str(path), size=1, duration=2, sha256="n")
    item = taken["id"]
    assert desktop.lists["videos"].indexOf(item) == -1
    # played and left again before the list had a chance to take the video up
    run(one(desktop, "Sidebar"), f"window.play({item}), window.go('downloads')")
    assert desktop.window.property("wantedVideo") == 0
    run(one(desktop, "Sidebar"), "window.go('library')")
    desktop.lists["videos"].refresh(True)
    pump(qapp, lambda: desktop.lists["videos"].indexOf(item) >= 0)
    settle(qapp)
    assert not one(desktop, "Player").isVisible() and warnings == []


def test_a_click_on_the_card_does_not_reach_what_is_behind_it(qapp, window, warnings, filled):
    desktop = window()
    ready(qapp, desktop)
    ask(qapp, desktop, "Skip 1 item", [])
    pump(qapp, lambda: card(desktop).property("ready"))
    behind = run(card(desktop), "Qt.point(x + 6, y + 6)")
    cover = run(card(desktop), """Qt.createQmlObject('import QtQuick; MouseArea { property int hits: 0; onPressed: hits++ }',
        parent).valueOf()""")
    cover.setProperty("width", desktop.window.width())
    cover.setProperty("height", desktop.window.height())
    cover.setProperty("z", card(desktop).property("z"))
    cover.stackBefore(card(desktop))  # right under the card
    QTest.mouseClick(desktop.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, behind.toPoint())
    assert cover.property("hits") == 0
    QTest.mouseClick(desktop.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, QPointF(5, 5).toPoint())
    assert cover.property("hits") == 1 and warnings == []


def labels(item):
    if item.metaObject().className().split("_QML")[0] == "Label":
        yield item
    for child in item.childItems():
        yield from labels(child)


def test_what_the_card_shows_is_never_read_as_markup(qapp, window, warnings, filled):
    desktop = window()
    ready(qapp, desktop)
    ask(qapp, desktop, "<i>title</i>", [])
    settle(qapp, 0.1)
    formats = {label.property("text"): run(label, "textFormat === Text.PlainText") for label in labels(card(desktop))}
    assert {"<b>line</b>", "<i>title</i>?"} <= set(formats)
    assert set(formats.values()) == {True}


def test_a_question_asked_while_the_window_is_away_can_only_be_answered_after_it_was_seen(qapp, window, warnings, filled):
    desktop = window()
    ready(qapp, desktop)
    desktop.window.hide()
    from_web_thread(lambda: desktop.hub.agents._ask(WHO, "Skip 1 item", ["x"], lambda: ""))
    settle(qapp, 1.5)
    assert card(desktop).property("ready") is False
    desktop.show()
    pump(qapp, lambda: desktop.window.isActive())
    assert card(desktop).property("ready") is False
    pump(qapp, lambda: card(desktop).property("ready"))
    assert warnings == []


@pytest.mark.parametrize("away", ["showMinimized", "hide"])
def test_the_card_settles_again_when_the_window_comes_back(qapp, window, warnings, filled, away):
    desktop = window()
    ready(qapp, desktop)
    ask(qapp, desktop, "Skip 1 item", [])
    pump(qapp, lambda: card(desktop).property("ready"))
    getattr(desktop.window, away)()
    pump(qapp, lambda: not card(desktop).property("ready"))
    desktop.show()
    pump(qapp, lambda: desktop.window.isActive())
    assert card(desktop).property("ready") is False
    pump(qapp, lambda: card(desktop).property("ready"))
    assert warnings == []
