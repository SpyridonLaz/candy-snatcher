"""app.pictures: one still picture per video. ffmpeg is faked, except in the last test."""

import subprocess
import threading
import time
from pathlib import Path

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QImage

from candy_hub import config
from candy_hub.app import pictures as module
from helpers import add, finish


def jpeg(path, width=480, height=270):
    image = QImage(width, height, QImage.Format.Format_RGB32)
    image.fill(0x336699)
    assert image.save(str(path), "JPG")


def wait(until, seconds=10):
    end = time.monotonic() + seconds
    while not until():
        assert time.monotonic() < end, "did not happen in time"
        time.sleep(0.005)


@pytest.fixture
def grabbed(monkeypatch):
    """Replaces grab(). `ok` says whether it manages; `calls` says what was asked."""
    state = {"ok": True, "calls": [], "gate": None, "entered": threading.Event()}

    def grab(video, target, seconds):
        state["calls"].append((video.name, seconds))
        state["entered"].set()
        if state["gate"]:
            assert state["gate"].wait(10)
        if state["ok"]:
            jpeg(target)
        return state["ok"]

    monkeypatch.setattr(module, "grab", grab)
    return state


@pytest.fixture
def pictures(library):
    made = module.Pictures(library)
    yield made
    made.stop()


def saved(library, tmp_path, video_id="11111", duration=20.0, exists=True):
    video = tmp_path / f"{video_id}.mp4"
    if exists:
        video.write_bytes(b"x")
    return finish(library, video_id, path=video, duration=duration)


def test_the_picture_is_kept_under_the_data_folder_per_library(pictures, grabbed, library, tmp_path):
    number = saved(library, tmp_path)
    made = pictures.path(number)
    assert made == tmp_path / "home" / "pictures" / library.id / f"{number}.jpg" and made.is_file()
    assert pictures.path(number) == made and len(grabbed["calls"]) == 1


@pytest.mark.parametrize("duration, moment", [(None, 0), (0, 0), (20, 3), (10_000, 4)])
def test_the_picture_is_taken_a_little_way_in(pictures, grabbed, library, tmp_path, duration, moment):
    pictures.path(saved(library, tmp_path, duration=duration))
    assert grabbed["calls"][0][1] == pytest.approx(moment)


def test_no_picture_for_a_missing_item_or_a_waiting_one(pictures, grabbed, library):
    add(library)
    assert pictures.path(999) is None and pictures.path(library.items("queued")[0]["id"]) is None
    assert grabbed["calls"] == []


def test_a_missing_file_is_tried_again_later(pictures, grabbed, library, tmp_path):
    number = saved(library, tmp_path, exists=False)
    assert pictures.path(number) is None
    (tmp_path / "11111.mp4").write_bytes(b"x")  # the drive is back
    assert pictures.path(number) is not None


def test_a_video_that_gives_no_frame_is_not_tried_again(pictures, grabbed, library, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: "ffmpeg")  # only then is it the video's fault
    grabbed["ok"] = False
    number = saved(library, tmp_path)
    assert pictures.path(number) is None and pictures.path(number) is None
    assert [seconds for _, seconds in grabbed["calls"]] == [3, 0]


def test_two_askers_at_once_make_it_once(pictures, grabbed, library, tmp_path):
    number = saved(library, tmp_path)
    grabbed["gate"] = threading.Event()
    results = []
    first = threading.Thread(target=lambda: results.append(pictures.path(number)))
    second = threading.Thread(target=lambda: results.append(pictures.path(number)))
    first.start()
    assert grabbed["entered"].wait(10)
    second.start()
    time.sleep(0.1)
    assert results == []
    grabbed["gate"].set()
    first.join(10)
    second.join(10)
    assert len(grabbed["calls"]) == 1 and results[0] == results[1] is not None


def test_an_error_while_making_it_lets_the_next_asker_try(pictures, library, tmp_path, monkeypatch):
    number = saved(library, tmp_path)

    def broken(video, target, seconds):
        raise RuntimeError("boom")

    monkeypatch.setattr(module, "grab", broken)
    for _ in range(2):
        with pytest.raises(RuntimeError):
            pictures.path(number)


def test_fill_makes_the_missing_pictures_of_saved_videos(pictures, grabbed, library, tmp_path):
    numbers = [saved(library, tmp_path, video_id) for video_id in ("11111", "22222", "33333")]
    add(library, "44444")
    jpeg(pictures._folder / f"{numbers[0]}.jpg")
    pictures.fill()
    wait(lambda: all((pictures._folder / f"{n}.jpg").is_file() for n in numbers))
    assert sorted(name for name, _ in grabbed["calls"]) == ["22222.mp4", "33333.mp4"]


