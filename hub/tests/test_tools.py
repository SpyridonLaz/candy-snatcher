"""tools: getting ffmpeg and Deno. Small zips come from a web server on this PC; nothing real is fetched."""

import errno
import hashlib
import http.client
import io
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
import yt_dlp
from yt_dlp.globals import supported_js_runtimes
from yt_dlp.utils import _jsruntime

from candy_hub import config, downloader, tools
from candy_hub.access import Access
from candy_hub.service import Hub
from candy_hub.voice.parts import VOICE
from helpers import FakeDownload, make_worker

REAL_FINDERS = dict(tools.FINDERS)
REAL_STARTS = tools._starts
NEW = b"the new program" * 100


def zipped(entries):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, data in entries.items():
            archive.writestr(name, data)
    return out.getvalue()


ZIP = zipped({"pack/readme.txt": b"hello", "pack/bin/ffmpeg.exe": NEW, "pack/bin/other.exe": b"no"})


@pytest.fixture(autouse=True)
def started(monkeypatch):
    """The stand-in files are not programs, so they are said to start. Holds what was asked of which file."""
    asked = []
    monkeypatch.setattr(tools, "_starts", lambda path, ask: asked.append((Path(path).name, ask)) or True)
    return asked


@pytest.fixture
def real_starts(monkeypatch):
    monkeypatch.setattr(tools, "_starts", REAL_STARTS)


def wait(until, seconds=10):
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, "did not happen in time"
        time.sleep(0.005)


@pytest.fixture
def server(monkeypatch):
    """A web server on this PC. `pages` maps a path to what to do with the request."""
    monkeypatch.setenv("no_proxy", "*")
    pages = {}

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            pages[self.path](self)

        def log_message(self, *args):
            pass

    made = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    made.daemon_threads = True
    threading.Thread(target=made.serve_forever, args=(0.01,), daemon=True).start()
    made.pages, made.release = pages, threading.Event()
    made.url = lambda path: f"http://127.0.0.1:{made.server_address[1]}{path}"
    yield made
    made.release.set()
    made.shutdown()
    made.server_close()


def send(body, *, status=200, length=None):
    def page(request):
        request.send_response(status)
        if length != "none":
            request.send_header("Content-Length", str(len(body) if length is None else length))
        request.end_headers()
        request.wfile.write(body)

    return page


