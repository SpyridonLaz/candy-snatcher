"""The pictures of a saved post: fetched from the picture servers of Facebook and Instagram and kept as JPG."""

from __future__ import annotations

import http.client
import json
import re
import subprocess
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

from . import config, facebook, snatch
from .downloader import ConnectionProblem, DownloadProblem, GiveUp, RateLimited
from .files import clean_text

MOST = 200  # pictures in one post
MAX_BYTES = 60 * 1024 * 1024
MAX_ADDRESS = 4000
AGENT = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/159.0.0.0 Safari/537.36"
INCOMPLETE = "Some pictures of this post may be missing."
SERVERS = (".fbcdn.net", ".cdninstagram.com")  # both sites use the first
EXPIRED = "The pictures' addresses no longer work. Press Save pictures to read the post again."


class BadPicture(GiveUp):
    """Only this picture can't be kept; the others of the post can."""


def usable(address: object) -> bool:
    """Only the sites' own picture servers: a page must not be able to send the hub anywhere else."""
    if not isinstance(address, str) or len(address) > MAX_ADDRESS or not address.isascii() or not address.isprintable():
        return False
    try:
        parts = urlsplit(address)
        return parts.scheme == "https" and (parts.hostname or "").endswith(SERVERS) and parts.port in (None, 443) and "@" not in parts.netloc
    except ValueError:
        return False


def sort_out(found: list) -> list[dict]:
    """The usable ones among what the browser sent, as {id, url}, each photo once."""
    good: dict[str, dict] = {}
    for one in found:
        if isinstance(one, dict) and facebook.is_video_id(one.get("id")) and usable(one.get("url")):  # ids look like those of videos
            good.setdefault(one["id"], {"id": one["id"], "url": one["url"]})
    return list(good.values())[:MOST]


def request_for(pictures: list[dict], creator: str, creator_url: str, whole: bool = True) -> str:
    """What the library keeps until the pictures are here. whole: these are all of them."""
    return json.dumps({"pictures": pictures, "creator": creator, "creator_url": creator_url, "whole": whole})


def wanted(item: dict) -> dict | None:
    """The request of a post with pictures, or None for a video."""
    if item["site"] not in snatch.SAVED or not item["request"]:
        return None
    request = json.loads(item["request"])
    return request if request.get("pictures") else None


def tag(item: dict, photo: str) -> str:
    """For the file name: the post and the site's id of the photo, so it is found again when the post changed."""
    if item.get("site", facebook.SITE) != facebook.SITE:
        return f"ig-{item['site_id'][:11]}-{photo}"  # private posts have longer codes; the photo's id is enough to tell them apart
    return f"fb-{item['site_id'].removeprefix('link-')[:8]}-{photo}"


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None  # a picture server answers by itself


def _open(address: str):
    request = urllib.request.Request(address, headers={"User-Agent": AGENT, "Accept": "image/jpeg,image/png;q=0.8,image/*;q=0.5"})
    return urllib.request.build_opener(_NoRedirect).open(request, timeout=20)


def fetch(address: str, target: Path, keep_going: Callable[[], None], name: str = "Facebook") -> None:
    """Saves one picture as it comes."""
    if not usable(address):
        raise GiveUp(f"That is not a picture on {name}.")
    try:
        with _open(address) as answer, target.open("wb") as out:
            size, whole = 0, answer.headers.get("Content-Length")
            while piece := answer.read(1 << 18):
                keep_going()
                size += len(piece)
                if size > MAX_BYTES:
                    raise BadPicture("A picture is too large.")
                out.write(piece)
    except urllib.error.HTTPError as error:
        if error.code == 429:
            raise RateLimited(f"{name} asked us to slow down.") from error
        if error.code >= 500:
            raise DownloadProblem(f"Connection problem at {name}.") from error
        raise GiveUp(EXPIRED) from error
    except (urllib.error.URLError, TimeoutError, ConnectionError, http.client.HTTPException) as error:
        raise ConnectionProblem("Connection problem.") from error
    if not size:
        raise DownloadProblem(f"{name} sent an empty picture.")
    if whole and whole.isdigit() and size != int(whole):  # the line was cut; Python says nothing about it
        raise ConnectionProblem("Connection problem.")


def is_jpg(path: Path) -> bool:
    with path.open("rb") as file:
        return file.read(3) == b"\xff\xd8\xff"


def to_jpg(source: Path, target: Path) -> None:
    """Facebook also sends AVIF, WebP and PNG."""
    ffmpeg = config.find_ffmpeg()
    if ffmpeg is None:
        raise DownloadProblem("ffmpeg is missing, so the picture could not be made a JPG.")
    try:
        subprocess.run(
            [ffmpeg, "-nostdin", "-v", "error", "-y", "-i", str(source), "-frames:v", "1", "-q:v", "2", "-update", "1", "-f", "image2", "-c:v", "mjpeg", str(target)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=60,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise BadPicture("A picture could not be made a JPG.") from error
    if not target.is_file() or not is_jpg(target):
        raise BadPicture("A picture could not be made a JPG.")


def write_details(source: Path, target: Path, *, title: str, creator: str, link: str, photo: str) -> None:
    """Writes title, creator and link into the file (XMP), so a restored copy still says where it came from.

    The picture itself stays untouched. The id keeps two equal pictures in one post from being equal files.
    """
    def words(text: str) -> str:
        return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", " ", clean_text(text))[:2000])

    xmp = (
        '<?xpacket begin="\ufeff" id="W5M0MpCehiHzreSzNTczkc9d"?><x:xmpmeta xmlns:x="adobe:ns:meta/">'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"><rdf:Description rdf:about="" xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f'<dc:title><rdf:Alt><rdf:li xml:lang="x-default">{words(title)}</rdf:li></rdf:Alt></dc:title>'
        f"<dc:creator><rdf:Seq><rdf:li>{words(creator)}</rdf:li></rdf:Seq></dc:creator>"
        f"<dc:source>{words(link)}</dc:source><dc:identifier>{words(photo)}</dc:identifier>"
        '</rdf:Description></rdf:RDF></x:xmpmeta><?xpacket end="r"?>'
    ).encode()
    body = b"http://ns.adobe.com/xap/1.0/\x00" + xmp
    data = source.read_bytes()
    place = 2
    if data[2:4] == b"\xff\xe0":  # the JFIF header stays first
        place = 4 + int.from_bytes(data[4:6], "big")
    target.write_bytes(data[:place] + b"\xff\xe1" + (len(body) + 2).to_bytes(2, "big") + body + data[place:])
