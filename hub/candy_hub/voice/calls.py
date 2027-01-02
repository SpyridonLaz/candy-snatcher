"""Starts and ends the voice conversation, and keeps its models in memory for a while."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol

from .. import config
from ..tools import Tools
from .parts import VOICE, VOICES

if TYPE_CHECKING:  # numpy and the models' program only load with the first conversation
    import numpy as np

    from ..agent.chat import Chat
    from ..library import Library
    from .ears import Ears
    from .mouth import Mouth
    from .talk import Talk

log = logging.getLogger(__name__)

SETTING = "voice"
KEEP = 300  # seconds the models stay after a conversation; they take about a gigabyte
SAMPLE = "Hi. This is how I sound. Shall we look through your videos?"
FAILED = "The voice conversation could not be started. The details are in the log."
NOT_READY = "Turn on the chat with Claude first."
NOT_INSTALLED = "The voice conversation is not installed yet. You find it in Settings."


class Device(Protocol):
    """Microphone and speakers: app/sound.py."""

    rate: int  # of the speakers

    def start(self, heard: Callable[[np.ndarray, np.ndarray], None], play: Callable[[int], np.ndarray], failed: Callable[[str], None]) -> None: ...
    def close(self) -> None: ...


class Calls:
    """on_change and on_say(text) may be called from any thread."""

    def __init__(self, chat: Chat, library: Library):
        self._chat, self._library = chat, library
        self.files = Tools(tools=(VOICE,))
        self._lock = threading.RLock()
        self._loading = threading.Lock()
        self._models: tuple[Ears, Mouth] | None = None
        self._talk: Talk | None = None
        self._device: Device | None = None  # set: a conversation runs or starts
        self._deaf = False
        self._release: threading.Timer | None = None
        self.on_change: Callable[[], None] = lambda: None
        self.on_say: Callable[[str], None] = lambda text: None

    def state(self) -> dict:
        with self._lock:
            talk = self._talk
            return {
                "on": self._device is not None, "voice": self.voice(),
                **(talk.state() if talk else {"phase": "starting" if self._device else "", "hint": ""}),
            }

    def level(self) -> float:
        """How loud the user is, 0 to 1."""
        talk = self._talk
        return talk.level if talk else 0.0

    def voice(self) -> str:
        kept = self._library.get(SETTING)
        return kept if kept in VOICES else VOICES[0]

    def choose(self, voice: str) -> None:
        if voice in VOICES:
            self._library.set(SETTING, voice)
            self.on_change()

    def sample(self, voice: str) -> tuple[np.ndarray, int]:
        """A sentence in this voice, and its rate."""
        mouth = self._load()[1]
        self._let_go_later()
        return mouth.say(SAMPLE, voice), mouth.rate

    # a conversation
    def prepare(self, device: Device) -> bool:
        """At once, before start(): from here on stop() counts. False when a conversation runs already."""
        with self._lock:
            if self._device is not None:
                return False
            self._device = device
        self.on_change()
        return True

    def start(self, device: Device) -> None:
        """Opens the microphone. Takes some seconds the first time. Raises ValueError with a reason for the user."""
        from .signal import Speaker
        from .talk import Talk

        try:
            chat = self._chat.state()
            if not (chat["on"] and chat["installed"]):
                raise ValueError(NOT_READY)
            if not VOICE.complete():
                raise ValueError(NOT_INSTALLED)
            ears, mouth = self._load()
            with self._lock:
                if self._device is not device:  # ended while it loaded
                    return
                speaker = Speaker(device.rate)
                talk = Talk(self._chat, ears, mouth, speaker, self.voice, self.on_change, lambda reason: self._ended(device, reason))
                talk.deaf = self._deaf
                self._talk = talk
                self._chat.speak(True)
                device.start(talk.sound, speaker.read, lambda reason: self._ended(device, reason))
        except Exception as error:
            self._ended(device, "")
            if isinstance(error, ValueError):
                raise
            log.exception("The voice conversation could not be started")
            raise ValueError(FAILED) from error
        self.on_change()

    def stop(self) -> None:
        if (device := self._device) is not None:  # not under the lock: closing waits for the sound's thread
            self._ended(device, "")

    def _ended(self, device: Device, reason: str) -> None:
        """The microphone closes first, whatever else happens."""
        device.close()
        with self._lock:
            if self._device is not device:
                return
            talk, self._talk, self._device = self._talk, None, None
            if talk:
                talk.close()
            self._chat.speak(False)
            self._let_go_later()
        self.on_change()
        if reason:
            self.on_say(reason)

    def hush(self) -> None:
        if talk := self._talk:
            talk.hush()

    def deaf(self, wanted: bool) -> None:
        """A video plays with sound, so nothing is listened to."""
        with self._lock:
            self._deaf = wanted
            if self._talk:
                self._talk.deaf = wanted

    def close(self) -> None:
        """The app ends."""
        self.stop()
        if self._release:
            self._release.cancel()

    # the models
    def _load(self) -> tuple[Ears, Mouth]:
        from .ears import Ears
        from .mouth import Mouth

        with self._loading:
            with self._lock:
                if self._release:
                    self._release.cancel()
            if self._models is None:
                self._models = Ears(config.voice_dir()), Mouth(config.voice_dir())
            return self._models

    def _let_go_later(self) -> None:
        def let_go() -> None:
            with self._loading, self._lock:
                if self._device is None:
                    self._models = None

        with self._lock:
            if self._release:
                self._release.cancel()
            self._release = threading.Timer(KEEP, let_go)
            self._release.daemon = True
            self._release.start()
