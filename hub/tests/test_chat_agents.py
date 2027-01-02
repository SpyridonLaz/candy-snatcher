"""The chat with more than one agent (agent/chat.py): choosing, consent for each, names; what Gemini needs from our tools."""

import asyncio
import json
import logging
import sys
import threading
import types
from dataclasses import replace

import pytest

from candy_hub import __main__ as app
from candy_hub import config
from candy_hub.agent import chat as module
from candy_hub.agent import claude, gemini, mcp, program
from candy_hub.agent.chat import Chat
from agent_helpers import make_hub
from chat_helpers import Bearer, Engines, wait
from conftest import guard_agents
from helpers import finish
from voice_helpers import Rig

pytestmark = pytest.mark.usefixtures("free_space")


@pytest.fixture
def hub(library, monkeypatch):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    return make_hub(library)


@pytest.fixture
def engines():
    return Engines()


@pytest.fixture
def chat(hub, engines):
    hub.chat = Chat(hub, start=engines, find=lambda: "the-program")
    hub.chat.turn_on()
    return hub.chat


def said(chat):
    return [(one.who, one.text) for one in chat.messages()]


def answered(chat, engines, text="hello", words="Hi."):
    chat.send(text)
    engines[-1].says(words)
    engines[-1].on_end("")


def on(chat):
    return {one["key"]: one["on"] for one in chat.state()["agents"]}


# choosing
def test_claude_is_the_agent_until_another_is_chosen(hub):
    state = Chat(hub).state()
    assert (state["agent"], state["name"], state["program"]) == ("claude", "Claude", "Claude Code")
    assert [(one["key"], one["name"]) for one in state["agents"]] == [("claude", "Claude"), ("gemini", "Gemini")]


def test_choosing_another_agent_begins_a_new_chat_without_the_old_program(chat, engines, hub):
    answered(chat, engines)
    changes, heard = [], []
    chat.on_change = lambda: changes.append(chat.state()["agent"])
    chat.listener = lambda what, *args: heard.append(what)
    chat.choose("gemini")
    state = chat.state()
    assert (state["agent"], state["name"], state["program"]) == ("gemini", "Gemini", "Google's Antigravity (agy)")
    assert said(chat) == [] and engines[0].closed and hub.access.agent_of(Bearer(engines[0].key)) is None
    assert heard == ["new"] and changes and set(changes) == {"gemini"}


def test_the_old_agent_has_no_say_in_the_new_chat(chat, engines):
    chat.send("hello")
    chat.choose("gemini")
    engines[0].says("Late words")
    engines[0].on_end("late problem")
    assert said(chat) == [] and not chat.state()["busy"]


def test_the_choice_is_remembered(chat, hub):
    chat.choose("gemini")
    assert Chat(hub).state()["agent"] == "gemini"


@pytest.mark.parametrize("key", ["claude", "codex", ""])
def test_choosing_the_same_or_an_unknown_agent_changes_nothing(chat, engines, key):
    answered(chat, engines)
    chat.choose(key)
    assert chat.state()["agent"] == "claude" and said(chat) == [("you", "hello"), ("agent", "Hi.")] and not engines[0].closed


def test_an_unknown_remembered_agent_means_claude(hub):
    hub.library.set("chat_agent", "codex")
    assert Chat(hub).state()["agent"] == "claude"


def test_each_agent_is_found_and_started_in_its_own_way(hub, monkeypatch):
    started = {"claude": Engines(), "gemini": Engines()}
    for key, engines in started.items():
        monkeypatch.setitem(module.KINDS, key, replace(module.KINDS[key], find=lambda key=key: f"{key}.exe", start=engines))
        hub.library.set(f"{key}_chat", "1")
    chat = Chat(hub)
    chat.warm()
    chat.choose("gemini")
    assert [one.program for one in started["claude"]] == ["claude.exe"] and [one.program for one in started["gemini"]] == ["gemini.exe"]


def test_each_agent_has_its_own_program_to_start_and_find():
    assert (module.KINDS["claude"].find, module.KINDS["claude"].start) == (claude.find, claude.Claude)
    assert (module.KINDS["gemini"].find, module.KINDS["gemini"].start) == (gemini.find, gemini.Gemini)


# turned on, each apart
def test_the_other_agent_is_not_turned_on_with_it_and_gets_nothing(chat, engines):
    chat.choose("gemini")
    assert chat.state()["on"] is False and on(chat) == {"claude": True, "gemini": False} and len(engines) == 1
    with pytest.raises(ValueError, match="turned off"):
        chat.send("hello")
    chat.warm()
    assert len(engines) == 1


