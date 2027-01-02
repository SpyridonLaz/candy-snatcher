"""Microphone and speakers of a voice conversation, in a thread of their own. What is heard goes on at once and is never kept."""

from __future__ import annotations

import logging
from collections.abc import Callable

import numpy as np
from PySide6.QtCore import QBuffer, QIODevice, QObject, Qt, QThread, QTimer, Signal, Slot
from PySide6.QtMultimedia import QAudioDevice, QAudioFormat, QAudioSink, QAudioSource, QMediaDevices, QtAudio

from ..voice.signal import RATE, Resampler, resample

log = logging.getLogger(__name__)

AHEAD = 0.06  # seconds of sound that wait in front of the speakers; less is heard as gaps, more makes interrupting slow
NO_MICROPHONE = "There is no microphone on this PC, or Windows does not show it."
NO_SPEAKERS = "There are no speakers or headphones on this PC."
LOST = "The microphone or the speakers were disconnected, so the conversation ended."
REFUSED = "The microphone could not be opened. Check that Windows allows it: Settings, Privacy & security, Microphone, desktop apps."

_all: list[Sound] = []  # Qt crashes when a running thread is thrown away, so they stay until the next one starts

_KINDS = {
    QAudioFormat.SampleFormat.UInt8: (np.uint8, 128, 128), QAudioFormat.SampleFormat.Int16: (np.int16, 32768, 0),
    QAudioFormat.SampleFormat.Int32: (np.int32, 2147483648, 0), QAudioFormat.SampleFormat.Float: (np.float32, 1, 0),
}


def _format(device: QAudioDevice) -> QAudioFormat:
    """The device's own, so Windows does not convert anything in between."""
    wanted = device.preferredFormat()
    if wanted.sampleFormat() not in _KINDS:
        wanted.setSampleFormat(QAudioFormat.SampleFormat.Int16)
    return wanted


def decode(data: bytes, form: QAudioFormat) -> np.ndarray:
    kind, full, middle = _KINDS[form.sampleFormat()]
    sound = np.frombuffer(data, kind).reshape(-1, form.channelCount()).astype(np.float32).mean(1)
    return ((sound - middle) / full).astype(np.float32)


def encode(sound: np.ndarray, form: QAudioFormat) -> bytes:
    kind, full, middle = _KINDS[form.sampleFormat()]
    sound = np.clip(sound, -1, 1).astype(np.float64) * (full if full == 1 else full - 1) + middle
    return np.repeat(sound.astype(kind), form.channelCount()).tobytes()


