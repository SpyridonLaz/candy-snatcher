"""A downloader that writes a small file instead of calling yt-dlp."""

from candy_hub.downloader import Result
from candy_hub.worker import Worker


def fake_details(source, target, *, title, creator, date, link, keep_going):
    """Stands in for ffmpeg: copies the video and appends the details, so hashes differ per item."""
    target.write_bytes(source.read_bytes() + f"|{title}|{creator}|{date}|{link}".encode())


def make_worker(library, download_fn, *, details_fn=fake_details, online_fn=lambda: True,
                answers_fn=lambda url, extractors: True):
    """Every test Worker gets fakes: the defaults would contact Facebook."""
    return Worker(library, download_fn, details_fn, online_fn, answers_fn)


class FakeDownload:
    def __init__(self, *, creator="Some Creator", title="A title", date="2026-01-02", data=b"video",
                 during=None, raises=None, duration=12.0):
        self.creator, self.title, self.date, self.data = creator, title, date, data
        self.during = during
        self.raises = raises
        self.duration = duration
        self.calls = []
        self.more = []  # the headers, cookies and site of each call

    def __call__(self, url, folder, extractors, on_progress, **more):
        self.calls.append((url, folder, None if extractors is None else list(extractors)))
        self.more.append(more)
        path = folder / "video.mp4"
        path.write_bytes(self.data)
        if self.during:
            self.during(on_progress)
        if self.raises:
            raise self.raises
        return Result(path=path, title=self.title, creator=self.creator, date=self.date, duration=self.duration)


def add(library, video_id="123456789", title="My video"):
    library.add_item("facebook", video_id, f"https://www.facebook.com/watch/?v={video_id}", title, True)


def finish(library, video_id, *, title="", creator="", path="gone.mp4", duration=None, digest=""):
    """A saved video, without downloading. Queued items before it must not exist."""
    library.add_item("facebook", video_id, f"https://www.facebook.com/watch/?v={video_id}", title, True)
    item = library.take_next()
    assert item["site_id"] == video_id
    library.finish(item["id"], title=title, creator=creator, file_path=str(path), size=1, duration=duration,
                   sha256=digest or video_id)
    return item["id"]


def videos(archive):
    return sorted(p for p in archive.rglob("*.mp4") if ".candy-snatcher" not in p.parts)


class Manual:
    """Stands in for app.background.Background: the test decides when, and in which order, work ends."""

    def __init__(self, auto=False):
        self.auto, self.jobs = auto, []

    def run(self, work, then=lambda result: None, failed=lambda error: None):
        self.jobs.append((work, then, failed))
        if self.auto:
            self.finish()

    def finish(self, n=0):
        work, then, failed = self.jobs.pop(n)
        try:
            result = work()
        except Exception as error:
            failed(error)
        else:
            then(result)

    def stop(self):
        self.jobs.clear()
