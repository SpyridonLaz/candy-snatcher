"""Facebook: which items we accept and where they live."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qs, urlsplit

SITE = "facebook"
NAME = "Facebook"
HOST = "facebook.com"
FOLDER = "Facebook"
EXTRACTORS = [r"facebook.*"]

# A long-standing public video (CNN, 2016). Used to tell "Facebook refuses everyone" from "this post is private".
PUBLIC_VIDEO = "10155529876156509"

CREATOR_PAGE = re.compile(r"https://www\.facebook\.com/[\w.%/-]{1,200}")

_VIDEO_ID = re.compile(r"[0-9]{5,25}")


def is_video_id(value: object) -> bool:
    return isinstance(value, str) and _VIDEO_ID.fullmatch(value) is not None


def id_in(address: str) -> str | None:
    """The id in the address of a Facebook video or reel page."""
    try:
        parts = urlsplit(address)
        host = parts.hostname or ""
    except ValueError:
        return None
    if host != "facebook.com" and not host.endswith(".facebook.com"):
        return None
    found = re.fullmatch(r"/reel/([0-9]{5,25})/?|/[^/]+/videos/(?:[^/]+/)?([0-9]{5,25})/?", parts.path)
    if found:
        return found[1] or found[2]
    values = parse_qs(parts.query).get("v", [""]) if parts.path.rstrip("/") == "/watch" else [""]
    return values[0] if is_video_id(values[0]) else None


def is_collection_id(value: object) -> bool:
    return is_video_id(value)  # the same kind of number


def file_tag(video_id: str) -> str:
    """Names the site too, because Bit Burrow puts all videos in one folder."""
    return f"fb-{video_id}"


def video_url(video_id: str) -> str:
    return f"https://www.facebook.com/watch/?v={video_id}"


def link_id(url: object) -> str | None:
    """Stable id for a saved item that is not a video, or None if the link is unusable."""
    if not isinstance(url, str) or len(url) > 2000:
        return None
    try:
        url.encode()
        parts = urlsplit(url)
    except ValueError:  # also covers text that is not valid Unicode
        return None
    if parts.scheme not in ("http", "https") or not parts.hostname:
        return None
    return "link-" + hashlib.sha256(url.encode()).hexdigest()[:24]


def read_entry(entry: dict) -> tuple[str, str, bool] | None:
    """A saved item from the browser as (id, address, whether it is a video), or None when it is unusable."""
    if is_video_id(entry.get("id")):
        return entry["id"], video_url(entry["id"]), True
    site_id = link_id(entry.get("url"))
    return (site_id, entry["url"], False) if site_id else None


def read_key(key: object) -> str | None:
    """The same for the keys of the whole list: an id or an address."""
    return key if is_video_id(key) else link_id(key)
