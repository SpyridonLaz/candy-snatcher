"""Who may talk to the hub: paired extensions, with a token."""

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


class Access:
    def __init__(self, library: Library):
        self._library = library
        self._lock = threading.Lock()
        self._code: str | None = None
        self._code_until = 0.0
        self._code_tries = 0

    @staticmethod
    def host_ok(request: HTTPConnection) -> bool:
        """Blocks DNS rebinding: a website that points its own name at 127.0.0.1."""
        return request.headers.get("host") in {f"127.0.0.1:{config.PORT}", f"localhost:{config.PORT}"}

    def is_extension(self, request: HTTPConnection) -> bool:
        origin = request.headers.get("origin")
        if origin is not None and not origin.startswith("chrome-extension://"):
            return False
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not token:
            return False
        digest = _hash(token)
        return any([hmac.compare_digest(digest, known) for known in self._library.client_hashes()])

    def client_of(self, token: object) -> int | None:
        """The paired browser this token belongs to."""
        return self._library.client_with(_hash(token)) if isinstance(token, str) and token else None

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
