"""The files Candy Snatcher and Bit Burrow share. Rules: ../.agentic/integrations.md, "Bit Burrow (backup)".

The hub never opens Bit Burrow's catalog and never starts its engine.
"""

from __future__ import annotations

import json
import logging
import threading
from pathlib import Path

log = logging.getLogger(__name__)

IGNORE = ".burrowignore"  # keeps Bit Burrow out of the folder that holds it
WORK = ".candy-snatcher"
LINK = ".burrowlink"
LIBRARY_COPY = "Candy Snatcher library"

# Best first: a file is safe when any backup location says so.
STATES = {
    "backed_up": "Backed up",
    "backup_only": "In backup only",
    "ready": "Ready to back up",
    "attention": "Needs a look in Bit Burrow",
}
UNKNOWN = "Unknown"


def incoming(archive: Path) -> Path:
    return archive / WORK / "incoming"


def prepare(archive: Path) -> None:
    """Creates our two helper folders. Never puts a marker in the archive's top folder."""
    for name in (WORK, LINK):
        folder = archive / name
        folder.mkdir(exist_ok=True)
        marker = folder / IGNORE
        if not marker.exists():
            marker.touch()


class BackupStatus:
    """What Bit Burrow last wrote about the archive's files, by SHA-256."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._seen: tuple | None = None
        self._states: dict[str, str] = {}
        self._written: float | None = None

    def read(self, archive: str) -> tuple[dict[str, str], float | None]:
        """States by hash, and when the newest report was written (None: no report yet)."""
        found = []
        if archive:
            for path in sorted((Path(archive) / LINK).glob("status-*.json")):
                try:
                    info = path.stat()
                except OSError:
                    continue
                found.append((str(path), info.st_mtime_ns, info.st_size))
        with self._lock:
            if tuple(found) != self._seen:
                self._states, self._written = self._load([Path(name) for name, _, _ in found])
                self._seen = tuple(found)
            return self._states, self._written

    @staticmethod
    def _load(paths: list[Path]) -> tuple[dict[str, str], float | None]:
        order = list(STATES)
        states: dict[str, str] = {}
        newest: float | None = None
        for path in paths:
            try:
                data = json.loads(path.read_bytes())  # in one go, so Bit Burrow can replace the file
            except (OSError, ValueError, RecursionError):
                continue
            if not isinstance(data, dict) or data.get("version") != 1 or not isinstance(data.get("files"), dict):
                continue
            written = data.get("written")
            if isinstance(written, (int, float)) and not isinstance(written, bool):
                newest = max(newest or 0, written)
            for digest, state in data["files"].items():
                if isinstance(state, str) and state in STATES and (digest not in states or order.index(state) < order.index(states[digest])):
                    states[digest] = state
        return states, newest
