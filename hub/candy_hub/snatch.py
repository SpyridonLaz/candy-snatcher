"""Videos sent from any page, and what the queue needs to know about each item's site."""

from __future__ import annotations

import functools
import hashlib
import ipaddress
import json
import re
import threading
import time
from dataclasses import dataclass, field
from urllib.parse import urlsplit

from . import facebook, instagram

SITE = "web"
LOGIN_LIFETIME = 24 * 3600
SAVED = {site.SITE: site for site in (facebook, instagram)}  # the sites whose Saved list can be read


def outside_host(address: object) -> str:
    """The host of a normal web address, or "" when it is broken or points into this PC or the home network."""
    if not isinstance(address, str) or len(address) > 8000 or re.search(r"[\s\x00-\x1f\\]", address):
        return ""
    try:
        parts = urlsplit(address)
        host = (parts.hostname or "").rstrip(".").encode("idna").decode() if parts.scheme in ("http", "https") else ""
        _ = parts.port
    except ValueError:  # also covers names that can't exist
        return ""
    if "@" in parts.netloc or "." not in host or host.endswith((".local", ".localhost", ".internal", ".home.arpa", ".lan", ".home")):
        return ""
    try:
        return host if ipaddress.ip_address(host).is_global else ""
    except ValueError:
        # Browsers also read 2130706433 or 0x7f.1 as an address; a real name ends in letters.
        return host if re.search(r"\.(xn--[a-z0-9-]+|[a-z]{2,})$", host) else ""


def site_name(host: str) -> str:
    return host.removeprefix("www.").removeprefix("m.")


def belongs(host: str, site: str) -> bool:
    return host == site or host.endswith(f".{site}")


@dataclass(frozen=True)
class Job:
    """How to fetch one item."""

    url: str
    folder: str
    tag: str
    name: str  # the site, for messages
    host: str
    extractors: list[str] | None  # None: any yt-dlp knows
    headers: dict[str, str] = field(default_factory=dict)
    seconds: float = 0  # how long the video should be; 0: unknown
    part: int = 0  # which item of a post that holds more; 0: the first


def job_for(item: dict) -> Job:
    if site := SAVED.get(item["site"]):
        part = json.loads(item["request"] or "{}").get("part", 0)
        return Job(item["source_url"], site.FOLDER, site.file_tag(item["site_id"]), site.NAME, site.HOST, site.EXTRACTORS, part=part)
    request = json.loads(item["request"])
    headers = {name: request[key] for name, key in (("Referer", "referer"), ("User-Agent", "agent")) if request.get(key)}
    page = request["how"] == "page"
    return Job(
        url=request["url"], folder=request["site"], tag=item["site_id"], name=request["site"], host=request["site"],
        extractors=None if page else ["generic"], headers={} if page else headers, seconds=request.get("seconds", 0),
    )


def read(data: dict) -> tuple[str, str, dict]:
    """A snatched video as (id, page address, request). Raises ValueError with a reason for the user."""
    page, url = data.get("page"), data.get("url")
    host = outside_host(page)
    if not host or not outside_host(url):
        raise ValueError("That page has no address the hub can use.")
    if data.get("how") not in ("page", "stream", "file"):
        raise ValueError("The extension sent something the hub does not know. Reload the extension.")
    seconds = data.get("seconds")
    seconds = float(seconds) if isinstance(seconds, (int, float)) and not isinstance(seconds, bool) and seconds == seconds else 0.0
    if seconds < 0:
        raise ValueError("Live streams can't be saved yet.")

    def header(value: object) -> str:
        return value if isinstance(value, str) and len(value) <= 2000 and value.isascii() and value.isprintable() else ""

    # Media addresses carry keys that change; the page, the kind and the path stay the same.
    path = "" if data["how"] == "page" else urlsplit(url).path
    digest = hashlib.sha256(f"{page.split('#')[0]}\n{path}".encode()).hexdigest()[:16]
    return f"web-{digest}", page, {
        "how": data["how"], "url": url, "site": site_name(host), "referer": header(data.get("referer")) if outside_host(data.get("referer")) else page if header(page) else "",
        "agent": header(data.get("agent")), "seconds": min(seconds, 1e6),
    }


def same_video(title: str, wanted: dict, old_title: str, old: dict) -> bool:
    """Whether two finds with the same id are one video: some pages tell their videos apart only after the "?"."""
    if wanted["how"] == "page":
        return True  # the page address is the whole address
    length, old_length = wanted["seconds"], old.get("seconds", 0)
    if length and old_length and abs(length - old_length) > max(3, old_length * 0.02):
        return False
    # Pages put a count of new messages before the title: "(3) Title".
    title, old_title = (re.sub(r"^\(\d+\+?\)\s*", "", one) for one in (title, old_title))
    return not title or not old_title or title == old_title


@functools.lru_cache(maxsize=256)
def supported(address: str) -> str:
    """The name of the site when yt-dlp has its own support for this page, else ""."""
    if not outside_host(address):
        return ""
    from yt_dlp.extractor import gen_extractor_classes

    for extractor in gen_extractor_classes():
        if extractor.IE_NAME != "generic" and extractor.working() and extractor.suitable(address):
            return extractor.IE_NAME.split(":")[0]
    return ""


class Logins:
    """Cookies the browser lent us, per site. Only in memory: never in the library, a file or the log."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._kept: dict[str, tuple[float, list[dict]]] = {}

    def keep(self, site: str, cookies: list) -> int:
        """Replaces what we had for the site; an empty list forgets it."""
        good = []
        for cookie in cookies[:500]:
            if not isinstance(cookie, dict):
                continue
            name, value, domain = cookie.get("name"), cookie.get("value"), cookie.get("domain")
            if all(isinstance(part, str) and len(part) <= 8192 for part in (name, value, domain)) and belongs(domain.lstrip("."), site):
                good.append({
                    "name": name, "value": value, "domain": domain, "path": cookie["path"] if isinstance(cookie.get("path"), str) else "/",
                    "secure": bool(cookie.get("secure")),
                })
        with self._lock:
            self._kept.pop(site, None)
            if good:
                self._kept[site] = (time.time() + LOGIN_LIFETIME, good)
        return len(good)

    def find(self, host: str) -> list[dict]:
        """The cookies for this host. Empty: no login."""
        with self._lock:
            for site, (until, cookies) in list(self._kept.items()):
                if time.time() > until:
                    del self._kept[site]
                elif belongs(host, site):
                    return cookies
        return []
