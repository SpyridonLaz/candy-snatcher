"""Start with Windows, settings and program start, all with fakes."""

import socket
import sys
import threading
from pathlib import Path

import pytest

from candy_hub import __main__ as program
from candy_hub import autostart, config, downloader
from candy_hub.app import desktop


@pytest.fixture(autouse=True)
def windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "win32")


def test_autostart_enable_then_disable(registry):
    assert autostart.enabled() is False
    autostart.set_enabled(True)
    assert autostart.enabled() is True and registry.values[autostart.NAME].endswith("--background")
    autostart.set_enabled(False)
    assert autostart.enabled() is False and registry.values == {}


def test_autostart_disable_twice_is_fine(registry):
    autostart.set_enabled(False)
    autostart.set_enabled(False)


def test_autostart_entry_for_another_install_is_not_enabled(registry):
    registry.values[autostart.NAME] = '"C:\\old\\candy-snatcher.exe" --background'
    assert autostart.enabled() is False


def test_autostart_is_off_outside_windows(monkeypatch):
    monkeypatch.setattr(sys, "platform", "linux")
    assert autostart.enabled() is False
    with pytest.raises(OSError):
        autostart.set_enabled(True)


@pytest.mark.parametrize("has_launcher, words", [(True, "candy-snatcher.exe"), (False, "-m candy_hub")])
def test_autostart_command_prefers_launcher(tmp_path, monkeypatch, has_launcher, words):
    if has_launcher:
        (tmp_path / "candy-snatcher.exe").write_bytes(b"")
    monkeypatch.setattr(sys, "executable", str(tmp_path / "python.exe"))
    assert words in autostart.command()


def test_data_dir_follows_candy_home(tmp_path, monkeypatch):
    monkeypatch.setenv("CANDY_HOME", str(tmp_path / "x"))
    assert config.data_dir() == tmp_path / "x"


def test_find_ffmpeg_looks_in_winget_folder(tmp_path, monkeypatch):
    exe = tmp_path / "Microsoft/WinGet/Packages/Gyan.FFmpeg_x/ffmpeg-8/bin/ffmpeg.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"")
    monkeypatch.setattr(config.shutil, "which", lambda name: None)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert config.find_ffmpeg() == str(exe)
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "none"))
    assert config.find_ffmpeg() is None


@pytest.fixture
def busy_port(monkeypatch):
    with socket.socket() as other:
        other.bind(("127.0.0.1", 0))
        other.listen()
        monkeypatch.setattr(config, "PORT", other.getsockname()[1])
        yield


def test_claim_port_returns_none_when_taken(busy_port):
    assert program.claim_port() is None


@pytest.mark.parametrize("arguments, asked", [([], 1), (["--headless"], 1), (["--background"], 0)])
def test_second_start_only_asks_the_running_copy_to_show(busy_port, monkeypatch, tmp_path, arguments, asked):
    calls = []
    monkeypatch.setattr(desktop, "ask_to_show", lambda: calls.append(True))
    monkeypatch.setattr(desktop, "Desktop", lambda hub: pytest.fail("a second start must not build a window"))
    monkeypatch.setattr(program.faulthandler, "enable", lambda file: pytest.fail("a second start must not take the crash log"))
    monkeypatch.setattr(sys, "argv", ["candy-snatcher", *arguments])
    program.main()
    assert len(calls) == asked and not (tmp_path / "home").exists()


class Exit(BaseException):
    """What the faked os._exit(1) raises, so that nothing after it runs."""


@pytest.fixture
def program_run(monkeypatch):
    """Runs main() with a fake server, worker and window. Returns what happened."""
    events, made = [], {}

    class FakeWorker:
        def __init__(self, library):
            self.library = library

        def start(self):
            events.append("worker started")

        def stop(self):
            events.append("worker stopped")
            return made.get("ended", True)

    class FakeLibrary(program.Library):
        def close(self):
            events.append("library closed")
            super().close()

    class Server:
        def __init__(self, settings):
            events.append("server made")
            made["settings"] = settings
            self.quit = threading.Event()

        def run(self, sockets):
            if not made.get("server_dies"):
                self.quit.wait(5)

        @property
        def should_exit(self):
            return self.quit.is_set()

        @should_exit.setter
        def should_exit(self, value):
            events.append("server told to stop")
            self.quit.set()

    class Window:
        def __init__(self, hub):
            made["hub"] = hub
            made["crashes_at_window"] = made.get("crashes")
            events.append("window built")

        def ring(self):
            events.append("rung")

        def run(self, *, hidden):
            events.append(f"window run hidden={hidden}")
            if made.get("window_raises"):
                raise made["window_raises"]

    def exit_(code):
        events.append(f"exit {code}")
        if code:
            raise Exit(code)

    real_create_app = program.create_app

    def create_app(library, worker, access, show, link, agents):
        made["show"] = show
        made["link"] = link
        made["worker"] = worker
        made["agents"] = agents
        return real_create_app(library, worker, access, show, link, agents)

    monkeypatch.setattr(program, "claim_port", lambda: object())
    monkeypatch.setattr(program, "Library", FakeLibrary)
    monkeypatch.setattr(program, "Worker", FakeWorker)
    monkeypatch.setattr(program, "create_app", create_app)
    monkeypatch.setattr(program.uvicorn, "Server", Server)
    monkeypatch.setattr(desktop, "Desktop", Window)
    monkeypatch.setattr(program.logging, "basicConfig", lambda handlers, **kwargs: handlers[0].close())
    monkeypatch.setattr(program.logging, "shutdown", lambda: events.append("log closed"))
    monkeypatch.setattr(program.os, "_exit", exit_)
    # Not the real one: it would take the crash reports of the test run away from pytest.
    monkeypatch.setattr(program.faulthandler, "enable", lambda file: made.update(crashes=file))
    monkeypatch.setattr(sys, "argv", ["candy-snatcher"])
    return events, made


