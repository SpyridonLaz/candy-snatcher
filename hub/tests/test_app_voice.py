"""The window's side of the voice conversation: the sound devices (all made up), VoiceLink, and what is seen and pressed."""

import threading

import numpy as np
import numpy.testing  # noqa: F401  (loaded now: a first load inside a test meets the faked registry)
import pytest
from PySide6.QtCore import QByteArray, QObject, Qt, QTimer, Signal
from PySide6.QtGui import QWindow
from PySide6.QtMultimedia import QAudio, QAudioFormat, QAudioSink, QAudioSource, QtAudio

from candy_hub.app import sound as S
from candy_hub.app import voice as app_voice
from candy_hub.tools import Pack, Part
from candy_hub.voice import calls as calls_module
from candy_hub.voice import ears as ears_module
from candy_hub.voice import mouth as mouth_module
from candy_hub.voice import talk as talk_module
from candy_hub.voice.parts import TERMS
from chat_helpers import wait
from conftest import pump
from helpers import Manual
from test_app_chat import CTRL, buttons, claude, click, engines, field, key, open_chat, panel, send, start, words  # noqa: F401 (fixtures)
from test_app_qml import clip, filled, items, one, run, settle, warnings, window  # noqa: F401 (fixtures)
from voice_helpers import FakeEars, FakeMouth

pytestmark = pytest.mark.usefixtures("free_space")
Sample = QAudioFormat.SampleFormat


def form(kind=Sample.Int16, rate=48000, channels=2):
    made = QAudioFormat()
    made.setSampleFormat(kind)
    made.setSampleRate(rate)
    made.setChannelCount(channels)
    return made


# sample formats
@pytest.mark.parametrize("kind", [Sample.UInt8, Sample.Int16, Sample.Int32, Sample.Float])
def test_sound_survives_the_way_to_the_device_and_back(kind):
    sound = np.array([0, 0.5, -0.5, 1, -1], np.float32)
    back = S.decode(S.encode(sound, form(kind)), form(kind))
    np.testing.assert_allclose(back, sound, atol=0.02)


def test_every_channel_gets_the_sound_and_too_loud_is_clipped():
    data = np.frombuffer(S.encode(np.array([2.0, -3.0], np.float32), form(channels=2)), np.int16)
    assert data.tolist() == [32767, 32767, -32767, -32767]


def test_the_channels_of_a_microphone_are_mixed():
    data = np.array([16384, 0, -16384, -16384], np.int16).tobytes()
    assert S.decode(data, form(channels=2)).tolist() == [0.25, -0.5]


# the devices, made up
class Card:
    def __init__(self, rate=48000, channels=2, missing=False):
        self.form, self.missing = form(Sample.Int16, rate, channels), missing

    def isNull(self):
        return self.missing

    def description(self):
        return "a made-up device"

    def preferredFormat(self):
        return QAudioFormat(self.form)


class Pipe(QObject):
    readyRead = Signal()

    def __init__(self):
        super().__init__()
        self.waiting, self.written, self.lock = bytearray(), bytearray(), threading.Lock()

    def give(self, data):  # from the test's thread; the sound's timer picks it up
        with self.lock:
            self.waiting += data

    def readAll(self):
        with self.lock:
            data, self.waiting = bytes(self.waiting), bytearray()
        return QByteArray(data)

    def write(self, data):
        self.written += bytes(data)


