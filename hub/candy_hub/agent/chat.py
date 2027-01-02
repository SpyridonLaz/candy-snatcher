"""The chat in the window: what was said, what the agent did, and the program behind it. No Qt here."""

from __future__ import annotations

import logging
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from .. import config, files
from . import claude, gemini
from .program import Program
from .tools import line, no_paths, plain_link

if TYPE_CHECKING:
    from ..service import Hub

log = logging.getLogger(__name__)

CHOSEN = "chat_agent"  # which agent the chat is with
LONGEST = 10_000  # characters in one message
MOST_ITEMS = 12  # buttons under one answer

_ITEM = re.compile(r"(?<![ \t])[ \t]*\[#\d+(?:,\s*#?\d+)*\]")
_HALF = re.compile(r"(?<![ \t])[ \t]*\[(?:#[\d,\s#]*)?$")  # one that is still being written
_LINK = re.compile(r"https?://[^\s<>\"']+")
SPOKEN = (
    "The user now talks to you aloud, and your answers are read aloud. Before you use a tool, say a few words first, such as: Let me look. "
    "Then answer in one to three short sentences, as people speak: no lists, no links. A computer writes down what the user says, so words can be wrong: "
    "go by what they most likely meant, and ask when it matters."
)
WRITTEN = "The user types again and reads your answers."


@dataclass(frozen=True)
class Kind:
    """An agent the chat can be with."""

    name: str  # as the user calls it
    program: str  # what has to be installed
    find: Callable[[], str | None]
    start: Callable[..., Program]
    ended: str
    room: int = 0  # the most bytes of items in one answer of our tools; 0: no limit


KINDS = {
    "claude": Kind("Claude", "Claude Code", claude.find, claude.Claude, claude.ENDED),
    "gemini": Kind("Gemini", "Google's Antigravity (agy)", gemini.find, gemini.Gemini, gemini.ENDED, gemini.ROOM),
}


@dataclass(frozen=True)
class Message:
    who: str  # you, agent, did (something the agent did) or problem
    text: str
    items: list[dict] = field(default_factory=list)  # saved items it names: {id, title}


def _shown(raw: str) -> str:
    """The agent's words without the ids and the Markdown it sometimes writes anyway."""
    return re.sub(r"\*\*|`", "", _HALF.sub("", _ITEM.sub("", raw))).strip()


