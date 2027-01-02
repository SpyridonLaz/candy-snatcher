"""What the tests of the chat share: the stand-in program, and a chat program that only notes."""

import json
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("claude_standin.py")
GEMINI_SCRIPT = Path(__file__).with_name("gemini_standin.py")


def wait(until, seconds=10):
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, "it did not happen in time"
        time.sleep(0.005)


def alive(pid):
    import pywintypes
    import win32api
    import win32process

    try:
        handle = win32api.OpenProcess(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
    except pywintypes.error:
        return False
    try:
        return win32process.GetExitCodeProcess(handle) == 259  # STILL_ACTIVE
    finally:
        handle.Close()


def kill(pid):
    """Only for processes a test started."""
    import pywintypes
    import win32api

    try:
        handle = win32api.OpenProcess(1, False, pid)  # PROCESS_TERMINATE
        win32api.TerminateProcess(handle, 1)
        handle.Close()
    except pywintypes.error:
        pass


class StandIn:
    def __init__(self, folder):
        self.notes = folder
        self.program = str(folder / "claude.cmd")  # the way npm installs Claude Code
        (folder / "claude.cmd").write_text(f'@"{sys.executable}" "{SCRIPT}" %*\n', "utf-8")

    def _read(self, name):
        path = self.notes / f"{name}.jsonl"
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.endswith("}")]

    def starts(self):
        return self._read("starts")

    def pids(self):
        return [one["pid"] for one in self._read("starts") + self._read("children")]

    def messages(self):
        """The user messages it got, as lists of their text parts."""
        return [[part["text"] for part in one["message"]["message"]["content"]] for one in self._read("lines") if one["message"]["type"] == "user"]

    def interrupts(self):
        return [one["message"] for one in self._read("lines") if one["message"]["type"] == "control_request"]


@pytest.fixture
def standin(tmp_path, monkeypatch):
    yield from _stand_in(StandIn, tmp_path, monkeypatch)


class GeminiStandIn:
    def __init__(self, folder):
        self.notes = folder
        self.program = str(folder / "agy.cmd")
        (folder / "agy.cmd").write_text(f'@"{sys.executable}" "{GEMINI_SCRIPT}" %*\n', "utf-8")

    _read = StandIn._read

    def mode(self, **how):
        """For programs started from now on: new="hold", "signedout", "broken" or "nomodels", models=[...], refuses_model=True."""
        (self.notes / "mode.json").write_text(json.dumps(how), "utf-8")

    def go(self):
        """Lets a held session open."""
        (self.notes / "go").write_text("")

    def starts(self):
        return self._read("gemini_starts")

    def pids(self):
        return [one["pid"] for one in self.starts() + self._read("gemini_children")]

    def lines(self):
        return [one["message"] for one in self._read("gemini_lines")]

    def methods(self):
        return [one["method"] for one in self.lines() if "method" in one]

    def asked(self, method):
        return [one["params"] for one in self.lines() if one.get("method") == method]

    def messages(self):
        """The user messages it got, as lists of their text parts."""
        return [[part["text"] for part in one["prompt"]] for one in self.asked("session/prompt")]


def _stand_in(kind, tmp_path, monkeypatch):
    folder = tmp_path / "stand in"  # with a space, as user folders have
    folder.mkdir(exist_ok=True)
    monkeypatch.setenv("CANDY_STANDIN", str(folder))
    made = kind(folder)
    yield made
    for pid in made.pids():
        if alive(pid):
            kill(pid)


@pytest.fixture
def agy(tmp_path, monkeypatch):
    yield from _stand_in(GeminiStandIn, tmp_path, monkeypatch)


class FakeEngine:
    """Takes the place of claude.Claude: the test says what the program says."""

    def __init__(self, program, key, on_text, on_end, on_gone):
        self.program, self.key = program, key
        self.on_text, self.on_end, self.on_gone = on_text, on_end, on_gone
        self.sent, self.stopped, self.closed, self.waited = [], 0, False, False

    def send(self, parts):
        self.sent.append(parts)

    def stop(self):
        self.stopped += 1

    def close(self):
        self.closed = True

    def gone(self):
        self.waited = True

    def says(self, *words, new=True):
        for number, one in enumerate(words):
            self.on_text(one, new and number == 0)


class Engines(list):
    """Every program the chat started, the newest last."""

    def __call__(self, *args):
        self.append(FakeEngine(*args))
        return self[-1]


class Bearer:
    def __init__(self, key):
        self.headers = {"authorization": f"Bearer {key}"}