class Machine:
    """What stands for QMediaDevices, QAudioSource and QAudioSink: no real device is touched."""

    def __init__(self):
        self.microphone, self.speakers = Card(44100, 1), Card(48000, 2)
        self.sources, self.sinks, self.refuses = [], [], False
        machine = self

        class Devices:
            @staticmethod
            def defaultAudioInput():
                return machine.microphone

            @staticmethod
            def defaultAudioOutput():
                return machine.speakers

        class Device(QObject):
            stateChanged = Signal(QAudio.State)

            def __init__(self, card, format, parent=None):
                super().__init__(parent)
                self.pipe, self.stopped, self.buffer, self.given = Pipe(), False, 0, None
                self.now = QtAudio.State.StoppedState

            def setBufferSize(self, size):
                self.buffer = size

            def bufferSize(self):
                return self.buffer

            def bytesFree(self):
                return self.buffer - 100

            def error(self):  # QtAudio, as the real ones answer; the signal below carries QAudio
                return QtAudio.Error.OpenError if machine.refuses else QtAudio.Error.NoError

            def state(self):
                return self.now

            def turn(self, name):
                self.now = getattr(QtAudio.State, name)
                self.stateChanged.emit(getattr(QAudio.State, name))

            def start(self, given=None):
                self.given, self.now = given, QtAudio.State.ActiveState
                return self.pipe

            def stop(self):
                self.stopped = True
                self.turn("StoppedState")  # as Qt does

        class Source(Device):
            def __init__(self, *args):
                super().__init__(*args)
                machine.sources.append(self)

        class Sink(Device):
            def __init__(self, *args):
                super().__init__(*args)
                machine.sinks.append(self)

        self.Devices, self.Source, self.Sink = Devices, Source, Sink


@pytest.fixture
def machine(qapp, monkeypatch):
    made = Machine()
    monkeypatch.setattr(S, "QMediaDevices", made.Devices)
    monkeypatch.setattr(S, "QAudioSource", made.Source)
    monkeypatch.setattr(S, "QAudioSink", made.Sink)
    return made


class Opened:
    def __init__(self, machine):
        self.sound = S.Sound()
        self.heard, self.asked, self.failed = [], [], []
        self.sound.start(lambda near, far: self.heard.append((len(near), len(far))), self.play, self.failed.append)

    def play(self, count):
        self.asked.append(count)
        return np.full(count, 0.5, np.float32)


@pytest.fixture
def opened(machine):
    made = Opened(machine)
    wait(lambda: machine.sources and machine.sinks and made.sound._timer is not None)
    yield made
    made.sound.close()


@pytest.mark.parametrize("which,text", [("microphone", S.NO_MICROPHONE), ("speakers", S.NO_SPEAKERS)])
def test_a_missing_device_is_said_at_once(machine, which, text):
    getattr(machine, which).missing = True
    with pytest.raises(ValueError) as error:
        S.Sound()
    assert str(error.value) == text and machine.sources == []


def test_nothing_is_opened_before_start(machine):
    made = S.Sound()
    assert made.rate == 48000 and machine.sources == [] and machine.sinks == []
    made.close()
    made.close()
    assert made._thread.isFinished() and machine.sources == []


def test_what_is_heard_comes_with_just_as_much_of_what_was_played(machine, opened):
    pipe = machine.sources[0].pipe
    for _ in range(20):
        before = len(opened.asked)
        pipe.give(bytes(441 * 2))
        wait(lambda: len(opened.asked) > before)
    wait(lambda: len(opened.heard) == len(opened.asked))
    assert all(near == far for near, far in opened.heard)
    assert abs(sum(near for near, _ in opened.heard) - 3200) <= 80
    assert abs(sum(opened.asked) - 9600) <= 1, "as much goes to the speakers as came in"
    assert len(machine.sinks[0].pipe.written) > 9600 * 4 * 0.9


def test_half_a_sample_waits_for_the_rest(machine, opened):
    pipe = machine.sources[0].pipe
    pipe.give(b"\x00")
    settle_for = threading.Event()
    settle_for.wait(0.1)
    assert opened.asked == []
    pipe.give(b"\x00" * 881)
    wait(lambda: opened.asked)


def test_closing_stops_both_devices_and_the_thread(machine, opened):
    opened.sound.close()
    assert machine.sources[0].stopped and machine.sinks[0].stopped and opened.sound._thread.isFinished()
    opened.sound.close()
    assert opened.failed == []


