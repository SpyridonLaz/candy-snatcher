"""Stand-ins for the voice conversation: a chat, ears that take each block's chance of speech from the sound itself, and a mouth."""

import threading
from collections import deque

import numpy as np

from candy_hub.voice.ears import BLOCK
from candy_hub.voice.signal import RATE, Speaker
from candy_hub.voice.talk import EARLY, PAUSE, Talk
from chat_helpers import wait

SPEECH, QUIET = 0.9, 0.05


def sound_of(chance, blocks=1):
    """Sound that FakeEars hears with this chance of speech; never perfect silence."""
    return np.full(blocks * BLOCK, 0.001 + chance * 0.1, np.float32)


class FakeEars:
    def __init__(self):
        self.answers = deque()  # what the next looks at the words give; then `words_are`
        self.words_are = ""
        self.looked = []  # the length of the sound of every look
        self.fails = self.deaf_fails = None

    def listen(self):
        def hearing(near, far):
            if self.deaf_fails:
                raise self.deaf_fails
            return [(near[at:at + BLOCK], round(float(near[at] - 0.001) * 10, 3)) for at in range(0, len(near), BLOCK)]

        return hearing

    def words(self, sound):
        self.looked.append(len(sound))
        if self.fails:
            raise self.fails
        return self.answers.popleft() if self.answers else self.words_are


class FakeMouth:
    rate = RATE

    def __init__(self):
        self.said = []  # (text, voice)
        self.seconds = 1.0  # how long every sentence sounds
        self.fails = None
        self.gate = threading.Event()  # cleared: sentences are not ready yet
        self.gate.set()

    def say(self, text, voice):
        self.said.append((text, voice))
        assert self.gate.wait(10)
        if self.fails:
            raise self.fails
        return np.full(int(self.seconds * self.rate), 0.5, np.float32)


class FakeChat:
    def __init__(self):
        self.listener = None
        self.busy, self.on, self.installed = False, True, True
        self.sent = []  # (words, spoken, note)
        self.stops = 0
        self.spoken = []  # what speak() was told
        self.refuses = ""

    def state(self):
        return {"busy": self.busy, "on": self.on, "installed": self.installed}

    def send(self, text, *, spoken=False, note=""):
        if self.refuses:
            raise ValueError(self.refuses)
        self.sent.append((text, spoken, note))
        self.tell("sent")

    def stop(self):
        self.stops += 1
        self.tell("hush")

    def speak(self, wanted):
        self.spoken.append(wanted)

    def tell(self, what, *args):
        if self.listener:
            self.listener(what, *args)


class Rig:
    """One Talk with everything around it faked. Every step returns when the conversation has dealt with it."""

    def __init__(self, chat=None):
        self.chat, self.ears, self.mouth, self.speaker = chat or FakeChat(), FakeEars(), FakeMouth(), Speaker(RATE)
        self.ended, self.changes = [], []
        self.voice = "F1"
        self.talk = Talk(self.chat, self.ears, self.mouth, self.speaker, lambda: self.voice,
                         lambda: self.changes.append(self.talk.state()), self.ended.append)

    def _mark(self):
        seen = threading.Event()
        self.talk._on_mark = seen.set
        self.talk._queue.put(("mark",))
        wait(lambda: seen.is_set() or self.talk._done)

    def settle(self):
        for _ in range(3):  # a worker's result may give the other worker something to do
            self._mark()
            for worker in (self.talk._writer, self.talk._sayer):
                if self.mouth.gate.is_set() and not self.talk._done:
                    worker.submit(lambda: None).result(10)
            self._mark()

    def hear(self, chance, blocks=1):
        for _ in range(blocks):
            near = sound_of(chance)
            self.talk.sound(near, np.zeros_like(near))
        self.settle()

    def speak_up(self, words, blocks=10):
        """The user says something and is still speaking."""
        self.ears.words_are = words
        self.hear(SPEECH, blocks)

    def user(self, words, silence=PAUSE):
        """The user says something and then is quiet."""
        self.speak_up(words)
        self.hear(QUIET, EARLY)
        self.hear(QUIET, silence - EARLY)

    def tell(self, what, *args):
        self.chat.tell(what, *args)
        self.settle()

    def claude(self, words, problem="", ends=True):
        """An answer of Claude to a typed message."""
        self.tell("sent")
        self.chat.busy = True
        self.tell("words", words, True)
        if ends:
            self.end(problem)

    def end(self, problem=""):
        self.chat.busy = False
        self.tell("ended", problem)

    def play(self, seconds):
        """The speakers take this much."""
        return self.speaker.read(int(seconds * RATE))

    def texts(self):
        return [text for text, _ in self.mouth.said]

    @property
    def phase(self):
        return self.talk.state()["phase"]

    def close(self):
        self.mouth.gate.set()
        self.talk.close()
        self.talk._thread.join(10)