def test_stop_ends_the_background_work(library, grabbed, tmp_path):
    before = set(threading.enumerate())
    made = module.Pictures(library)
    [thread] = set(threading.enumerate()) - before
    for video_id in ("11111", "22222", "33333"):
        saved(library, tmp_path, video_id)
    grabbed["gate"] = threading.Event()
    made.fill()
    assert grabbed["entered"].wait(10)
    made.stop()
    grabbed["gate"].set()
    thread.join(10)
    assert not thread.is_alive() and len(grabbed["calls"]) == 1


# grab(): ffmpeg itself faked
@pytest.fixture
def ffmpeg(monkeypatch):
    state = {"writes": b"jpeg", "raises": None, "commands": []}

    def run(command, **options):
        state["commands"].append((command, options))
        if state["writes"] is not None:
            Path(command[-1]).write_bytes(state["writes"])
        if state["raises"]:
            raise state["raises"]

    monkeypatch.setattr(config, "find_ffmpeg", lambda: "ffmpeg-made-up")
    monkeypatch.setattr(module.subprocess, "run", run)
    return state


def test_grab_writes_the_picture_and_leaves_no_half_file(ffmpeg, tmp_path):
    assert module.grab(tmp_path / "v.mp4", tmp_path / "7.jpg", 1.234) is True
    assert [p.name for p in tmp_path.glob("*.jpg")] == ["7.jpg"]
    command, options = ffmpeg["commands"][0]
    assert command[0] == "ffmpeg-made-up" and command[command.index("-ss") + 1] == "1.23"
    assert command[command.index("-i") + 1] == str(tmp_path / "v.mp4") and command[-1].endswith(".part.jpg")
    assert options["timeout"] == 30 and not options.get("shell")


@pytest.mark.parametrize("writes, raises", [
    (None, None), (b"", None), (b"half", subprocess.TimeoutExpired("ffmpeg", 30)), (b"half", OSError("disk")),
])
def test_a_failed_grab_leaves_nothing(ffmpeg, tmp_path, writes, raises):
    ffmpeg.update(writes=writes, raises=raises)
    assert module.grab(tmp_path / "v.mp4", tmp_path / "7.jpg", 0) is False
    assert list(tmp_path.glob("*.jpg")) == []


def test_grab_without_ffmpeg_fails_quietly(ffmpeg, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    assert module.grab(tmp_path / "v.mp4", tmp_path / "7.jpg", 0) is False and ffmpeg["commands"] == []


# the provider the screens use
@pytest.mark.parametrize("wanted, width", [(QSize(240, -1), 240), (QSize(-1, -1), 480), (QSize(2000, -1), 480)])
def test_the_provider_gives_the_picture_no_larger_than_wanted(pictures, grabbed, library, tmp_path, qapp, wanted, width):
    number = saved(library, tmp_path)
    image = module.PictureProvider(pictures).requestImage(str(number), QSize(), wanted)
    assert image.width() == width


@pytest.mark.parametrize("name", ["", "abc", "999", "../1"])
def test_the_provider_gives_an_empty_image_for_a_name_without_picture(pictures, grabbed, qapp, name):
    assert module.PictureProvider(pictures).requestImage(name, QSize(), QSize()).isNull()


@pytest.mark.skipif(config.find_ffmpeg() is None, reason="ffmpeg is not installed")
def test_real_ffmpeg_makes_a_picture_from_a_video(tmp_path, qapp):
    video = tmp_path / "v.mp4"
    subprocess.run([config.find_ffmpeg(), "-v", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=10:duration=2",
                    "-pix_fmt", "yuv420p", str(video)], check=True, timeout=60,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    assert module.grab(video, tmp_path / "1.jpg", 0.3) is True
    assert QImage(str(tmp_path / "1.jpg")).width() == 480
    assert module.grab(video, tmp_path / "2.jpg", 100) is False and not (tmp_path / "2.jpg").exists()


def test_stop_does_not_look_at_the_library_again(library, grabbed, monkeypatch):
    # The hub closes the library right after the window stops the pictures.
    before = set(threading.enumerate())
    made = module.Pictures(library)
    [thread] = set(threading.enumerate()) - before
    asked = []
    monkeypatch.setattr(library, "items", lambda status, **more: asked.append(status) or [])
    time.sleep(0.05)  # idle, waiting to be woken
    made.stop()
    thread.join(10)
    assert not thread.is_alive() and asked == []


def test_a_video_is_tried_again_once_ffmpeg_is_installed(pictures, grabbed, library, tmp_path, monkeypatch):
    number = saved(library, tmp_path)
    grabbed["ok"] = False
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    assert pictures.path(number) is None
    grabbed["ok"] = True
    monkeypatch.setattr(config, "find_ffmpeg", lambda: "ffmpeg")
    assert pictures.path(number) is not None
