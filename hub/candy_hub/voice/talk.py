"""One spoken conversation: who speaks when, and what becomes of the words. Sound and models come from outside.

Everything is decided in one thread, which takes from a queue: sound from the microphone, words from the chat, and results of the two slow
workers (understanding and speaking)."""

from __future__ import annotations

import logging
import queue
import re
import threading
import time
from collections import deque
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from difflib import SequenceMatcher
from textwrap import wrap
from typing import TYPE_CHECKING

import numpy as np

from . import mouth as speech
from .ears import BLOCK
from .signal import RATE, Speaker, resample

if TYPE_CHECKING:
    from ..agent.chat import Chat
    from .ears import Ears
    from .mouth import Mouth

log = logging.getLogger(__name__)

IDLE = 120  # seconds without anyone speaking
NO_SOUND = 6  # seconds without anything from the microphone
MUTE = 3  # seconds of perfect silence, which no real microphone gives
LEARN = 1.5  # seconds of Claude's voice until the echo removal knows the room


def _blocks(seconds: float) -> int:
    return round(seconds * RATE / BLOCK)


BEFORE = _blocks(0.5)  # kept from before the first sure sign of speech
BEFORE_OVER = _blocks(1.3)  # the same while Claude speaks: then it takes longer to be sure
EARLY = _blocks(0.3)  # silence after which the words are looked at already
PAUSE = _blocks(0.7)  # silence that ends a turn
THINKS = _blocks(1.3)  # the same after an unfinished sentence
LONGEST = _blocks(60)
DOUBT = _blocks(0.8)  # how long Claude stays quiet on suspicion
ECHO = _blocks(0.3)  # how long his voice may still be in the room

IDLE_TEXT = "The conversation ended after two minutes of silence."
NO_SOUND_TEXT = "No sound comes from the microphone. Check that it is connected, and that Windows allows it: Settings, Privacy & security, Microphone, desktop apps."
MUTE_TEXT = "The microphone gives only silence. It may be muted, or Windows blocks it under Privacy & security, Microphone."
BROKEN_TEXT = "The conversation stopped because of an error. The details are in the log."

_SENTENCE = re.compile(r"(?<=[.!?…;:])[\"')\]]*\s+|\n+")
_NOTHING = {"hm", "hmm", "hmmm", "mm", "mmm", "mhm", "mmhm", "mmhmm", "uh", "uhh", "um", "umm", "uhhuh", "er", "erm", "ah", "eh", "χμ", "χμμ", "μμ", "εε", "εεε"}
_UNFINISHED = {"and", "or", "but", "so", "because", "the", "a", "an", "of", "to", "with", "from", "for", "in", "on", "that", "και", "ή", "αλλά", "με", "από", "για", "το", "τα", "τη", "την", "του", "της", "που", "να"}


def _plain(text: str) -> list[str]:
    return [word for word in (re.sub(r"[\W_]", "", one.casefold()) for one in text.split()) if word]


class Sentences:
    """Cuts what Claude writes into sentences as soon as each is complete."""

    def __init__(self):
        self._rest = ""

    def add(self, words: str) -> list[str]:
        self._rest += words
        *whole, self._rest = _SENTENCE.split(self._rest)
        return [one for one in whole if one.strip()]

    def end(self) -> list[str]:
        rest, self._rest = self._rest, ""
        return [rest] if rest.strip() else []


class _Turn:
    """The user speaks."""

    def __init__(self, blocks: list[np.ndarray], over: bool, young: bool):
        self.blocks = blocks
        self.over = over  # while Claude was speaking, or just after
        self.young = young  # and the echo removal had not learned the room
        self.quiet = 0  # blocks since the last speech
        self.look = 0  # which look at the words counts
        self.words: str | None = None  # of that look
        self.full = False  # long enough: it ends although the user goes on
        self.after: list[tuple[np.ndarray, float]] = []  # what came then, for the next turn


