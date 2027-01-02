"""Who may talk to the hub: paired extensions and connected AI agents, each with a token of its own kind."""

from __future__ import annotations

import hashlib
import hmac
import secrets
import threading
import time

from starlette.requests import HTTPConnection

from . import config
from .library import Library

CODE_LIFETIME = 300  # seconds
CODE_TRIES = 5


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _token(request: HTTPConnection) -> str:
    scheme, _, token = request.headers.get("authorization", "").partition(" ")
    return token if scheme.lower() == "bearer" else ""


class Access:
    def __init__(self, library: Library):
        self._library = library
        self._lock = threading.Lock()
        self._code: str | None = None
        self._code_until = 0.0
        self._code_tries = 0
        self._lent = 0
        self._guests: dict[str, dict] = {}  # agents the app itself runs, by the hash of their key; only in memory

    @staticmethod
    def host_ok(request: HTTPConnection) -> bool:
        """Blocks DNS rebinding: a website that points its own name at 127.0.0.1."""
        return request.headers.get("host") in {f"127.0.0.1:{config.PORT}", f"localhost:{config.PORT}"}

    def is_extension(self, request: HTTPConnection) -> bool:
        origin = request.headers.get("origin")
        if origin is not None and not origin.startswith("chrome-extension://"):
            return False
        token = _token(request)
        if not token:
            return False
        digest = _hash(token)
        return any([hmac.compare_digest(digest, known) for known in self._library.client_hashes()])

    def client_of(self, token: object) -> int | None:
        """The paired browser this token belongs to."""
        return self._library.client_with(_hash(token)) if isinstance(token, str) and token else None

    # agents
    def new_agent(self, name: str) -> str:
        """A key for one AI agent. Only its hash is kept."""
        token = secrets.token_urlsafe(32)
        self._library.add_agent(name, _hash(token))
        return token

    def lend(self, name: str) -> tuple[str, dict]:
        """A key for an agent that the app runs itself, and who that is: {id, name, links}. links: addresses the user typed.
        Their ids are below zero and never come back."""
        token = secrets.token_urlsafe(32)
        with self._lock:
            self._lent += 1
            who = {"id": -self._lent, "name": name, "links": set()}
            self._guests[_hash(token)] = who
        return token, who

    def take_back(self, who: dict) -> None:
        with self._lock:
            self._guests = {key: one for key, one in self._guests.items() if one is not who}

    def agent_of(self, request: HTTPConnection) -> dict | None:
        """The agent this request comes from, as {id, name}."""
        token = _token(request)
        if not token:
            return None
        digest = _hash(token)
        return self._guests.get(digest) or self._library.agent_with(digest)

    # pairing
    def new_code(self) -> dict:
        with self._lock:
            self._code = f"{secrets.randbelow(10**6):06d}"
            self._code_until = time.time() + CODE_LIFETIME
            self._code_tries = 0
            return {"code": self._code, "seconds": CODE_LIFETIME}

    def redeem(self, code: str, name: str) -> str | None:
        """Trade a valid code for a token. The code works once."""
        with self._lock:
            if self._code is None or time.time() > self._code_until:
                self._code = None
                return None
            self._code_tries += 1
            good = hmac.compare_digest(code.encode(), self._code.encode())
            if good or self._code_tries >= CODE_TRIES:
                self._code = None
            if not good:
                return None
        token = secrets.token_urlsafe(32)
        self._library.add_client(name, _hash(token))
        return token
