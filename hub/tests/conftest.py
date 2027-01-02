"""Shared fixtures. No test touches the real registry, home folder, network or windows."""

import collections
import os
import socket
import sys
import time
import types

import pytest
import yt_dlp

# Before anything imports Qt: no test ever opens a window on the screen.
os.environ["QT_QPA_PLATFORM"] = "offscreen"
# Without a screen Qt has no fonts of its own, and text without a font has the wrong size.
os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"))

from candy_hub.library import Library

Usage = collections.namedtuple("Usage", "total used free")


class FakeKey:
    def __init__(self, registry):
        self.registry = registry

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_winreg() -> types.SimpleNamespace:
    values: dict[str, str] = {}

    def set_value(key, name, reserved, kind, value):
        values[name] = value

    def query_value(key, name):
        if name not in values:
            raise FileNotFoundError(name)
        return values[name], 1

    def delete_value(key, name):
        if name not in values:
            raise FileNotFoundError(name)
        del values[name]

    return types.SimpleNamespace(
        values=values,
        HKEY_CURRENT_USER=1,
        REG_SZ=1,
        OpenKey=lambda root, path: FakeKey(values),
        CreateKey=lambda root, path: FakeKey(values),
        SetValueEx=set_value,
        QueryValueEx=query_value,
        DeleteValue=delete_value,
    )


class Clock:
    def __init__(self, now=1_900_000_000.0):
        self.now = now

    def __call__(self):
        return self.now


def _local_only(real):
    def guarded(self, *args):
        address = args[-1]
        if isinstance(address, tuple) and address[0] not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"a test tried to reach the network: {address}")
        return real(self, *args)

    return guarded


@pytest.fixture(autouse=True)
def isolation(tmp_path, monkeypatch):
    registry = fake_winreg()
    monkeypatch.setitem(sys.modules, "winreg", registry)
    monkeypatch.setenv("CANDY_HOME", str(tmp_path / "home"))

    for method in ("connect", "connect_ex", "sendto"):
        monkeypatch.setattr(socket.socket, method, _local_only(getattr(socket.socket, method)))

    class NoYoutubeDL:
        """A test that needs yt-dlp replaces this with its own fake."""

        def __init__(self, *args, **kwargs):
            raise AssertionError("a test reached the real yt-dlp")

    monkeypatch.setattr(yt_dlp, "YoutubeDL", NoYoutubeDL)

    real_lookup = socket.getaddrinfo

    def local_names(host, *args, **kwargs):
        if host not in (None, "127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"a test tried to look up a name: {host}")
        return real_lookup(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", local_names)
    for name in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        monkeypatch.delenv(name, raising=False)
    return registry


@pytest.fixture
def registry(isolation):
    return isolation


@pytest.fixture
def clock(monkeypatch):
    clock = Clock()
    monkeypatch.setattr(time, "time", clock)
    return clock


@pytest.fixture
def free_space(monkeypatch):
    """Controls what the drive reports as free."""
    space = {"free": 500 * 1024**3}
    monkeypatch.setattr("shutil.disk_usage", lambda path: Usage(10**12, 0, space["free"]))
    return space


@pytest.fixture
def library(tmp_path):
    library = Library(tmp_path / "home" / "library.db")
    yield library
    library.close()


@pytest.fixture
def archive(tmp_path, library):
    folder = tmp_path / "archive"
    folder.mkdir()
    library.set("archive_dir", str(folder))
    return folder


@pytest.fixture(scope="session")
def qapp():
    """One Qt application for the whole run; Qt allows no second one."""
    from PySide6.QtQuickControls2 import QQuickStyle
    from PySide6.QtWidgets import QApplication

    QQuickStyle.setStyle("Basic")  # as desktop.py does, before any screen is loaded
    return QApplication.instance() or QApplication(["candy-tests"])


def pump(app, until, seconds=10):
    """Runs Qt's events until `until()` is true. Real time: time.time may be faked."""
    end = time.monotonic() + seconds
    while True:
        app.processEvents()
        if until():
            return
        if time.monotonic() > end:
            raise AssertionError("the window did not get there in time")
        time.sleep(0.005)


def _is_standin(path) -> bool:
    """A stand-in lies in the folder where it writes its notes. The variable alone says nothing about the program that is started."""
    notes = os.environ.get("CANDY_STANDIN")
    return bool(notes) and os.path.normcase(os.path.dirname(os.path.abspath(path))) == os.path.normcase(os.path.abspath(notes))


def guard_agents(monkeypatch):
    """The body of no_real_agent, apart so that a test can see that it catches."""
    from candy_hub.agent import program

    real, caught = program.subprocess.Popen, []

    def start(command, *args, **more):
        name = os.path.splitext(os.path.basename(str(command[0])))[0].lower()
        if name in ("claude", "agy") and not _is_standin(str(command[0])):
            caught.append(command[0])
            raise OSError("a test started a real agent")
        return real(command, *args, **more)

    monkeypatch.setattr(program, "subprocess", types.SimpleNamespace(**{**vars(program.subprocess), "Popen": start}))
    yield
    assert not caught, f"this test started the real {caught}"


@pytest.fixture(autouse=True)
def no_real_agent(monkeypatch):
    """A test that forgets its stand-in must fail, never start the user's own Claude or Gemini: that costs their plan."""
    yield from guard_agents(monkeypatch)
