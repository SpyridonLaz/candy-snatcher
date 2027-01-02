"""What the window can see and do. No Qt here, so it can be used and tested without a screen."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from . import autostart, burrow, downloader, extension_folder, facebook, files, instagram, snatch
from .access import Access
from .agent.chat import Chat
from .agent.tools import Agents
from .library import Library
from .link import Link
from .tools import Tools
from .voice.calls import Calls
from .worker import Worker


def adopt_instagram(library: Library, code: str) -> None:
    library.adopt(instagram.SITE, code, instagram.video_url(code), lambda address: instagram.id_in(address) == code)


def take_post(library: Library, code: str, pictures: str, videos: list[int], title: str = "") -> bool:
    """What the browser found in an Instagram post. pictures: the request for them, or "". videos: their places in the post.
    The pictures stay one item; every video is one of its own, because the library knows one file per video."""
    videos = list(dict.fromkeys(videos))
    own = pictures or json.dumps({"part": videos.pop(0)})
    parts = [instagram.part_id(code, place) for place in videos]
    others = [(part, instagram.video_url(code, place), json.dumps({"part": place})) for place, part in zip(videos, parts)]
    if not library.want_post(code, own, title, others):
        return False
    if parts:
        library.slot_in(instagram.SITE, [code, *parts])  # next to the rest of their post
    return True


def take(library: Library, worker: Worker, data: dict, title: str = "") -> str:
    """Queues a video from a page: "added", "again" or "known", as in Library.snatch. data: see snatch.read.
    Raises ValueError with a reason for the user."""
    page = data.get("page")
    if isinstance(page, str) and (video_id := facebook.id_in(page)) and data.get("how") == "page":
        new = library.add_item(facebook.SITE, video_id, facebook.video_url(video_id), title, True)
        state = "added" if new else "again" if library.retry_known(facebook.SITE, video_id) else "known"
    elif isinstance(page, str) and (code := instagram.id_in(page)) and data.get("how") == "page":
        adopt_instagram(library, code)
        new = library.add_item(instagram.SITE, code, instagram.video_url(code), title, True)
        state = "added" if new else "again" if library.retry_known(instagram.SITE, code) else "known"
    else:
        site_id, page, wanted = snatch.read(data)
        state = library.snatch(
            snatch.SITE, site_id, page, title, json.dumps(wanted),
            same=lambda old_title, old: snatch.same_video(title, wanted, old_title, json.loads(old or "{}")),
        )
    worker.wake()
    return state


class Hub:
    def __init__(self, library: Library, worker: Worker, access: Access, link: Link | None = None):
        self.library = library
        self.worker = worker
        self.access = access
        self.link = link or Link(library, access)
        self.link.newest_version = lambda: extension_folder.version(extension_folder.folder())
        self._backup = burrow.BackupStatus()
        self.tools = Tools(on_installed=lambda: worker.wake())
        self.agents = Agents(self)
        self.chat = Chat(self)
        self.voice = Calls(self.chat, library)

    def state(self) -> dict:
        archive = self.library.get("archive_dir")
        free = None
        if archive:
            try:
                free = shutil.disk_usage(archive).free
            except OSError:
                pass
        waiting = self.worker.waiting_reason()
        here = self.link.connected()
        _, reported = self._backup.read(archive)
        return {
            "archive": archive,
            "free": free,
            "paused": self.worker.paused,
            "waiting": {"code": waiting[0], "text": waiting[1]} if waiting else None,
            "current": self.worker.current(),
            "counts": self.library.counts(),
            "groups": self.library.groups(),
            "stale_posts": self.library.stale_posts(),
            "instagram_posts": self.library.waiting_posts(),
            "clients": [client | {"here": client["id"] in here} for client in self.library.clients()],
            "autostart": autostart.enabled(),
            "backup_reported": reported,
            "tools": self.tools.state(),
            "agents": self.agents.state(),
            "report": json.loads(self.library.get("report", "null")),
            "instagram_report": json.loads(self.library.get("report_instagram", "null")),
            "version": self.library.version(),
        }

    def details(self, item_id: int) -> dict | None:
        """One item, whether its file is still there, and its backup status."""
        item = self.library.item(item_id)
        if item is None:
            return None
        states, reported = self._backup.read(self.library.get("archive_dir"))
        item["present"] = bool(item["file_path"]) and Path(item["file_path"]).is_file()
        item["backup"] = burrow.STATES.get(states.get(item["sha256"], ""), burrow.UNKNOWN) if reported else ""
        return item

    def creator_page(self, item_id: int) -> str:
        """The page of who posted it. Older videos have none in the library: then the site is asked, once."""
        item = self.library.item(item_id)
        if item is None:
            raise ValueError("That video is no longer in the library.")
        if item["creator_url"]:
            return item["creator_url"]
        job = snatch.job_for(item)
        more = {} if item["site"] == facebook.SITE else {"headers": job.headers, "cookies": self.worker.logins.find(job.host), "site": job.name}
        try:
            url = downloader.find_creator(job.url, job.extractors, **more)
        except downloader.DownloadProblem as problem:
            raise ValueError(f"The creator's page could not be looked up. {problem}") from problem
        if not url:
            raise ValueError(f"{job.name} does not say where the creator's page is.")
        self.library.set_creator_url(item_id, url)
        return url

    @staticmethod
    def _name(text: str) -> str:
        return " ".join(files.clean_text(text).split())[:200]  # as long as the site's own names

    def name_site(self, site: str, name: str) -> None:
        """An own name for a site; an empty one brings the original back."""
        self.library.name_site(site, self._name(name))

    def tell_browser(self, command: str, site: str = facebook.SITE) -> None:
        """check, import, pictures or stop. Raises ValueError when no browser listens."""
        # An extension from before Instagram does not know "site", so it never reads Facebook instead.
        if not (self.link.send(command) if site == facebook.SITE else self.link.send("site", site=site, what=command)):
            raise ValueError("Your browser is not connected. Open it, and check that the extension is installed.")

    def set_archive(self, folder: str) -> Path:
        """Raises ValueError with a readable reason when the folder can't be used."""
        path = files.check_archive(files.clean_text(folder))
        self.library.set("archive_dir", str(path))
        self.worker.wake()
        return path

    def add_link(self, link: str) -> str:
        """The address of a page with a video that yt-dlp can fetch by itself."""
        return take(self.library, self.worker, {"how": "page", "page": link, "url": link})

    def retry(self, item_ids: list[int]) -> int:
        count = sum(self.library.retry(item_id) for item_id in item_ids)
        self.worker.wake()
        return count

    def skip(self, item_id: int) -> None:
        if not self.library.skip(item_id):
            raise ValueError("That one is being downloaded right now, or is already gone from the list.")

    def delete(self, item_id: int) -> bool:
        """Moves a saved item's files to the Recycle Bin and takes it out of the library. Copies in a backup stay.
        False when there was no file left to move."""
        item = self.library.item(item_id)
        if item is None or item["status"] != "done":
            raise ValueError("That one is no longer in the library.")
        paths = [Path(path) for path in self.library.files_of(item_id)]
        archive = Path(self.library.get("archive_dir") or ".")

        def check(path: Path) -> None:
            """A missing file may only be out of reach: its drive is away, or the archive folder was moved."""
            if path.exists():
                return
            kept_in = path.parents[min(2, len(path.parents) - 1)]  # <archive>/<site>/<creator>/<file>
            if not kept_in.is_dir() or path.is_relative_to(archive) and not archive.is_dir():
                raise ValueError("The folder this was saved in can't be found. Connect its drive, or put the folder back, then try again.")

        for path in paths:  # all of them before the first one goes
            check(path)
        moved = False
        for path in paths:  # files first: when one stays, the item stays too
            if files.to_trash(path):
                moved = True
            else:
                check(path)
        self.library.delete(item_id)
        return moved

    def bring_back(self, item_id: int) -> None:
        self.library.bring_back(item_id)
        self.worker.wake()

    def retry_all(self) -> int:
        count = self.library.retry_all()
        self.worker.wake()
        return count