def test_choosing_an_agent_that_is_on_starts_it(chat, engines, hub):
    chat.choose("gemini")
    chat.turn_on()
    chat.choose("claude")
    chat.choose("gemini")
    assert on(chat) == {"claude": True, "gemini": True} and len(engines) == 4 and not engines[-1].closed
    assert [one.closed for one in engines[:-1]] == [True, True, True]


def test_a_chat_turned_on_before_there_were_two_agents_stays_on(hub):
    hub.library.set("claude_chat", "1")
    assert Chat(hub).state()["on"] is True


def test_the_key_names_the_agent_and_says_how_long_answers_may_be(chat, engines, hub):
    who = hub.access.agent_of(Bearer(engines[0].key))
    assert (who["name"], who["room"]) == ("Claude", 0)
    chat.choose("gemini")
    chat.turn_on()
    who = hub.access.agent_of(Bearer(engines[1].key))
    assert (who["name"], who["room"]) == ("Gemini", gemini.ROOM)


def test_turning_off_the_agent_that_is_not_in_the_chat_leaves_the_chat_alone(chat, engines):
    chat.choose("gemini")
    chat.turn_on()
    answered(chat, engines)
    changes = []
    chat.on_change = lambda: changes.append(1)
    chat.turn_off("claude")
    assert on(chat) == {"claude": False, "gemini": True} and changes
    assert said(chat) == [("you", "hello"), ("agent", "Hi.")] and not engines[-1].closed


@pytest.mark.parametrize("key", ["", "gemini"])
def test_turning_off_the_agent_of_the_chat_ends_it(chat, engines, key):
    chat.choose("gemini")
    chat.turn_on()
    answered(chat, engines)
    chat.turn_off(key)
    assert on(chat) == {"claude": True, "gemini": False} and said(chat) == [] and engines[-1].closed


# the agent's name in what the user reads
@pytest.fixture
def with_gemini(chat):
    chat.choose("gemini")
    chat.turn_on()
    return chat


def test_a_second_message_is_refused_with_the_agents_name(with_gemini):
    with_gemini.send("hello")
    with pytest.raises(ValueError, match="Gemini is still answering."):
        with_gemini.send("again")


def test_a_program_that_ends_by_itself_is_said_with_its_name(with_gemini, engines):
    with_gemini.send("hello")
    engines[-1].on_gone("")
    assert said(with_gemini)[-1] == ("problem", gemini.ENDED)
    with_gemini.send("again")
    assert said(with_gemini)[-1] == ("you", "again") and len(engines) == 3


def test_a_new_start_is_said_with_the_agents_name(with_gemini, engines):
    answered(with_gemini, engines)
    engines[-1].on_gone("")
    with_gemini.send("again")
    assert ("did", "Gemini was started again. It does not know what was said above.") in said(with_gemini)


def test_a_program_that_is_not_there_is_named(hub, engines):
    chat = Chat(hub, start=engines, find=lambda: None)
    chat.choose("gemini")
    chat.turn_on()
    chat.send("hello")
    assert said(chat)[-1] == ("problem", "Google's Antigravity (agy) is not on this PC. Install it and sign in, then try again.")
    assert chat.state()["installed"] is False and engines == [] and hub.agents.listeners == {}


def test_a_program_that_can_not_be_started_is_named(hub):
    def start(*args):
        raise OSError("no")

    chat = Chat(hub, start=start, find=lambda: "the-program")
    chat.choose("gemini")
    chat.turn_on()
    chat.send("hello")
    assert said(chat)[-1] == ("problem", "Google's Antigravity (agy) could not be started. The details are in the log.")
    assert hub.agents.listeners == {}


def test_closing_waits_for_the_program_without_holding_the_chat(chat, engines):
    seen = []

    def gone():  # what the program's thread does while it ends
        other = threading.Thread(target=lambda: seen.append(chat.state()["busy"]), daemon=True)
        other.start()
        other.join(5)
        seen.append(other.is_alive())

    engines[0].gone = gone
    chat.close()
    assert engines[0].closed and seen == [False, False]


# a conversation by voice while the agent is changed
@pytest.fixture
def talking(chat):
    rig = Rig(chat)
    yield rig
    rig.close()


def test_a_conversation_ends_when_the_chosen_agent_is_not_turned_on(chat, talking):
    chat.choose("gemini")
    wait(lambda: talking.ended)
    assert talking.ended == [""]


