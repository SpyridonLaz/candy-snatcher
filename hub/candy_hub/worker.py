"""The queue: one download at a time, in the background."""

from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import sqlite3
import threading
import time
from pathlib import Path

from . import burrow, config, facebook, files, instagram, photos, snatch
from .downloader import (
    ConnectionProblem, DownloadProblem, GiveUp, NEEDS_LOGIN, NeedsLogin, NoVideo, RateLimited, Stopped, answers, download, online, write_details,
)
from .library import Library

log = logging.getLogger(__name__)

UNREACHABLE = ("archive-missing", "The archive folder can't be reached. Is the drive connected?")


class Worker:
    def __init__(self, library: Library, download_fn=download, details_fn=write_details, online_fn=online, answers_fn=answers,
                 picture_fn=photos.fetch):
        self.library = library
        self._download = download_fn
        self._write_details = details_fn
        self._online = online_fn
        self._answers = answers_fn
        self._fetch_picture = picture_fn
        self.logins = snatch.Logins()
        self.ask_login = lambda site: None  # asks the browser for a login, when one is connected
        self._stop = threading.Event()
        self._wake = threading.Event()
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()
        self._current: dict | None = None
        self._hold_until = 0.0
        self._hold_reason = ""
        self._failed_in_a_row = 0
        self._resting: dict[str, tuple[float, str]] = {}  # sites that have to wait while the others go on: until when, and why
        self._insta_failed = 0  # in a row
        self._refused: dict[int, bool] = {}  # items the site did not give without a login

    def use_login(self, site: str, cookies: list) -> int:
        """The browser lent its login for a site; an empty list takes it back."""
        count = self.logins.keep(site, cookies)
        if count:
            self.library.retry_logins(NEEDS_LOGIN)
            self.wake()
        return count

    # control
    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="downloads", daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 30) -> bool:
        """Ends the running download and waits for it. False when it did not end in time."""
        self._stop.set()
        self._wake.set()
        if self._thread:
            self._thread.join(timeout)
            return not self._thread.is_alive()
        return True

    def wake(self) -> None:
        self._wake.set()

    @property
    def paused(self) -> bool:
        return self.library.get("paused") == "1"

    def set_paused(self, paused: bool, *, keep_hold: bool = False) -> None:
        """Pausing lets the running download finish. Resuming also ends a hold, unless keep_hold."""
        self.library.set("paused", "1" if paused else "0")
        if not paused and not keep_hold:
            self._hold_until = 0.0
            self._resting.clear()
        self.wake()

    # state for the page
    def current(self) -> dict | None:
        with self._lock:
            return dict(self._current) if self._current else None

    def waiting_reason(self) -> tuple[str, str] | None:
        """Why nothing new starts right now, as (code, text), or None when free to work."""
        archive = self.library.get("archive_dir")
        if not archive:
            return "no-archive", "Choose an archive folder to start downloading."
        if self.paused:
            return "paused", "Downloads are paused."
        if config.find_ffmpeg() is None:
            return "no-ffmpeg", "ffmpeg is missing. Install it under Settings."
        if not Path(archive).is_dir():
            return UNREACHABLE
        try:
            free = shutil.disk_usage(archive).free
        except OSError:
            return UNREACHABLE
        if free < config.MIN_FREE_BYTES:
            return "disk-full", "Less than 10 GB is free on the archive drive."
        if time.time() < self._hold_until:
            return "hold", self._hold_reason
        if (resting := self._rest()) and self.library.only_waits_for(resting):
            return "hold", self._resting[resting[0]][1]
        return None

    def _rest(self) -> list[str]:
        """The sites that have to wait right now."""
        return [site for site, (until, _) in list(self._resting.items()) if time.time() < until]

    # work
    def _run(self) -> None:
        while not self._stop.is_set():
            self._wake.clear()
            try:
                worked = self.step()
            except Exception:
                log.exception("Unexpected problem in the download queue")
                worked = False
            if self._stop.is_set():
                return
            if worked:
                self._stop.wait(config.PAUSE_BETWEEN_DOWNLOADS)
            else:
                self._wake.wait(5)

    def step(self) -> bool:
        """Handle one due item. Returns True when a download was attempted."""
        if self.waiting_reason():
            return False
        archive = Path(self.library.get("archive_dir"))
        try:
            burrow.prepare(archive)
        except OSError as error:
            self._hold(config.OFFLINE_DELAY, f"Can't write to the archive folder: {error.strerror or error}")
            return False
        # Only this thread downloads, so anything still marked as running is left over from a failed write.
        self.library.release_interrupted()
        item = self.library.take_next(self._rest())
        if item is None:
            self._copy_library(archive)  # when the queue is done, so the copy holds the whole import
            return False
        with self._lock:
            self._current = {"id": item["id"], "title": item["title"], "percent": None}
        try:
            self._fetch(item, archive)
            self._succeeded(item)
        except Stopped:
            self.library.requeue(item["id"], count_attempt=False)
        except RateLimited as problem:
            if item["site"] == facebook.SITE:  # another site's limit does not stop the queue
                self._hold(config.RATE_LIMIT_DELAY, f"{problem} Trying again later.")
            elif item["site"] == instagram.SITE:  # a whole list may be waiting, so don't go on asking
                self._resting[instagram.SITE] = (time.time() + config.RATE_LIMIT_DELAY, f"{problem} Trying again later.")
            # With a delay it goes behind the others, so one bad video can't block the queue.
            self.library.requeue(item["id"], str(problem), config.RATE_LIMIT_DELAY, count_attempt=False)
        except GiveUp as problem:
            self._succeeded(item)  # the site answered, about this one video
            if isinstance(problem, NoVideo) and item["site"] == instagram.SITE and not item["request"]:
                self.library.no_video(item["site_id"])
                return True
            self.library.fail(item["id"], str(problem))
        except DownloadProblem as problem:
            self._trouble(item, archive, problem)
        except OSError as error:
            log.exception("File problem with item %s", item["id"])
            self._trouble(item, archive, DownloadProblem(f"Could not save the file: {error.strerror or error}"))
        except Exception:
            log.exception("Unexpected problem with item %s", item["id"])
            self._trouble(item, archive, DownloadProblem("Something unexpected went wrong. Details are in the log."))
        finally:
            files.drop_partial(archive, item["id"])
            with self._lock:
                self._current = None
        return True

    def _succeeded(self, item: dict) -> None:
        if item["site"] == instagram.SITE:
            self._insta_failed = 0
        else:
            self._failed_in_a_row = 0

    def _hold(self, seconds: float, reason: str) -> None:
        self._hold_reason = reason
        self._hold_until = time.time() + seconds

    def _trouble(self, item: dict, archive: Path, problem: DownloadProblem) -> None:
        """Something that may pass. Problems that would hit every item must not use up the whole queue."""
        reason = str(problem)
        if not archive.is_dir():
            self.library.requeue(item["id"], UNREACHABLE[1], count_attempt=False)
            return
        if isinstance(problem, ConnectionProblem) and not self._online():
            self._hold(config.OFFLINE_DELAY, "Facebook can't be reached. Trying again in a few minutes.")
            self.library.requeue(item["id"], reason, config.OFFLINE_DELAY, count_attempt=False)
            return
        if isinstance(problem, NeedsLogin):
            self.ask_login(snatch.job_for(item).host)
        if item["attempts"] >= config.MAX_ATTEMPTS:
            self.library.fail(item["id"], reason)
        else:
            self.library.requeue(item["id"], reason, problem.retry_delays[item["attempts"] - 1])
        if item["site"] == instagram.SITE:
            self._insta_failed += 1
            if self._insta_failed >= config.FAILURES_BEFORE_HOLD:
                if self._answers(instagram.video_url(instagram.PUBLIC_VIDEO), instagram.EXTRACTORS):
                    self._insta_failed = 0
                else:
                    self._resting[instagram.SITE] = (time.time() + config.TROUBLE_DELAY, f"Instagram refused several downloads in a row, so it waits an hour. Last reason: {reason}")
            return
        if item["site"] != facebook.SITE:
            return
        self._failed_in_a_row += 1
        if self._failed_in_a_row < config.FAILURES_BEFORE_HOLD:
            return
        if self._answers(facebook.video_url(facebook.PUBLIC_VIDEO), facebook.EXTRACTORS):
            self._failed_in_a_row = 0  # Facebook works, so it is these posts: private ones, for example
        else:
            # From here on one item per hour tests whether the problem is over.
            self._hold(config.TROUBLE_DELAY, f"Several downloads in a row failed, so the queue waits an hour. Last reason: {reason}")

    def _progress(self, percent: float | None) -> None:
        if self._stop.is_set():
            raise Stopped
        with self._lock:
            if self._current:
                self._current["percent"] = percent

    def _keep_going(self) -> None:
        self._progress(None)

    def _fetch(self, item: dict, archive: Path) -> None:
        if post := photos.wanted(item):
            self._fetch_pictures(item, post, archive)
            return
        job = snatch.job_for(item)
        if stored := files.find_stored(archive, job.folder, job.tag):
            log.info("Item %s was already in the archive", item["id"])
            self.library.finish(
                item["id"],
                title=item["title"] or stored.stem,
                creator=stored.parent.name,
                file_path=str(stored),
                size=stored.stat().st_size,
                duration=None,
                sha256=files.sha256(stored, self._keep_going),
            )
            return
        folder = files.partial_dir(archive, item["id"])
        # Public first: a login is only used where it is needed.
        more = {}
        if item["site"] not in snatch.SAVED:
            more = {"headers": job.headers, "site": job.name, "cookies": self.logins.find(job.host)}
        elif self._refused.pop(item["id"], False) and (cookies := self.logins.find(job.host)):
            more = {"cookies": cookies}
        if item["site"] == instagram.SITE:
            more |= {"site": job.name, "part": job.part}
        try:
            result = self._download(job.url, folder, job.extractors, self._progress, **more)
        except NeedsLogin:
            self._refused[item["id"]] = True
            raise
        if job.seconds > 30 and result.duration and result.duration < job.seconds / 2:
            raise GiveUp("The site sent a much shorter video than the one on the page, probably an ad. Open the page and snatch it again.")
        title = item["title"] or result.title or "Untitled"
        date = result.date or time.strftime("%Y-%m-%d")
        # The details go in before hashing, so a restored copy still says where it came from.
        finished = folder / f"finished{result.path.suffix}"
        self._write_details(
            result.path, finished, title=title, creator=result.creator, date=date, link=item["source_url"],
            keep_going=self._keep_going,
        )
        digest = files.sha256(finished, self._keep_going)
        target = files.store(finished, archive, job.folder, result.creator or ("" if item["site"] in snatch.SAVED else "Videos"), date, title, job.tag)
        self.library.finish(
            item["id"],
            title=title,
            creator=result.creator,
            file_path=str(target),
            size=target.stat().st_size,
            duration=result.duration,
            sha256=digest,
            creator_url=result.creator_url,
        )
        log.info("Saved item %s", item["id"])

    def _fetch_pictures(self, item: dict, post: dict, archive: Path) -> None:
        folder = files.partial_dir(archive, item["id"])
        site = snatch.SAVED[item["site"]]
        name = {} if site is facebook else {"name": site.NAME}
        title, date = item["title"] or "Post", time.strftime("%Y-%m-%d")
        pictures = post["pictures"]
        done: list[tuple[str, int, str]] = []
        bad: GiveUp | None = None
        for number, picture in enumerate(pictures, 1):
            self._progress((number - 1) * 100 / len(pictures))
            tag = photos.tag(item, picture["id"])
            # Already here from a try that was cut off.
            target = files.find_stored(archive, site.FOLDER, tag, files.JPG)
            if target is None:
                raw, jpg, finished = folder / f"{number}.raw", folder / f"{number}.jpg", folder / f"finished-{number}.jpg"
                try:
                    self._fetch_picture(picture["url"], raw, self._keep_going, **name)
                    if photos.is_jpg(raw):
                        jpg = raw
                    else:
                        photos.to_jpg(raw, jpg)
                except photos.BadPicture as problem:
                    log.warning("A picture of item %s was left out: %s", item["id"], problem)
                    bad = problem
                    continue
                photos.write_details(jpg, finished, title=title, creator=post["creator"], link=item["source_url"], photo=picture["id"])
                target = files.store(finished, archive, site.FOLDER, post["creator"], date, title, tag)
            done.append((str(target), target.stat().st_size, files.sha256(target, self._keep_going)))
        if not done:  # trying again would not help, so it goes back to the list with the reason
            self.library.fail(item["id"], str(bad))
            self.library.no_pictures(item["site_id"], str(bad), site.SITE)
            return
        self.library.finish_pictures(
            item["id"], title=title, creator=post["creator"], creator_url=post["creator_url"], files=done,
            note=photos.INCOMPLETE if bad or not post.get("whole", True) else "",
        )
        log.info("Saved %s pictures of item %s", len(done), item["id"])

    def _copy_library(self, archive: Path) -> None:
        """At most once a week per archive, and only after changes: Bit Burrow keeps every version it sees."""
        last = json.loads(self.library.get("library_copy", "{}"))
        if last.get("archive") != str(archive):
            last = {}
        if time.time() < last.get("next_at", 0):
            return
        version = self.library.version()
        if not self.library.counts()["done"] or version == last.get("version"):
            return
        working = burrow.incoming(archive) / "library.db"
        try:
            working.parent.mkdir(parents=True, exist_ok=True)
            self.library.copy_to(working)
            folder = archive / burrow.LIBRARY_COPY
            folder.mkdir(exist_ok=True)
            # Named after this library, so a new one never replaces the copy of a lost one.
            os.replace(working, folder / f"library-{self.library.id}.db")
        except (OSError, sqlite3.Error):
            log.exception("Could not copy the library into the archive")
            with contextlib.suppress(OSError):
                working.unlink(missing_ok=True)
            version, wait = last.get("version"), 3600
        else:
            wait = config.LIBRARY_COPY_EVERY
        self.library.set(
            "library_copy", json.dumps({"archive": str(archive), "version": version, "next_at": time.time() + wait})
        )
