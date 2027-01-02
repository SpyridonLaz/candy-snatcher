"""The separate programs the hub needs: what is there, and getting what is missing.

Every download is a fixed version with a known checksum. A file that differs is never unpacked.
"""

from __future__ import annotations

import errno
import hashlib
import http.client
import logging
import os
import shutil
import ssl
import subprocess
import sys
import threading
import urllib.error
import urllib.request
import zipfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path, PurePosixPath

from . import config

log = logging.getLogger(__name__)

# packaging/build.ps1 reads these two, so the setup ships the same build. It has no GPL parts.
FFMPEG_URL = "https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-11-30-12-45/ffmpeg-n9.1-7-gb19b76de55-win64-lgpl-9.1.zip"
FFMPEG_SHA256 = "b6542fbb6d391bab3c52f77210e2403b3804b90241c3099f8497d8f4ca772536"


@dataclass(frozen=True)
class Tool:
    key: str
    name: str
    why: str
    exe: str  # the one file taken out of the zip
    url: str
    size: int  # of the zip, in bytes
    sha256: str
    ask: str = "--version"  # makes it say its version and stop


@dataclass(frozen=True)
class Part:
    name: str  # what the user is told when it can't be had
    file: str
    url: str
    size: int
    sha256: str


@dataclass(frozen=True)
class Pack:
    """Several files that are used as they come, each in its own place below one folder."""

    key: str
    name: str
    why: str
    folder: Callable[[], Path]
    parts: tuple[Part, ...]

    @property
    def size(self) -> int:
        return sum(part.size for part in self.parts)

    def has(self, part: Part) -> bool:
        """Only a checked file ever gets this name, so the size is enough."""
        try:
            return (self.folder() / part.file).stat().st_size == part.size
        except OSError:
            return False

    def complete(self) -> bool:
        return all(self.has(part) for part in self.parts)


TOOLS = (
    Tool(
        "ffmpeg", "ffmpeg", "Puts videos together and makes the still pictures. Nothing is downloaded without it.",
        "ffmpeg.exe", FFMPEG_URL, 178_485_182, FFMPEG_SHA256, "-version",
    ),
    Tool(
        "deno", "Deno", "Runs the scripts of sites such as YouTube, which may refuse a video without it.",
        "deno.exe", "https://github.com/denoland/deno/releases/download/v2.9.10/deno-x86_64-pc-windows-msvc.zip",
        44_231_544, "a450f28de01bcad49005eb4a1963883e871c19a0a1f642292882e5d079f3482d",
    ),
)


class Cancelled(Exception):
    """The user stopped the installation."""


def _where(path: str) -> str:
    if Path(path).parent == config.tools_dir():
        return "Installed by Candy Snatcher."
    if (packed := getattr(sys, "_MEIPASS", None)) and Path(path).parent == Path(packed):
        return "Came with Candy Snatcher."
    return "Found on this PC."


def _find_ffmpeg() -> str:
    path = config.find_ffmpeg()
    return _where(path) if path and _starts(path, "-version") else ""


def _starts(path: str, ask: str) -> bool:
    try:
        return subprocess.run(
            [path, ask], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
        ).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _find_script_runner() -> str:
    """Asks yt-dlp, because it refuses versions that are too old. Node.js or Bun do as well as Deno."""
    import yt_dlp  # noqa: F401  fills the list of runtimes
    from yt_dlp.globals import supported_js_runtimes

    for name, options in config.js_runtimes().items():
        info = supported_js_runtimes.value[name](path=options.get("path")).info
        if info and info.supported:
            other = {"node": " Node.js does this job.", "bun": " Bun does this job."}.get(name, "")
            return _where(info.path) + other
    return ""


FINDERS: dict[str, Callable[[], str]] = {"ffmpeg": _find_ffmpeg, "deno": _find_script_runner}


