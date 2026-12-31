"""write_details with the real ffmpeg on a tiny generated clip."""

import json
import subprocess
from pathlib import Path

import pytest

from candy_hub import config, downloader
from candy_hub.downloader import DownloadProblem, Stopped, write_details

FFMPEG = config.find_ffmpeg()
FFPROBE = str(Path(FFMPEG).with_name("ffprobe" + Path(FFMPEG).suffix)) if FFMPEG else ""
needs_ffmpeg = pytest.mark.skipif(not FFMPEG, reason="ffmpeg is not installed")

DETAILS = {
    "title": 'Γάτες 🎉 = "fun"; & more',
    "creator": "Ann O'Neil",
    "date": "2026-01-02",
    "link": "https://www.facebook.com/watch/?v=123456789",
}


def ffmpeg(*args):
    return subprocess.run([FFMPEG, "-nostdin", "-v", "error", *map(str, args)], capture_output=True, check=True).stdout


@pytest.fixture(scope="module")
def clip(tmp_path_factory):
    path = tmp_path_factory.mktemp("clip") / "video.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=64x64:rate=5:duration=1", "-f", "lavfi", "-i", "sine=duration=1",
           "-c:v", "mpeg4", "-c:a", "aac", "-shortest", path)
    return path


def tags(path):
    done = subprocess.run([FFPROBE, "-v", "error", "-show_format", "-of", "json", str(path)], capture_output=True, check=True)
    return json.loads(done.stdout)["format"]["tags"]


def streams(path):
    return ffmpeg("-i", path, "-map", "0", "-c", "copy", "-f", "streamhash", "-")


@needs_ffmpeg
def test_details_are_written_and_picture_and_sound_stay_untouched(clip, tmp_path):
    target = tmp_path / "finished.mp4"
    write_details(clip, target, keep_going=lambda: None, **DETAILS)
    found = tags(target)
    assert (found["title"], found["artist"], found["date"], found["comment"]) == tuple(DETAILS.values())
    assert streams(target) == streams(clip)
    assert b"\n0," in streams(clip) and b"\n1," in streams(clip), "picture and sound were both compared"
    assert clip.is_file()


@needs_ffmpeg
def test_video_without_sound_is_accepted(tmp_path):
    silent = tmp_path / "video.mp4"
    ffmpeg("-f", "lavfi", "-i", "testsrc=size=64x64:rate=5:duration=1", "-c:v", "mpeg4", silent)
    write_details(silent, tmp_path / "finished.mp4", keep_going=lambda: None, **DETAILS)
    assert tags(tmp_path / "finished.mp4")["comment"] == DETAILS["link"]


@needs_ffmpeg
def test_broken_video_is_a_download_problem(tmp_path):
    (tmp_path / "video.mp4").write_bytes(b"not a video")
    with pytest.raises(DownloadProblem, match="details could not be written"):
        write_details(tmp_path / "video.mp4", tmp_path / "finished.mp4", keep_going=lambda: None, **DETAILS)


def test_missing_ffmpeg_is_a_download_problem(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    with pytest.raises(DownloadProblem, match="ffmpeg is missing"):
        write_details(tmp_path / "a.mp4", tmp_path / "b.mp4", keep_going=lambda: None, **DETAILS)


def test_stop_kills_a_running_ffmpeg(tmp_path, monkeypatch):
    events = []

    class Endless:
        def __init__(self, command, **kwargs):
            pass

        def wait(self, timeout=None):
            if timeout is not None:
                raise subprocess.TimeoutExpired("ffmpeg", timeout)
            events.append("waited")

        def kill(self):
            events.append("killed")

    monkeypatch.setattr(config, "find_ffmpeg", lambda: "ffmpeg")
    monkeypatch.setattr(downloader.subprocess, "Popen", Endless)

    def stop():
        raise Stopped

    with pytest.raises(Stopped):
        write_details(tmp_path / "a.mp4", tmp_path / "b.mp4", keep_going=stop, **DETAILS)
    assert events == ["killed", "waited"]
