"""Starting and ending the voice conversation (voice/calls.py), with a made-up chat, models and sound device."""

import threading

import numpy as np
import pytest

from candy_hub.tools import Pack, Part
from candy_hub.voice import calls as module
from candy_hub.voice import ears as ears_module
from candy_hub.voice import mouth as mouth_module
from candy_hub.voice import talk as talk_module
from candy_hub.voice.calls import Calls
from chat_helpers import wait
from voice_helpers import FakeChat, FakeEars, FakeMouth


class Device:
    rate = 48000

    def __init__(self, fails=None):
        self.started, self.closed, self.fails = None, 0, fails

    def start(self, heard, play, failed):
        if self.fails:
            raise self.fails
        self.started = (heard, play, failed)

    def close(self):
        self.closed += 1


@pytest.fixture
def installed(tmp_path, monkeypatch):
    (tmp_path / "v").mkdir()
    (tmp_path / "v" / "a.bin").write_bytes(b"abc")
    pack = Pack("voice", "Voice conversation", "why", lambda: tmp_path / "v", (Part("The voice conversation", "a.bin", "http://127.0.0.1/a", 3, "0" * 64),))
    monkeypatch.setattr(module, "VOICE", pack)
    return tmp_path / "v"


@pytest.fixture
def models(monkeypatch):
    made = []

    def ears(folder):
        made.append("ears")
        return FakeEars()

    def mouth(folder):
        made.append("mouth")
        return FakeMouth()

    monkeypatch.setattr(ears_module, "Ears", ears)
    monkeypatch.setattr(mouth_module, "Mouth", mouth)
    return made


@pytest.fixture
def chat():
    return FakeChat()


@pytest.fixture
def calls(chat, library, installed, models, monkeypatch):
    for name in ("NO_SOUND", "IDLE"):  # a conversation must not end by itself and hide that nothing else ended it
        monkeypatch.setattr(talk_module, name, 600)
    made = Calls(chat, library)
    made.said, made.changes = [], []
    made.on_say = made.said.append
    made.on_change = lambda: made.changes.append(made.state()["on"])
    yield made
    made.close()


def begin(calls, device=None):
    device = device or Device()
    assert calls.prepare(device)
    calls.start(device)
    return device


def test_at_first_no_conversation_runs_and_no_model_is_loaded(calls, models):
    assert calls.state() == {"on": False, "voice": "F1", "phase": "", "hint": ""}
    assert calls.level() == 0.0 and models == []


# voices
@pytest.mark.parametrize("voice", ["F1", "F3", "M1", "M3"])
def test_a_chosen_voice_is_remembered(calls, library, chat, voice):
    calls.choose(voice)
    assert Calls(chat, library).voice() == voice


@pytest.mark.parametrize("voice", ["", "F2", "../x"])
def test_another_voice_is_not_taken(calls, library, voice):
    calls.choose("M1")
    calls.choose(voice)
    assert calls.voice() == "M1" and library.get("voice") == "M1"


def test_a_sample_is_made_in_the_asked_voice_without_a_conversation(calls, chat, models):
    sound, rate = calls.sample("M3")
    assert len(sound) and rate == 16000
    assert not calls.state()["on"] and chat.spoken == []


# starting
def test_preparing_counts_as_running_before_the_microphone_opens(calls):
    device = Device()
    assert calls.prepare(device) is True
    assert calls.state()["on"] and calls.state()["phase"] == "starting" and device.started is None
    assert calls.prepare(Device()) is False


def test_starting_opens_the_device_and_tells_the_chat(calls, chat):
    device = begin(calls)
    heard, play, failed = device.started
    assert calls.state() == {"on": True, "voice": "F1", "phase": "listening", "hint": ""}
    assert chat.spoken == [True] and chat.listener is not None
    assert len(play(480)) == 480


@pytest.mark.parametrize("field", ["on", "installed"])
def test_without_the_chat_it_does_not_start(calls, chat, models, field):
    setattr(chat, field, False)
    device = Device()
    calls.prepare(device)
    with pytest.raises(ValueError, match="Turn on the chat"):
        calls.start(device)
    assert device.started is None and device.closed and not calls.state()["on"] and models == []


def test_without_the_files_it_does_not_start(calls, installed, models):
    (installed / "a.bin").write_bytes(b"ab")
    device = Device()
    calls.prepare(device)
    with pytest.raises(ValueError, match="not installed"):
        calls.start(device)
    assert device.started is None and device.closed and not calls.state()["on"] and models == []


