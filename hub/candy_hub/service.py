"""What the window can see and do. No Qt here, so it can be used and tested without a screen."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from . import autostart, burrow, downloader, extension_folder, facebook, files, snatch
from .access import Access
from .library import Library
from .link import Link
from .tools import Tools
from .worker import Worker


class Hub:
    def __init__(self, library: Library, worker: Worker, access: Access, link: Link | None = None):
        self.library = library
        self.worker = worker
        self.access = access
        self.link = link or Link(library, access)
        self.link.newest_version = lambda: extension_folder.version(extension_folder.folder())
        self._backup = burrow.BackupStatus()
        self.tools = Tools(on_installed=lambda: worker.wake())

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
            "collections": self.library.collections(),
            "groups": self.library.groups(),
            "stale_posts": self.library.stale_posts(),
            "clients": [client | {"here": client["id"] in here} for client in self.library.clients()],
            "autostart": autostart.enabled(),
            "backup_reported": reported,
            "tools": self.tools.state(),
            "report": json.loads(self.library.get("report", "null")),
            "version": self.library.version(),
        }

    def details(self, item_id: int) -> dict | None:
        """One item with its collections, whether its file is still there, and its backup status."""
        item = self.library.item(item_id)
        if item is None:
            return None
        states, reported = self._backup.read(self.library.get("archive_dir"))
        item["collections"] = self.library.collections_of([item_id])[item_id]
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

    def name_collection(self, collection_id: int, name: str) -> None:
        """An own name for a collection; an empty one brings the site's name back."""
        self.library.name_collection(collection_id, self._name(name))

    def name_site(self, site: str, name: str) -> None:
        self.library.name_site(site, self._name(name))

    def tell_browser(self, command: str) -> None:
        """check, import, pictures or stop. Raises ValueError when no browser listens."""
        if not self.link.send(command):
            raise ValueError("Your browser is not connected. Open it, and check that the extension is installed.")

    def set_archive(self, folder: str) -> Path:
        """Raises ValueError with a readable reason when the folder can't be used."""
        path = files.check_archive(files.clean_text(folder))
        self.library.set("archive_dir", str(path))
        self.worker.wake()
        return path

    def retry(self, item_ids: list[int]) -> int:
        count = sum(self.library.retry(item_id) for item_id in item_ids)
        self.worker.wake()
        return count

    def skip(self, item_id: int) -> None:
        if not self.library.skip(item_id):
            raise ValueError("That one is being downloaded right now, or is already gone from the list.")

    def bring_back(self, item_id: int) -> None:
        self.library.bring_back(item_id)
        self.worker.wake()

    def retry_all(self) -> int:
        count = self.library.retry_all()
        self.worker.wake()
        return count