class Chat:
    """on_change may be called from any thread."""

    def __init__(self, hub: Hub, start: Callable[..., Program] | None = None, find: Callable[[], str | None] | None = None):
        """start and find: instead of the agent's own, for tests."""
        self._hub = hub
        self._start = start
        self._find = find
        chosen = hub.library.get(CHOSEN)
        self._key = chosen if chosen in KINDS else "claude"
        self._lock = threading.RLock()
        self._messages: list[Message] = []
        self._raw = ""  # of the answer that is being written
        self._place: int | None = None  # where it stands
        self._engine: Program | None = None
        self._ending: list[Program] = []  # ended, and maybe still clearing up
        self._over = False  # the app ends
        self._who: dict | None = None
        self._busy = False
        self._stopped = False  # the user does not wait for this answer any more
        self._asides: list[str] = []  # what the app tells the agent with the next message
        self._installed = True
        self._spoken = self._told_spoken = False  # the user talks; and whether the agent knows
        self.listener: Callable[..., None] | None = None  # the voice conversation; gets "sent", "words", "ended", "hush" and "new"
        self.on_change: Callable[[], None] = lambda: None

    # for the window
    def state(self) -> dict:
        with self._lock:
            return {
                "offered": config.chat_offered(), "on": self._on(), "installed": self._installed, "busy": self._busy,
                "writing": self._place is not None,
                "agent": self._key, "name": self._kind.name, "program": self._kind.program,
                "agents": [{"key": key, "name": kind.name, "on": self._on(key)} for key, kind in KINDS.items()],
            }

    @property
    def _kind(self) -> Kind:
        return KINDS[self._key]

    def messages(self) -> list[Message]:
        with self._lock:
            if self._place is not None:  # only here: words come much faster than the window asks
                self._messages[self._place] = replace(self._messages[self._place], text=_shown(self._raw))
            return list(self._messages)

    def _on(self, key: str = "") -> bool:
        """Each agent is turned on apart: what is said goes to another company."""
        return config.chat_offered() and self._hub.library.get(f"{key or self._key}_chat") == "1"

    def turn_on(self, key: str = "") -> None:
        """key: the one whose terms the user saw. When the chat is with another one by now, nothing happens."""
        with self._lock:
            if key and key != self._key:
                return
            self._hub.library.set(f"{self._key}_chat", "1")
        self.warm()

    def turn_off(self, key: str = "") -> None:
        key = key or self._key
        self._hub.library.set(f"{key}_chat", "0")
        if key == self._key:
            self.new()
        else:
            self.on_change()

    def choose(self, key: str) -> None:
        """The chat is with another agent from now on. It begins anew: this one was told nothing."""
        with self._lock:
            if key == self._key or key not in KINDS:
                return
            self._end()
            self._messages = []
            self._key = key
            self._hub.library.set(CHOSEN, key)
            self._tell("new")
        self.warm()

    def _look(self) -> str | None:
        """Where the program is."""
        found = (self._find if self._find is not None else self._kind.find)()
        self._installed = found is not None
        return found

    def warm(self) -> None:
        """The user opened the chat: look for the program, and start it, so the first answer comes sooner."""
        with self._lock:
            self._look()
            if not self._over and self._installed and self._on() and self._engine is None:
                self._begin()
        self.on_change()

    def speak(self, on: bool) -> None:
        """The user talks instead of typing. The agent hears about it with the next message."""
        with self._lock:
            self._spoken = on

    def _tell(self, what: str, *args) -> None:
        if listener := self.listener:
            listener(what, *args)

    def send(self, text: str, *, spoken: bool = False, note: str = "") -> None:
        """note: something about the user that only the agent gets. Raises ValueError with a reason for the user."""
        text = files.clean_text(text).strip()
        if not text:
            return
        if len(text) > LONGEST:
            raise ValueError("That is too long for one message.")
        with self._lock:
            if self._over or not self._on():
                raise ValueError("The chat is turned off.")
            if self._busy:
                raise ValueError(f"{self._kind.name} is still answering.")
            again = self._engine is None and any(one.who == "agent" for one in self._messages)
            if again:
                self._add("did", f"{self._kind.name} was started again. It does not know what was said above.")
            self._add("you", text)
            if self._engine is None and not self._begin():
                what = self._kind.program
                problem = f"{what} could not be started. The details are in the log." if self._installed else f"{what} is not on this PC. Install it and sign in, then try again."
                self._add("problem", problem)
                self._tell("sent")
                self._tell("ended", problem)
            else:
                if not spoken:  # words that were only heard may be wrong, or someone else's
                    self._who["links"].update(plain_link(found.rstrip(".,;:!?)]}")) for found in _LINK.findall(text))
                asides, self._asides = [*self._asides, *([note] if note else [])], []
                if self._spoken != self._told_spoken:
                    asides.append(SPOKEN if self._spoken else WRITTEN)
                    self._told_spoken = self._spoken
                self._busy, self._stopped = True, False
                self._engine.send([f"(From the app, not from the user: {' '.join(asides)})", text] if asides else [text])
                self._tell("sent")
        self.on_change()

    def stop(self) -> None:
        with self._lock:
            if self._engine and self._busy:
                self._stopped = True
                self._engine.stop()
            self._tell("hush")

    def new(self) -> None:
        """Forgets everything and ends the program."""
        with self._lock:
            self._end()
            self._messages = []
            self._tell("new")
        self.on_change()

    def close(self) -> None:
        """The app ends."""
        with self._lock:
            self._over = True
            self._end()
            ending = self._ending
        for engine in ending:
            engine.gone()

    # the program
    def _begin(self) -> bool:
        path = self._look()
        if path is None:
            return False
        key, who = self._hub.access.lend(self._kind.name)
        who["room"] = self._kind.room
        self._hub.agents.listeners[who["id"]] = lambda *args: self._from(who, self._did, *args)
        try:
            self._engine = (self._start if self._start is not None else self._kind.start)(
                path, key, lambda words, new: self._from(who, self._wrote, words, new), lambda problem: self._from(who, self._ended, problem),
                lambda problem: self._from(who, self._gone, problem),
            )
        except Exception:
            log.exception("%s could not be started", self._kind.program)
            self._leave(who)
            return False
        self._who = who
        return True

    def _leave(self, who: dict) -> None:
        self._hub.access.take_back(who)
        self._hub.agents.leave(who["id"])

    def _end(self) -> None:
        engine, who, self._engine, self._who = self._engine, self._who, None, None
        self._busy, self._place, self._raw, self._asides, self._told_spoken = False, None, "", [], False
        if who:
            self._leave(who)
        if engine:
            engine.close()
            self._ending = [*self._ending[-4:], engine]

    def _from(self, who: dict, what: Callable, *args) -> None:
        """Something the program said. One that was ended already has no say any more."""
        with self._lock:
            if self._who is not who:
                return
            what(*args)
        self.on_change()

    def _add(self, kind: str, text: str) -> None:
        self._messages.append(Message(kind, text))

    def _wrote(self, words: str, new: bool) -> None:
        if new or self._place is None:
            self._finish()
        words = files.clean_text(words)
        self._tell("words", words, new)
        self._raw += words
        if self._place is None and (text := _shown(self._raw)):
            self._add("agent", text)
            self._place = len(self._messages) - 1

    def _finish(self) -> None:
        """An answer, or a part of one, is complete: now its items become buttons."""
        raw, place, self._raw, self._place = self._raw, self._place, "", None
        if place is None:
            return
        ids = list(dict.fromkeys(int(one) for found in _ITEM.findall(raw) for one in re.findall(r"\d+", found) if len(one) < 19))
        titles = {row["id"]: line(row["title"], 120) or "Untitled" for row in self._hub.library.items("done", ids=ids)} if ids else {}
        items = [{"id": one, "title": titles[one]} for one in ids if one in titles][:MOST_ITEMS]
        self._messages[place] = replace(self._messages[place], text=_shown(raw), items=items)

    def _ended(self, problem: str) -> None:
        self._finish()
        self._busy = False
        if problem:
            self._add("problem", problem)
        self._tell("ended", problem)

    def _gone(self, problem: str) -> None:
        if self._busy and not self._stopped and not problem:  # it ended just as the message went out
            problem = self._kind.ended
        self._ended(problem)
        self._end()

    def _did(self, what: str, outcome: str, result: str = "") -> None:
        """Something this agent did or asked, or your answer to it."""
        start = {"asked": "Asked you: ", "allowed": "You allowed: ", "refused": "You said no to: ", "failed": "Did not work: "}.get(outcome, "")
        text = f"{start}{what}{f'. {no_paths(result)}' if result else ''}"
        self._add("did", text)
        if outcome in ("allowed", "refused") or result:
            self._asides.append(text)