def test_a_conversation_goes_on_with_another_agent_that_is_turned_on(chat, talking, engines):
    chat.choose("gemini")  # turned on once, then back
    wait(lambda: talking.ended)
    chat.turn_on()
    rig = Rig(chat)
    try:
        chat.choose("claude")
        rig.settle()
        assert rig.ended == []
        rig.user("find the pasta")
        wait(lambda: engines[-1].sent)
        assert engines[-1].sent[0][-1] == "find the pasta"
    finally:
        rig.close()


# the start of the app
def test_the_app_removes_what_a_crash_left_of_gemini_when_it_starts(monkeypatch):
    cleaned = threading.Event()

    class Server:
        def __init__(self, *args, **kwargs):
            self.started, self.should_exit = True, False

        def run(self, *args, **kwargs):
            pass

    class Stop(Exception):
        pass

    def library(*args):
        raise Stop

    monkeypatch.setattr(sys, "argv", ["candy-snatcher", "--headless"])
    monkeypatch.setattr(app, "claim_port", lambda: object())
    monkeypatch.setattr(app, "RotatingFileHandler", lambda *args, **kwargs: logging.NullHandler())
    monkeypatch.setattr(app.logging, "basicConfig", lambda **kwargs: None)
    monkeypatch.setattr(app.uvicorn, "Server", Server)
    monkeypatch.setattr(app, "Library", library)  # the start goes no further than this
    monkeypatch.setattr(app.gemini, "clean", cleaned.set)
    with pytest.raises(Stop):
        app.main()
    assert cleaned.wait(5)


def test_a_second_start_of_the_app_leaves_the_running_chats_folder(monkeypatch):
    cleaned = []
    monkeypatch.setattr(sys, "argv", ["candy-snatcher", "--headless"])
    monkeypatch.setattr(app, "claim_port", lambda: None)
    monkeypatch.setattr(app.gemini, "clean", lambda: cleaned.append(1))
    try:
        app.main()
    except SystemExit:
        pass
    assert cleaned == []


# what Gemini needs from our tools
def test_every_tool_is_described_in_one_line_with_its_arguments():
    tools = asyncio.run(mcp._server(None).list_tools())
    lines = mcp.described().splitlines()
    assert [line.split(" ", 2)[1] for line in lines] == [tool.name for tool in tools]
    for tool, line in zip(tools, lines):
        needed = tool.input_schema.get("required", [])
        for name in tool.input_schema.get("properties", {}):
            assert (f'"{name}": ' if name in needed else f'"{name}"?: ') in line, line
    assert any("newest|oldest" in line for line in lines) and any("[number]" in line for line in lines)


def who(room=0):
    return {"id": -1, "name": "Gemini", "links": set(), "room": room}


def size(entries):
    return sum(len(json.dumps(one, ensure_ascii=False).encode()) + 1 for one in entries)


@pytest.fixture
def many_saved(library, archive):
    return [finish(library, str(10000 + n), title=f"Ünï καραμέλα {n} " + "ü" * 150) for n in range(60)]


def pages(hub, asker):
    found, start = [], 0
    while start is not None:
        page = hub.agents.search(asker, "", "", "all", "newest", start)
        found.append(page)
        start = page.get("next_start")
    return found


def test_answers_for_gemini_stay_small_and_the_pages_join_up_exactly(hub, many_saved):
    found = pages(hub, who(gemini.ROOM))
    assert len(found) > 2 and all(size(page["items"]) <= gemini.ROOM for page in found)
    assert sorted(one["id"] for page in found for one in page["items"]) == sorted(many_saved)
    assert all(page["total"] == 60 for page in found)


def test_an_answer_holds_at_least_one_item_however_little_room_there_is(hub, many_saved):
    page = hub.agents.search(who(1), "", "", "all", "newest", 0)
    assert len(page["items"]) == 1 and page["next_start"] == 1


def test_an_agent_without_a_limit_gets_full_pages(hub, many_saved):
    assert [len(page["items"]) for page in pages(hub, who())] == [50, 10]


@pytest.fixture
def many_lists(library, many_saved):
    return [library.make_list(f"Κατάλογος {n} " + "ü" * 40, many_saved[:1]) for n in range(80)]


