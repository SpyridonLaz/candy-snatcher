"""Downloads one video with yt-dlp and turns its errors into plain reasons."""

from __future__ import annotations

import contextlib
import http.cookiejar
import ipaddress
import logging
import re
import shutil
import socket
import subprocess
import sys
import threading
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from . import config
from .files import clean_text

log = logging.getLogger(__name__)


class DownloadProblem(Exception):
    """A download that did not work but may later; str() is the reason shown to the user."""

    retry_delays = config.RETRY_DELAYS


class ConnectionProblem(DownloadProblem):
    """No or a broken connection; may have nothing to do with the video."""


class NeedsLogin(DownloadProblem):
    """The site showed a login page: a private post, or a passing limit for visitors without an account."""

    retry_delays = config.LOGIN_RETRY_DELAYS


class GiveUp(DownloadProblem):
    """Trying again will not help."""


class NoVideo(GiveUp):
    """An Instagram post without a video: its pictures can still be saved."""


class RateLimited(DownloadProblem):
    """The site refuses us for now; the whole queue should wait."""


class Stopped(Exception):
    """The hub asked the download to stop."""


@dataclass
class Result:
    path: Path
    title: str
    creator: str
    date: str  # YYYY-MM-DD, or "" when unknown
    duration: float | None
    creator_url: str = ""


NEEDS_LOGIN = "Needs a login"

# First match wins.
_REASONS: list[tuple[str, type[DownloadProblem], str]] = [
    (r"inside the home network", GiveUp, "The link leads to an address on this PC or in the home network, so it was not opened."),
    (r"\b429\b|too many requests|temporarily blocked|rate.?limit", RateLimited, "{site} asked us to slow down."),
    (r"http error 5\d\d|service unavailable|bad gateway", DownloadProblem, "Connection problem at {site}."),
    (r"no space left|not enough space|errno 28", DownloadProblem, "The drive is full."),
    (r"\bdrm\b", GiveUp, "This video is copy-protected (DRM), so it is skipped."),
    (r"requested format", DownloadProblem, "{site} did not offer a usable video file."),
    (r"log.?in|logged.?in|cookies|registered users|private (video|post|group)|(is|are) private", NeedsLogin, NEEDS_LOGIN + ": probably private, for members or for adults."),
    (r"isn.t available to everyone|certain audiences", NeedsLogin, NEEDS_LOGIN + ": {site} shows this only to some people who are signed in."),
    (r"\b404\b|not available|unavailable|removed|deleted|no longer", GiveUp, "The video is no longer available."),
    (r"ffmpeg\S* (is )?not (found|installed)", DownloadProblem, "ffmpeg is missing, so the video could not be put together."),
    (r"ffmpeg|postprocessing", DownloadProblem, "The video's parts could not be put together."),
    (r"unsupported url|no video|cannot parse|no suitable extractor", DownloadProblem,
     "{site} did not hand over the video. It may need a login, or yt-dlp may need an update."),
    (r"timed? ?out|getaddrinfo|connection|network|unreachable|ssl", ConnectionProblem, "Connection problem."),
]


def explain(message: str, site: str = "Facebook") -> DownloadProblem:
    if site == "Instagram" and re.search(r"no video (in this post|formats found)", message, re.IGNORECASE):
        return NoVideo("There is no video in this post.")
    for pattern, kind, reason in _REASONS:
        if re.search(pattern, message, re.IGNORECASE):
            return kind(reason.replace("{site}", site))
    return DownloadProblem("The download failed for an unknown reason. Details are in the log.")


# yt-dlp's Facebook titles can start with "9.9K views · 339 reactions | ".
_COUNT = r"[\d.,]+\s?[KMB]? (?:views?|reactions?|comments?|shares?)"
_COUNTS = re.compile(rf"^{_COUNT}(?: · {_COUNT})* \| ")


class _Quiet:
    """yt-dlp's messages go to our log only. They can name a page, never a cookie."""

    def debug(self, message: str) -> None:
        pass

    info = warning = debug

    def error(self, message: str) -> None:
        # Media addresses can hold a key that opens the video.
        log.info("yt-dlp: %s", re.sub(r"(https?://[^\s?]+)\?\S+", r"\1?…", message))


def _lend(ydl, cookies: list[dict]) -> None:
    """Hands the browser's cookies to yt-dlp without writing them anywhere."""
    for cookie in cookies:
        domain = cookie["domain"]
        ydl.cookiejar.set_cookie(http.cookiejar.Cookie(
            0, cookie["name"], cookie["value"], None, False, domain, domain.startswith("."), domain.startswith("."),
            cookie["path"], True, cookie["secure"], None, True, None, None, {},
        ))


