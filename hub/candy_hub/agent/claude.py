"""Runs the user's own Claude Code for one chat, with Candy Snatcher's tools and nothing else."""

from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from pathlib import Path

from .. import config
from . import program
from .program import PROMPT, SERVER

TOOLS = f"mcp__{SERVER}__"
MODEL = "sonnet"
RETRIES = 4  # Claude Code itself tries for minutes; after this many the user hears about it

NOT_SIGNED_IN = "Claude Code is not signed in. Open a terminal, type claude, sign in there, and try again."
OFFLINE = "Claude can't be reached. Check your internet connection and try again."
BUSY = "Claude is overloaded right now. Try again in a few minutes."
NOT_LIMITED = "This version of Claude Code can't be held to Candy Snatcher's tools, so the chat was stopped. Look for an update of Candy Snatcher."
NO_TOOLS = "Claude could not connect to Candy Snatcher. Try a new chat."
ENDED = "Claude Code stopped unexpectedly. Send your message again to start it anew."


def find() -> str | None:
    """Claude Code on this PC."""
    names = ("claude.exe", "claude.cmd") if sys.platform == "win32" else ("claude",)
    return program.find(names, [Path.home() / ".local" / "bin", Path(os.environ.get("APPDATA", "")) / "npm"])


def _environment(key: str) -> dict[str, str]:
    """Without settings of another Claude this may run in, and without API keys: those would cost money per word.
    The switches keep this PC's folders, user name and notes out of what Claude is told. There is none for the account's email address."""
    kept = ("CLAUDE_CONFIG_DIR", "CLAUDE_CODE_GIT_BASH_PATH", "CLAUDE_CODE_OAUTH_TOKEN")
    switches = ("ENVIRONMENT_INFO", "CLAUDE_MDS", "AUTO_MEMORY", "NONESSENTIAL_TRAFFIC")
    clean = {name: value for name, value in os.environ.items() if name.upper() in kept or not name.upper().startswith(("CLAUDE", "ANTHROPIC"))}
    return clean | {f"CLAUDE_CODE_DISABLE_{name}": "1" for name in switches} | {"CANDY_KEY": key}


class Claude(program.Program):
    name = "claude"
    ended = ENDED

    def __init__(self, path: str, key: str, on_text: Callable[[str, bool], None], on_end: Callable[[str], None], on_gone: Callable[[str], None]):
        super().__init__(on_text, on_end, on_gone)
        self._checked = False  # it has our tools and no others; before that nothing it says counts
        self._free_at = 0.0  # when the plan's limit ends
        folder = (config.data_dir() / "claude-chat").resolve()
        room = folder / "empty"
        room.mkdir(parents=True, exist_ok=True)
        (folder / "prompt.txt").write_text(PROMPT, "utf-8")
        server = {"type": "http", "url": f"http://{config.HOST}:{config.PORT}/mcp", "headers": {"Authorization": "Bearer ${CANDY_KEY}"}}
        (folder / "tools.json").write_text(json.dumps({"mcpServers": {SERVER: server}}), "utf-8")
        # The paths are as seen from the empty room: a folder name with & or % would not survive a claude.cmd.
        self._start(
            [path, "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--include-partial-messages", "--verbose",
             "--tools", "", "--strict-mcp-config", "--mcp-config", os.path.join("..", "tools.json"), "--setting-sources", "",
             "--permission-mode", "dontAsk", "--allowedTools", f"{TOOLS}*", "--disable-slash-commands", "--no-chrome",
             "--no-session-persistence", "--model", MODEL, "--system-prompt-file", os.path.join("..", "prompt.txt")],
            room, _environment(key), folder / "errors.txt",
        )

    def _ask(self, parts: list[str]) -> None:
        self._free_at = 0.0
        self._outbox.put({"type": "user", "message": {"role": "user", "content": [{"type": "text", "text": part} for part in parts]}})

    def _call_off(self) -> None:
        self._outbox.put({"type": "control_request", "request_id": "stop", "request": {"subtype": "interrupt"}})

    def _hear(self, event: dict) -> None:
        kind, sub = event.get("type"), event.get("subtype")
        if kind == "stream_event":
            inner = event.get("event") or {}
            if inner.get("type") == "content_block_start":
                self._opens = True
            words = (inner.get("delta") or {}).get("text")
            if isinstance(words, str) and self._checked:
                self._wrote(words)
        elif kind == "system" and sub == "init":
            if any(not str(tool).startswith(TOOLS) for tool in event.get("tools") or []):
                self._give_up(NOT_LIMITED)
            elif not event.get("tools"):
                self._give_up(NO_TOOLS)
            else:
                self._checked = True
        elif kind == "system" and sub == "api_retry":
            if (event.get("attempt") or 0) >= RETRIES and not self._problem:
                self._problem = BUSY if event.get("error_status") else OFFLINE
                self._interrupt()
        elif kind == "rate_limit_event":
            info = event.get("rate_limit_info") or {}
            self._free_at = info.get("resetsAt") or 0.0 if info.get("status") == "rejected" else 0.0
        elif kind == "assistant" and event.get("error"):
            self._problem = self._explain(str(event["error"]), event)
        elif kind == "result":
            if event.get("is_error") and not self._problem and not self._stopping:
                self._problem = self._explain("", event)
            problem = self._problem
            self._answered(problem)
            if problem == NOT_SIGNED_IN:
                self._end_process()  # a new one sees the new sign-in

    def _explain(self, code: str, event: dict) -> str:
        if code in ("authentication_failed", "oauth_org_not_allowed"):
            return NOT_SIGNED_IN
        if code == "rate_limit" or self._free_at > time.time():
            when = time.strftime(" It works again on %d %b at %H:%M.", time.localtime(self._free_at)) if self._free_at > time.time() else " Try again later."
            return f"You have used up what your Claude plan allows for now.{when}"
        said = event.get("result")
        if not said:
            said = " ".join(part.get("text", "") for part in (event.get("message") or {}).get("content") or [] if isinstance(part, dict))
        return f"Claude could not answer. {str(said)[:300]}".strip()
