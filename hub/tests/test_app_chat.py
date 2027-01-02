"""The chat beside the library, in the window, with a chat program that only notes."""

import sys
import threading
import time

import pytest
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtGui import QWheelEvent
from PySide6.QtTest import QTest

from candy_hub import config
from candy_hub.agent.chat import Message
from candy_hub.app.chat import ChatList
from chat_helpers import Bearer, Engines
from conftest import pump
from helpers import Manual
from test_app_agents import WHO, from_web_thread
from test_app_photos import post
from test_app_qml import clip, filled, items, one, ready, run, settle, warnings, window  # noqa: F401 (fixtures)

pytestmark = pytest.mark.usefixtures("free_space")
CTRL, SHIFT = Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.ShiftModifier
NONE = Qt.KeyboardModifier.NoModifier


@pytest.fixture
def engines():
    return Engines()


@pytest.fixture
def start(qapp, window, library, engines, filled):
    def build(on=True, installed=True, width=1280, count=3):
        if on:
            library.set("claude_chat", "1")
        desktop = window(show=False)
        desktop.hub.chat._start = engines
        desktop.hub.chat._find = lambda: "claude" if installed else None
        desktop.window.setWidth(width)
        desktop.window.setHeight(760)
        desktop.show()
        ready(qapp, desktop, count)
        desktop.window.requestActivate()
        pump(qapp, lambda: desktop.window.isActive())
        return desktop

    return build


def walk(item):
    yield item
    for child in item.childItems():
        yield from walk(child)


def panel(desktop):
    return one(desktop, "Chat")


def field(desktop):
    [found] = [item for item in walk(panel(desktop)) if "TextArea" in item.metaObject().className()]
    return found


def thread(desktop):
    [found] = [item for item in walk(panel(desktop)) if "ListView" in item.metaObject().className()]
    return found


def key(qapp, desktop, which, mods=NONE):
    QTest.keyClick(desktop.window, which, mods)
    settle(qapp, 0.15)


def click(qapp, desktop, item):
    point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2)).toPoint()
    QTest.mouseClick(desktop.window, Qt.MouseButton.LeftButton, NONE, point)
    settle(qapp, 0.15)


def buttons(root, text):
    return [item for item in walk(root) if item.metaObject().className().startswith(("Press", "IconButton", "NavItem"))
            and item.property("text") == text and item.isVisible()]


def words(root):
    return [str(item.property("text")) for item in walk(root) if item.isVisible() and item.property("text")]


def open_chat(qapp, desktop):
    key(qapp, desktop, Qt.Key.Key_J, CTRL)
    assert panel(desktop).isVisible()


def type_in(qapp, desktop, text):
    field(desktop).setProperty("text", text)
    field(desktop).setProperty("cursorPosition", len(text))
    settle(qapp, 0.05)


def send(qapp, desktop, engines, text):
    type_in(qapp, desktop, text)
    key(qapp, desktop, Qt.Key.Key_Return)
    pump(qapp, lambda: engines and engines[-1].sent and engines[-1].sent[-1][-1] == text)
    settle(qapp, 0.2)


def claude(qapp, engine, what):
    """Something the program says, from its own thread."""
    from_web_thread(lambda: what(engine))
    settle(qapp, 0.25)


def says(*parts):
    return lambda engine: engine.says(*parts)


def ends(engine):
    engine.on_end("")


def said(desktop):
    return [(one.property("who"), one.property("words")) for one in sorted(items(panel(desktop), "ChatMessage"), key=lambda item: item.y())]


# before the first use
def test_the_chat_asks_for_consent_before_anything_is_started(qapp, start, engines, warnings):
    desktop = start(on=False)
    assert not panel(desktop).isVisible()
    open_chat(qapp, desktop)
    assert any("goes to Anthropic" in text for text in words(panel(desktop))) and buttons(panel(desktop), "Turn on")
    assert not field(desktop).isVisible() and engines == []
    click(qapp, desktop, buttons(panel(desktop), "Turn on")[0])
    pump(qapp, lambda: field(desktop).isVisible() and field(desktop).property("activeFocus"))
    assert len(engines) == 1 and engines[0].sent == [] and desktop.hub.library.get("claude_chat") == "1"
    assert warnings == []


def test_ctrl_j_closes_the_consent_again_and_starts_nothing(qapp, start, engines, warnings):
    desktop = start(on=False)
    open_chat(qapp, desktop)
    key(qapp, desktop, Qt.Key.Key_J, CTRL)
    assert not panel(desktop).isVisible() and engines == [] and warnings == []