def test_it_can_be_closed_from_its_own_thread(machine):
    made = S.Sound()
    made.start(lambda near, far: made.close(), lambda count: np.zeros(count, np.float32), lambda why: None)
    wait(lambda: machine.sources and made._timer is not None)
    machine.sources[0].pipe.give(bytes(882))
    wait(made._thread.isFinished)
    assert machine.sources[0].stopped and machine.sinks[0].stopped


def test_a_refused_microphone_is_reported(machine):
    machine.refuses = True
    made = Opened(machine)
    wait(lambda: made.failed)
    made.sound.close()
    assert made.failed == [S.REFUSED] and machine.sources[0].stopped


def test_the_handler_of_a_state_change_takes_no_value_from_qt(machine, opened):
    """Qt's audio can't hand its value to another thread. Only real hardware shows that, so the shape is checked."""
    known = opened.sound.metaObject()
    taken = [known.method(i).parameterCount() for i in range(known.methodCount()) if bytes(known.method(i).name()) == b"_changed"]
    assert taken == [0]


def test_a_sample_plays_on_the_speakers_only_and_stops(machine):
    sample = S.Sample()
    sample.play(np.full(1600, 0.5, np.float32), 16000)
    (sink,) = machine.sinks
    assert abs(sink.given.size() - 4800 * 4) <= 2000 and machine.sources == []
    sample.stop()
    sample.stop()
    assert sink.stopped


def test_a_sample_without_speakers_says_so(machine):
    machine.speakers.missing = True
    with pytest.raises(ValueError, match="no speakers"):
        S.Sample().play(np.zeros(10, np.float32), 16000)
    assert machine.sinks == []


def handled(sound):
    """Waits until the sound's thread has got through what was sent to it."""
    done = threading.Event()
    QTimer.singleShot(0, sound, done.set)
    assert done.wait(10)


@pytest.mark.parametrize("which", ["sources", "sinks"])
def test_a_device_that_stops_by_itself_is_reported(machine, opened, which):
    getattr(machine, which)[0].turn("StoppedState")
    wait(lambda: opened.failed)
    assert opened.failed == [S.LOST]


@pytest.mark.parametrize("which", ["sources", "sinks"])
def test_a_device_with_nothing_to_do_is_not_lost(machine, opened, which):
    getattr(machine, which)[0].turn("IdleState")
    handled(opened.sound)
    assert opened.failed == []


# the fakes against the real classes (making one opens no device; a real one is never started)
@pytest.mark.parametrize("real,fake", [(QAudioSource, "Source"), (QAudioSink, "Sink")])
def test_the_made_up_devices_answer_with_the_same_kinds_as_real_ones(machine, real, fake):
    real, fake = real(), getattr(machine, fake)(None, None)
    assert type(fake.error()) is type(real.error())
    assert type(fake.state()) is type(real.state())


def with_a_real_signal(real, made):
    """A real Qt device whose signal is Qt's own; everything that would touch the hardware is made up."""

    class Device(real):
        def __init__(self, *args):
            super().__init__()
            self.pipe, self.now = Pipe(), QtAudio.State.StoppedState
            made.append(self)

        def setBufferSize(self, size):
            self.buffer = size

        def bufferSize(self):
            return self.buffer

        def bytesFree(self):
            return self.buffer - 100

        def error(self):
            return QtAudio.Error.NoError

        def state(self):
            return self.now

        def start(self, given=None):
            self.now = QtAudio.State.ActiveState
            return self.pipe

        def stop(self):
            self.now = QtAudio.State.StoppedState

    return Device


@pytest.mark.parametrize("real,name", [(QAudioSource, "QAudioSource"), (QAudioSink, "QAudioSink")])
def test_qts_own_signal_of_a_lost_device_reaches_the_sounds_thread(machine, monkeypatch, real, name):
    made = []
    monkeypatch.setattr(S, name, with_a_real_signal(real, made))
    opened = Opened(machine)
    try:
        wait(lambda: opened.sound._timer is not None)
        (device,) = made
        device.now = QtAudio.State.StoppedState
        device.stateChanged.emit(QAudio.State.StoppedState)  # from this thread to the sound's, as Qt's audio does
        wait(lambda: opened.failed, 2)
        assert opened.failed == [S.LOST]
    finally:
        opened.sound.close()


