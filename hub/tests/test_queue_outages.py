"""Problems that hit every download, on a simulated clock with the real worker and library. Nothing may be lost.

The archive's file operations are faked in memory: hundreds of real files would make these tests take half a minute,
and what is tested here is what happens to the queue.
"""

import pytest

from candy_hub import config, files
from candy_hub.downloader import ConnectionProblem, NeedsLogin, Result
from helpers import add, make_worker

pytestmark = pytest.mark.usefixtures("free_space")

PRIVATE = "99999"  # one genuinely private post in the middle of the queue
HOUR = 3600


class World:
    def __init__(self, library, clock, monkeypatch, *, login=0, offline=0, no_ffmpeg=0):
        self.library, self.clock, self.start = library, clock, clock.now
        self.login, self.offline = login, offline
        self.tries = 0
        monkeypatch.setattr(config, "find_ffmpeg",
                            lambda: None if self.elapsed() < no_ffmpeg else "ffmpeg")
        saved = clock.path / "saved.mp4"
        saved.write_bytes(b"x")
        monkeypatch.setattr(files, "find_stored", lambda *args: None)
        monkeypatch.setattr(files, "partial_dir", lambda archive, item_id: clock.path)
        monkeypatch.setattr(files, "drop_partial", lambda *args: None)
        monkeypatch.setattr(files, "sha256", lambda path, keep_going: "0" * 64)
        monkeypatch.setattr(files, "store", lambda *args: saved)
        self.worker = make_worker(library, self.download, details_fn=lambda *args, **kwargs: None,
                                  online_fn=lambda: self.elapsed() >= self.offline,
                                  # The public video fails while everything does.
                                  answers_fn=lambda *args: self.elapsed() >= max(self.login, self.offline))

    def elapsed(self):
        return self.clock.now - self.start

    def download(self, url, folder, extractors, on_progress):
        self.tries += 1
        if self.elapsed() < self.offline:
            raise ConnectionProblem("Connection problem.")
        if self.elapsed() < self.login or self.private(url):
            raise NeedsLogin("Needs a login: probably a private or group post.")
        return Result(folder / "video.mp4", "Video", "Ann", "2026-01-02", 1)

    def private(self, url):
        return url.endswith(PRIVATE)

    def run(self, until, on_tick=lambda: None):
        while self.elapsed() < until:
            if self.worker.step():
                self.clock.now += config.PAUSE_BETWEEN_DOWNLOADS
            else:
                if not self.library.counts()["queued"]:
                    return
                self.clock.now += 60
            on_tick()


@pytest.fixture
def queue(library, archive, clock, tmp_path):
    clock.path = tmp_path
    library._db.execute("PRAGMA synchronous=OFF")  # hundreds of commits; durability is not under test
    for number in range(300):
        if number == 150:
            add(library, PRIVATE, "Private")
        add(library, str(10000 + number), f"Video {number}")
    return library


@pytest.mark.parametrize("outage", [
    {"login": HOUR},
    {"login": 8 * HOUR},
    {"offline": 8 * HOUR},
    {"no_ffmpeg": 8 * HOUR},
], ids=["login-1h", "login-8h", "offline-8h", "no-ffmpeg-8h"])
def test_outage_loses_nothing_and_only_the_private_item_fails(queue, clock, monkeypatch, outage):
    world = World(queue, clock, monkeypatch, **outage)
    end = max(outage.values())

    def nothing_failed_during_the_outage():
        if world.elapsed() < end:
            assert queue.counts()["failed"] == 0

    world.run(48 * HOUR, nothing_failed_during_the_outage)
    counts = queue.counts()
    assert (counts["done"], counts["failed"], counts["queued"], counts["downloading"]) == (300, 1, 0, 0)
    failed = queue.items("failed")[0]
    assert (failed["site_id"], failed["attempts"]) == (PRIVATE, 3)


@pytest.mark.parametrize("outage, most_tries", [({"login": HOUR}, 3), ({"offline": HOUR}, 12)], ids=["login", "offline"])
def test_outage_does_not_hammer_the_site(queue, clock, monkeypatch, outage, most_tries):
    world = World(queue, clock, monkeypatch, **outage)
    world.run(HOUR - 60)
    assert world.tries <= most_tries


def test_no_ffmpeg_uses_no_try_at_all(queue, clock, monkeypatch):
    world = World(queue, clock, monkeypatch, no_ffmpeg=8 * HOUR)
    world.run(8 * HOUR - 60)
    assert world.tries == 0
    assert {row["attempts"] for row in queue.items("queued")} == {0}


def test_sixty_private_posts_first_do_not_slow_the_others(library, archive, clock, tmp_path, monkeypatch):
    clock.path = tmp_path
    library._db.execute("PRAGMA synchronous=OFF")
    for number in range(300):
        add(library, str(10000 + number), f"Video {number}")
    world = World(library, clock, monkeypatch)
    world.private = lambda url: int(url.rsplit("=", 1)[1]) < 10060

    world.run(2 * HOUR)
    assert library.counts()["done"] == 240
    world.run(48 * HOUR)
    counts = library.counts()
    assert (counts["done"], counts["failed"], counts["queued"], counts["downloading"]) == (240, 60, 0, 0)
    assert {row["site_id"] for row in library.items("failed")} == {str(10000 + n) for n in range(60)}