def ran(hidden):
    return ["window built", "server made", "worker started", f"window run hidden={hidden}", "worker stopped",
            "server told to stop", "library closed", "log closed", "exit 0"]


@pytest.mark.parametrize("arguments, hidden", [([], False), (["--background"], True)])
def test_start_shows_the_window_unless_background(program_run, monkeypatch, arguments, hidden):
    monkeypatch.setattr(sys, "argv", ["candy-snatcher", *arguments])
    crash_log = config.data_dir() / "crash.log"
    crash_log.parent.mkdir(parents=True, exist_ok=True)
    crash_log.write_text("an earlier crash\n", encoding="utf-8")
    program.main()
    assert program_run[0] == ran(hidden)
    crashes = program_run[1]["crashes_at_window"]  # on before Qt starts, and still open at the end
    assert Path(crashes.name) == crash_log and not crashes.closed
    crashes.write("this one\n")
    crashes.close()
    assert crash_log.read_text(encoding="utf-8") == "an earlier crash\nthis one\n"


@pytest.mark.parametrize("ended", [True, False])
def test_quit_stops_the_worker_before_the_server_and_closes_the_library(program_run, ended):
    events, made = program_run
    made["ended"] = ended
    program.main()
    assert events == ran(False)


def test_the_web_server_can_ring_the_window_and_shares_its_library(program_run):
    events, made = program_run
    program.main()
    made["show"]()
    assert events[-1] == "rung" and made["hub"].library is made["hub"].access._library


@pytest.mark.parametrize("error", [RuntimeError("no window here"), ImportError("no Qt here")])
def test_a_window_that_cannot_be_built_is_logged_and_nothing_else_starts(program_run, monkeypatch, caplog, error):
    events, _ = program_run

    def broken(hub):
        raise error

    monkeypatch.setattr(desktop, "Desktop", broken)
    with pytest.raises(Exit) as exit_:
        program.main()
    assert exit_.value.args == (1,) and events == ["library closed", "log closed", "exit 1"]
    [record] = [r for r in caplog.records if r.name == "candy_hub.__main__"]
    assert record.getMessage() == "The window could not be opened, so the hub stops"
    assert record.exc_info[1] is error


def test_a_window_that_fails_while_running_is_logged_and_the_hub_stops_cleanly(program_run, caplog):
    events, made = program_run
    made["window_raises"] = RuntimeError("gone")
    program.main()
    [record] = [r for r in caplog.records if r.name == "candy_hub.__main__"]
    assert record.getMessage() == "The window failed, so the hub stops"
    assert events == ran(False)


def test_ctrl_c_stops_cleanly_without_an_error(program_run, caplog):
    events, made = program_run
    made["window_raises"] = KeyboardInterrupt()
    program.main()
    assert events == ran(False) and not [r for r in caplog.records if r.name == "candy_hub.__main__"]


def test_headless_builds_no_window_and_ends_with_the_server(program_run, monkeypatch):
    events, made = program_run
    made["server_dies"] = True
    monkeypatch.setattr(sys, "argv", ["candy-snatcher", "--headless"])
    program.main()
    assert events == ["server made", "worker started", "worker stopped", "server told to stop", "library closed",
                      "log closed", "exit 0"]
    made["show"]()  # /ext/show with no window: does nothing


def test_server_gives_open_connections_three_seconds_at_quit(program_run):
    program.main()
    assert program_run[1]["settings"].timeout_graceful_shutdown == 3


def test_the_old_no_tray_switch_is_gone(program_run, monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["candy-snatcher", "--no-tray"])
    with pytest.raises(SystemExit):
        program.main()
    assert program_run[0] == []


def test_guard_refuses_the_real_youtube_dl_and_outside_connections():
    with pytest.raises(AssertionError, match="real yt-dlp"):
        downloader.answers("https://www.facebook.com/watch/?v=1", ["facebook.*"])
    with socket.socket() as out, pytest.raises(AssertionError, match="network"):
        out.connect(("192.0.2.1", 443))
    with pytest.raises(AssertionError, match="look up"):
        downloader.online()
