"""app.bridge.Bridge: what the screens can call. Explorer and the browser are faked."""

import pytest
from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication

from candy_hub import autostart, config, tools
from candy_hub.access import Access
from candy_hub.app import bridge as module
from candy_hub.app.bridge import Bridge
from candy_hub.service import Hub
from helpers import FakeDownload, Manual, add, finish, make_worker

pytestmark = pytest.mark.usefixtures("free_space")


@pytest.fixture(autouse=True)
def outside(monkeypatch):
    """What would have left the program."""
    done = {"started": [], "opened": []}
    monkeypatch.setattr(module.subprocess, "Popen", done["started"].append)
    monkeypatch.setattr(module.QDesktopServices, "openUrl", lambda url: done["opened"].append(url))
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    return done


@pytest.fixture
def hub(library):
    return Hub(library, make_worker(library, FakeDownload()), Access(library))


@pytest.fixture
def work():
    return Manual(auto=True)


@pytest.fixture
def bridge(qapp, hub, work):
    return Bridge(hub, work)


def watch(bridge):
    events = []
    bridge.stateChanged.connect(lambda: events.append("state"))
    bridge.libraryChanged.connect(lambda: events.append("library"))
    bridge.detailsChanged.connect(lambda: events.append("details"))
    bridge.said.connect(lambda text, bad: events.append((text, bad)))
    return events


def said(events):
    return [event for event in events if isinstance(event, tuple)]


def test_the_state_has_no_none_for_the_screens(bridge):
    state = bridge.state
    assert (state["free"], state["current"], state["report"], state["backup_reported"]) == (0, {}, {}, 0)


def test_free_space_is_rounded_to_gigabytes(hub, library, archive, work, free_space, qapp):
    free_space["free"] = 12_400_000_000
    assert Bridge(hub, work).state["free"] == 12


def test_look_says_nothing_when_nothing_changed(bridge):
    events = watch(bridge)
    bridge.look()
    assert events == []


def test_a_change_of_state_alone_does_not_reload_the_lists(bridge, hub):
    events = watch(bridge)
    hub.worker.set_paused(True)
    bridge.look()
    assert events == ["state"] and bridge.state["paused"] is True


@pytest.mark.parametrize("change", ["new item", "finished", "filed"])
def test_new_items_and_collections_reload_the_lists(library, bridge, change):
    add(library, "11111")
    bridge.look()
    events = watch(bridge)
    if change == "new item":
        add(library, "22222")
    elif change == "finished":
        item = library.take_next()
        library.finish(item["id"], title="t", creator="", file_path="x", size=1, duration=None, sha256="a")
    else:
        library.file_under("facebook", "700001", "Cooking", ["11111"])
    bridge.look()
    assert events == ["state", "library"]


def test_only_one_look_runs_at_a_time(qapp, hub):
    work = Manual()
    bridge = Bridge(hub, work)
    bridge.look()
    bridge.look()
    assert len(work.jobs) == 1
    work.finish()
    bridge.look()
    assert len(work.jobs) == 1


def test_a_look_that_failed_does_not_block_the_next_one(qapp, hub, monkeypatch):
    work = Manual(auto=True)
    bridge = Bridge(hub, work)
    real = hub.state
    monkeypatch.setattr(hub, "state", lambda: 1 / 0)
    bridge.look()
    monkeypatch.setattr(hub, "state", real)
    hub.worker.set_paused(True)
    bridge.look()
    assert bridge.state["paused"] is True


def test_the_hub_is_followed_only_while_watched(bridge, hub):
    hub.worker.set_paused(True)
    bridge.watch(True)
    assert bridge.state["paused"] is True and bridge._timer.isActive() and bridge._timer.interval() == 1000
    bridge.watch(False)
    assert not bridge._timer.isActive()


def test_pause_and_resume_show_the_new_state(bridge, hub):
    bridge.setPaused(True)
    assert hub.worker.paused and bridge.state["paused"]
    bridge.setPaused(False)
    assert not bridge.state["paused"]


def test_retry_and_retry_all(bridge, library):
    ids = []
    for video_id in ("11111", "22222", "33333"):
        add(library, video_id)
    for _ in range(3):
        item = library.take_next()
        library.fail(item["id"], "x")
        ids.append(item["id"])
    bridge.retry(ids[0])
    assert library.counts()["failed"] == 2 and bridge.state["counts"]["queued"] == 1
    bridge.retryAll()
    assert library.counts()["failed"] == 0


def test_choosing_a_folder_says_where_videos_go(bridge, library, tmp_path):
    events = watch(bridge)
    bridge.setArchive(QUrl.fromLocalFile(str(tmp_path / "arch")))
    assert library.get("archive_dir") == str(tmp_path / "arch") == bridge.state["archive"]
    assert said(events) == [(f"New videos go to {tmp_path / 'arch'}", False)]


def test_a_folder_that_cannot_be_used_gives_the_reason(bridge, library):
    events = watch(bridge)
    bridge.setArchive(QUrl("relative"))
    [(text, bad)] = said(events)
    assert bad and text and "details are in the log" not in text and library.get("archive_dir") == ""