def _proxies() -> set[tuple[str, int]]:
    """The real addresses of the user's own proxies; those may well be on this PC."""
    found = set()
    for address in urllib.request.getproxies().values():
        try:
            parts = urlsplit(address if "//" in address else f"http://{address}")
            port = parts.port or (443 if parts.scheme == "https" else 1080 if parts.scheme.startswith("socks") else 80)
            try:
                found.add((str(ipaddress.ip_address(parts.hostname)), port))
            except ValueError:  # a name
                found.update((one[4][0], port) for one in socket.getaddrinfo(parts.hostname, port, 0, socket.SOCK_STREAM))
        except (OSError, ValueError):  # not there right now, or nonsense
            pass
    return found


_guarded = threading.local()


def _check_connection(event: str, args: tuple) -> None:
    """Python calls this before every connection, whichever library makes it."""
    if event != "socket.connect" or not getattr(_guarded, "on", False):
        return
    host, port = args[1][:2]
    try:
        address = ipaddress.ip_address(str(host).partition("%")[0])
    except ValueError:  # a name that was not looked up yet, so nobody knows where it leads
        raise OSError("An address inside the home network, maybe") from None
    address = getattr(address, "ipv4_mapped", None) or address
    if not address.is_global and (str(address), port) not in _guarded.proxies:
        raise OSError("An address inside the home network")


sys.addaudithook(_check_connection)


@contextlib.contextmanager
def _outside_only():
    """yt-dlp follows redirects and addresses inside addresses, so a harmless looking link can end at the router.
    In here, this thread only reaches the internet. ffmpeg, a program of its own that fetches some streams, is not covered."""
    _guarded.proxies = _proxies()
    _guarded.on = True
    try:
        yield
    finally:
        _guarded.on = False


def _no_live(info: dict, *, incomplete: bool = False) -> None:
    """A live stream has no end, so it would hold up the queue and fill the drive."""
    if info.get("is_live") or info.get("live_status") == "is_live":
        raise GiveUp("Live streams can't be saved yet.")


def _watched(popen: type, folder: Path, keep_going: Callable[[], None]) -> type:
    """yt-dlp's Popen, but waiting for ffmpeg ends when the hub quits or the drive fills up. yt-dlp then ends ffmpeg."""

    class Watched(popen):
        def wait(self, timeout: float | None = None) -> int:
            while timeout is None:
                try:
                    return super().wait(0.5)
                except subprocess.TimeoutExpired:
                    keep_going()  # raises Stopped when the hub quits
                    if shutil.disk_usage(folder).free < config.MIN_FREE_BYTES / 2:
                        raise DownloadProblem("The drive is full.") from None
            return super().wait(timeout)

    return Watched