def test_a_microphone_closed_before_it_opened_is_never_opened(machine):
    made = S.Sound()
    busy, go = threading.Event(), threading.Event()
    QTimer.singleShot(0, made, lambda: (busy.set(), go.wait(10)))  # its thread has something else to do
    assert busy.wait(10)
    made.start(lambda near, far: None, lambda count: np.zeros(count, np.float32), lambda why: None)
    threading.Timer(0.2, go.set).start()
    made.close()
    assert made._thread.isFinished() and machine.sources == [] and machine.sinks == []


def test_a_running_sound_is_not_thrown_away_when_the_next_is_made(machine):
    first, second = S.Sound(), S.Sound()
    assert first in S._all and second in S._all
    first.close()
    third = S.Sound()
    assert first not in S._all and second in S._all
    second.close()
    third.close()


# VoiceLink
class Files:
    def __init__(self):
        self.entry = {"found": "", "installing": False}
        self.did = []

    def state(self):
        return [dict(self.entry)]

    def look(self):
        self.did.append("look")

    def install(self, key):
        self.did.append(("install", key))
        self.entry["installing"] = True

    def cancel(self, key):
        self.did.append(("cancel", key))


class Calls:
    def __init__(self):
        self.files, self.did, self.on = Files(), [], False
        self.prepares, self.fails = True, None

    def state(self):
        return {"on": self.on, "voice": "F1", "phase": "", "hint": ""}

    def level(self):
        return 0.5

    def prepare(self, device):
        self.did.append("prepare")
        return self.prepares

    def start(self, device):
        self.did.append("start")
        if self.fails:
            raise self.fails

    def stop(self):
        self.did.append("stop")

    def hush(self):
        self.did.append("hush")

    def deaf(self, wanted):
        self.did.append(("deaf", wanted))

    def choose(self, voice):
        self.did.append(("choose", voice))

    def sample(self, voice):
        self.did.append(("sample", voice))
        return np.zeros(10, np.float32), 16000


class Speakers:
    stops = 0

    def __init__(self, made):
        self.made = made

    def play(self, sound, rate):
        self.made.append(rate)

    def stop(self):
        self.stops += 1


class Microphone:
    made: list = []
    rate = 48000

    def __init__(self):
        self.closed, self.started = 0, None
        Microphone.made.append(self)

    def start(self, heard, play, failed):
        self.started = (heard, play, failed)

    def close(self):
        self.closed += 1


@pytest.fixture
def faked(monkeypatch):
    """No device in the window either."""
    played = []
    Microphone.made = []
    monkeypatch.setattr(app_voice, "Sound", Microphone)
    monkeypatch.setattr(app_voice, "Sample", lambda: Speakers(played))
    return played


@pytest.fixture
def link(qapp, faked):
    calls, background = Calls(), Manual()
    made = app_voice.VoiceLink(calls, background)
    said = []
    made.said.connect(said.append)
    return made, calls, background, said, faked


def test_start_counts_at_once_and_opens_in_the_background(link):
    voice, calls, background, said, _ = link
    voice.start()
    assert calls.did == ["prepare"]
    background.finish()
    assert calls.did == ["prepare", "start"] and said == []


def test_start_while_a_conversation_is_on_does_nothing(link, qapp):
    voice, calls, background, _, _ = link
    calls.on = True
    calls.on_change()
    pump(qapp, lambda: voice.property("state")["on"])
    voice.start()
    assert Microphone.made == [] and calls.did == []


