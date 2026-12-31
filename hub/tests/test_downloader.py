from pathlib import Path

import pytest
import yt_dlp

from candy_hub import config, downloader
from candy_hub.downloader import (
    ConnectionProblem, DownloadProblem, GiveUp, NeedsLogin, RateLimited, Stopped, explain,
)


@pytest.mark.parametrize("message, kind, words", [
    ("HTTP Error 429: Too Many Requests", RateLimited, "slow down"),
    ("You are temporarily blocked", RateLimited, "slow down"),
    ("rate-limit reached; log in to continue", RateLimited, "slow down"),
    ("[Errno 28] No space left on device", DownloadProblem, "drive is full"),
    ("[WinError 112] There is not enough space on the disk", DownloadProblem, "drive is full"),
    ("This video is DRM protected", GiveUp, "DRM"),
    ("This video is only available for registered users. Use --cookies", NeedsLogin, "login"),
    ("HTTP Error 404: Not Found", GiveUp, "no longer available"),
    ("Video unavailable", GiveUp, "no longer available"),
    ("You have requested merging of multiple formats but ffmpeg is not installed", DownloadProblem, "ffmpeg is missing"),
    ("[facebook] 123456789: Cannot parse data", DownloadProblem, "did not hand over"),
    ("The read operation timed out", ConnectionProblem, "Connection"),
    ("HTTP Error 502: Bad Gateway", DownloadProblem, "Connection"),
    ("something odd", DownloadProblem, "unknown reason"),
    ("", DownloadProblem, "unknown reason"),
])
def test_explain_maps_message_to_kind_and_reason(message, kind, words):
    problem = explain(message)
    assert type(problem) is kind
    assert words in str(problem)


def test_explain_treats_http_503_service_unavailable_as_temporary():
    problem = explain("Unable to download webpage: HTTP Error 503: Service Unavailable (caused by <HTTPError 503>)")
    assert type(problem) is DownloadProblem, f"gave up for good: {problem}"


def test_explain_does_not_report_failed_ffmpeg_run_as_missing_ffmpeg():
    problem = explain("ERROR: ffmpeg exited with code 1")
    assert "ffmpeg is missing" not in str(problem)


REAL_YDL = yt_dlp.YoutubeDL


class FakeYDL:
    """Stands in for yt_dlp.YoutubeDL; behaviour is set per test."""

    behaviour = None
    options = None

    def __init__(self, options):
        FakeYDL.options = options

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def extract_info(self, url, download):
        return FakeYDL.behaviour(FakeYDL.options)


@pytest.fixture
def ydl(monkeypatch):
    monkeypatch.setattr(yt_dlp, "YoutubeDL", FakeYDL)
    monkeypatch.setattr(config, "find_ffmpeg", lambda: "ffmpeg")
    return FakeYDL


def produces(folder: Path, data=b"x", **info):
    def behaviour(options):
        path = folder / "video.mp4"
        path.write_bytes(data)
        return {"requested_downloads": [{"filepath": str(path)}], **info}

    return behaviour


def run(folder, progress=lambda percent: None):
    return downloader.download("u", folder, ["facebook.*"], progress)


def test_download_returns_file_and_metadata(tmp_path, ydl):
    ydl.behaviour = produces(tmp_path, title="T", uploader="U", upload_date="20260102", duration=3)
    result = run(tmp_path)
    assert (result.title, result.creator, result.date, result.duration) == ("T", "U", "2026-01-02", 3)
    assert result.path.is_file()
    assert ydl.options["allowed_extractors"] == ["facebook.*"] and ydl.options["noplaylist"] is True


def test_download_leaves_missing_metadata_empty(tmp_path, ydl):
    ydl.behaviour = produces(tmp_path, upload_date="junk")
    result = run(tmp_path)
    assert (result.title, result.creator, result.date, result.duration) == ("", "", "", None)


def test_download_takes_first_playlist_entry(tmp_path, ydl):
    inner = produces(tmp_path, title="first")
    ydl.behaviour = lambda options: {"entries": [None, inner(options)]}
    assert run(tmp_path).title == "first"


def test_download_escapes_percent_in_folder_path(tmp_path, ydl):
    folder = tmp_path / "100%"
    folder.mkdir()
    ydl.behaviour = produces(folder)
    run(folder)
    assert "100%%" in ydl.options["outtmpl"]["default"]


@pytest.mark.parametrize("info", [None, {}, {"requested_downloads": [{}]}, {"entries": [None]}])
def test_download_without_a_file_is_a_problem(tmp_path, ydl, info):
    ydl.behaviour = lambda options: info
    with pytest.raises(DownloadProblem, match="without a video file"):
        run(tmp_path)


def test_download_rejects_an_empty_file(tmp_path, ydl):
    ydl.behaviour = produces(tmp_path, data=b"")
    with pytest.raises(DownloadProblem):
        run(tmp_path)


def test_download_translates_yt_dlp_errors(tmp_path, ydl):
    def boom(options):
        raise yt_dlp.utils.DownloadError("HTTP Error 429")

    ydl.behaviour = boom
    with pytest.raises(RateLimited):
        run(tmp_path)


def test_download_lets_stop_through(tmp_path, ydl):
    def stop(percent):
        raise Stopped

    ydl.behaviour = lambda options: options["progress_hooks"][0]({"downloaded_bytes": 1})
    with pytest.raises(Stopped):
        run(tmp_path, stop)


