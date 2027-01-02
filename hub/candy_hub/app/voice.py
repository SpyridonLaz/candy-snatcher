"""The voice conversation as the window shows it. The conversation itself is in ../voice/."""

from __future__ import annotations

import threading

from PySide6.QtCore import Property, QObject, Qt, QTimer, Signal, Slot

from ..voice.calls import Calls
from ..voice.parts import TERMS
from .background import Background
from .sound import Sample, Sound


class VoiceLink(QObject):
    stateChanged = Signal()
    levelChanged = Signal()
    filesChanged = Signal()
    said = Signal(str)  # why it ended or can't be done
    _moved = Signal()  # from any thread
    _told = Signal(str)

    def __init__(self, calls: Calls, background: Background):
        super().__init__()
        self._calls = calls
        self._background = background
        self._state = calls.state()
        self._files = calls.files.state()[0]
        self._level = 0.0
        self._sample = Sample()
        self._moved.connect(self._look, Qt.ConnectionType.QueuedConnection)
        self._told.connect(self.said, Qt.ConnectionType.QueuedConnection)
        calls.on_change = self._moved.emit
        calls.on_say = self._told.emit
        self._meter = QTimer(self, interval=80)
        self._meter.timeout.connect(self._measure)
        self._watch = QTimer(self, interval=500)  # while it installs
        self._watch.timeout.connect(self._look_at_files)

    state = Property("QVariantMap", lambda self: self._state, notify=stateChanged)
    level = Property(float, lambda self: self._level, notify=levelChanged)
    files = Property("QVariantMap", lambda self: self._files, notify=filesChanged)
    terms = Property(str, lambda self: TERMS, constant=True)

    @Slot()
    def _look(self) -> None:
        state = self._calls.state()
        if state != self._state:
            self._state = state
            self.stateChanged.emit()
        if state["on"] != self._meter.isActive():
            self._meter.start() if state["on"] else self._meter.stop()
            self._measure()

    def _measure(self) -> None:
        level = round(self._calls.level(), 2)
        if level != self._level:
            self._level = level
            self.levelChanged.emit()

    def _look_at_files(self) -> None:
        files = self._calls.files.state()[0]
        if files["installing"] != self._watch.isActive():
            self._watch.start() if files["installing"] else self._watch.stop()
        if files != self._files:
            self._files = files
            self.filesChanged.emit()

    def _tell(self, error: object) -> None:
        self.said.emit(str(error) if isinstance(error, ValueError) else "That did not work. The details are in the log.")

    # what the window does
    @Slot()
    def start(self) -> None:
        if self._state["on"]:
            return
        try:
            self._sample.stop()
            device = Sound()
        except ValueError as error:
            self._tell(error)
            return
        if self._calls.prepare(device):
            self._background.run(lambda: self._calls.start(device), failed=self._tell)
        else:
            device.close()

    @Slot()
    def stop(self) -> None:
        """In a thread of its own: the microphone must not wait for slow work in the background."""
        threading.Thread(target=self._calls.stop, name="voice-stop", daemon=True).start()

    @Slot()
    def hush(self) -> None:
        self._calls.hush()

    @Slot(bool)
    def deaf(self, wanted: bool) -> None:
        self._calls.deaf(wanted)  # not in the background: on and off must not swap places

    @Slot(str)
    def choose(self, voice: str) -> None:
        """Takes this voice and lets the user hear it, unless Claude is about to speak with it anyway."""
        self._calls.choose(voice)
        if self._state["on"]:
            return

        def play(made: tuple) -> None:
            if self._calls.state()["on"]:  # a conversation began meanwhile
                return
            try:
                self._sample.play(*made)
            except ValueError as error:
                self._tell(error)

        self._background.run(lambda: self._calls.sample(voice), play, self._tell)

    # its files
    @Slot()
    def check(self) -> None:
        self._background.run(self._calls.files.look, lambda result: self._look_at_files())

    @Slot()
    def install(self) -> None:
        self._calls.files.install("voice")
        self._look_at_files()

    @Slot()
    def cancel(self) -> None:
        self._calls.files.cancel("voice")
        self._look_at_files()
