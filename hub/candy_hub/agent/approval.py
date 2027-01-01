"""Things an agent wants to do that wait for the user's Allow or No. The hub does the work, never the agent."""

from __future__ import annotations

import logging
import secrets
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass

log = logging.getLogger(__name__)

LIFETIME = 3600  # seconds a question stays open
MOST_OPEN = 5  # per agent, so one can't keep the others out
NO_LASTS = 600  # seconds after a No in which the same question is not asked again...
MOST_NOS = 3  # ...and after this many, no question at all
KEPT = 200  # answered ones, so the agent can still ask how it went


@dataclass
class Request:
    id: str
    agent_id: int
    agent: str
    title: str  # what happens after Allow
    lines: list[str]  # on what, one per line
    work: Callable[[], str] | None  # returns what was done, in words
    at: float  # on a clock that is never set back
    key: object  # the same key is the same question
    state: str = "waiting"  # waiting, working, done, refused, failed or expired
    result: str = ""
    refused_at: float | None = None


class Requests:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._all: dict[str, Request] = {}  # oldest first
        self._gone: set[int] = set()  # disconnected agents; a call of theirs may still be running

    def _waiting(self) -> list[Request]:
        """With the lock held. Old questions end here."""
        now = time.monotonic()
        for one in self._all.values():
            if one.state == "waiting" and now - one.at >= LIFETIME:
                one.state, one.work = "expired", None
        return [one for one in self._all.values() if one.state == "waiting"]

    def ask(self, who: dict, title: str, lines: list[str], work: Callable[[], str], ids: list[int] | None = None) -> tuple[Request, bool]:
        """The question, and whether it is a new one: asking the same again changes nothing. ids: the items, as titles can be alike.
        Raises ValueError when too many are open, or when the user just said no."""
        key = (title, ids or lines)
        with self._lock:
            if who["id"] in self._gone:
                raise ValueError("This agent is not connected any more.")
            now = time.monotonic()
            waiting = [one for one in self._waiting() if one.agent_id == who["id"]]
            nos = [one for one in self._all.values() if one.agent_id == who["id"] and one.refused_at is not None and now - one.refused_at < NO_LASTS]
            if len(nos) >= MOST_NOS or any(one.key == key for one in nos):
                raise ValueError("The user just said no. Don't ask again; talk about it with the user first. It can be asked again in ten minutes.")
            for one in waiting:
                if one.key == key:
                    return one, False
            if len(waiting) >= MOST_OPEN:
                raise ValueError("Too many requests are waiting for the user already. Wait until some are answered.")
            new = Request(secrets.token_hex(4), who["id"], who["name"], title, lines, work, now, key)
            self._all[new.id] = new
            answered = [one.id for one in self._all.values() if one.state not in ("waiting", "working")]
            for old in answered[: max(0, len(answered) - KEPT)]:
                del self._all[old]
            return new, True

    def waiting(self) -> list[dict]:
        """For the window, oldest first."""
        with self._lock:
            return [{"id": one.id, "agent": one.agent, "title": one.title, "lines": list(one.lines)} for one in self._waiting()]

    def find(self, who: dict, request_id: str) -> Request | None:
        """Only the agent that asked can look."""
        with self._lock:
            self._waiting()
            one = self._all.get(request_id)
            return one if one and one.agent_id == who["id"] else None

    def answer(self, request_id: str, allow: bool) -> Request | None:
        """The user's answer. Does the work when allowed. None: it was no longer waiting."""
        with self._lock:
            one = next((one for one in self._waiting() if one.id == request_id), None)
            if one is None:
                return None
            work, one.work = one.work, None
            one.state = "working" if allow else "refused"
            if not allow:
                one.refused_at = time.monotonic()
        if allow:
            try:
                result, state = work(), "done"
            except ValueError as error:
                result, state = str(error), "failed"
            except Exception:
                log.exception("An allowed request of an agent failed")
                result, state = "That did not work. The details are in the log.", "failed"
            with self._lock:
                one.result, one.state = result, state
        return one

    def drop(self, agent_id: int) -> None:
        """Its agent was disconnected."""
        with self._lock:
            self._gone.add(agent_id)
            for one in self._waiting():
                if one.agent_id == agent_id:
                    one.state, one.work = "refused", None
