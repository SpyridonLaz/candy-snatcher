"""What the window can see and do. No Qt here, so it can be used and tested without a screen."""

from __future__ import annotations

import json
import shutil
from pathlib import Path

from . import autostart, burrow, extension_folder, files
from .access import Access
from .library import Library
from .link import Link
from .worker import Worker


class Hub:
    def __init__(self, library: Library, worker: Worker, access: Access, link: Link | None = None):
        self.library = library
        self.worker = worker
        self.access = access
        self.link = link or Link(library, access)
        self.link.newest_version = lambda: extension_folder.version(extension_folder.folder())
        self._backup = burrow.BackupStatus()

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
            "clients": [client | {"here": client["id"] in here} for client in self.library.clients()],
            "autostart": autostart.enabled(),
            "backup_reported": reported,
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

    def tell_browser(self, command: str) -> None:
        """check, import or stop. Raises ValueError when no browser listens."""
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

    def retry_all(self) -> int:
        count = self.library.retry_all()
        self.worker.wake()
        return count