def test_an_unexpected_error_gives_a_plain_message(bridge, hub, monkeypatch):
    monkeypatch.setattr(hub, "retry_all", lambda: 1 / 0)
    events = watch(bridge)
    bridge.retryAll()
    assert said(events) == [("That did not work. The details are in the log.", True)]


def test_inspect_gives_the_details_without_none(bridge, library):
    number = finish(library, "11111", title="T")
    events = watch(bridge)
    bridge.inspect(number)
    assert events == ["details"] and bridge.details["id"] == number
    assert bridge.details["duration"] == "" and None not in bridge.details.values()
    bridge.inspect(999)
    assert bridge.details == {}


def test_show_in_folder_selects_the_file(bridge, library, tmp_path, outside):
    video = tmp_path / "a folder, with space" / "v.mp4"
    video.parent.mkdir()
    video.write_bytes(b"x")
    bridge.showInFolder(finish(library, "11111", path=video))
    assert outside["started"] == [f'explorer /select,"{video}"']


@pytest.mark.parametrize("case", ["file gone", "never saved", "no such item"])
def test_show_in_folder_tells_when_there_is_no_file(bridge, library, outside, case):
    number = 999
    if case == "file gone":
        number = finish(library, "11111", path="C:\\made-up\\gone.mp4")
    elif case == "never saved":
        add(library, "11111")
        number = library.items("queued")[0]["id"]
    events = watch(bridge)
    bridge.showInFolder(number)
    assert said(events) == [("The file is no longer in the archive folder.", True)] and outside["started"] == []


@pytest.mark.parametrize("link", ["https://example.com/v", "http://example.com/v"])
def test_web_links_are_opened(bridge, outside, link):
    bridge.openLink(link)
    assert [url.toString() for url in outside["opened"]] == [link]


@pytest.mark.parametrize("link", ["", "file:///C:/Windows/notepad.exe", "C:\\x.exe", "javascript:alert(1)",
                                  "ms-settings:", "\\\\server\\share\\x", " https://example.com", "httpx://x"])
def test_nothing_else_is_opened(bridge, outside, link):
    bridge.openLink(link)
    assert outside["opened"] == [] and outside["started"] == []


def test_copy_link(bridge):
    events = watch(bridge)
    bridge.copyLink("https://example.com/v")
    assert QGuiApplication.clipboard().text() == "https://example.com/v" and said(events) == [("Link copied", False)]


def test_open_the_archive_only_when_there_is_one(bridge, outside, tmp_path):
    bridge.openArchive()
    assert outside["opened"] == []
    bridge.setArchive(QUrl.fromLocalFile(str(tmp_path / "arch")))
    bridge.openArchive()
    assert [url.toLocalFile() for url in outside["opened"]] == [(tmp_path / "arch").as_posix()]


def test_pair_and_disconnect_a_browser(bridge, hub, library):
    code = bridge.newCode()
    assert len(code["code"]) == 6 and code["seconds"] == 300
    assert hub.access.redeem(code["code"], "Chrome")
    bridge.look()
    [client] = bridge.state["clients"]
    bridge.removeClient(client["id"])
    assert bridge.state["clients"] == [] and library.client_hashes() == []


def test_start_with_windows_is_switched(bridge, registry, monkeypatch):
    monkeypatch.setattr(autostart.sys, "platform", "win32")
    bridge.setAutostart(True)
    assert autostart.NAME in registry.values and bridge.state["autostart"] is True
    bridge.setAutostart(False)
    assert registry.values == {} and bridge.state["autostart"] is False


def test_a_refused_registry_change_says_why(bridge, monkeypatch):
    def refuse(wanted):
        raise PermissionError(13, "Access is denied")

    monkeypatch.setattr(autostart, "set_enabled", refuse)
    events = watch(bridge)
    bridge.setAutostart(True)
    assert said(events) == [("Windows refused the change: Access is denied", True)]


def test_the_window_settings_file_is_in_the_data_folder(bridge, tmp_path):
    assert bridge.settingsFile.toLocalFile() == (tmp_path / "home" / "window.ini").as_posix()


# programs the hub needs
@pytest.fixture
def programs(monkeypatch):
    """Which programs a look finds, by key."""
    there = {"ffmpeg": "", "deno": ""}
    monkeypatch.setattr(tools, "FINDERS", {key: lambda key=key: there[key] for key in there})
    return there


def test_checking_the_programs_reloads_the_lists_only_when_one_appeared(bridge, programs):
    events = watch(bridge)
    bridge.checkTools()
    bridge.look()
    assert events == ["state"] and [tool["checked"] for tool in bridge.state["tools"]] == [True, True]
    programs["ffmpeg"] = "Found on this PC."
    events.clear()
    bridge.checkTools()
    bridge.look()
    assert events == ["state", "library"] and bridge.state["tools"][0]["found"] == "Found on this PC."
    events.clear()
    bridge.checkTools()
    bridge.look()
    assert events == []


def test_install_and_cancel_reach_the_named_program(bridge, hub, monkeypatch):
    asked = []
    monkeypatch.setattr(hub.tools, "install", lambda key: asked.append(("install", key)))
    monkeypatch.setattr(hub.tools, "cancel", lambda key: asked.append(("cancel", key)))
    bridge.installTool("deno")
    bridge.cancelTool("ffmpeg")
    assert asked == [("install", "deno"), ("cancel", "ffmpeg")]
