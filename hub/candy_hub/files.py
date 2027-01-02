"""File names, folders and moves inside the archive."""

from __future__ import annotations

import ctypes
import glob
import hashlib
import os
import re
import shutil
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable

from . import burrow

MAX_PATH = 199  # Bit Burrow rule: full path under 200
MAX_NAME = 120  # Bit Burrow rule
MAX_ARCHIVE = 120  # leaves room for the creator, title and id

_FORBIDDEN = re.compile(r'[<>:"/\\|?*\x00-\x1f\x7f]')
_RESERVED = re.compile(r"(con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³])(\..*)?", re.IGNORECASE)
_VIDEO = r"\.(mp4|mkv|webm)"
JPG = r"\.jpg"
_REMOTE_DRIVE = 4
_REPARSE_POINT = 0x400


def clean_text(text: str) -> str:
    """Drops halves of cut emoji, which neither SQLite nor file names can hold."""
    return re.sub(r"[\ud800-\udfff]", "", text)


def units(text: object) -> int:
    """Length the way Windows counts it: most emoji count as two."""
    return len(str(text).encode("utf-16-le", "surrogatepass")) // 2


def _shorten(text: str, limit: int) -> str:
    text = text[:limit]
    while units(text) > limit:
        text = text[:-1]
    return text


def safe_name(text: str, limit: int, fallback: str) -> str:
    """A single file or folder name that Windows accepts, at most limit long (plus a possible "_")."""
    name = re.sub(r"\s+", " ", _FORBIDDEN.sub(" ", clean_text(text))).strip(" .")
    name = _shorten(name, limit).strip(" .")
    if not name:
        return _shorten(fallback, limit).strip()
    return f"_{name}" if _RESERVED.fullmatch(name) else name


# choosing the archive folder
def _is_link(path: Path) -> bool:
    try:
        return bool(getattr(path.lstat(), "st_file_attributes", 0) & _REPARSE_POINT) or path.is_symlink()
    except OSError:
        return False


def _is_remote(path: Path) -> bool:
    if path.anchor.startswith("\\\\"):
        return True
    return sys.platform == "win32" and ctypes.windll.kernel32.GetDriveTypeW(path.anchor) == _REMOTE_DRIVE


def _cloud_folders() -> list[Path]:
    names = ("OneDrive", "OneDriveConsumer", "OneDriveCommercial")
    return [Path(os.environ[name]) for name in names if os.environ.get(name)]


def check_archive(raw: str) -> Path:
    """Validate a folder the user picked, creating it if needed. Raises ValueError with a plain reason."""
    raw = raw.strip().strip('"')
    if not raw:
        raise ValueError("Choose a folder.")
    path = Path(os.path.normpath(raw))
    if not path.is_absolute():
        raise ValueError("Use a full path, such as D:\\Candy Snatcher.")
    if units(path) > MAX_ARCHIVE:
        raise ValueError("That folder's path is too long. Choose one closer to the top of the drive.")
    # Bit Burrow can't back these up.
    if _is_remote(path):
        raise ValueError("That is a network drive. Choose a folder on a drive of this PC.")
    if any(path.is_relative_to(folder) for folder in _cloud_folders()):
        raise ValueError("That folder is synced to the cloud. Choose one outside OneDrive.")
    if any(part.lower() == ".bitburrow" for part in path.parts):
        raise ValueError("That folder belongs to Bit Burrow. Choose another one.")
    if any(_is_link(folder) for folder in (path, *path.parents)):
        raise ValueError("That is a linked or cloud folder. Choose a normal folder.")
    try:
        path.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryFile(dir=path):
            pass
        burrow.prepare(path)
    except OSError as error:
        raise ValueError(f"Can't write to that folder: {error.strerror or error}") from error
    return path


def to_trash(path: Path, tries: int = 10) -> bool:
    """Moves a file to the Recycle Bin, never past it. False when there is no such file. Raises ValueError with a plain reason."""
    from PySide6.QtCore import QFile

    for left in range(tries, 0, -1):
        if not path.exists():
            return False
        if QFile.moveToTrash(str(path)):  # refuses where Windows would delete for good
            return True
        if left > 1:
            time.sleep(0.2)  # the player may still be letting go of it
    raise ValueError("The file could not be moved to the Recycle Bin. It may be open in another program, or its drive has no Recycle Bin.")


# one download
def partial_dir(archive: Path, item_id: int) -> Path:
    """An empty working folder for one download."""
    path = burrow.incoming(archive) / str(item_id)
    shutil.rmtree(path, ignore_errors=True)
    path.mkdir(parents=True, exist_ok=True)
    return path


def drop_partial(archive: Path, item_id: int) -> None:
    shutil.rmtree(burrow.incoming(archive) / str(item_id), ignore_errors=True)


def sha256(path: Path, keep_going: Callable[[], None] = lambda: None) -> str:
    """keep_going is called for every block and may raise to stop."""
    digest = hashlib.sha256()
    with path.open("rb") as file:
        while block := file.read(4 * 1024 * 1024):
            digest.update(block)
            keep_going()
    return digest.hexdigest()


def find_stored(archive: Path, site: str, tag: str, kinds: str = _VIDEO) -> Path | None:
    """A complete video with this tag that is already in the archive, e.g. from just before a crash."""
    ours = re.compile(rf".*{re.escape(f'[{tag}]')}( \(\d+\))?{kinds}", re.IGNORECASE | re.DOTALL)
    for path in sorted((archive / site).glob(f"*/*{glob.escape(f'[{tag}]')}*")):
        if ours.fullmatch(path.name) and path.is_file() and path.stat().st_size > 0:
            return path
    return None


def store(source: Path, archive: Path, site: str, creator: str, date: str, title: str, tag: str) -> Path:
    """Move a finished file to its final name without ever replacing an existing file."""
    tail = f"[{tag}]"
    fixed = len(f"{date}  {tail} (999){source.suffix}")
    # Creator and title share what the rest of the path leaves over.
    room = MAX_PATH - units(archive / site) - 2 - fixed
    folder = archive / site / safe_name(creator, max(8, min(60, room // 3)), "Unknown creator")
    label = safe_name(title, max(8, min(MAX_NAME - fixed, room - units(folder.name))), "Untitled")
    folder.mkdir(parents=True, exist_ok=True)
    for number in range(1, 1000):
        extra = "" if number == 1 else f" ({number})"
        target = folder / f"{date} {label} {tail}{extra}{source.suffix}"
        try:
            # Reserve the name first, so nothing can appear there in between.
            os.close(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
        except FileExistsError:
            # An empty file with our tag is a reservation left by a crash.
            if not target.is_file() or target.stat().st_size > 0:
                continue
        try:
            os.replace(source, target)
        except OSError:
            target.unlink(missing_ok=True)
            raise
        return target
    raise OSError("Too many files with the same name")