def _trust() -> ssl.SSLContext:
    """Windows' certificates plus certifi's: a fresh Windows may not have fetched the one GitHub uses yet."""
    context = ssl.create_default_context()
    try:
        import certifi

        context.load_verify_locations(certifi.where())
    except (ImportError, OSError):
        pass
    return context


def _fetch(tool: Tool | Part, target: Path, on_progress: Callable[[int], None], stop: threading.Event) -> None:
    """Saves the file. Raises ValueError with a readable reason unless it is exactly the expected file."""
    digest, done = hashlib.sha256(), 0
    unreachable = f"{tool.name} could not be downloaded. Check the internet connection, then try again."
    with target.open("wb") as out:
        try:
            answer = urllib.request.urlopen(tool.url, timeout=20, context=_trust())
        except urllib.error.HTTPError as error:
            raise ValueError(f"{tool.name} is not available for download right now. Try again later.") from error
        except (OSError, http.client.HTTPException) as error:
            raise ValueError(unreachable) from error
        with answer:
            while True:
                if stop.is_set():
                    raise Cancelled
                try:
                    piece = answer.read1(1 << 18)
                except (OSError, http.client.HTTPException) as error:
                    raise ValueError(unreachable) from error
                if not piece:
                    break
                done += len(piece)
                if done > tool.size:
                    break
                digest.update(piece)
                out.write(piece)
                on_progress(min(99, done * 100 // tool.size))
    if done < tool.size:
        raise ValueError(unreachable)
    if done > tool.size or digest.hexdigest() != tool.sha256:
        raise ValueError(f"The {tool.name} download is not the expected file, so it was not installed. Try again later.")


def _unpack(tool: Tool, packed: Path, target: Path) -> None:
    with zipfile.ZipFile(packed) as archive:
        inside = next((entry for entry in archive.infolist() if PurePosixPath(entry.filename).name == tool.exe), None)
        if inside is None:
            raise ValueError(f"The {tool.name} download does not hold {tool.exe}.")
        with archive.open(inside) as source, target.open("wb") as out:
            shutil.copyfileobj(source, out, 1 << 20)


def install(tool: Tool, on_progress: Callable[[int], None], stop: threading.Event) -> Path:
    """Downloads, checks and unpacks one tool. Leaves nothing behind when it fails."""
    folder = config.tools_dir()
    packed, working, target = folder / f"{tool.key}.part.zip", folder / f"{tool.key}.part.exe", folder / tool.exe
    try:
        folder.mkdir(parents=True, exist_ok=True)
        _fetch(tool, packed, on_progress, stop)
        _unpack(tool, packed, working)
        if not _starts(str(working), tool.ask):  # an older copy, or one elsewhere on this PC, may still do
            raise ValueError(f"{tool.name} does not start on this PC, so it was not installed. Windows or a virus scanner may be blocking it.")
        if stop.is_set():
            raise Cancelled
        os.replace(working, target)
        return target
    except OSError as error:
        if error.errno == errno.ENOSPC:
            raise ValueError("The drive is full.") from error
        raise ValueError(f"{tool.name} could not be saved: {error.strerror or error}") from error
    finally:
        _remove(packed)
        _remove(working)


def install_pack(pack: Pack, on_progress: Callable[[int], None], stop: threading.Event) -> None:
    """Downloads and checks what is missing. Finished files stay when it fails, so the next try goes on from there."""
    before = 0
    for part in pack.parts:
        if not pack.has(part):
            target = pack.folder() / part.file
            working = target.with_name(f"{target.name}.part")
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                _fetch(part, working, lambda percent: on_progress(min(99, (before + part.size * percent // 100) * 100 // pack.size)), stop)
                if stop.is_set():
                    raise Cancelled
                os.replace(working, target)
            except OSError as error:
                if error.errno == errno.ENOSPC:
                    raise ValueError("The drive is full.") from error
                raise ValueError(f"{pack.name} could not be saved: {error.strerror or error}") from error
            finally:
                _remove(working)
        before += part.size


def _remove(left: Path) -> None:
    try:
        left.unlink(missing_ok=True)
    except OSError:
        log.warning("%s could not be removed", left)


def _clear_leftovers(tools: tuple[Tool | Pack, ...]) -> None:
    """Quitting during an installation leaves its files."""
    for one in tools:
        if isinstance(one, Pack):
            for part in one.parts:
                _remove(one.folder() / f"{part.file}.part")
    for left in config.tools_dir().glob("*.part.*"):
        _remove(left)


class Tools:
    """What is installed and what is being installed. Every call may come from any thread."""

    def __init__(self, on_installed: Callable[[], None] = lambda: None, tools: tuple[Tool | Pack, ...] = TOOLS):
        self._tools = {tool.key: tool for tool in tools}
        self._on_installed = on_installed
        self._lock = threading.Lock()
        self._looking = threading.Lock()  # one check at a time, so an old answer never replaces a newer one
        self._found: dict[str, str] = {}  # where each one comes from; "" when it is missing
        self._running: dict[str, threading.Event] = {}  # set to stop
        self._percent: dict[str, int] = {}
        self._problem: dict[str, str] = {}
        _clear_leftovers(tools)

    def state(self) -> list[dict]:
        with self._lock:
            return [
                {
                    "key": tool.key, "name": tool.name, "why": tool.why, "size": tool.size,
                    "checked": tool.key in self._found,
                    "found": self._found.get(tool.key, ""),
                    "installing": tool.key in self._running,
                    "stopping": tool.key in self._running and self._running[tool.key].is_set(),
                    "percent": self._percent.get(tool.key, 0),
                    "problem": self._problem.get(tool.key, ""),
                }
                for tool in self._tools.values()
            ]

    def look(self, *, wait: bool = False) -> None:
        """Checks what is there. Starts other programs to ask their version, so never in the window's thread.

        Does nothing while another check runs, unless told to wait for it."""
        if not self._looking.acquire(blocking=wait):
            return
        try:
            for key in self._tools:
                tool = self._tools[key]
                found = ("Installed by Candy Snatcher." if tool.complete() else "") if isinstance(tool, Pack) else FINDERS[key]()
                with self._lock:
                    self._found[key] = found
                    if found:
                        self._problem.pop(key, None)
        finally:
            self._looking.release()

    def install(self, key: str) -> threading.Thread | None:
        """Starts the installation in the background. None when it is running already."""
        tool = self._tools[key]
        with self._lock:
            if key in self._running:
                return None
            stop = self._running[key] = threading.Event()
            self._percent[key] = 0
            self._problem.pop(key, None)
        thread = threading.Thread(target=self._install, args=(tool, stop), name=f"install {key}", daemon=True)
        thread.start()
        return thread

    def cancel(self, key: str) -> None:
        with self._lock:
            if stop := self._running.get(key):
                stop.set()

    def _install(self, tool: Tool | Pack, stop: threading.Event) -> None:
        problem, installed = "", False

        def progress(percent: int) -> None:
            with self._lock:
                self._percent[tool.key] = percent

        try:
            (install_pack if isinstance(tool, Pack) else install)(tool, progress, stop)
            installed = True
            log.info("%s was installed", tool.name)
            self.look(wait=True)
            if not self._found[tool.key]:
                problem = f"{tool.name} was installed but does not start on this PC."
        except Cancelled:
            pass
        except ValueError as error:
            log.warning("%s was not installed: %s (%r)", tool.name, error, error.__cause__)
            problem = "" if stop.is_set() else str(error)
        except Exception:
            log.exception("%s was not installed", tool.name)
            problem = "That did not work. The details are in the log."
        finally:
            with self._lock:
                self._running.pop(tool.key, None)
                if problem:
                    self._problem[tool.key] = problem
        if installed and not problem:
            self._on_installed()
