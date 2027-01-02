"""What the chat (agent/chat.py) does for a spoken conversation, with a program that only notes."""

import logging
import sys

import pytest

from candy_hub import __main__ as app
from candy_hub import config
from candy_hub.agent import chat as module
from candy_hub.agent.chat import SPOKEN, WRITTEN, Chat
from agent_helpers import make_hub
from candy_hub.voice import talk as talk_module
from candy_hub.voice.calls import Calls
from chat_helpers import Bearer, Engines, wait
from helpers import FakeDownload, make_worker
from voice_helpers import QUIET, Rig

pytestmark = pytest.mark.usefixtures("free_space")
A = "https://www.facebook.com/watch/?v=111"


@pytest.fixture
def hub(library, monkeypatch):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    return make_hub(library)


@pytest.fixture
def engines():
    return Engines()


@pytest.fixture
def chat(hub, engines):
    hub.chat = Chat(hub, start=engines, find=lambda: "claude")
    hub.chat.turn_on()
    return hub.chat


@pytest.fixture
def heard(chat):
    told = []
    chat.listener = lambda *args: told.append(args)
    return told


def say(chat, engines, text, **how):
    """Sends and lets Claude finish; gives what the program got."""
    chat.send(text, **how)
    engine = engines[-1]
    engine.on_end("")
    return engine.sent[-1]


def aside(text):
    return f"(From the app, not from the user: {text})"


def test_claude_is_told_once_that_the_user_talks(chat, engines):
    chat.speak(True)
    assert say(chat, engines, "hello", spoken=True) == [aside(SPOKEN), "hello"]
    assert say(chat, engines, "again", spoken=True) == ["again"]


def test_claude_is_told_once_that_the_user_types_again(chat, engines):
    chat.speak(True)
    say(chat, engines, "hello", spoken=True)
    chat.speak(False)
    assert say(chat, engines, "typed") == [aside(WRITTEN), "typed"]
    assert say(chat, engines, "more") == ["more"]


def test_a_conversation_without_words_tells_claude_nothing(chat, engines):
    chat.speak(True)
    chat.speak(False)
    assert say(chat, engines, "typed") == ["typed"]


def test_a_restarted_claude_is_told_again(chat, engines):
    chat.speak(True)
    say(chat, engines, "hello", spoken=True)
    engines[-1].on_gone("")
    assert say(chat, engines, "again", spoken=True) == [aside(SPOKEN), "again"]
    assert len(engines) == 2


def test_the_note_goes_to_claude_and_not_into_the_chat(chat, engines):
    assert say(chat, engines, "the dogs", spoken=True, note="The user interrupted.") == [aside("The user interrupted."), "the dogs"]
    assert [(one.who, one.text) for one in chat.messages()] == [("you", "the dogs")]
    assert say(chat, engines, "next", spoken=True) == ["next"]


def test_a_link_that_was_only_spoken_does_not_count_as_typed(hub, chat, engines):
    chat.send(f"get {A}", spoken=True)
    assert hub.access.agent_of(Bearer(engines[0].key))["links"] == set()
    assert hub.agents.add_links(hub.access.agent_of(Bearer(engines[0].key)), [A])["state"] == "waiting"


def test_the_listener_hears_the_message_the_words_and_the_end(chat, engines, heard):
    chat.send("hello")
    engines[0].says("Hi ", "there.")
    engines[0].on_end("A problem.")
    assert heard == [("sent",), ("words", "Hi ", True), ("words", "there.", False), ("ended", "A problem.")]


def test_the_listener_hears_a_stop_even_when_claude_is_done(chat, heard):
    chat.stop()
    assert heard == [("hush",)]


@pytest.mark.parametrize("how", ["new", "turn_off"])
def test_the_listener_hears_that_the_chat_was_emptied(chat, heard, how):
    getattr(chat, how)()
    assert heard == [("new",)]


def test_a_program_that_goes_away_ends_the_answer_for_the_listener(chat, engines, heard):
    chat.send("hello")
    engines[0].on_gone("")
    assert heard[-1][0] == "ended" and heard[-1][1] == module.claude.ENDED


@pytest.mark.parametrize("text", ["", "   "])
def test_nothing_said_is_not_sent(chat, engines, heard, text):
    chat.send(text, spoken=True, note="x")
    assert heard == [] and chat.messages() == []


# the end of the app
def test_the_voice_conversation_closes_before_the_chat_even_when_it_fails(monkeypatch, caplog):
    steps = []

    class Server:
        def __init__(self, settings):
            self.should_exit = False

        def run(self, sockets):
            pass

    def worker(library):
        made = make_worker(library, FakeDownload())
        made.start = lambda: None
        made.stop = lambda: True
        return made

    def voice_close(self):
        steps.append("voice")
        raise RuntimeError("the microphone will not close")

    monkeypatch.setattr(sys, "argv", ["candy-snatcher", "--headless"])
    monkeypatch.setattr(app, "claim_port", lambda: object())
    monkeypatch.setattr(app, "RotatingFileHandler", lambda *args, **kwargs: logging.NullHandler())
    monkeypatch.setattr(app.logging, "basicConfig", lambda **kwargs: None)
    monkeypatch.setattr(app.logging, "shutdown", lambda: None)
    monkeypatch.setattr(app.os, "_exit", lambda code: steps.append(f"exit {code}"))
    monkeypatch.setattr(app.uvicorn, "Server", Server)
    monkeypatch.setattr(app, "Worker", worker)
    monkeypatch.setattr(Calls, "close", voice_close)
    monkeypatch.setattr(Chat, "close", lambda self: steps.append("chat"))
    app.main()
    assert steps == ["voice", "chat", "exit 0"]
    assert "did not end as it should" in caplog.text


# a Claude that can't be started, in a conversation
def test_a_claude_that_cannot_start_is_said_aloud_and_silence_ends_the_conversation(hub, monkeypatch):
    def broken(*args, **kwargs):
        raise OSError("no such program")

    monkeypatch.setattr(talk_module, "IDLE", 2)
    hub.chat = Chat(hub, start=broken, find=lambda: "claude")
    hub.chat.turn_on()
    rig = Rig(hub.chat)
    try:
        rig.user("Show me the dogs")
        problem = "Claude Code could not be started. The details are in the log."
        assert " ".join(rig.texts()) == problem
        rig.play(5)
        rig.hear(QUIET)
        assert rig.phase == "listening"
        rig.hear(QUIET, 80)
        wait(lambda: rig.ended)
        assert rig.ended == [talk_module.IDLE_TEXT]
    finally:
        rig.close()