def test_a_second_device_is_closed_again(link):
    voice, calls, background, _, _ = link
    calls.prepares = False
    voice.start()
    assert Microphone.made[0].closed == 1 and background.jobs == []


@pytest.mark.parametrize("error,text", [(ValueError("Not installed."), "Not installed."), (RuntimeError("x"), "That did not work. The details are in the log.")])
def test_a_failed_start_is_said_in_words(link, error, text):
    voice, calls, background, said, _ = link
    calls.fails = error
    voice.start()
    background.finish()
    assert said == [text]


def test_without_a_microphone_it_says_so_and_prepares_nothing(link, monkeypatch):
    voice, calls, _, said, _ = link

    def none():
        raise ValueError(S.NO_MICROPHONE)

    monkeypatch.setattr(app_voice, "Sound", none)
    voice.start()
    assert said == [S.NO_MICROPHONE] and calls.did == []


def test_a_chosen_voice_is_played_when_no_conversation_is_on(link):
    voice, calls, background, _, played = link
    voice.choose("M1")
    background.finish()
    assert calls.did == [("choose", "M1"), ("sample", "M1")] and played == [16000]


def test_during_a_conversation_no_sample_is_played(link, qapp):
    voice, calls, background, _, _ = link
    calls.on = True
    calls.on_change()
    pump(qapp, lambda: voice.property("state")["on"])
    voice.choose("M1")
    assert calls.did == [("choose", "M1")] and background.jobs == []


def test_the_level_is_measured_only_during_a_conversation(link, qapp):
    voice, calls, _, _, _ = link
    assert not voice._meter.isActive() and voice.property("level") == 0
    calls.on = True
    calls.on_change()
    pump(qapp, lambda: voice.property("level") == 0.5)
    calls.on = False
    calls.on_change()
    pump(qapp, lambda: not voice._meter.isActive())


def test_end_reaches_the_conversation_without_waiting_for_the_background(link):
    voice, calls, background, _, _ = link
    voice.hush()
    voice.stop()
    wait(lambda: "stop" in calls.did, 2)
    assert calls.did == ["hush", "stop"] and not background.jobs


def test_a_sample_that_is_ready_after_a_conversation_began_is_not_played(link):
    voice, calls, background, _, played = link
    voice.choose("M1")
    calls.on = True
    background.finish()
    assert played == []


def test_starting_a_conversation_stops_the_sample(link):
    voice, _, _, _, _ = link
    voice.start()
    assert voice._sample.stops == 1


def test_deaf_on_and_off_arrive_at_once_and_in_this_order(link):
    voice, calls, background, _, _ = link
    voice.deaf(True)
    voice.deaf(False)
    assert calls.did == [("deaf", True), ("deaf", False)] and not background.jobs  # nothing ran in the background


def test_installing_is_watched_until_it_is_over(link, qapp):
    voice, calls, _, _, _ = link
    voice.install()
    assert calls.files.did == [("install", "voice")] and voice.property("files")["installing"] and voice._watch.isActive()
    calls.files.entry = {"found": "Installed by Candy Snatcher.", "installing": False}
    pump(qapp, lambda: not voice._watch.isActive())
    assert voice.property("files")["found"]
    voice.cancel()
    assert calls.files.did[-1] == ("cancel", "voice") and voice.property("terms") == TERMS


# the window
@pytest.fixture
def models(monkeypatch, faked, tmp_path):
    """The real Calls, with made-up files and models behind it."""
    for name in ("NO_SOUND", "IDLE"):  # the fake microphone is silent: the conversation must not end by itself
        monkeypatch.setattr(talk_module, name, 600)
    folder = tmp_path / "voicefiles"
    folder.mkdir()
    (folder / "a.bin").write_bytes(b"abc")
    pack = Pack("voice", "Voice conversation", "why", lambda: folder, (Part("The voice conversation", "a.bin", "http://127.0.0.1:9/a", 3, "0" * 64),))
    monkeypatch.setattr(calls_module, "VOICE", pack)
    mouth = FakeMouth()
    mouth.seconds = 20
    monkeypatch.setattr(ears_module, "Ears", lambda where: FakeEars())
    monkeypatch.setattr(mouth_module, "Mouth", lambda where: mouth)
    return folder / "a.bin"