def measure(path: Path) -> float | None:
    """The length of a video file in seconds."""
    ffmpeg = config.find_ffmpeg()
    if ffmpeg is None:
        return None
    try:
        done = subprocess.run(
            [ffmpeg, "-nostdin", "-hide_banner", "-i", str(path)], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    found = re.search(rb"Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", done.stderr)
    return int(found[1]) * 3600 + int(found[2]) * 60 + float(found[3]) if found else None


def download(
    url: str, folder: Path, extractors: list[str] | None, on_progress: Callable[[float | None], None], *,
    headers: dict[str, str] | None = None, cookies: list[dict] | None = None, site: str = "Facebook", part: int = 0,
) -> Result:
    """Download url into folder. part: which item of a post that holds more. on_progress gets a percentage or None and may raise Stopped."""
    import yt_dlp
    from yt_dlp.downloader import external

    def hook(status: dict) -> None:
        total = status.get("total_bytes") or status.get("total_bytes_estimate")
        done = status.get("downloaded_bytes")
        on_progress(min(100.0, done * 100 / total) if total and done is not None else None)

    options = {
        # Highest resolution first, then H.264. No HEVC: this PC can't play or check it.
        "format": "bv*[vcodec!^=?hev][vcodec!^=?hvc]+ba/b[vcodec!^=?hev][vcodec!^=?hvc]/bv*+ba/b",
        "format_sort": ["res", "vcodec:h264"],
        "merge_output_format": "mp4",
        "outtmpl": {"default": str(folder / "video").replace("%", "%%") + ".%(ext)s"},
        "allowed_extractors": extractors or ["default"],
        "http_headers": headers or {},
        "js_runtimes": config.js_runtimes(),  # some sites, such as YouTube, need one to be installed
        "noplaylist": True,
        "playlist_items": str(part or 1),  # a page is one video, never a whole channel
        "ffmpeg_location": config.find_ffmpeg(),
        "socket_timeout": 20,
        "retries": 3,
        "fragment_retries": 5,
        "cachedir": False,
        "updatetime": False,
        "noprogress": True,
        "quiet": True,
        "logger": _Quiet(),
        "progress_hooks": [hook],
        "match_filter": _no_live,
    }
    popen = external.Popen  # for streams that ffmpeg fetches; only one download runs at a time
    external.Popen = _watched(popen, folder, lambda: on_progress(None))
    try:
        with _outside_only(), yt_dlp.YoutubeDL(options) as ydl:
            _lend(ydl, cookies or [])
            info = ydl.extract_info(url, download=True)
    except Stopped:
        raise
    except yt_dlp.utils.YoutubeDLError as error:
        raise explain(str(error), site) from error
    finally:
        external.Popen = popen

    if info and info.get("entries"):
        info = next((entry for entry in info["entries"] if entry), None)
    downloads = (info or {}).get("requested_downloads") or []
    path = Path(downloads[0]["filepath"]) if downloads and downloads[0].get("filepath") else None
    if path is None or not path.is_file() or path.stat().st_size == 0:
        raise DownloadProblem("The download finished without a video file.")

    title = info.get("title") or ""
    if info.get("extractor_key") == "Instagram" and (caption := " ".join(str(info.get("description") or "").split())):
        title = caption[:300]  # its own title is only "Video by <name>"
    day = info.get("upload_date") or ""
    return Result(
        path=path,
        title=_COUNTS.sub("", clean_text(title)),
        creator=clean_text(info.get("uploader") or info.get("channel") or ""),
        date=f"{day[:4]}-{day[4:6]}-{day[6:8]}" if re.fullmatch(r"\d{8}", day) else "",
        duration=info.get("duration") or measure(path),
        creator_url=creator_link(info),
    )


def creator_link(info: dict) -> str:
    """The page of whoever posted the video, or ""."""
    for key in ("uploader_url", "channel_url"):
        if isinstance(url := info.get(key), str) and re.match(r"https?://[^\s/]", url) and len(url) <= 2000:
            return url
    owner = str(info.get("uploader_id") or "")
    if str(info.get("extractor_key") or "").startswith("Facebook") and re.fullmatch(r"[0-9]{5,25}|pfbid[0-9A-Za-z]{10,200}", owner):
        return f"https://www.facebook.com/{owner}"
    name = str(info.get("channel") or "")
    if info.get("extractor_key") == "Instagram" and re.fullmatch(r"[\w.]{1,30}", name, re.ASCII):
        return f"https://www.instagram.com/{name}/"
    return ""


def find_creator(url: str, extractors: list[str] | None, *, headers: dict[str, str] | None = None, cookies: list[dict] | None = None,
                 site: str = "Facebook") -> str:
    """Asks the site who posted a video. Downloads nothing."""
    import yt_dlp

    options = {"allowed_extractors": extractors or ["default"], "http_headers": headers or {}, "noplaylist": True, "playlist_items": "1",
               "socket_timeout": 10, "retries": 0, "extractor_retries": 0, "cachedir": False, "quiet": True, "logger": _Quiet(),
               "ignore_no_formats_error": True}
    try:
        with _outside_only(), yt_dlp.YoutubeDL(options) as ydl:
            _lend(ydl, cookies or [])
            info = ydl.extract_info(url, download=False) or {}
    except yt_dlp.utils.YoutubeDLError as error:
        raise explain(str(error), site) from error
    if info.get("entries"):
        info = next((entry for entry in info["entries"] if entry), {})
    return creator_link(info)


def answers(url: str, extractors: list[str]) -> bool:
    """Whether the site still hands out a video that is known to be public. Downloads nothing."""
    import yt_dlp

    options = {"allowed_extractors": extractors, "noplaylist": True, "socket_timeout": 20, "cachedir": False,
               "quiet": True, "logger": _Quiet()}
    try:
        with _outside_only(), yt_dlp.YoutubeDL(options) as ydl:
            ydl.extract_info(url, download=False)
    except yt_dlp.utils.YoutubeDLError as error:
        return isinstance(explain(str(error)), GiveUp)  # "removed" is an answer too
    return True


def online() -> bool:
    """Whether Facebook can be reached at all."""
    try:
        with socket.create_connection(("www.facebook.com", 443), timeout=8):
            return True
    except OSError:
        return False


def write_details(
    source: Path, target: Path, *, title: str, creator: str, date: str, link: str, keep_going: Callable[[], None]
) -> None:
    """Copy the video with its title, creator and link written inside. The picture and sound stay untouched."""
    ffmpeg = config.find_ffmpeg()
    if ffmpeg is None:
        raise DownloadProblem("ffmpeg is missing, so the video could not be put together.")
    details = {"title": title, "artist": creator, "date": date, "comment": link}
    command = [ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(source), "-map", "0:v", "-map", "0:a?", "-c", "copy"]
    for name, value in details.items():
        command += ["-metadata", f"{name}={value}"]
    if target.suffix == ".mp4":
        command += ["-movflags", "+faststart"]
    messages = target.with_name("ffmpeg.log")
    with messages.open("wb") as errors:
        process = subprocess.Popen(
            [*command, str(target)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=errors,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            while True:
                try:
                    code = process.wait(0.5)
                    break
                except subprocess.TimeoutExpired:
                    keep_going()  # raises Stopped when the hub quits
        except BaseException:
            process.kill()
            process.wait()
            raise
    if code != 0 or not target.is_file() or target.stat().st_size == 0:
        log.info("ffmpeg: %s", messages.read_text("utf-8", "replace")[-1000:])
        raise DownloadProblem("The video's details could not be written into the file.")