def test_the_overview_for_gemini_reaches_every_list_part_by_part(hub, many_lists):
    found, start, parts = [], 0, 0
    while start is not None:
        seen = hub.agents.overview(who(gemini.ROOM), start)
        assert len(json.dumps(seen, ensure_ascii=False).encode()) <= gemini.ROOM
        found += [one["id"] for one in seen["lists"]]
        start, parts = seen.get("lists_next_start"), parts + 1
    assert parts > 1 and sorted(found) == sorted(many_lists)


@pytest.mark.parametrize("start, count", [(-5, 80), (79, 1), (80, 0), (10**30, 0)])
def test_the_overview_goes_on_with_the_lists_from_where_asked(hub, many_lists, start, count):
    seen = hub.agents.overview(who(), start)
    assert len(seen["lists"]) == count and "lists_next_start" not in seen


def test_the_overview_without_a_limit_has_every_list(hub, many_lists):
    seen = hub.agents.overview(who())
    assert len(seen["lists"]) == 80 and "lists_next_start" not in seen


def test_the_lists_of_one_item_are_cut_for_gemini(hub, many_saved, many_lists):
    entry = hub.agents.details(who(gemini.ROOM), many_saved[0], False)
    assert 0 < len(entry["lists"]) < 80 and size(entry["lists"]) <= 0.4 * gemini.ROOM


# the guard of the tests themselves (conftest.py)
@pytest.fixture
def guard(monkeypatch):
    """A second guard around the autouse one, so that what it catches here does not fail the test."""
    started = []

    class Popen:
        def __init__(self, command, *args, **more):
            started.append(command[0])

    monkeypatch.setattr(program, "subprocess", types.SimpleNamespace(**{**vars(program.subprocess), "Popen": Popen}))
    watching = guard_agents(monkeypatch)
    next(watching)

    def caught() -> bool:
        try:
            next(watching)
        except StopIteration:
            return False
        except AssertionError:
            return True

    return started, caught


@pytest.mark.parametrize("path", [r"C:\Users\me\.local\bin\claude.exe", r"C:\npm\CLAUDE.CMD", r"C:\agy\bin\agy.exe", "agy"])
@pytest.mark.parametrize("variable", [False, True])
def test_the_guard_catches_a_real_agent_also_when_the_stand_in_variable_is_set(guard, monkeypatch, tmp_path, path, variable):
    started, caught = guard
    if variable:
        monkeypatch.setenv("CANDY_STANDIN", str(tmp_path))
    with pytest.raises(OSError):
        program.subprocess.Popen([path])
    assert started == [] and caught()


@pytest.mark.parametrize("name", ["claude.cmd", "agy.cmd"])
def test_the_guard_lets_a_stand_in_through(guard, monkeypatch, tmp_path, name):
    started, caught = guard
    monkeypatch.setenv("CANDY_STANDIN", str(tmp_path))
    program.subprocess.Popen([str(tmp_path / name)])
    assert started == [str(tmp_path / name)] and not caught()


@pytest.mark.parametrize("key", ["claude", "gemini"])
def test_the_guard_still_fails_the_test_when_the_chat_swallows_the_error(guard, hub, key, tmp_path):
    started, caught = guard
    chat = Chat(hub, find=lambda: rf"C:\real\{ {'claude': 'claude', 'gemini': 'agy'}[key] }.exe")
    chat.choose(key)
    chat.turn_on()
    chat.send("hello")
    assert "could not be started" in said(chat)[-1][1]
    assert started == [] and caught()


def test_turning_on_the_agent_whose_terms_were_seen_does_nothing_when_the_chat_is_with_another(chat, hub, engines):
    chat.choose("gemini")
    before = len(engines)
    chat.turn_on("claude")
    assert hub.library.get("gemini_chat") != "1" and len(engines) == before
    chat.turn_on("gemini")
    assert hub.library.get("gemini_chat") == "1" and len(engines) == before + 1


@pytest.mark.parametrize("end", [lambda chat: chat.new(), lambda chat: chat.choose("gemini"), lambda chat: chat.turn_off()],
                         ids=["new chat", "another agent", "turned off"])
def test_closing_also_waits_for_a_program_that_was_ended_just_before(chat, engines, end):
    chat.turn_on()
    end(chat)
    assert engines[0].closed and not engines[0].waited
    chat.close()
    assert engines[0].waited


def test_nothing_is_started_once_the_app_ends(chat, engines):
    chat.turn_on()
    chat.close()
    chat.warm()
    chat.turn_on()
    with pytest.raises(ValueError, match="turned off"):
        chat.send("hello")
    assert len(engines) == 1
