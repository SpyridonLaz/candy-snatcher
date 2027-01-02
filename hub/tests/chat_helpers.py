"""What the tests of the chat share: the stand-in program, and a chat program that only notes."""

import json
import sys
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).with_name("claude_standin.py")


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
    folder = tmp_path / "stand in"  # with a space, as user folders have
    folder.mkdir()
    monkeypatch.setenv("CANDY_STANDIN", str(folder))
    made = StandIn(folder)
    yield made
    for pid in made.pids():
        if alive(pid):
            kill(pid)


class FakeEngine:
    """Takes the place of claude.Claude: the test says what the program says."""

    def __init__(self, program, key, on_text, on_end, on_gone):
        self.program, self.key = program, key
        self.on_text, self.on_end, self.on_gone = on_text, on_end, on_gone
        self.sent, self.stopped, self.closed = [], 0, False

    def send(self, parts):
        self.sent.append(parts)

    def stop(self):
        self.stopped += 1

    def close(self):
        self.closed = True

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