def test_without_claude_code_the_chat_says_how_to_get_it(qapp, start, engines, warnings):
    desktop = start(installed=False)
    open_chat(qapp, desktop)
    pump(qapp, lambda: buttons(panel(desktop), "How to install it"))
    assert buttons(panel(desktop), "Try again") and not buttons(panel(desktop), "Turn on")
    assert not field(desktop).isVisible() and engines == []
    desktop.hub.chat._find = lambda: "claude"
    click(qapp, desktop, buttons(panel(desktop), "Try again")[0])
    pump(qapp, lambda: field(desktop).isVisible())
    assert len(engines) == 1 and warnings == []


def test_a_chat_that_is_not_offered_is_nowhere_in_the_window(qapp, start, engines, monkeypatch, warnings):
    monkeypatch.setattr(config, "chat_offered", lambda: False)
    desktop = start()
    key(qapp, desktop, Qt.Key.Key_J, CTRL)
    assert not panel(desktop).isVisible() and not buttons(one(desktop, "Sidebar"), "Ask Claude") and engines == []
    run(one(desktop, "Sidebar"), "window.go('settings')")
    settle(qapp)
    assert not any("Claude in this window" in text for text in words(one(desktop, "Preferences"))) and warnings == []


def test_the_sidebar_opens_and_closes_the_chat(qapp, start, engines, warnings):
    desktop = start()
    [row] = buttons(one(desktop, "Sidebar"), "Ask Claude")
    click(qapp, desktop, row)
    assert panel(desktop).isVisible() and field(desktop).property("activeFocus") and row.property("checked")
    click(qapp, desktop, row)
    assert not panel(desktop).isVisible() and not row.property("checked") and warnings == []