class Talk:
    """on_end(reason) comes once from the conversation's own thread; on_change from there too, whenever state() may differ."""

    def __init__(self, chat: Chat, ears: Ears, mouth: Mouth, speaker: Speaker, voice: Callable[[], str], on_change: Callable[[], None], on_end: Callable[[str], None]):
        self._chat, self._ears, self._mouth, self._speaker, self._voice = chat, ears, mouth, speaker, voice
        self._on_change, self._on_end = on_change, on_end
        self._queue: queue.SimpleQueue[tuple] = queue.SimpleQueue()
        self._hearing = ears.listen()
        self._writer = ThreadPoolExecutor(1, "voice-words")
        self._sayer = ThreadPoolExecutor(1, "voice-sound")
        self._before: deque[np.ndarray] = deque(maxlen=BEFORE_OVER)
        self._chances: deque[float] = deque(maxlen=8)
        self._turn: _Turn | None = None
        self._sentences = Sentences()
        self._answer = 0  # which answer may be spoken; older ones are dropped
        self._making = 0  # its sentences that are still being made
        self._skip = False  # the rest of this answer is not wanted
        self._next = ""  # said, and waiting for the chat to be free
        self._note = ""
        self._doubt = self._lately = 0
        self._idle = self._zeros = 0.0
        self._last = time.monotonic()
        self._done = False
        self._shown: dict = {"phase": "listening", "hint": ""}
        self.deaf = False  # a video plays with sound: it would be taken for the user
        self.level = 0.0
        chat.listener = self._from_chat
        self._busy = chat.state()["busy"]  # after that: an answer that ends right now is in the queue
        self._thread = threading.Thread(target=self._run, name="voice", daemon=True)
        self._thread.start()

    # from other threads
    def sound(self, near: np.ndarray, far: np.ndarray) -> None:
        """From the microphone, and what went to the speakers in the same time."""
        self._last = time.monotonic()
        self._queue.put(("sound", near, far))

    def hush(self) -> None:
        """Claude stops speaking; the conversation goes on."""
        self._queue.put(("hush",))

    def close(self) -> None:
        self._queue.put(("close", ""))

    def state(self) -> dict:
        return self._shown

    def _from_chat(self, what: str, *args) -> None:
        self._queue.put((what, *args))

    # the conversation
    def _run(self) -> None:
        reason = BROKEN_TEXT
        try:
            while True:
                try:
                    what, *args = self._queue.get(timeout=1)
                except queue.Empty:
                    what, args = "", []
                if what == "close":
                    reason = args[0]
                    break
                if what:
                    getattr(self, f"_on_{what}")(*args)
                if time.monotonic() - self._last > NO_SOUND:
                    self._stop(NO_SOUND_TEXT)
                self._show()
        except Exception:
            log.exception("The voice conversation failed")
        self._done = True
        if self._chat.listener == self._from_chat:
            self._chat.listener = None
        self._speaker.clear()
        self._writer.shutdown(wait=False, cancel_futures=True)
        self._sayer.shutdown(wait=False, cancel_futures=True)
        self._on_end(reason)

    def _stop(self, reason: str) -> None:
        self._queue.put(("close", reason))
        self._last = time.monotonic()

    def _show(self) -> None:
        if self.deaf:
            phase = "deaf"
        elif self._turn:
            phase = "hearing"
        elif self._speaker.busy:
            phase = "speaking"
        else:
            phase = "thinking" if self._busy or self._making or self._next else "listening"
        now = {"phase": phase, "hint": MUTE_TEXT if self._zeros >= MUTE else ""}
        if now != self._shown:
            self._shown = now
            self._on_change()

    # the microphone
    def _on_sound(self, near: np.ndarray, far: np.ndarray) -> None:
        seconds = len(near) / RATE
        self._zeros = 0.0 if near.any() else self._zeros + seconds
        self._idle = 0.0 if self._turn or self._speaker.busy or self._making else self._idle + seconds
        if self._idle >= IDLE:
            self._stop(IDLE_TEXT)
            self._idle = 0.0
        for block, chance in self._hearing(near, far):  # also while deaf: the echo removal keeps its place
            self.level = max(self.level * 0.85, min(1.0, float(np.sqrt((block**2).mean())) * 10))
            if not self.deaf:
                self._hear(block, chance)
            elif self._turn:
                self._turn = None
                self._speaker.resume()

    def _hear(self, block: np.ndarray, chance: float) -> None:
        self._chances.append(chance)
        turn = self._turn
        if turn is None:
            self._before.append(block)
            speaking = self._speaker.busy
            self._lately = ECHO if speaking else max(0, self._lately - 1)
            young = speaking and self._speaker.played < LEARN
            if speaking and not young:
                self._suspect()
            if self._starts(speaking, young):
                self._turn = _Turn(list(self._before)[-(BEFORE_OVER if speaking else BEFORE):], self._lately > 0, young)
                self._before.clear()
                self._doubt = 0
                self._speaker.pause()  # also keeps a sentence that gets ready now from starting over the user
            return
        if turn.full:
            turn.after.append((block, chance))
            return
        turn.blocks.append(block)
        if chance >= 0.35:
            turn.quiet = 0
            turn.words = None
            turn.look += 1  # a look that is under way is too early
        else:
            turn.quiet += 1
            if turn.quiet == EARLY:
                self._read(turn)
        if len(turn.blocks) >= LONGEST:
            turn.full = True
            self._read(turn)
        self._finish()

    def _starts(self, speaking: bool, young: bool) -> bool:
        if young:
            return sum(one > 0.6 for one in self._chances) >= 7
        if speaking:
            return sum(one > 0.5 for one in self._chances) >= 5
        return sum(one > 0.5 for one in list(self._chances)[-5:]) >= 3

    def _suspect(self) -> None:
        """Lower Claude's voice when someone may be speaking: then they are heard sooner."""
        if sum(one > 0.25 for one in list(self._chances)[-3:]) >= 2:
            self._doubt = DOUBT
        elif self._doubt:
            self._doubt -= 1
        self._speaker.lower(self._doubt > 0)

    def _read(self, turn: _Turn) -> None:
        turn.look += 1
        look, sound = turn.look, np.concatenate(turn.blocks)
        self._work(self._writer, lambda: self._queue.put(("read", turn, look, self._ears.words(sound))))

    def _on_read(self, turn: _Turn, look: int, words: str) -> None:
        if turn is self._turn and look == turn.look:
            turn.words = words
            self._finish()

    def _finish(self) -> None:
        """Ends the turn when it has been quiet for long enough and its words are known."""
        turn = self._turn
        if turn is None or turn.words is None or (turn.quiet < PAUSE and not turn.full):
            return
        words = _plain(turn.words)
        if words and turn.quiet < THINKS and not turn.full and (words[-1] in _UNFINISHED or turn.words.endswith((",", "…", "..."))):
            return
        self._turn = None
        self._chances.clear()
        if all(one in _NOTHING for one in words) or self._echo(turn, words):
            self._speaker.resume()
        else:
            self._said(turn.words)
        for block, chance in turn.after:
            self._hear(block, chance)

    def _echo(self, turn: _Turn, words: list[str]) -> bool:
        """Claude's own voice from the speakers. Short answers count as the user's, as they often repeat Claude's words."""
        if not turn.over or (len(words) < 3 and not turn.young):
            return False
        same = SequenceMatcher(None, words, _plain(self._speaker.recent), autojunk=False).get_matching_blocks()
        return sum(one.size for one in same) >= 0.8 * len(words)

    def _said(self, words: str) -> None:
        if self._speaker.busy or self._making:  # it was cut off
            heard = self._speaker.heard()
            self._note = f'The user interrupted you and heard only this much of your answer: "{heard}"' if heard else "The user spoke before your answer was heard."
        self._silence()
        self._next = f"{self._next} {words}".strip()
        if self._busy:
            self._chat.stop()
        else:
            self._deliver()

    def _deliver(self) -> None:
        reason = ""
        for _ in range(2):  # twice: the answer to a typed message may end between the two questions
            try:
                self._chat.send(self._next, spoken=True, note=self._note)
            except ValueError as error:
                if self._chat.state()["busy"]:  # a typed message was quicker; its end brings this one
                    return
                reason = str(error)
            else:
                self._busy, self._next, self._note = True, "", ""
                return
        self._stop(reason)

    # the chat
    def _silence(self) -> None:
        """Nothing more of this answer is spoken."""
        self._speaker.clear()
        self._sentences = Sentences()
        self._answer += 1
        self._making = 0
        self._doubt = 0
        self._skip = True

    def _on_hush(self) -> None:
        self._silence()
        if self._turn:
            self._speaker.pause()

    def _on_sent(self) -> None:
        """A message went to Claude, typed or spoken."""
        self._on_hush()
        self._busy, self._skip = True, False

    def _on_words(self, words: str, new: bool) -> None:
        if not self._skip:
            for one in [*(self._sentences.end() if new else []), *self._sentences.add(words)]:
                self._say(one)

    def _on_ended(self, problem: str) -> None:
        self._busy = False
        if not self._skip:
            for one in [*self._sentences.end(), *([problem] if problem else [])]:
                self._say(one)
        if self._next:
            self._deliver()

    def _on_new(self) -> None:
        """The chat was emptied, or turned off."""
        self._on_hush()
        self._busy, self._next, self._note = False, "", ""
        if not self._chat.state()["on"]:
            self._stop("")

    # speaking
    def _say(self, text: str) -> None:
        from ..agent.chat import _shown as shown  # without ids and Markdown

        for part in wrap(shown(text), speech.LONGEST):
            self._say_part(part)

    def _say_part(self, text: str) -> None:
        answer = self._answer
        self._making += 1

        def make() -> None:
            sound = np.zeros(0, np.float32)
            if answer == self._answer and not self._done:
                sound = resample(self._mouth.say(text, self._voice()), self._mouth.rate, self._speaker.rate)
            self._queue.put(("made", answer, text, sound))

        self._work(self._sayer, make)

    def _on_made(self, answer: int, text: str, sound: np.ndarray) -> None:
        if answer == self._answer:
            self._making -= 1
            if len(sound):
                self._speaker.add(text, sound)

    def _work(self, where: ThreadPoolExecutor, work: Callable[[], None]) -> None:
        def job() -> None:
            try:
                work()
            except Exception:
                log.exception("The voice conversation failed")
                self._queue.put(("close", BROKEN_TEXT))

        where.submit(job)