def bars(desktop):
    return [bar for bar in items(desktop.window.contentItem(), "VoiceBar") if bar.isVisible()]


def on(desktop):
    return desktop.hub.voice.state()["on"]


def talking(qapp, desktop):
    pump(qapp, lambda: desktop.voice.property("files")["found"])
    open_chat(qapp, desktop)
    click(qapp, desktop, buttons(panel(desktop), "Talk with Claude")[0])
    pump(qapp, lambda: desktop.voice.property("state")["phase"] == "listening")
    settle(qapp, 0.2)
    return Microphone.made[-1]


def ended(qapp, desktop, device):
    pump(qapp, lambda: not desktop.voice.property("state")["on"], 2)
    assert device.closed and not on(desktop)


def test_without_the_files_the_microphone_button_leads_to_the_setup(qapp, start, models, warnings):
    models.unlink()
    desktop = start()
    open_chat(qapp, desktop)
    click(qapp, desktop, buttons(panel(desktop), "Talk with Claude: set it up first")[0])
    settings = one(desktop, "Preferences")
    pump(qapp, lambda: settings.isVisible())
    settle(qapp)
    assert "Talk aloud in the chat" in words(settings) and "Read the terms" in words(settings)
    assert any(text.startswith("Install (") and "voice" not in text for text in words(settings))
    assert Microphone.made == [] and not on(desktop) and bars(desktop) == [] and warnings == []


def test_a_conversation_has_a_sign_and_an_end_button(qapp, start, models, warnings):
    desktop = start()
    device = talking(qapp, desktop)
    (bar,) = bars(desktop)
    assert "Listening" in words(bar) and device.started is not None
    assert not buttons(panel(desktop), "Talk with Claude")
    click(qapp, desktop, buttons(bar, "End the conversation")[0])
    ended(qapp, desktop, device)
    assert bars(desktop) == [] and buttons(panel(desktop), "Talk with Claude") and warnings == []


def test_ctrl_m_opens_the_chat_and_starts_and_ends_a_conversation(qapp, start, models, warnings):
    desktop = start()
    pump(qapp, lambda: desktop.voice.property("files")["found"])
    key(qapp, desktop, Qt.Key.Key_M, CTRL)
    pump(qapp, lambda: on(desktop) and bars(desktop))
    assert panel(desktop).isVisible()
    device = Microphone.made[-1]
    key(qapp, desktop, Qt.Key.Key_M, CTRL)
    ended(qapp, desktop, device)
    assert warnings == []


def test_holding_ctrl_m_does_not_switch_again_and_again(qapp, start, models):
    desktop = start()
    [shortcut] = [one for one in desktop.window.findChildren(QObject) if str(one.property("sequence")) == "Ctrl+M"]
    assert shortcut.property("autoRepeat") is False


@pytest.mark.parametrize("which", ["sources", "sinks"])
def test_a_lost_device_ends_the_conversation_and_says_why(qapp, start, models, machine, monkeypatch, warnings, which):
    monkeypatch.setattr(app_voice, "Sound", S.Sound)  # the real one, on made-up devices
    desktop = start()
    said = []
    desktop.voice.said.connect(said.append)
    pump(qapp, lambda: desktop.voice.property("files")["found"])
    open_chat(qapp, desktop)
    click(qapp, desktop, buttons(panel(desktop), "Talk with Claude")[0])
    pump(qapp, lambda: desktop.voice.property("state")["phase"] == "listening")
    pump(qapp, lambda: machine.sources and machine.sources[0].now == QtAudio.State.ActiveState)
    settle(qapp, 0.2)
    getattr(machine, which)[0].turn("StoppedState")
    pump(qapp, lambda: not desktop.voice.property("state")["on"] and said, 2)
    assert said == [S.LOST] and not on(desktop) and machine.sources[0].stopped and warnings == []