def test_ctrl_j_focuses_an_open_chat_and_closes_it_only_while_typing(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    assert field(desktop).property("activeFocus")
    one(desktop, "Library").forceActiveFocus()
    settle(qapp, 0.1)
    assert not field(desktop).property("activeFocus")
    key(qapp, desktop, Qt.Key.Key_J, CTRL)
    assert panel(desktop).isVisible() and field(desktop).property("activeFocus")
    key(qapp, desktop, Qt.Key.Key_J, CTRL)
    assert not panel(desktop).isVisible() and len(engines) == 1 and warnings == []


# writing
def test_enter_sends_and_the_answer_grows_in_the_chat(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    send(qapp, desktop, engines, "Hello")
    assert field(desktop).property("text") == "" and field(desktop).property("activeFocus")
    assert said(desktop) == [("you", "Hello")] and "Claude is working…" in words(panel(desktop))
    claude(qapp, engines[0], says("Hi ", "there"))
    assert said(desktop) == [("you", "Hello"), ("agent", "Hi there")] and "Claude is working…" not in words(panel(desktop))
    claude(qapp, engines[0], ends)
    assert buttons(panel(desktop), "Send") and warnings == []


def test_the_working_line_shows_without_a_qml_warning(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    send(qapp, desktop, engines, "Hello")
    pump(qapp, lambda: "Claude is working…" in words(panel(desktop)))
    settle(qapp)
    assert warnings == []


def test_shift_enter_begins_a_new_line_and_sends_nothing(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    type_in(qapp, desktop, "one")
    key(qapp, desktop, Qt.Key.Key_Return, SHIFT)
    assert field(desktop).property("text").replace(" ", "\n") == "one\n" and engines[0].sent == []
    assert warnings == []


def test_enter_on_blank_text_sends_nothing(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    type_in(qapp, desktop, "   ")
    key(qapp, desktop, Qt.Key.Key_Return)
    assert engines[0].sent == [] and warnings == []


def test_while_claude_answers_enter_keeps_the_next_message_in_the_field(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    send(qapp, desktop, engines, "one")
    type_in(qapp, desktop, "two")
    key(qapp, desktop, Qt.Key.Key_Return)
    assert field(desktop).property("text") == "two" and engines[0].sent == [["one"]] and warnings == []


def test_a_message_that_is_too_long_stays_in_the_field(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    told = []
    desktop.chat.said.connect(told.append)
    long = "x" * 10_001
    type_in(qapp, desktop, long)
    key(qapp, desktop, Qt.Key.Key_Return)
    pump(qapp, lambda: told)
    assert told == ["That is too long for one message."] and engines[0].sent == []
    assert field(desktop).property("text") == long


def test_escape_stops_an_answer_and_then_closes_the_chat(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    send(qapp, desktop, engines, "one")
    key(qapp, desktop, Qt.Key.Key_Escape)
    pump(qapp, lambda: engines[0].stopped == 1)
    assert panel(desktop).isVisible()
    claude(qapp, engines[0], ends)
    key(qapp, desktop, Qt.Key.Key_Escape)
    assert not panel(desktop).isVisible() and engines[0].stopped == 1 and warnings == []


def test_the_button_sends_then_stops(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    type_in(qapp, desktop, "one")
    click(qapp, desktop, buttons(panel(desktop), "Send")[0])
    pump(qapp, lambda: engines[0].sent == [["one"]] and buttons(panel(desktop), "Stop"))
    assert field(desktop).property("text") == ""
    click(qapp, desktop, buttons(panel(desktop), "Stop")[0])
    pump(qapp, lambda: engines[0].stopped == 1)
    assert warnings == []


def test_new_chat_empties_the_panel(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    assert not buttons(panel(desktop), "New chat")
    send(qapp, desktop, engines, "one")
    click(qapp, desktop, buttons(panel(desktop), "New chat")[0])
    pump(qapp, lambda: engines[0].closed and desktop.chat.count == 0)
    settle(qapp)
    assert not items(panel(desktop), "ChatMessage") and "For example:" in words(panel(desktop))
    assert field(desktop).property("activeFocus") and warnings == []


def test_an_example_is_sent_with_a_click(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    click(qapp, desktop, buttons(panel(desktop), "Why did my downloads fail?")[0])
    pump(qapp, lambda: engines[0].sent == [["Why did my downloads fail?"]])
    assert warnings == []


def test_turning_it_off_in_the_settings_ends_the_program(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    run(one(desktop, "Sidebar"), "window.go('settings')")
    settle(qapp)
    assert any("Claude in this window" in text for text in words(one(desktop, "Preferences")))
    run(one(desktop, "Preferences"), "chat.turnOff('claude')")
    pump(qapp, lambda: engines[0].closed and not desktop.chat.state["on"])
    settle(qapp)
    assert buttons(panel(desktop), "Turn on") and desktop.hub.library.get("claude_chat") == "0"
    assert not any("Claude in this window" in text for text in words(one(desktop, "Preferences"))) and warnings == []


# what is shown
def test_what_claude_writes_is_never_read_as_markup(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    send(qapp, desktop, engines, "<b>me</b>")
    claude(qapp, engines[0], says('<img src="http://example.com/x.png"><a href="http://example.com">x</a>'))
    edits = [item for item in walk(panel(desktop)) if "TextEdit" in item.metaObject().className()]
    assert len(edits) == 2 and all(run(item, "textFormat === TextEdit.PlainText") and run(item, "readOnly") for item in edits)
    assert said(desktop)[1][1].startswith("<img src=") and warnings == []


def test_what_the_agent_did_and_a_problem_show_in_the_chat(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    send(qapp, desktop, engines, "one")
    agent = desktop.hub.access.agent_of(Bearer(engines[0].key))
    from_web_thread(lambda: desktop.hub.agents.note(agent, "Looked at the overview"))
    claude(qapp, engines[0], lambda engine: engine.on_end("Something is wrong."))
    assert said(desktop) == [("you", "one"), ("did", "Looked at the overview"), ("problem", "Something is wrong.")]
    assert warnings == []


def test_a_named_item_has_a_button_that_plays_it(qapp, start, engines, filled, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    send(qapp, desktop, engines, "one")
    claude(qapp, engines[0], says(f"Here [#{filled[1]}]"))
    claude(qapp, engines[0], ends)
    [button] = buttons(panel(desktop), "Video 1")
    click(qapp, desktop, button)
    player = one(desktop, "Player")
    pump(qapp, lambda: player.isVisible())
    settle(qapp, 0.8)
    assert player.property("itemId") == filled[1] and panel(desktop).isVisible() and warnings == []


# beside the player and the library
def test_what_claude_opens_while_the_user_types_leaves_the_keys_in_the_chat(qapp, start, engines, filled, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    type_in(qapp, desktop, "ab")
    from_web_thread(lambda: desktop.hub.agents.play({"id": 1, "name": "Claude"}, filled[1]))
    player = one(desktop, "Player")
    pump(qapp, lambda: player.isVisible())
    settle(qapp, 0.8)
    assert field(desktop).property("activeFocus")
    key(qapp, desktop, Qt.Key.Key_Space)
    key(qapp, desktop, Qt.Key.Key_F)
    assert field(desktop).property("text") == "ab f" and desktop.window.property("full") is False
    assert player.width() == desktop.window.width() - panel(desktop).width() and warnings == []


def test_what_claude_shows_while_the_user_types_leaves_the_keys_in_the_chat(qapp, start, engines, filled, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    from_web_thread(lambda: desktop.hub.agents.show({"id": 1, "name": "Claude"}, [filled[0]], "", "", "all", "Picked"))
    pump(qapp, lambda: one(desktop, "Library").property("heading") == "Picked")
    settle(qapp)
    assert field(desktop).property("activeFocus") and warnings == []


def test_in_full_screen_the_video_has_everything_and_ctrl_j_does_nothing(qapp, start, engines, filled, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    run(one(desktop, "Sidebar"), f"window.play({filled[0]})")
    player = one(desktop, "Player")
    pump(qapp, lambda: player.isVisible())
    settle(qapp, 0.8)
    run(one(desktop, "Sidebar"), "window.setFull(true)")
    settle(qapp, 0.5)
    chat = panel(desktop)
    assert desktop.window.property("full") and player.width() == desktop.window.width()
    assert chat.property("opacity") == 0 and not chat.property("enabled")
    key(qapp, desktop, Qt.Key.Key_J, CTRL)
    assert chat.isVisible()
    run(one(desktop, "Sidebar"), "window.setFull(false)")
    settle(qapp, 0.5)
    assert chat.property("opacity") == 1 and player.width() == desktop.window.width() - chat.width() and warnings == []


@pytest.mark.parametrize("width, beside", [(1280, True), (1000, False)])
def test_the_library_makes_room_only_in_a_wide_window(qapp, start, engines, width, beside, warnings):
    desktop = start(width=width)
    library = one(desktop, "Library")
    open_chat(qapp, desktop)
    chat = panel(desktop)
    right = library.mapToScene(QPointF(library.width(), 0)).x()
    assert chat.x() + chat.width() == desktop.window.width()
    assert right == (chat.x() if beside else desktop.window.width()) and warnings == []


def test_a_question_sits_inside_the_chat_above_the_field_and_hides_no_words(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    send(qapp, desktop, engines, "one")
    claude(qapp, engines[0], says("\n".join(["line"] * 80)))
    agent = desktop.hub.access.agent_of(Bearer(engines[0].key))
    from_web_thread(lambda: desktop.hub.agents._ask(agent, "Skip 1 item", ["x"], lambda: ""))
    card = one(desktop, "ApprovalCard")
    pump(qapp, lambda: card.isVisible())
    settle(qapp, 0.6)
    chat, list_ = panel(desktop), thread(desktop)
    top = card.mapToScene(QPointF(0, 0))
    assert top.x() >= chat.x() and top.x() + card.width() <= desktop.window.width()
    assert top.y() + card.height() <= field(desktop).mapToScene(QPointF(0, 0)).y()
    assert list_.mapToScene(QPointF(0, list_.height())).y() <= top.y()
    assert list_.property("atYEnd") and warnings == []


def test_closing_the_chat_takes_the_question_back_to_the_corner(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    send(qapp, desktop, engines, "one")
    agent = desktop.hub.access.agent_of(Bearer(engines[0].key))
    from_web_thread(lambda: desktop.hub.agents._ask(agent, "Skip 1 item", ["x"], lambda: ""))
    card = one(desktop, "ApprovalCard")
    pump(qapp, lambda: card.isVisible())
    click(qapp, desktop, buttons(panel(desktop), "Close the chat")[0])
    assert not panel(desktop).isVisible() and card.isVisible() and card.width() == 400 and warnings == []


def test_the_chat_follows_the_end_until_the_user_scrolls_up(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    send(qapp, desktop, engines, "one")
    long = "\n".join(["line"] * 100)
    claude(qapp, engines[0], says(long))
    list_ = thread(desktop)
    assert list_.property("contentHeight") > list_.height() and list_.property("atYEnd")
    claude(qapp, engines[0], lambda engine: engine.says(long, new=False))
    assert list_.property("atYEnd")
    list_.setProperty("follow", False)  # what the wheel and the scroll bar set
    list_.setProperty("contentY", list_.property("originY"))
    settle(qapp, 0.1)
    claude(qapp, engines[0], lambda engine: engine.says(long, new=False))
    assert not list_.property("atYEnd") and list_.property("contentY") == pytest.approx(list_.property("originY"))
    claude(qapp, engines[0], ends)
    send(qapp, desktop, engines, "two")
    assert list_.property("follow") and list_.property("atYEnd") and warnings == []


def test_a_turn_of_the_wheel_up_stops_following_the_end_at_once(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    send(qapp, desktop, engines, "one")
    claude(qapp, engines[0], says("\n".join(["line"] * 200)))
    list_ = thread(desktop)
    middle = list_.mapToScene(QPointF(list_.width() / 2, list_.height() / 2))
    QTest.wheelEvent(desktop.window, middle, QPoint(0, 960))
    desktop.window.setHeight(desktop.window.height() - 60)  # a reason to go to the end, while the wheel still moves
    settle(qapp, 0.6)
    assert not list_.property("atYEnd") and warnings == []


def test_the_window_keeps_running_while_a_send_does_not_return(qapp, start, engines, warnings):
    """The program calls are made away from the window's thread."""
    desktop = start()
    open_chat(qapp, desktop)
    release, called = threading.Event(), []
    engines[0].send = lambda parts: (called.append(threading.current_thread() is threading.main_thread()), release.wait(8))
    type_in(qapp, desktop, "one")
    try:
        key(qapp, desktop, Qt.Key.Key_Return)
        pump(qapp, lambda: called)
        assert called == [False]
        run(one(desktop, "Sidebar"), "window.go('settings')")
        settle(qapp)
        assert desktop.window.property("place") == "settings"
    finally:
        release.set()
    settle(qapp)


# a message on its way
def test_a_second_enter_before_the_window_heard_back_sends_nothing_and_loses_nothing(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    told = []
    desktop.chat.said.connect(told.append)
    type_in(qapp, desktop, "first")
    QTest.keyClick(desktop.window, Qt.Key.Key_Return)  # no events are run between the two
    assert desktop.chat.state["busy"]
    field(desktop).setProperty("text", "second")
    QTest.keyClick(desktop.window, Qt.Key.Key_Return)
    pump(qapp, lambda: engines[0].sent == [["first"]])
    settle(qapp)
    assert engines[0].sent == [["first"]] and field(desktop).property("text") == "second" and told == [] and warnings == []


@pytest.mark.parametrize("error, reason", [(ValueError("Claude is still answering."), "Claude is still answering."),
                                           (OSError("x"), "That did not work. The details are in the log.")], ids=["reason", "failure"])
def test_a_message_the_hub_did_not_take_comes_back_into_the_field(qapp, start, engines, warnings, error, reason):
    desktop = start()
    open_chat(qapp, desktop)
    told, release = [], threading.Event()
    desktop.chat.said.connect(told.append)

    def refuse(text):
        release.wait(8)
        raise error

    desktop.hub.chat.send = refuse
    type_in(qapp, desktop, "first")
    key(qapp, desktop, Qt.Key.Key_Return)
    assert field(desktop).property("text") == ""
    type_in(qapp, desktop, "typed since")
    release.set()
    pump(qapp, lambda: told)
    settle(qapp, 0.2)
    assert told == [reason] and field(desktop).property("text") == "first\ntyped since"
    assert not desktop.chat.state["busy"] and warnings == []


# looking at the chat
class Scripted:
    """The chat as ChatList reads it."""

    on_change = None
    failing = False

    def __init__(self):
        self.rows = []

    def state(self):
        return {"offered": True, "on": True, "installed": True, "busy": False, "writing": False}

    def messages(self):
        if self.failing:
            raise OSError("not now")
        return list(self.rows)


def test_a_failed_look_at_the_chat_is_tried_again_after_a_second(qapp):
    chat, background = Scripted(), Manual()
    shown = ChatList(chat, background)
    chat.rows, chat.failing = [Message("you", "hello")], True
    chat.on_change()
    pump(qapp, lambda: background.jobs)
    failed = time.monotonic()
    background.finish()
    chat.failing = False
    pump(qapp, lambda: background.jobs, 5)  # nothing else changed in the chat
    assert time.monotonic() - failed > 0.8
    background.finish()
    assert shown.count == 1


def test_a_change_while_the_chat_is_being_looked_at_is_looked_at_too(qapp):
    chat, background = Scripted(), Manual()
    shown = ChatList(chat, background)
    chat.on_change()
    pump(qapp, lambda: background.jobs)
    work, then, failed = background.jobs.pop()
    found = work()  # read before the change
    chat.rows = [Message("you", "hello")]
    chat.on_change()
    settle(qapp, 0.2)
    then(found)
    pump(qapp, lambda: background.jobs)
    background.finish()
    assert shown.count == 1


# scrolling
def long_thread(qapp, desktop, engines):
    open_chat(qapp, desktop)
    send(qapp, desktop, engines, "one")
    claude(qapp, engines[0], says("\n".join(["line"] * 200)))
    list_ = thread(desktop)
    assert list_.property("atYEnd")
    return list_


def more(qapp, engines):
    claude(qapp, engines[0], lambda engine: engine.says("\n" + "\n".join(["more"] * 20), new=False))


def wheel(qapp, desktop, item, notches):
    point = item.mapToScene(QPointF(item.width() / 2, item.height() / 2))
    for _ in range(abs(notches)):
        event = QWheelEvent(point, point, QPoint(), QPoint(0, 120 if notches > 0 else -120), Qt.MouseButton.NoButton, NONE,
                            Qt.ScrollPhase.NoScrollPhase, False)
        event.setTimestamp(int(time.monotonic() * 1000))  # the list reads the speed of the wheel from it
        qapp.sendEvent(desktop.window, event)
        settle(qapp, 0.02)
    settle(qapp, 1.0)


def test_the_wheel_stops_the_following_until_it_is_back_at_the_end(qapp, start, engines, warnings):
    desktop = start()
    list_ = long_thread(qapp, desktop, engines)
    wheel(qapp, desktop, list_, 3)
    assert not list_.property("atYEnd") and not list_.property("follow")
    at = list_.property("contentY")
    more(qapp, engines)
    assert not list_.property("atYEnd") and list_.property("contentY") == pytest.approx(at)
    wheel(qapp, desktop, list_, -40)
    assert list_.property("follow")
    more(qapp, engines)
    assert list_.property("atYEnd") and warnings == []


def test_dragging_the_scroll_bar_stops_the_following_until_it_is_back_at_the_end(qapp, start, engines, warnings):
    desktop = start()
    list_ = long_thread(qapp, desktop, engines)

    def drag(to_end):
        [bar] = [item for item in list_.childItems() if "Scroll" in item.metaObject().className()]
        x, size, position = bar.width() / 2, bar.property("size"), bar.property("position")
        begin = bar.mapToScene(QPointF(x, (position + size / 2) * bar.height())).toPoint()
        end = bar.mapToScene(QPointF(x, bar.height() - 1 if to_end else 1)).toPoint()
        QTest.mousePress(desktop.window, Qt.MouseButton.LeftButton, NONE, begin)
        for step in range(1, 6):
            QTest.mouseMove(desktop.window, begin + (end - begin) * (step / 5))
            settle(qapp, 0.03)
        QTest.mouseRelease(desktop.window, Qt.MouseButton.LeftButton, NONE, end)
        settle(qapp)

    drag(to_end=False)
    assert not list_.property("atYEnd") and not list_.property("follow")
    more(qapp, engines)
    assert not list_.property("atYEnd")
    drag(to_end=True)
    assert list_.property("follow")
    more(qapp, engines)
    assert list_.property("atYEnd") and warnings == []


# where the keys go
def test_a_post_with_pictures_opened_while_the_user_types_leaves_the_keys_in_the_chat(qapp, start, engines, filled, library, archive, warnings):
    made = post(library, archive, "777001", 2)
    desktop = start(count=4)
    open_chat(qapp, desktop)
    from_web_thread(lambda: desktop.hub.agents.play(WHO, made))
    player = one(desktop, "Player")
    pump(qapp, lambda: player.isVisible())
    settle(qapp, 0.5)
    assert player.property("still") and field(desktop).property("activeFocus") and warnings == []


def test_something_saved_since_the_list_was_read_opens_without_taking_the_keys(qapp, start, engines, filled, library, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    library.add_item("facebook", "88888", "https://www.facebook.com/watch/?v=88888", "New", True)
    [saved] = [row["id"] for row in library.items("queued") if row["site_id"] == "88888"]
    library.finish(saved, title="New", creator="", file_path=library.item(filled[0])["file_path"], size=1, duration=2, sha256="88888")
    assert desktop.lists["videos"].indexOf(saved) == -1
    from_web_thread(lambda: desktop.hub.agents.play(WHO, saved))
    player = one(desktop, "Player")
    pump(qapp, lambda: player.isVisible())
    settle(qapp, 0.8)
    assert player.property("itemId") == saved and field(desktop).property("activeFocus") and warnings == []


@pytest.mark.parametrize("playing", [False, True], ids=["library", "player"])
def test_closing_the_chat_gives_the_keys_to_what_is_in_sight(qapp, start, engines, filled, warnings, playing):
    desktop = start()
    open_chat(qapp, desktop)
    player = one(desktop, "Player")
    if playing:
        from_web_thread(lambda: desktop.hub.agents.play(WHO, filled[0]))
        pump(qapp, lambda: player.isVisible())
        settle(qapp, 0.8)
    assert field(desktop).property("activeFocus")
    key(qapp, desktop, Qt.Key.Key_Escape)
    assert not panel(desktop).isVisible()
    focus = desktop.window.activeFocusItem()
    assert focus is not None
    if playing:
        assert player.property("activeFocus")
    else:
        while focus is not None and "GridView" not in focus.metaObject().className():
            focus = focus.parentItem()
        assert focus is not None and focus.isVisible()
    assert warnings == []


# the question card
def question(qapp, desktop, title, done):
    from_web_thread(lambda: desktop.hub.agents._ask(WHO, title, ["x"], lambda: done.append(title) or "Done."))
    card = one(desktop, "ApprovalCard")
    pump(qapp, lambda: card.isVisible() and card.property("ready"))
    return card


def test_a_card_that_moves_must_settle_again(qapp, start, engines, warnings):
    desktop = start()
    card = question(qapp, desktop, "Skip 1 item", [])
    before = card.x()
    key(qapp, desktop, Qt.Key.Key_J, CTRL)
    assert card.x() != before and not card.property("ready")
    pump(qapp, lambda: card.property("ready"))
    assert warnings == []


def test_one_more_space_after_an_answer_does_not_answer_the_next_question(qapp, start, engines, warnings):
    desktop = start()
    done = []
    card = question(qapp, desktop, "First", done)
    from_web_thread(lambda: desktop.hub.agents._ask(WHO, "Second", ["x"], lambda: done.append("Second") or "Done."))
    [allow] = buttons(card, "Allow")
    allow.forceActiveFocus()
    key(qapp, desktop, Qt.Key.Key_Space)
    pump(qapp, lambda: done == ["First"] and card.property("asked") == desktop.hub.agents.requests.waiting()[0]["id"])
    pump(qapp, lambda: card.property("ready"))
    key(qapp, desktop, Qt.Key.Key_Space)
    settle(qapp)
    assert done == ["First"] and len(desktop.hub.agents.requests.waiting()) == 1 and warnings == []


def test_the_card_stays_in_the_corner_beside_a_chat_that_is_not_turned_on(qapp, start, engines, warnings):
    desktop = start(on=False)
    open_chat(qapp, desktop)
    card = question(qapp, desktop, "Skip 1 item", [])
    assert card.width() == 400 and warnings == []


def test_in_full_screen_the_card_leaves_the_hidden_chat(qapp, start, engines, filled, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    run(one(desktop, "Sidebar"), f"window.play({filled[0]})")
    pump(qapp, lambda: one(desktop, "Player").isVisible())
    settle(qapp, 0.8)
    card = question(qapp, desktop, "Skip 1 item", [])
    assert card.width() < 400
    run(one(desktop, "Sidebar"), "window.setFull(true)")
    settle(qapp, 0.5)
    assert card.width() == 400
    run(one(desktop, "Sidebar"), "window.setFull(false)")
    settle(qapp, 0.5)
    assert card.width() < 400 and warnings == []


# Gemini beside Claude
def named(root, name):
    """The button with this accessible name."""
    [found] = [item for item in walk(root) if item.metaObject().className().startswith(("Press", "IconButton", "T.AbstractButton", "QQuickAbstractButton", "Chat", "AbstractButton"))
               and item.isVisible() and run(item, "Accessible.name") == name]
    return found


def choices(desktop):
    return [item for item in items(desktop.window.contentItem(), "Choice") if item.isVisible()]


def pick(qapp, desktop, text):
    """The name at the top of the chat, and one line of its menu."""
    name = desktop.chat.state["name"]
    click(qapp, desktop, named(panel(desktop), f"Talking to {name}. Choose another agent"))
    pump(qapp, lambda: choices(desktop))
    settle(qapp)
    [line] = [item for item in choices(desktop) if item.property("text") == text]
    click(qapp, desktop, line)


def to_gemini(qapp, desktop):
    pick(qapp, desktop, "Gemini, not turned on")
    pump(qapp, lambda: desktop.chat.state["agent"] == "gemini")
    settle(qapp)


def test_the_name_at_the_top_offers_both_agents_and_says_which_is_not_on(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    click(qapp, desktop, named(panel(desktop), "Talking to Claude. Choose another agent"))
    pump(qapp, lambda: choices(desktop))
    assert [(item.property("text"), item.property("checked")) for item in choices(desktop)] == [
        ("Claude", True), ("Gemini, not turned on", False)]
    assert warnings == []


def test_choosing_gemini_asks_for_its_own_consent_and_starts_nothing(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    send(qapp, desktop, engines, "for Claude")
    claude(qapp, engines[0], ends)
    to_gemini(qapp, desktop)
    pump(qapp, lambda: engines[0].closed and desktop.chat.count == 0)
    settle(qapp)
    shown = words(panel(desktop))
    assert "Talk to Gemini about your library" in shown and buttons(panel(desktop), "Turn on")
    assert any("goes to Google" in text and "switch off Enable Telemetry" in text for text in shown)
    assert any("Antigravity (agy)" in text and "Google plan" in text for text in shown)
    assert not any("Anthropic" in text or "Claude Code" in text for text in shown)
    assert not field(desktop).isVisible() and len(engines) == 1 and desktop.hub.library.get("gemini_chat") != "1"
    assert warnings == []


def test_turned_on_gemini_is_the_name_everywhere_in_the_chat(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    to_gemini(qapp, desktop)
    click(qapp, desktop, buttons(panel(desktop), "Turn on")[0])
    pump(qapp, lambda: field(desktop).isVisible() and len(engines) == 2)
    assert desktop.hub.library.get("gemini_chat") == "1" and desktop.hub.library.get("claude_chat") == "1"
    assert buttons(one(desktop, "Sidebar"), "Ask Gemini") and not buttons(one(desktop, "Sidebar"), "Ask Claude")
    assert "Ask Gemini" in words(panel(desktop)) and run(field(desktop), "Accessible.name") == "Message to Gemini"
    send(qapp, desktop, engines, "Hello")
    assert "Gemini is working…" in words(panel(desktop))
    claude(qapp, engines[1], says("Hi"))
    edits = [item for item in walk(panel(desktop)) if "TextEdit" in item.metaObject().className()]
    assert sorted(run(item, "Accessible.name") for item in edits) == ["Gemini: Hi", "You: Hello"]
    assert warnings == []


def test_choosing_the_other_agent_again_goes_back_without_asking(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    to_gemini(qapp, desktop)
    pick(qapp, desktop, "Claude")
    pump(qapp, lambda: desktop.chat.state["agent"] == "claude" and field(desktop).isVisible())
    pump(qapp, lambda: field(desktop).property("activeFocus"))
    assert not buttons(panel(desktop), "Turn on") and warnings == []


def test_without_antigravity_the_chat_says_how_to_get_it(qapp, start, engines, library, warnings):
    library.set("chat_agent", "gemini")
    desktop = start(installed=False)
    open_chat(qapp, desktop)
    pump(qapp, lambda: buttons(panel(desktop), "How to install it"))
    assert "Google's Antigravity (agy) is not on this PC. Install it, sign in there, and try again." in words(panel(desktop))
    assert not buttons(panel(desktop), "Turn on") and engines == [] and warnings == []


@pytest.mark.parametrize("key_, name, other", [("gemini", "Gemini", "claude"), ("claude", "Claude", "gemini")])
def test_the_settings_turn_each_agent_off_apart(qapp, start, engines, library, key_, name, other, warnings):
    library.set("gemini_chat", "1")
    desktop = start()
    open_chat(qapp, desktop)
    run(one(desktop, "Sidebar"), "window.go('settings')")
    settle(qapp)
    settings = one(desktop, "Preferences")
    for each in ("Claude", "Gemini"):
        assert f"{each} in this window (Ctrl+J), turned on" in words(settings)
    off = named(settings, f"Turn off {name}")
    run(off, "clicked()")
    pump(qapp, lambda: desktop.hub.library.get(f"{key_}_chat") == "0")
    pump(qapp, lambda: f"{name} in this window (Ctrl+J), turned on" not in words(settings))
    assert desktop.hub.library.get(f"{other}_chat") == "1"
    assert any("in this window (Ctrl+J), turned on" in text for text in words(settings))
    assert engines[0].closed is (key_ == "claude") and warnings == []


def test_a_turn_on_for_claude_that_comes_late_does_not_turn_on_gemini(qapp, start, engines, warnings):
    desktop = start()
    open_chat(qapp, desktop)
    to_gemini(qapp, desktop)
    desktop.chat.turnOn("claude")  # the click under Claude's terms, arriving after the choice
    settle(qapp, 1)
    assert desktop.hub.library.get("gemini_chat") != "1" and buttons(panel(desktop), "Turn on")
    assert len(engines) == 1 and warnings == []