def test_a_device_that_says_why_it_cannot_open_is_heard(calls, chat):
    device = Device(ValueError("No microphone was found."))
    calls.prepare(device)
    with pytest.raises(ValueError, match="No microphone"):
        calls.start(device)
    assert device.closed and not calls.state()["on"] and chat.spoken[-1] is False
    wait(lambda: chat.listener is None)


def test_any_other_failure_gets_a_readable_reason_and_closes_the_device(calls, monkeypatch):
    monkeypatch.setattr(ears_module, "Ears", lambda folder: 1 / 0)
    device = Device()
    calls.prepare(device)
    with pytest.raises(ValueError, match="could not be started"):
        calls.start(device)
    assert device.closed and not calls.state()["on"]


def test_stopping_while_the_models_load_never_opens_the_microphone(calls, chat, monkeypatch):
    loading, go = threading.Event(), threading.Event()

    def slow(folder):
        loading.set()
        assert go.wait(10)
        return FakeEars()

    monkeypatch.setattr(ears_module, "Ears", slow)
    device = Device()
    calls.prepare(device)
    work = threading.Thread(target=calls.start, args=(device,))
    work.start()
    assert loading.wait(10)
    calls.stop()
    assert not calls.state()["on"] and device.closed
    go.set()
    work.join(10)
    assert device.started is None and chat.listener is None and True not in chat.spoken


def test_stopping_between_prepare_and_start_never_opens_the_microphone(calls):
    device = Device()
    calls.prepare(device)
    calls.stop()
    calls.start(device)
    assert device.started is None and not calls.state()["on"]


# ending
def test_stopping_closes_the_device_and_tells_the_chat(calls, chat):
    device = begin(calls)
    thread = calls._talk._thread
    calls.stop()
    assert device.closed and chat.spoken == [True, False] and calls.said == []
    assert not calls.state()["on"] and calls.changes[-1] is False
    wait(lambda: chat.listener is None, 2)
    thread.join(2)
    assert not thread.is_alive()


def test_stopping_nothing_does_nothing(calls, chat):
    calls.stop()
    calls.hush()
    assert chat.spoken == [] and calls.changes == []


def test_a_failing_device_ends_it_and_its_reason_is_said(calls):
    device = begin(calls)
    device.started[2]("The microphone was disconnected.")
    assert device.closed and not calls.state()["on"]
    assert calls.said == ["The microphone was disconnected."]


def test_a_conversation_that_ends_itself_closes_the_device_and_says_why(calls, monkeypatch):
    monkeypatch.setattr(talk_module, "NO_SOUND", 0.1)
    device = begin(calls)
    wait(lambda: calls.said)
    assert device.closed and not calls.state()["on"] and calls.said == [talk_module.NO_SOUND_TEXT]


def test_the_end_of_an_old_conversation_leaves_the_new_one_alone(calls):
    first = begin(calls)
    calls.stop()
    second = begin(calls)
    first.started[2]("late")
    assert calls.state()["on"] and second.closed == 0 and calls.said == []


def test_closing_the_app_ends_the_conversation(calls):
    device = begin(calls)
    calls.close()
    assert device.closed and not calls.state()["on"]


def test_deaf_counts_for_a_conversation_that_starts_later_and_for_a_running_one(calls):
    calls.deaf(True)
    begin(calls)
    wait(lambda: calls._talk.deaf)
    calls.deaf(False)
    assert calls._talk.deaf is False


# memory
def test_the_models_are_kept_for_the_next_conversation(calls, models):
    begin(calls)
    calls.stop()
    begin(calls)
    calls.sample("F1")
    assert models == ["ears", "mouth"]


def test_the_models_are_let_go_a_while_after_the_end(calls, models, monkeypatch):
    monkeypatch.setattr(module, "KEEP", 0.05)
    begin(calls)
    assert calls._models is not None
    calls.stop()
    wait(lambda: calls._models is None)
    begin(calls)
    assert models == ["ears", "mouth"] * 2


def test_the_models_stay_while_a_new_conversation_runs(calls, models, monkeypatch):
    monkeypatch.setattr(module, "KEEP", 0.2)
    begin(calls)
    calls.stop()
    begin(calls)
    threading.Event().wait(0.5)
    assert calls._models is not None and models == ["ears", "mouth"]


def test_the_models_stay_when_a_sample_was_made_during_a_long_conversation(calls, monkeypatch):
    monkeypatch.setattr(module, "KEEP", 0.05)
    begin(calls)
    calls.sample("F1")
    threading.Event().wait(0.3)
    assert calls._models is not None