def test_escape_stops_claudes_voice_before_it_closes_the_chat(qapp, start, engines, models, warnings):
    desktop = start()
    device = talking(qapp, desktop)
    send(qapp, desktop, engines, "hello")
    claude(qapp, engines[-1], lambda engine: (engine.says("A very long answer."), engine.on_end("")))
    pump(qapp, lambda: desktop.voice.property("state")["phase"] == "speaking")
    assert buttons(bars(desktop)[0], "Stop speaking")
    field(desktop).forceActiveFocus()
    key(qapp, desktop, Qt.Key.Key_Escape)
    pump(qapp, lambda: desktop.voice.property("state")["phase"] == "listening")
    assert panel(desktop).isVisible() and on(desktop) and device.closed == 0
    key(qapp, desktop, Qt.Key.Key_Escape)
    ended(qapp, desktop, device)
    assert not panel(desktop).isVisible() and warnings == []


@pytest.mark.parametrize("how", ["closing the chat", "minimising", "hiding the window", "turning the chat off", "Claude Code going away"])
def test_the_conversation_ends_with(qapp, start, models, warnings, how):
    desktop = start()
    device = talking(qapp, desktop)
    if how == "closing the chat":
        click(qapp, desktop, buttons(panel(desktop), "Close the chat")[0])
    elif how == "minimising":
        desktop.window.showMinimized()
    elif how == "hiding the window":
        desktop.window.hide()
    elif how == "turning the chat off":
        desktop.hub.chat.turn_off()
    else:
        desktop.hub.chat._find = lambda: None
        desktop.hub.chat.warm()
        desktop.hub.chat.on_change()
    settle(qapp, 0.2)
    ended(qapp, desktop, device)
    assert warnings == []


def test_in_full_screen_the_sign_stays_visible(qapp, start, models, warnings):
    desktop = start()
    device = talking(qapp, desktop)
    desktop.window.setVisibility(QWindow.Visibility.FullScreen)
    pump(qapp, lambda: desktop.window.visibility() == QWindow.Visibility.FullScreen)
    settle(qapp)
    assert [bar for bar in bars(desktop) if bar.property("onVideo") and bar.opacity() == 1], "no sign in full screen"
    assert on(desktop) and device.closed == 0 and warnings == []


def test_choosing_a_voice_in_the_settings_remembers_and_plays_it(qapp, start, models, faked, warnings):
    desktop = start()
    pump(qapp, lambda: desktop.voice.property("files")["found"])
    run(one(desktop, "Sidebar"), "window.go('settings')")
    settle(qapp)
    settings = one(desktop, "Preferences")
    (third,) = buttons(settings, "Voice 3")
    run(third, "clicked()")
    pump(qapp, lambda: faked)
    assert desktop.hub.voice.voice() == "M1" and Microphone.made == [] and warnings == []


def test_with_gemini_the_microphone_and_the_sign_carry_its_name(qapp, start, models, library, warnings):
    library.set("chat_agent", "gemini")
    library.set("gemini_chat", "1")
    desktop = start()
    pump(qapp, lambda: desktop.voice.property("files")["found"])
    open_chat(qapp, desktop)
    click(qapp, desktop, buttons(panel(desktop), "Talk with Gemini")[0])
    pump(qapp, lambda: desktop.voice.property("state")["phase"] == "listening")
    settle(qapp, 0.2)
    send(qapp, desktop, desktop.hub.chat._start, "hello")
    pump(qapp, lambda: "Gemini is thinking" in words(bars(desktop)[0]))
    claude(qapp, desktop.hub.chat._start[-1], lambda engine: (engine.says("A very long answer."), engine.on_end("")))
    pump(qapp, lambda: "Gemini is speaking" in words(bars(desktop)[0]))
    assert warnings == []