@pytest.mark.parametrize("status, percent", [
    ({"total_bytes": 200, "downloaded_bytes": 50}, 25.0),
    ({"total_bytes_estimate": 100, "downloaded_bytes": 150}, 100.0),
    ({"total_bytes": 0, "downloaded_bytes": 5}, None),
    ({"total_bytes": 10}, None),
])
def test_download_reports_progress(tmp_path, ydl, status, percent):
    seen = []
    write = produces(tmp_path)

    def behaviour(options):
        options["progress_hooks"][0](status)
        return write(options)

    ydl.behaviour = behaviour
    run(tmp_path, seen.append)
    assert seen == [percent]


@pytest.mark.parametrize("kind, delays", [
    (DownloadProblem, config.RETRY_DELAYS), (ConnectionProblem, config.RETRY_DELAYS), (NeedsLogin, (3600, 21600)),
])
def test_each_kind_of_problem_has_its_retry_delays(kind, delays):
    assert kind.retry_delays == delays


def video(format_id, height, codec, audio="none"):
    return {"format_id": format_id, "height": height, "width": height, "vcodec": codec, "acodec": audio,
            "ext": "mp4", "url": f"https://example.invalid/{format_id}"}


SOUND = {"format_id": "sound", "vcodec": "none", "acodec": "mp4a.40.2", "ext": "m4a", "url": "https://example.invalid/s"}


def chosen(tmp_path, ydl, formats):
    """The formats real yt-dlp picks with the hub's options. Nothing is downloaded."""
    ydl.behaviour = produces(tmp_path)
    run(tmp_path)
    options = {key: ydl.options[key] for key in ("format", "format_sort")}
    info = {"id": "1", "title": "t", "extractor": "facebook", "extractor_key": "Facebook",
            "webpage_url": "https://example.invalid/", "formats": [dict(f) for f in formats]}
    with REAL_YDL({**options, "quiet": True, "simulate": True, "cachedir": False}) as picker:
        return picker.process_ie_result(info, download=False)["format_id"]


@pytest.mark.parametrize("formats, expected", [
    ([video("low", 360, "avc1.4d401e"), video("high", 1080, "vp09.00.40.08"), SOUND], "high+sound"),
    ([video("vp9", 720, "vp09.00.31.08"), video("h264", 720, "avc1.64001f"), SOUND], "h264+sound"),
    ([video("hevc", 1080, "hev1.1.6"), video("h264", 720, "avc1.64001f"), SOUND], "h264+sound"),
    ([video("hvc", 1080, "hvc1.1.6"), video("vp9", 1080, "vp09.00.40.08"), SOUND], "vp9+sound"),
    ([video("hevc", 1080, "hev1.1.6"), SOUND], "hevc+sound"),
    ([video("low", 360, "avc1.4d401e", "mp4a.40.2"), video("high", 720, "avc1.64001f", "mp4a.40.2")], "high"),
], ids=["resolution", "h264-first", "no-hevc", "no-hvc", "hevc-if-only", "combined"])
def test_format_choice(tmp_path, ydl, formats, expected):
    assert chosen(tmp_path, ydl, formats) == expected


@pytest.mark.parametrize("raw, title", [
    ("9.9K views · 339 reactions | Cats | at home", "Cats | at home"),
    ("1,234 views | Cats", "Cats"),
    ("1.2M views · 1 comment · 2 shares | Cats", "Cats"),
    ("Top 10 reactions | Cats", "Top 10 reactions | Cats"),
    ("339 reactions to this", "339 reactions to this"),
])
def test_view_and_reaction_counts_are_removed_from_titles(tmp_path, ydl, raw, title):
    ydl.behaviour = produces(tmp_path, title=raw)
    assert run(tmp_path).title == title


@pytest.mark.parametrize("error, result", [(None, True), (OSError("down"), False), (TimeoutError(), False)])
def test_online_tries_facebook_over_https(monkeypatch, error, result):
    asked = []

    class Connection:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def connect(address, timeout):
        asked.append((address, timeout))
        if error:
            raise error
        return Connection()

    monkeypatch.setattr(downloader.socket, "create_connection", connect)
    assert downloader.online() is result
    assert asked == [(("www.facebook.com", 443), 8)]


@pytest.mark.parametrize("message", [
    "This is a private video", "This private post", "private group", "This video is private", "These posts are private",
])
def test_explain_reads_these_private_phrases_as_a_login_problem(message):
    assert type(explain(message)) is NeedsLogin


def test_explain_does_not_take_private_in_a_path_for_a_login_problem():
    assert type(explain("Unable to open C:/private/video.mp4: odd")) is DownloadProblem


def test_explain_retries_a_missing_format():
    problem = explain("[facebook] 1: Requested format is not available. Use --list-formats")
    assert type(problem) is DownloadProblem and str(problem) == "Facebook did not offer a usable video file."


def check_public():
    return downloader.answers("u", ["facebook.*"])


def test_answers_looks_the_video_up_without_downloading(ydl, monkeypatch):
    asked = []
    monkeypatch.setattr(ydl, "extract_info", lambda self, url, download: asked.append((url, download)))
    assert check_public() is True
    assert asked == [("u", False)]
    assert ydl.options["allowed_extractors"] == ["facebook.*"] and ydl.options["noplaylist"] is True
    assert ydl.options["socket_timeout"] == 20 and ydl.options["cachedir"] is False


@pytest.mark.parametrize("message, answered", [
    ("Video unavailable", True),
    ("HTTP Error 404: Not Found", True),
    ("You must log in", False),
    ("HTTP Error 429: Too Many Requests", False),
    ("The read operation timed out", False),
    ("Cannot parse data", False),
])
def test_answers_counts_only_a_gone_video_as_an_answer_among_errors(ydl, message, answered):
    def behaviour(options):
        raise yt_dlp.utils.DownloadError(message)

    ydl.behaviour = behaviour
    assert check_public() is answered
