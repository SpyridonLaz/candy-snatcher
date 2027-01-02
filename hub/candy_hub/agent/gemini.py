"""Runs the user's own Gemini (agy, the Antigravity program) for one chat, with Candy Snatcher's tools and nothing else.

It is spoken to over ACP, its official way for other windows. It gets a settings folder of its own for every chat, because it
writes conversations to disk; that folder goes when the chat ends. Its sign-in is elsewhere and is never touched."""

from __future__ import annotations

import itertools
import json
import logging
import os
import re
import secrets
import shutil
import sys
import threading
import time
from collections.abc import Callable
from pathlib import Path

from .. import __version__, config
from . import program
from .program import PROMPT, SERVER

log = logging.getLogger(__name__)

AGENT = "candy-snatcher"
MODELS = ("gemini-4-hydrogen-low", "gemini-4-carbon-low")  # the first that the account has; else its own choice
ROOM = 8000  # bytes of items in one answer of our tools. Longer answers go to a file it can't read, and it is told the file's path
SILENCE = 60  # seconds without a sign of life. It says nothing while Google refuses it for a limit
FORBIDDEN = ("command", "write_file", "read_file", "read_url", "execute_url", "download_url")
HARMLESS = {"manage_task", "list_resources", "read_resource"}  # it always has these; they only reach its own tasks and our server

NOT_SIGNED_IN = "Gemini is not signed in. Open a terminal, type agy, sign in there, and try again."
NO_MODELS = "Gemini can't be used right now. Check your internet connection, and that you are signed in: open a terminal and type agy."
SILENT = "Gemini does not answer. Google may be busy, or your plan's limit is reached: agy usage in a terminal shows it."
LIMIT = "You have used up what your Google plan allows for now. agy usage in a terminal shows when it works again."
BUSY = "Gemini is overloaded right now. Try again in a few minutes."
NOT_LIMITED = "This version of Gemini can't be held to Candy Snatcher's tools, so the chat was stopped. Look for an update of Candy Snatcher."
ENDED = "Gemini stopped unexpectedly. Send your message again to start it anew."

_ERROR = re.compile(r"\n⚠ (.+)", re.S)  # it writes its own problems as if the model said them, but then the answer has no "usage"


def find() -> str | None:
    """Gemini's program on this PC."""
    return program.find(("agy.exe",) if sys.platform == "win32" else ("agy",), [Path(os.environ.get("LOCALAPPDATA", "")) / "agy" / "bin"])


def _folder() -> Path:
    return (config.data_dir() / "gemini-chat").resolve()


def _remove(folder: Path) -> None:
    for _ in range(20):  # Windows lets go of an ended program's files a moment later
        shutil.rmtree(folder, ignore_errors=True)
        if not folder.exists():
            return
        time.sleep(0.1)
    log.warning("A Gemini conversation could not be removed from %s", folder)


def clean() -> None:
    """What a crash left behind. Only at the start, when no chat runs."""
    for left in list(_folder().glob("*")):  # not what a chat makes meanwhile
        _remove(left)


def _environment() -> dict[str, str]:
    """Without settings of another Gemini, and without API keys: those would cost money per word."""
    return {name: value for name, value in os.environ.items() if not name.upper().startswith(("GEMINI", "GOOGLE", "ANTIGRAVITY", "AGY"))}


def _explain(text: str) -> str:
    if re.search(r"UNAUTHENTICATED|PERMISSION_DENIED|code 40[13]\b", text):
        return NOT_SIGNED_IN
    if re.search(r"RESOURCE_EXHAUSTED|code 429\b|quota|exhausted", text, re.I):
        return LIMIT
    if re.search(r"UNAVAILABLE|code 5\d\d\b|overloaded", text):
        return BUSY
    return f"Gemini could not answer. {' '.join(text.split())[:300]}"