class Sound(QObject):
    """Made in the window's thread, then used from any. The microphone sets the pace: for every piece that comes in,
    just as much goes out, so the echo of what is played always comes after the same delay."""

    _starting = Signal()
    _ending = Signal()

    def __init__(self):
        super().__init__()
        inward, outward = QMediaDevices.defaultAudioInput(), QMediaDevices.defaultAudioOutput()
        if inward.isNull():
            raise ValueError(NO_MICROPHONE)
        if outward.isNull():
            raise ValueError(NO_SPEAKERS)
        self._inward, self._outward = (inward, _format(inward)), (outward, _format(outward))
        self.rate: int = self._outward[1].sampleRate()
        self._thread = QThread()
        self._thread.setObjectName("sound")
        self._source: QAudioSource | None = None
        self._sink: QAudioSink | None = None
        self._timer: QTimer | None = None
        self._over = False
        _all[:] = [*(one for one in _all if one._thread.isRunning()), self]
        self.moveToThread(self._thread)
        self._starting.connect(self._open, Qt.ConnectionType.QueuedConnection)
        self._ending.connect(self._shut, Qt.ConnectionType.QueuedConnection)
        self._thread.start()

    def start(self, heard: Callable[[np.ndarray, np.ndarray], None], play: Callable[[int], np.ndarray], failed: Callable[[str], None]) -> None:
        self._heard, self._play, self._failed = heard, play, failed
        self._starting.emit()

    def close(self) -> None:
        """Returns when the microphone is closed, or after two seconds."""
        self._over = True
        self._ending.emit()
        if QThread.currentThread() is not self._thread:
            self._thread.wait(2000)

    # in the sound's own thread
    def _open(self) -> None:
        if self._over:
            return
        self._to_near = Resampler(self._inward[1].sampleRate(), RATE)
        self._to_far = Resampler(self.rate, RATE)
        self._rest = b""
        self._far = np.zeros(64, np.float32)  # the two change of rates are never exactly in step
        self._owed = 0.0  # samples the speakers should have got by now
        self._ahead = AHEAD
        self._sink = QAudioSink(*self._outward)
        self._sink.setBufferSize(self._outward[1].bytesForDuration(400_000))
        self._out = self._sink.start()
        self._source = QAudioSource(*self._inward)
        self._source.setBufferSize(self._inward[1].bytesForDuration(200_000))
        self._in = self._source.start()
        if self._in is None or self._out is None or self._source.error() != QtAudio.Error.NoError:
            log.warning("Microphone %s: %s, speakers %s: %s", self._inward[0].description(), self._source.error(), self._outward[0].description(), self._sink.error())
            self._fail(REFUSED)
            return
        self._source.stateChanged.connect(self._changed)
        self._sink.stateChanged.connect(self._changed)
        self._silence(self._ahead)
        self._in.readyRead.connect(self._pump)
        self._timer = QTimer(self, interval=10, timerType=Qt.TimerType.PreciseTimer)  # some devices do not tell
        self._timer.timeout.connect(self._pump)
        self._timer.start()

    def _shut(self) -> None:
        if self._timer is not None:
            self._timer.stop()
            self._timer.deleteLater()
        for one in (self._source, self._sink):
            if one is not None:
                one.stop()
        self._source = self._sink = self._timer = None
        self._thread.quit()

    @Slot()
    def _changed(self) -> None:
        # Asks the devices: the signal brings the same value from QAudio, which never equals the one from QtAudio and can't be handed over between threads.
        if not self._over and any(one is not None and one.state() == QtAudio.State.StoppedState for one in (self._source, self._sink)):
            self._fail(LOST)

    def _fail(self, reason: str) -> None:
        if not self._over:
            log.warning("Sound: %s", reason)
            self._failed(reason)

    def _silence(self, seconds: float) -> None:
        self._out.write(bytes(self._outward[1].bytesForDuration(int(seconds * 1e6))))

    def _pump(self) -> None:
        if self._over or self._source is None:
            return
        form, out = self._inward[1], self._outward[1]
        data = self._rest + bytes(self._in.readAll())
        whole = len(data) // form.bytesPerFrame() * form.bytesPerFrame()
        data, self._rest = data[:whole], data[whole:]
        if not data:
            return
        sound = decode(data, form)
        self._owed += len(sound) * self.rate / form.sampleRate()
        count = int(self._owed)
        self._owed -= count
        played = self._play(count)
        self._write(played, out)
        near = self._to_near(sound)
        self._far = np.concatenate((self._far, self._to_far(played)))
        missing = len(near) - len(self._far)
        if missing > 0:
            self._far = np.concatenate((self._far, np.zeros(missing, np.float32)))
        far, self._far = self._far[: len(near)], self._far[len(near):]
        self._heard(near, far)

    def _write(self, played: np.ndarray, out: QAudioFormat) -> None:
        """Keeps about the same amount waiting, although no two devices have quite the same clock."""
        waiting = self._sink.bufferSize() - self._sink.bytesFree()
        if waiting <= 0:  # it ran dry
            self._ahead = min(0.2, self._ahead + 0.02)
            self._silence(self._ahead)
        elif waiting > out.bytesForDuration(int((self._ahead + 0.1) * 1e6)) and not played.any():
            return
        self._out.write(encode(played, out))


class Sample(QObject):
    """Plays one clip without the microphone. In the window's thread."""

    def __init__(self):
        super().__init__()
        self._sink: QAudioSink | None = None

    def play(self, sound: np.ndarray, rate: int) -> None:
        device = QMediaDevices.defaultAudioOutput()
        if device.isNull():
            raise ValueError(NO_SPEAKERS)
        self.stop()
        form = _format(device)
        self._buffer = QBuffer(self)
        self._buffer.setData(encode(resample(sound, rate, form.sampleRate()), form))
        self._buffer.open(QIODevice.OpenModeFlag.ReadOnly)
        self._sink = QAudioSink(device, form, self)
        self._sink.start(self._buffer)

    def stop(self) -> None:
        if self._sink is not None:
            self._sink.stop()
            self._sink.deleteLater()
            self._buffer.deleteLater()
            self._sink = None