def stalls(server, body, *, then_finishes):
    """Sends half, waits for server.release, then sends the rest or drops the connection."""
    def page(request):
        request.send_response(200)
        request.send_header("Content-Length", str(len(body)))
        request.end_headers()
        request.wfile.write(body[: len(body) // 2])
        request.wfile.flush()
        server.release.wait(10)
        if then_finishes:
            try:
                request.wfile.write(body[len(body) // 2:])
            except OSError:
                pass  # the other side gave up

    return page


def tool(server, body=ZIP, *, key="ffmpeg", page=None, **changed):
    path = f"/{key}.zip"
    server.pages[path] = page or send(body)
    values = {"key": key, "name": key.title(), "why": "w", "exe": f"{key}.exe", "url": server.url(path),
              "size": len(body), "sha256": hashlib.sha256(body).hexdigest()}
    return tools.Tool(**{**values, **changed})


def run_install(made, on_progress=lambda percent: None, stop=None):
    return tools.install(made, on_progress, stop or threading.Event())


def present():
    """Every file in the tools folder."""
    folder = config.tools_dir()
    return sorted(p.name for p in folder.iterdir()) if folder.exists() else []


def old_exe():
    config.tools_dir().mkdir(parents=True)
    (config.tools_dir() / "ffmpeg.exe").write_bytes(b"old")


# install()
def test_install_puts_only_the_named_program_in_the_tools_folder(server):
    seen = []
    target = run_install(tool(server), seen.append)
    assert target == config.tools_dir() / "ffmpeg.exe" and target.read_bytes() == NEW
    assert present() == ["ffmpeg.exe"]
    assert seen and seen == sorted(seen) and 0 <= seen[-1] <= 99


def test_install_ignores_the_folder_the_program_has_inside_the_zip(server, tmp_path):
    run_install(tool(server, zipped({"../../ffmpeg.exe": NEW, "../evil.txt": b"x"})))
    assert present() == ["ffmpeg.exe"]
    assert [p for p in tmp_path.rglob("*") if p.name in ("ffmpeg.exe", "evil.txt")] == [config.tools_dir() / "ffmpeg.exe"]


def test_install_follows_a_redirect(server):
    def moved(request):
        request.send_response(302)
        request.send_header("Location", "/real.zip")
        request.end_headers()

    made = tool(server, page=moved)
    server.pages["/real.zip"] = send(ZIP)
    assert run_install(made).read_bytes() == NEW


def test_install_replaces_an_older_program(server):
    old_exe()
    assert run_install(tool(server)).read_bytes() == NEW


NOT_EXPECTED = "not the expected file, so it was not installed. Try again later."
UNREACHABLE = "could not be downloaded. Check the internet connection, then try again."
NOT_AVAILABLE = "is not available for download right now. Try again later."


@pytest.mark.parametrize("changed, page, said", [
    ({"sha256": "0" * 64}, None, NOT_EXPECTED),
    ({}, send(ZIP + b"more", length="none"), NOT_EXPECTED),
    ({}, send(ZIP[:-10]), UNREACHABLE),
    ({}, send(ZIP[: len(ZIP) // 2], length=len(ZIP)), UNREACHABLE),
    ({}, send(b"gone", status=404), NOT_AVAILABLE),
    ({}, send(b"busy", status=503), NOT_AVAILABLE),
    ({}, lambda request: None, UNREACHABLE),
], ids=["wrong hash", "too long", "too short", "dropped", "not found", "unavailable", "hung up"])
def test_install_refuses_and_keeps_the_old_program(server, changed, page, said):
    old_exe()
    with pytest.raises(ValueError, match=said):
        run_install(tool(server, page=page, **changed))
    assert present() == ["ffmpeg.exe"] and (config.tools_dir() / "ffmpeg.exe").read_bytes() == b"old"


def test_install_without_a_connection_says_so(server):
    made = tool(server)
    server.shutdown()
    server.server_close()
    with pytest.raises(ValueError, match=UNREACHABLE):
        run_install(made)
    assert present() == []


def test_install_refuses_a_zip_without_the_program(server):
    with pytest.raises(ValueError, match="does not hold ffmpeg.exe"):
        run_install(tool(server, zipped({"bin/ffprobe.exe": b"x"})))
    assert present() == []


def full(*args, **kwargs):
    raise OSError(errno.ENOSPC, "No space left on device")


def test_a_full_drive_while_unpacking_is_named(server, monkeypatch):
    old_exe()
    monkeypatch.setattr(tools.shutil, "copyfileobj", full)
    with pytest.raises(ValueError, match="^The drive is full.$"):
        run_install(tool(server))
    assert present() == ["ffmpeg.exe"]


def test_a_full_drive_while_downloading_is_named(server):
    with pytest.raises(ValueError, match="^The drive is full.$"):
        run_install(tool(server), full)  # stands in for the write that fails
    assert present() == []


def test_a_program_that_cannot_be_replaced_is_reported(server, monkeypatch):
    old_exe()

    def in_use(source, target):
        raise PermissionError(errno.EACCES, "Access is denied")

    monkeypatch.setattr(tools.os, "replace", in_use)
    with pytest.raises(ValueError, match="Ffmpeg could not be saved: Access is denied"):
        run_install(tool(server))
    assert present() == ["ffmpeg.exe"] and (config.tools_dir() / "ffmpeg.exe").read_bytes() == b"old"


def test_cancel_after_the_download_still_keeps_the_old_program(server, monkeypatch):
    old_exe()
    stop = threading.Event()
    real = shutil.copyfileobj

    def copy(*args):
        real(*args)
        stop.set()

    monkeypatch.setattr(tools.shutil, "copyfileobj", copy)
    with pytest.raises(tools.Cancelled):
        run_install(tool(server), stop=stop)
    assert present() == ["ffmpeg.exe"] and (config.tools_dir() / "ffmpeg.exe").read_bytes() == b"old"


NOT_STARTING = "does not start on this PC, so it was not installed. Windows or a virus scanner may be blocking it."


def test_the_new_program_is_tried_before_it_replaces_the_old_one(server, monkeypatch):
    old_exe()
    seen = []

    def starts(path, ask):
        seen.append((Path(path).name, ask, Path(path).read_bytes(), (config.tools_dir() / "ffmpeg.exe").read_bytes()))
        return True

    monkeypatch.setattr(tools, "_starts", starts)
    run_install(tool(server, ask="-say"))
    assert seen == [("ffmpeg.part.exe", "-say", NEW, b"old")]


def test_a_new_program_that_does_not_start_leaves_the_old_one(server, real_starts):
    old_exe()
    with pytest.raises(ValueError, match=f"^Ffmpeg {NOT_STARTING}$"):
        run_install(tool(server))
    assert present() == ["ffmpeg.exe"] and (config.tools_dir() / "ffmpeg.exe").read_bytes() == b"old"


@pytest.mark.skipif(sys.platform != "win32", reason="uses a Windows program")
def test_a_real_program_passes_the_check_and_is_installed(server, real_starts):
    program = (Path(os.environ["WINDIR"]) / "System32" / "curl.exe").read_bytes()
    assert run_install(tool(server, zipped({"bin/ffmpeg.exe": program}))).read_bytes() == program


def test_an_ffmpeg_on_path_is_still_found_when_the_new_one_does_not_start(server, monkeypatch):
    monkeypatch.setattr(tools, "FINDERS", {"ffmpeg": REAL_FINDERS["ffmpeg"]})
    monkeypatch.setattr(config.shutil, "which", lambda name: str(Path("elsewhere") / "ffmpeg.exe"))
    monkeypatch.setattr(tools, "_starts", lambda path, ask: not path.endswith(".part.exe"))
    managed, done = manage(tool(server))
    finish(managed.install("ffmpeg"))
    assert one(managed)["problem"] == f"Ffmpeg {NOT_STARTING}" and done == []
    managed.look()
    assert (one(managed)["found"], one(managed)["problem"]) == ("Found on this PC.", "")


def test_cancel_while_the_new_program_is_tried_keeps_the_old_one(server, monkeypatch):
    old_exe()
    stop = threading.Event()
    monkeypatch.setattr(tools, "_starts", lambda path, ask: stop.set() or True)
    with pytest.raises(tools.Cancelled):
        run_install(tool(server), stop=stop)
    assert present() == ["ffmpeg.exe"] and (config.tools_dir() / "ffmpeg.exe").read_bytes() == b"old"


def test_only_the_file_with_exactly_the_program_name_is_taken(server):
    made = tool(server, zipped({"bin/notffmpeg.exe": b"wrong", "bin/ffmpeg.exe": NEW}))
    assert run_install(made).read_bytes() == NEW


def test_a_file_that_only_ends_like_the_program_does_not_count(server):
    with pytest.raises(ValueError, match="does not hold ffmpeg.exe"):
        run_install(tool(server, zipped({"bin/notffmpeg.exe": b"wrong"})))
    assert present() == []


def locked(monkeypatch):
    """Working files can't be removed, as when a virus scanner holds them."""
    real = Path.unlink

    def unlink(path, *args, **kwargs):
        if ".part." in path.name:
            raise PermissionError(errno.EACCES, "Access is denied")
        real(path, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)


def test_a_failed_cleanup_keeps_the_real_reason(server, monkeypatch):
    locked(monkeypatch)
    with pytest.raises(ValueError, match=NOT_EXPECTED):
        run_install(tool(server, sha256="0" * 64))


def test_a_leftover_that_cannot_be_removed_does_not_stop_the_start(monkeypatch):
    config.tools_dir().mkdir(parents=True)
    (config.tools_dir() / "ffmpeg.part.zip").write_bytes(b"x")
    locked(monkeypatch)
    tools.Tools()
    assert present() == ["ffmpeg.part.zip"]


def test_leftovers_of_an_interrupted_install_are_cleared_at_start():
    config.tools_dir().mkdir(parents=True)
    for name in ("ffmpeg.part.zip", "ffmpeg.part.exe", "deno.part.zip", "ffmpeg.exe", "deno.exe"):
        (config.tools_dir() / name).write_bytes(b"x")
    tools.Tools()
    assert present() == ["deno.exe", "ffmpeg.exe"]


# the download itself
def endless(server, *, length=None):
    """Keeps sending for a few seconds. `ran_out` is set when nobody hung up before the end."""
    ran_out = threading.Event()

    def page(request):
        request.send_response(200)
        if length:
            request.send_header("Content-Length", str(length))
        request.end_headers()
        try:
            for _ in range(300):
                request.wfile.write(b"x" * 1000)
                request.wfile.flush()
                if server.release.wait(0.01):
                    return
        except OSError:
            return
        ran_out.set()

    return page, ran_out


def test_cancel_ends_a_long_download_early(server):
    page, ran_out = endless(server, length=10**9)
    stop = threading.Event()
    with pytest.raises(tools.Cancelled):
        run_install(tool(server, page=page, size=10**9), lambda percent: stop.set(), stop)
    assert not ran_out.is_set() and present() == []


def test_an_answer_that_never_ends_is_cut_off(server):
    page, ran_out = endless(server)
    with pytest.raises(ValueError, match=NOT_EXPECTED):
        run_install(tool(server, page=page, size=1500))
    assert not ran_out.is_set() and present() == []


def test_the_download_has_a_time_limit_and_trusts_the_chosen_certificates(server, monkeypatch):
    seen, context = {}, object()

    def urlopen(url, **options):
        seen.update(options, url=url)
        raise OSError("no")

    monkeypatch.setattr(tools, "_trust", lambda: context)
    monkeypatch.setattr(tools.urllib.request, "urlopen", urlopen)
    made = tool(server)
    with pytest.raises(ValueError, match=UNREACHABLE):
        run_install(made)
    assert seen["url"] == made.url and seen["context"] is context and 0 < seen["timeout"] <= 60


def test_certificates_are_checked():
    context = tools._trust()
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname


def nonsense(request):
    request.wfile.write(b"nonsense\r\n\r\n")


def bad_chunk(request):
    request.send_response(200)
    request.send_header("Transfer-Encoding", "chunked")
    request.end_headers()
    request.wfile.write(b"zz\r\n")


@pytest.mark.parametrize("page, cause", [
    (nonsense, http.client.BadStatusLine), (bad_chunk, http.client.IncompleteRead),
], ids=["on open", "on read"])
def test_a_garbled_answer_counts_as_not_downloaded(server, page, cause):
    with pytest.raises(ValueError, match=UNREACHABLE) as raised:
        run_install(tool(server, page=page))
    assert isinstance(raised.value.__cause__, cause) and present() == []


# Tools
@pytest.fixture
def finders(monkeypatch):
    """A program is there when it is in the tools folder. `broken`: installed but does not start."""
    state = {"broken": False}

    def finder(key):
        def find():
            there = (config.tools_dir() / f"{key}.exe").is_file() and not state["broken"]
            return "Installed by Candy Snatcher." if there else ""

        return find

    monkeypatch.setattr(tools, "FINDERS", {key: finder(key) for key in ("ffmpeg", "deno")})
    return state


def manage(*made):
    done = []
    return tools.Tools(lambda: done.append(True), made), done


def one(managed, key="ffmpeg"):
    return next(entry for entry in managed.state() if entry["key"] == key)


def finish(thread):
    thread.join(10)
    assert not thread.is_alive()


def test_state_before_looking_is_unchecked(server):
    managed, _ = manage(tool(server))
    assert managed.state() == [{"key": "ffmpeg", "name": "Ffmpeg", "why": "w", "size": len(ZIP), "checked": False,
                                "found": "", "installing": False, "stopping": False, "percent": 0, "problem": ""}]


def test_look_says_what_is_missing_and_what_is_there(server, finders):
    managed, _ = manage(tool(server), tool(server, key="deno"))
    config.tools_dir().mkdir(parents=True)
    (config.tools_dir() / "deno.exe").write_bytes(b"x")
    managed.look()
    assert [(e["checked"], e["found"]) for e in managed.state()] == [
        (True, ""), (True, "Installed by Candy Snatcher.")]


def test_a_finished_install_is_found_and_announced_once(server, finders):
    managed, done = manage(tool(server))
    finish(managed.install("ffmpeg"))
    state = one(managed)
    assert (state["found"], state["installing"], state["problem"]) == ("Installed by Candy Snatcher.", False, "")
    assert done == [True]


def test_progress_shows_while_installing_and_a_second_install_is_ignored(server, finders):
    managed, done = manage(tool(server, page=stalls(server, ZIP, then_finishes=True)))
    thread = managed.install("ffmpeg")
    wait(lambda: one(managed)["percent"] > 0)
    assert one(managed)["installing"] is True and one(managed)["percent"] < 100
    assert managed.install("ffmpeg") is None
    server.release.set()
    finish(thread)
    assert done == [True]


def test_two_programs_install_at_once(server, finders):
    deno = zipped({"deno.exe": b"deno"})
    managed, done = manage(
        tool(server, page=stalls(server, ZIP, then_finishes=True)),
        tool(server, deno, key="deno", page=stalls(server, deno, then_finishes=True)))
    threads = [managed.install("ffmpeg"), managed.install("deno")]
    assert [entry["installing"] for entry in managed.state()] == [True, True]
    server.release.set()
    for thread in threads:
        finish(thread)
    assert present() == ["deno.exe", "ffmpeg.exe"] and done == [True, True]


def test_cancel_stops_without_a_problem_and_without_announcing(server, finders):
    old_exe()
    managed, done = manage(tool(server, page=stalls(server, ZIP, then_finishes=True)))
    thread = managed.install("ffmpeg")
    wait(lambda: one(managed)["percent"] > 0)
    managed.cancel("ffmpeg")
    server.release.set()
    finish(thread)
    assert (one(managed)["installing"], one(managed)["problem"], done) == (False, "", [])
    assert present() == ["ffmpeg.exe"] and (config.tools_dir() / "ffmpeg.exe").read_bytes() == b"old"


def test_cancel_leaves_no_problem_when_the_connection_then_drops(server, finders):
    managed, done = manage(tool(server, page=stalls(server, ZIP, then_finishes=False)))
    thread = managed.install("ffmpeg")
    wait(lambda: one(managed)["percent"] > 0)
    managed.cancel("ffmpeg")
    server.release.set()
    finish(thread)
    assert done == [] and present() == []
    assert one(managed)["problem"] == ""


def test_stopping_shows_from_cancel_until_the_install_has_ended(server, finders):
    managed, _ = manage(tool(server, page=stalls(server, ZIP, then_finishes=True)))
    thread = managed.install("ffmpeg")
    wait(lambda: one(managed)["percent"] > 0)
    assert one(managed)["stopping"] is False
    managed.cancel("ffmpeg")
    assert (one(managed)["installing"], one(managed)["stopping"]) == (True, True)
    server.release.set()
    finish(thread)
    assert (one(managed)["installing"], one(managed)["stopping"]) == (False, False)


def test_a_cancel_during_the_final_look_still_announces_the_program(server, finders, monkeypatch):
    managed, done = manage(tool(server))
    look = tools.FINDERS["ffmpeg"]

    def cancels():
        managed.cancel("ffmpeg")
        return look()

    monkeypatch.setitem(tools.FINDERS, "ffmpeg", cancels)
    finish(managed.install("ffmpeg"))
    assert done == [True] and present() == ["ffmpeg.exe"]
    assert (one(managed)["found"], one(managed)["problem"]) == ("Installed by Candy Snatcher.", "")


def test_a_new_install_starts_again_at_zero_percent(server, finders):
    managed, _ = manage(tool(server))
    finish(managed.install("ffmpeg"))
    assert one(managed)["percent"] > 0

    def silent(request):
        server.release.wait(10)

    server.pages["/ffmpeg.zip"] = silent
    thread = managed.install("ffmpeg")
    assert one(managed)["percent"] == 0
    server.release.set()
    finish(thread)


def slow_look(monkeypatch):
    """The first check of ffmpeg waits for `release`, and answers with what was there before it began."""
    calls, entered, release = [], threading.Event(), threading.Event()

    def find():
        there = "there" if (config.tools_dir() / "ffmpeg.exe").is_file() else ""
        calls.append(there)
        if len(calls) == 1:
            entered.set()
            release.wait(5)
        return there

    monkeypatch.setattr(tools, "FINDERS", {"ffmpeg": find})
    return calls, entered, release


def test_a_second_look_returns_at_once_and_one_told_to_wait_does_not(server, monkeypatch):
    calls, entered, release = slow_look(monkeypatch)
    managed, _ = manage(tool(server))
    first = threading.Thread(target=managed.look, daemon=True)
    first.start()
    assert entered.wait(5)
    managed.look()
    assert first.is_alive() and len(calls) == 1
    waiting = threading.Thread(target=managed.look, kwargs={"wait": True}, daemon=True)
    waiting.start()
    waiting.join(0.1)
    assert waiting.is_alive() and len(calls) == 1
    release.set()
    finish(first)
    finish(waiting)
    assert len(calls) == 2


def test_an_install_waits_for_a_running_look_and_then_looks_again(server, monkeypatch):
    calls, entered, release = slow_look(monkeypatch)
    managed, done = manage(tool(server))
    first = threading.Thread(target=managed.look, daemon=True)
    first.start()
    assert entered.wait(5)
    thread = managed.install("ffmpeg")
    wait(lambda: present() == ["ffmpeg.exe"])
    thread.join(0.2)
    assert thread.is_alive() and done == []
    release.set()
    finish(thread)
    finish(first)
    assert (one(managed)["found"], one(managed)["problem"], done) == ("there", "", [True])


def test_cancel_when_nothing_runs_does_nothing(server, finders):
    managed, done = manage(tool(server))
    managed.cancel("ffmpeg")
    finish(managed.install("ffmpeg"))
    assert done == [True]


def test_try_again_clears_the_old_problem(server, finders):
    managed, done = manage(tool(server, page=send(b"", status=503)))
    finish(managed.install("ffmpeg"))
    assert one(managed)["problem"] == f"Ffmpeg {NOT_AVAILABLE}"
    assert one(managed)["installing"] is False and done == []
    server.pages["/ffmpeg.zip"] = stalls(server, ZIP, then_finishes=True)
    thread = managed.install("ffmpeg")
    assert one(managed)["problem"] == ""
    server.release.set()
    finish(thread)
    assert (one(managed)["problem"], done) == ("", [True])


def test_finding_the_program_elsewhere_clears_the_problem(server, finders):
    managed, _ = manage(tool(server, page=send(b"", status=503)))
    finish(managed.install("ffmpeg"))
    config.tools_dir().mkdir(parents=True, exist_ok=True)
    (config.tools_dir() / "ffmpeg.exe").write_bytes(b"x")
    managed.look()
    assert one(managed)["problem"] == ""


def test_a_program_that_does_not_start_is_a_problem(server, finders):
    finders["broken"] = True
    managed, done = manage(tool(server))
    finish(managed.install("ffmpeg"))
    assert one(managed)["problem"] == "Ffmpeg was installed but does not start on this PC." and done == []


def test_an_ffmpeg_that_does_not_start_is_a_problem(server, monkeypatch, real_starts):
    """With the real check. The downloaded file is not a program at all."""
    monkeypatch.setattr(tools, "FINDERS", REAL_FINDERS)
    managed, done = manage(tool(server))
    finish(managed.install("ffmpeg"))
    assert one(managed)["problem"] == f"Ffmpeg {NOT_STARTING}"
    assert done == [] and present() == []


def test_an_unexpected_error_is_a_problem_and_ends_the_install(server, monkeypatch):
    def broken():
        raise RuntimeError("boom")

    monkeypatch.setattr(tools, "FINDERS", {"ffmpeg": broken})
    managed, done = manage(tool(server))
    finish(managed.install("ffmpeg"))
    assert one(managed)["problem"] == "That did not work. The details are in the log."
    assert one(managed)["installing"] is False and done == []


def test_a_finished_install_wakes_the_worker(server, finders, library, monkeypatch):
    worker = make_worker(library, FakeDownload())
    woken = []
    monkeypatch.setattr(worker, "wake", lambda: woken.append(True))
    hub = Hub(library, worker, Access(library))
    hub.tools._tools = {"ffmpeg": tool(server)}
    finish(hub.tools.install("ffmpeg"))
    assert woken == [True]


def test_the_hub_state_lists_both_programs(library, free_space):
    hub = Hub(library, make_worker(library, FakeDownload()), Access(library))
    assert [(e["key"], e["checked"]) for e in hub.state()["tools"]] == [("ffmpeg", False), ("deno", False)]


# the pinned downloads
@pytest.mark.parametrize("pinned", tools.TOOLS, ids=lambda t: t.key)
def test_every_download_is_pinned(pinned):
    assert pinned.url.startswith("https://github.com/") and "/latest/" not in pinned.url
    assert pinned.url.endswith(".zip") and pinned.size > 1_000_000 and re.fullmatch(r"[0-9a-f]{64}", pinned.sha256)


def test_each_program_is_asked_for_its_version_the_way_it_understands():
    assert {t.key: t.ask for t in tools.TOOLS} == {"ffmpeg": "-version", "deno": "--version"}


def test_the_build_script_can_read_the_ffmpeg_address_and_checksum():
    root = Path(__file__).parents[2]
    script = (root / "packaging" / "build.ps1").read_text(encoding="utf-8")
    [pattern] = re.findall(r"tools\.py -Pattern '([^']+)'", script)
    source = Path(tools.__file__).read_text(encoding="utf-8")
    assert re.findall(pattern, source, re.MULTILINE) == [tools.FFMPEG_URL, tools.FFMPEG_SHA256]


# where the programs are looked for
def test_ffmpeg_from_settings_comes_before_path_and_after_the_packaged_one(tmp_path, monkeypatch):
    monkeypatch.setattr(config.shutil, "which", lambda name: "on-path")
    assert config.find_ffmpeg() == "on-path"
    old_exe()
    assert config.find_ffmpeg() == str(config.tools_dir() / "ffmpeg.exe")
    (tmp_path / "ffmpeg.exe").write_bytes(b"x")
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path), raising=False)
    assert config.find_ffmpeg() == str(tmp_path / "ffmpeg.exe")


@pytest.mark.parametrize("where, said", [
    ("tools", "Installed by Candy Snatcher."), ("packed", "Came with Candy Snatcher."), ("bin", "Found on this PC."),
])
def test_ffmpeg_says_where_it_comes_from(tmp_path, monkeypatch, where, said):
    monkeypatch.setattr(sys, "_MEIPASS", str(tmp_path / "packed"), raising=False)
    folder = config.tools_dir() if where == "tools" else tmp_path / where
    monkeypatch.setattr(config, "find_ffmpeg", lambda: str(folder / "ffmpeg.exe"))
    monkeypatch.setattr(tools, "_starts", lambda path, ask: True)
    assert REAL_FINDERS["ffmpeg"]() == said


@pytest.mark.parametrize("name, content, starts", [
    ("good.cmd", b"@exit /b 0", True), ("bad.cmd", b"@exit /b 1", False), ("junk.exe", b"not a program", False),
    ("missing.exe", None, False),
], ids=["exits 0", "exits 1", "not a program", "no file"])
def test_a_program_starts_only_when_it_runs_and_exits_well(tmp_path, name, content, starts):
    if content is not None:
        (tmp_path / name).write_bytes(content)
    assert REAL_STARTS(str(tmp_path / name), "--version") is starts


def test_a_program_is_asked_with_the_given_word(tmp_path):
    (tmp_path / "picky.cmd").write_bytes(b'@if "%1"=="-version" exit /b 0\r\n@exit /b 1\r\n')
    assert REAL_STARTS(str(tmp_path / "picky.cmd"), "-version") is True
    assert REAL_STARTS(str(tmp_path / "picky.cmd"), "--version") is False


def test_a_program_that_hangs_does_not_count_as_starting(monkeypatch):
    def hangs(command, **options):
        assert command == ["x", "-version"] and options["timeout"] > 0
        raise subprocess.TimeoutExpired(command, options["timeout"])

    monkeypatch.setattr(tools.subprocess, "run", hangs)
    assert REAL_STARTS("x", "-version") is False


def test_asking_a_program_opens_no_console_window(monkeypatch):
    seen = {}

    def run(command, **options):
        seen.update(options)
        return subprocess.CompletedProcess(command, 0)

    monkeypatch.setattr(tools.subprocess, "run", run)
    assert REAL_STARTS("x", "--version") is True
    assert seen.get("creationflags", 0) == getattr(subprocess, "CREATE_NO_WINDOW", 0)


def test_a_missing_ffmpeg_is_not_found(monkeypatch):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    assert REAL_FINDERS["ffmpeg"]() == ""


def test_the_installed_deno_is_handed_to_yt_dlp_first():
    assert list(config.js_runtimes().items()) == [("deno", {}), ("node", {}), ("bun", {})]
    config.tools_dir().mkdir(parents=True)
    (config.tools_dir() / "deno.exe").write_bytes(b"x")
    assert config.js_runtimes()["deno"] == {"path": str(config.tools_dir() / "deno.exe")}


def test_downloads_use_the_installed_deno(tmp_path, monkeypatch):
    seen = []

    class Capture:
        def __init__(self, options):
            seen.append(options)
            raise downloader.Stopped

    monkeypatch.setattr(yt_dlp, "YoutubeDL", Capture)
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    config.tools_dir().mkdir(parents=True)
    (config.tools_dir() / "deno.exe").write_bytes(b"x")
    with pytest.raises(downloader.Stopped):
        downloader.download("u", tmp_path, None, lambda percent: None)
    assert seen[0]["js_runtimes"]["deno"] == {"path": str(config.tools_dir() / "deno.exe")}


@pytest.fixture
def versions(monkeypatch):
    """The runtimes that answer on this made-up PC, with what `--version` prints. yt-dlp's own rules judge it."""
    printed = {}
    monkeypatch.setattr(_jsruntime, "_get_exe_version_output",
                        lambda path, args, **more: printed.get(Path(path).stem.lower(), False))
    assert {"deno", "node", "bun"} <= set(supported_js_runtimes.value)
    return printed


ELSEWHERE = "Found on this PC."


@pytest.mark.parametrize("printed, said", [
    ({}, ""),
    ({"deno": "deno 2.9.10"}, ELSEWHERE),
    ({"node": "v22.0.0"}, ELSEWHERE + " Node.js does this job."),
    ({"bun": "1.2.11"}, ELSEWHERE + " Bun does this job."),
    ({"deno": "deno 2.2.9", "node": "v21.9.0", "bun": "1.2.10"}, ""),
    ({"deno": "deno 1.0.0", "node": "v24.1.0"}, ELSEWHERE + " Node.js does this job."),
], ids=["none", "deno", "node", "bun", "all too old", "old deno, new node"])
def test_a_script_runner_counts_only_when_yt_dlp_supports_it(versions, printed, said):
    versions.update(printed)
    assert REAL_FINDERS["deno"]() == said


def test_the_installed_deno_is_said_to_be_ours(versions):
    versions["deno"] = "deno 2.9.10"
    config.tools_dir().mkdir(parents=True)
    (config.tools_dir() / "deno.exe").write_bytes(b"x")
    assert REAL_FINDERS["deno"]() == "Installed by Candy Snatcher."


# several files used as they come (a Pack)
def pack(server, folder, *bodies, **serve):
    """A Pack of these files, below `folder`; file n is data/n.bin."""
    parts = []
    for number, body in enumerate(bodies):
        server.pages[f"/{number}.bin"] = serve.get(f"serve{number}", send(body))
        parts.append(tools.Part("The voice", f"data/{number}.bin", server.url(f"/{number}.bin"), len(body), hashlib.sha256(body).hexdigest()))
    return tools.Pack("voice", "Voice", "why", lambda: folder, tuple(parts))


def files(folder):
    return sorted(path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_file())


ONE_BODY, TWO_BODY = b"1" * 300_000, b"2" * 100_000


def test_a_pack_is_installed_below_its_folder_and_found_as_installed(server, tmp_path):
    made = pack(server, tmp_path / "voice", ONE_BODY, TWO_BODY)
    managed = manage(made)
    finish(managed[0].install("voice"))
    assert files(tmp_path / "voice") == ["data/0.bin", "data/1.bin"]
    assert (tmp_path / "voice" / "data" / "1.bin").read_bytes() == TWO_BODY
    entry = one(managed[0], "voice")
    assert entry["found"] == "Installed by Candy Snatcher." and not entry["problem"] and not entry["installing"]
    assert entry["size"] == made.size == 400_000 and made.complete()


def test_the_progress_of_a_pack_never_goes_back_and_stays_below_100(server, tmp_path):
    made = pack(server, tmp_path / "voice", ONE_BODY, TWO_BODY)
    seen = []
    tools.install_pack(made, seen.append, threading.Event())
    assert seen == sorted(seen) and 0 <= seen[0] and seen[-1] == 99


def test_a_file_with_the_wrong_content_never_gets_its_name(server, tmp_path):
    made = pack(server, tmp_path / "voice", ONE_BODY, TWO_BODY, serve1=send(b"3" * len(TWO_BODY)))
    managed = manage(made)
    finish(managed[0].install("voice"))
    assert files(tmp_path / "voice") == ["data/0.bin"], "the finished file stays, nothing of the bad one"
    entry = one(managed[0], "voice")
    assert entry["found"] == "" and NOT_EXPECTED in entry["problem"]
    assert not made.complete()


def test_the_next_try_fetches_only_what_is_missing(server, tmp_path):
    made = pack(server, tmp_path / "voice", ONE_BODY, TWO_BODY, serve1=send(b"", status=404))
    managed = manage(made)
    finish(managed[0].install("voice"))
    assert one(managed[0], "voice")["problem"]
    server.pages["/0.bin"] = send(b"", status=500)  # asking again would fail
    server.pages["/1.bin"] = send(TWO_BODY)
    finish(managed[0].install("voice"))
    assert made.complete() and not one(managed[0], "voice")["problem"]


def test_a_file_of_the_wrong_size_is_not_found_and_is_replaced(server, tmp_path):
    made = pack(server, tmp_path / "voice", ONE_BODY)
    (tmp_path / "voice" / "data").mkdir(parents=True)
    (tmp_path / "voice" / "data" / "0.bin").write_bytes(b"short")
    assert not made.complete()
    tools.install_pack(made, lambda percent: None, threading.Event())
    assert (tmp_path / "voice" / "data" / "0.bin").read_bytes() == ONE_BODY


def test_cancelling_a_pack_keeps_finished_files_and_removes_the_part(server, tmp_path):
    made = pack(server, tmp_path / "voice", ONE_BODY, TWO_BODY)
    server.pages["/1.bin"] = stalls(server, TWO_BODY, then_finishes=True)
    managed = manage(made)
    working = managed[0].install("voice")
    wait(lambda: (tmp_path / "voice" / "data" / "1.bin.part").is_file())
    assert not (tmp_path / "voice" / "data" / "1.bin").exists()
    managed[0].cancel("voice")
    server.release.set()
    finish(working)
    assert files(tmp_path / "voice") == ["data/0.bin"]
    assert not one(managed[0], "voice")["problem"] and one(managed[0], "voice")["found"] == ""


def test_a_part_left_by_a_quit_is_removed_at_the_next_look(server, tmp_path):
    made = pack(server, tmp_path / "voice", ONE_BODY, TWO_BODY)
    (tmp_path / "voice" / "data").mkdir(parents=True)
    (tmp_path / "voice" / "data" / "1.bin.part").write_bytes(b"half")
    manage(made)[0].look()
    assert files(tmp_path / "voice") == []


def test_a_full_drive_leaves_no_part(server, tmp_path, monkeypatch):
    made = pack(server, tmp_path / "voice", ONE_BODY)

    def replace(source, target):
        raise OSError(errno.ENOSPC, "full")

    monkeypatch.setattr(tools.os, "replace", replace)
    with pytest.raises(ValueError, match="The drive is full."):
        tools.install_pack(made, lambda percent: None, threading.Event())
    assert files(tmp_path / "voice") == []


def test_the_message_about_a_wrong_voice_file_reads_well(server, tmp_path):
    server.pages["/x.bin"] = send(b"wrong")
    name = VOICE.parts[0].name
    made = tools.Pack("voice", VOICE.name, "why", lambda: tmp_path / "voice", (tools.Part(name, "x.bin", server.url("/x.bin"), 5, "0" * 64),))
    with pytest.raises(ValueError) as error:
        tools.install_pack(made, lambda percent: None, threading.Event())
    assert "The The" not in str(error.value), str(error.value)


def test_a_pack_cancelled_when_a_file_has_just_arrived_does_not_keep_it(server, tmp_path, monkeypatch):
    made = pack(server, tmp_path / "voice", ONE_BODY)
    stop = threading.Event()

    def fetch(part, working, progress, event):
        working.write_bytes(ONE_BODY)
        stop.set()

    monkeypatch.setattr(tools, "_fetch", fetch)
    with pytest.raises(tools.Cancelled):
        tools.install_pack(made, lambda percent: None, stop)
    assert files(tmp_path / "voice") == []