class Gemini(program.Program):
    name = "gemini"
    ended = ENDED

    def __init__(self, path: str, key: str, on_text: Callable[[str, bool], None], on_end: Callable[[str], None], on_gone: Callable[[str], None]):
        super().__init__(on_text, on_end, on_gone)
        from .mcp import described  # takes over a second to load

        self._key = key
        self._numbers = itertools.count(1)
        self._calls: dict[int, Callable[[dict | None, dict | None], None]] = {}  # what to do with each answer
        self._lock = threading.Lock()  # over the two below
        self._session = ""
        self._waiting: list[str] | None = None  # a message from before it was ready
        self._heard_at = 0.0
        self._held = ""  # words that may be its own problem; the end of the answer tells
        self._home = _folder() / secrets.token_hex(4)
        self._room = self._home / "empty"
        self._room.mkdir(parents=True)
        rules = json.dumps({"permissions": {"allow": [f"mcp({SERVER}/*)"], "deny": [f"{one}(*)" for one in FORBIDDEN]}})
        for where in (self._home, self._home / "antigravity-cli"):
            where.mkdir(exist_ok=True)
            (where / "settings.json").write_text(rules, "utf-8")
        agents = self._home / "config" / "agents"
        agents.mkdir(parents=True)
        (agents / f"{AGENT}.md").write_text(
            f"---\nname: {AGENT}\ndescription: The assistant inside Candy Snatcher.\ntools: []\nmainAgent: true\nsubagent: false\nexcludeDefaultComponents: true\n---\n"
            f"{PROMPT}\nCall the tools with call_mcp_tool, ServerName \"{SERVER}\", and the ToolNames and Arguments below (? may be left out). "
            f"These are all there are, so never look for files about them.\n{described()}\n", "utf-8",
        )
        try:
            self._begin(path)
        except BaseException:
            _remove(self._home)
            raise

    def _begin(self, path: str) -> None:
        self._start(
            [path, "acp", "--sandbox", "--agent", AGENT, "--gemini-dir", str(self._home), "--include-default-customizations=false", "--disable-telemetry"],
            self._room, _environment(), self._home / "errors.txt",
        )
        self._call("initialize", {"protocolVersion": 1, "clientCapabilities": {}, "clientInfo": {"name": AGENT, "version": __version__}}, self._greeted)

    # the lines
    def _call(self, method: str, params: dict, then: Callable[[dict | None, dict | None], None]) -> None:
        number = next(self._numbers)
        self._calls[number] = then
        self._outbox.put({"jsonrpc": "2.0", "id": number, "method": method, "params": params})

    def _greeted(self, result: dict | None, error: dict | None) -> None:
        server = {"type": "http", "name": SERVER, "url": f"http://{config.HOST}:{config.PORT}/mcp", "headers": [{"name": "Authorization", "value": f"Bearer {self._key}"}]}
        self._call("session/new", {"cwd": str(self._room), "mcpServers": [server]}, self._opened)

    def _opened(self, result: dict | None, error: dict | None) -> None:
        if error or not result:
            self._give_up(NOT_SIGNED_IN if (error or {}).get("code") == -32000 else _explain(str((error or {}).get("message") or "")))
            return
        models = [one.get("modelId") for one in (result.get("models") or {}).get("availableModels") or []]
        if not models:
            self._give_up(NO_MODELS)
            return
        if wanted := next((one for one in MODELS if one in models), None):
            self._call("session/set_model", {"sessionId": result["sessionId"], "modelId": wanted}, lambda result, error: None)
        with self._lock:
            self._session = result["sessionId"]
            waiting, self._waiting = self._waiting, None
        if waiting:
            self._prompt(waiting)

    def _ask(self, parts: list[str]) -> None:
        self._heard_at, self._held = time.monotonic(), ""
        self._watch(self._turn, SILENCE)
        with self._lock:
            if not self._session:
                self._waiting = parts
                return
        self._prompt(parts)

    def _prompt(self, parts: list[str]) -> None:
        turn = self._turn

        def done(result: dict | None, error: dict | None) -> None:
            if turn != self._turn or not self._answering:
                return
            if error and not self._problem:
                self._problem = _explain(str(error.get("message") or ""))
            if self._held and not (result or {}).get("usage"):
                self._problem = self._problem or _explain(_ERROR.match(self._held)[1])
                self._held = ""
            self._let_go()
            problem = self._problem
            self._answered(problem)
            if problem == NOT_SIGNED_IN:
                self._end_process()  # a new one sees the new sign-in

        self._call("session/prompt", {"sessionId": self._session, "prompt": [{"type": "text", "text": part} for part in parts]}, done)

    def _call_off(self) -> None:
        with self._lock:
            waited, self._waiting = self._waiting is not None, None
        if waited:  # it never got the message
            self._answered(self._problem)
        else:
            self._outbox.put({"jsonrpc": "2.0", "method": "session/cancel", "params": {"sessionId": self._session}})

    def _watch(self, turn: int, seconds: float) -> None:
        def look() -> None:
            if self._closed or not self._answering or self._turn != turn or self._stopping or self._problem:
                return
            left = SILENCE - (time.monotonic() - self._heard_at)
            if left > 0:
                self._watch(turn, left)
            else:
                self._problem = SILENT
                self._interrupt()

        timer = threading.Timer(max(0.05, seconds), look)
        timer.daemon = True
        timer.start()

    def _hear(self, event: dict) -> None:
        self._heard_at = time.monotonic()
        method, number = event.get("method"), event.get("id")
        params = event.get("params") or {}
        if method is None:
            if then := self._calls.pop(number, None):
                then(event.get("result"), event.get("error"))
        elif number is not None:
            self._refuse(number, method, params)
        elif method == "session/update":
            self._told(params.get("update") or {})

    def _refuse(self, number: object, method: str, params: dict) -> None:
        """What it is allowed needs no question, so every question is about something else."""
        if method == "session/request_permission":
            no = next((one.get("optionId") for one in params.get("options") or [] if str(one.get("kind", "")).startswith("reject")), None)
            self._outbox.put({"jsonrpc": "2.0", "id": number, "result": {"outcome": {"outcome": "selected", "optionId": no} if no else {"outcome": "cancelled"}}})
        else:
            self._outbox.put({"jsonrpc": "2.0", "id": number, "error": {"code": -32601, "message": "Not offered here."}})

    def _told(self, update: dict) -> None:
        kind = update.get("sessionUpdate")
        if kind == "agent_message_chunk":
            words = (update.get("content") or {}).get("text")
            if not isinstance(words, str):
                return
            self._let_go()  # more came, so it was part of the answer
            if _ERROR.match(words):
                self._held = words
            else:
                self._wrote(words)
        elif kind in ("tool_call", "tool_call_update"):
            self._let_go()
            self._opens = True
            used = update.get("rawInput") or {}
            ours = update.get("name") == "call_mcp_tool" and used.get("ServerName") == SERVER or update.get("name") in HARMLESS
            if update.get("status") in ("in_progress", "completed") and not ours:  # its own tools are unknown to it; one that starts means the limits don't hold
                log.error("Gemini used %s", update.get("name"))
                self._give_up(NOT_LIMITED)

    def _let_go(self) -> None:
        held, self._held = self._held, ""
        self._wrote(held)

    def _cleared(self) -> None:
        _remove(self._home)
