"""Instagram: which items we accept and where they live. The same names as in facebook.py."""

from __future__ import annotations

import hashlib
import re
from urllib.parse import urlsplit

SITE = "instagram"
NAME = "Instagram"
HOST = "instagram.com"
FOLDER = "Instagram"
EXTRACTORS = [r"instagram.*"]

# A long-standing public post with videos (Instagram's own, 2017). Used to tell "refuses everyone" from "this post is private".
PUBLIC_VIDEO = "BQ0eAlwhDrw"
CREATOR_PAGE = re.compile(r"https://www\.instagram\.com/[\w.]{1,30}/", re.ASCII)

_CODE = r"[A-Za-z0-9_-]{5,60}"  # private posts have long ones


def is_post_id(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(_CODE, value) is not None


def id_in(address: str) -> str | None:
    """The code in the address of a post or reel."""
    try:
        parts = urlsplit(address)
        host = parts.hostname or ""
    except ValueError:
        return None
    if host != HOST and not host.endswith(f".{HOST}"):
        return None
    found = re.fullmatch(rf"(?:/[\w.]+)?/(?:p|tv|reels?)/({_CODE})/?", parts.path, re.ASCII)
    return found[1] if found and "/share/" not in parts.path else None


def part_id(code: str, place: int) -> str:
    """One video of a post that holds more. Codes have no dot."""
    return f"{code}.{place}"


def file_tag(site_id: str) -> str:
    """Private posts have long codes; those are shortened, so paths stay within Bit Burrow's limit."""
    code, dot, place = site_id.partition(".")
    if len(code) > 15:
        code = f"{code[:11]}-{hashlib.sha256(code.encode()).hexdigest()[:8]}"
    return f"ig-{code}{dot}{place}"


def video_url(code: str, place: int = 0) -> str:
    return f"https://www.instagram.com/p/{code}/" + (f"?img_index={place}" if place else "")


def read_entry(entry: dict) -> tuple[str, str, bool] | None:
    """A saved item from the browser as (id, address, whether to download it as a video), or None when it is unusable."""
    code = entry.get("id")
    return (code, video_url(code), entry.get("post") is not True) if is_post_id(code) else None


def read_key(key: object) -> str | None:
    return key if is_post_id(key) else None


def is_collection_id(value: object) -> bool:
    return False  # the full list holds everything, so collections are not read
