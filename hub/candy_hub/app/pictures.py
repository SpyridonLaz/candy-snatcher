"""A still picture of every video, made once with ffmpeg and kept next to the library."""

from __future__ import annotations

import contextlib
import logging
import os
import subprocess
import threading
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QImageReader
from PySide6.QtQml import QQmlImageProviderBase
from PySide6.QtQuick import QQuickImageProvider

from .. import config
from ..library import Library

log = logging.getLogger(__name__)

WIDTH = 480
QUIETLY = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)


def grab(video: Path, target: Path, seconds: float) -> bool:
    """Saves the frame at that moment, or a small copy of a picture. False when there is none."""
    if video.suffix.lower() == ".jpg":
        return shrink(video, target)
    ffmpeg = config.find_ffmpeg()
    if ffmpeg is None:
        return False
    working = target.with_name(f"{target.stem}-{threading.get_ident()}.part.jpg")
    try:
        subprocess.run(
            [ffmpeg, "-v", "error", "-nostdin", "-y", "-threads", "1", "-ss", f"{seconds:.2f}", "-i", str(video),
             "-frames:v", "1", "-vf", f"scale='min({WIDTH},iw)':-2", "-q:v", "4", str(working)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            timeout=30, creationflags=QUIETLY, check=False,
        )
        if not working.is_file() or not working.stat().st_size:
            return False
        os.replace(working, target)
        return True
    except (OSError, subprocess.TimeoutExpired):
        return False
    finally:
        working.unlink(missing_ok=True)


def shrink(picture: Path, target: Path) -> bool:
    reader = QImageReader(str(picture))
    reader.setAutoTransform(True)
    image = reader.read()
    if image.isNull():
        return False
    if image.width() > WIDTH:
        image = image.scaledToWidth(WIDTH, Qt.TransformationMode.SmoothTransformation)
    working = target.with_name(f"{target.stem}-{threading.get_ident()}.part.jpg")
    try:
        if not image.save(str(working), "JPG", 88):
            return False
        os.replace(working, target)
        return True
    except OSError:
        return False
    finally:
        working.unlink(missing_ok=True)


class Pictures:
    """Makes missing pictures: at once for what is on screen, and quietly one by one for the rest."""

    def __init__(self, library: Library):
        self._library = library
        self._folder = config.data_dir() / "pictures" / library.id
        self._folder.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._making: dict[int, threading.Event] = {}
        self._hopeless: set[int] = set()  # not tried again until the next start
        self._stop = threading.Event()
        self._wake = threading.Event()
        threading.Thread(target=self._fill, name="pictures", daemon=True).start()

    def path(self, item_id: int) -> Path | None:
        """The picture's file, made now when it is missing. None when there is none."""
        target = self._folder / f"{item_id}.jpg"
        if target.is_file():
            return target
        with self._lock:
            if item_id in self._hopeless:
                return None
            busy = self._making.get(item_id)
            if busy is None:
                self._making[item_id] = threading.Event()
        if busy is not None:
            busy.wait(40)
            return target if target.is_file() else None
        try:
            item = self._library.item(item_id)
            video = Path(item["file_path"]) if item and item["file_path"] else None
            if video is None or not video.is_file():
                return None  # perhaps an unplugged drive: worth another try later
            moment = min((item["duration"] or 0) * 0.15, 4)
            if grab(video, target, moment) or grab(video, target, 0):
                return target
            if config.find_ffmpeg() is not None:  # else it can still be installed from Settings
                with self._lock:
                    self._hopeless.add(item_id)
            return None
        finally:
            with self._lock:
                self._making.pop(item_id).set()

    def fill(self) -> None:
        """New videos arrived: make their pictures in the background."""
        self._wake.set()

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()

    def _fill(self) -> None:
        while not self._stop.is_set():
            self._wake.wait()
            self._wake.clear()
            if self._stop.is_set():
                return  # the library may be closed by now
            try:
                have = {entry.name for entry in os.scandir(self._folder)}
                saved = [row["id"] for row in self._library.items("done")]
                known = set(saved)
                for name in have:  # of deleted ones
                    if name.removesuffix(".jpg").isdecimal() and int(name.removesuffix(".jpg")) not in known:
                        with contextlib.suppress(OSError):  # in use: next time
                            (self._folder / name).unlink(missing_ok=True)
                missing = [item_id for item_id in saved if f"{item_id}.jpg" not in have]
                for item_id in missing:
                    if self._stop.is_set():
                        return
                    self.path(item_id)
            except Exception:
                log.exception("Making pictures failed")


class PictureProvider(QQuickImageProvider):
    """image://pictures/<item id> for the window. Loaded outside the window's thread."""

    def __init__(self, pictures: Pictures):
        super().__init__(QQmlImageProviderBase.ImageType.Image, QQmlImageProviderBase.Flag.ForceAsynchronousImageLoading)
        self._pictures = pictures

    def requestImage(self, name: str, size: QSize, wanted: QSize) -> QImage:
        image = QImage()
        try:
            if path := self._pictures.path(int(name)):
                image = QImage(str(path))
        except Exception:
            log.exception("No picture for %s", name)
        if not image.isNull() and wanted.width() > 0 and wanted.width() < image.width():
            image = image.scaledToWidth(wanted.width(), Qt.TransformationMode.SmoothTransformation)
        return image
