"""The screens (app/qml/Candy), loaded offscreen with a temporary library. Any QML warning fails the test."""

import subprocess
import threading
import time

import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, Qt, QtMsgType, qInstallMessageHandler
from PySide6.QtGui import QImage
from PySide6.QtQml import QQmlComponent, QQmlExpression, qmlContext
from PySide6.QtTest import QTest

from candy_hub import config, tools
from candy_hub.access import Access
from candy_hub.app import desktop as module
from candy_hub.app import pictures
from candy_hub.service import Hub
from conftest import pump
from helpers import FakeDownload, add, finish, make_worker
from test_app_desktop import FakeTray

pytestmark = pytest.mark.usefixtures("free_space")
FFMPEG = config.find_ffmpeg()  # before any test replaces it


@pytest.fixture
def warnings(monkeypatch):
    found = []

    def collect(kind, context, text):
        if kind in (QtMsgType.QtDebugMsg, QtMsgType.QtInfoMsg):
            return
        if "plugin does not support" not in text:  # the offscreen screen can't raise or activate
            found.append(f"{context.file}:{context.line} {text}")

    monkeypatch.setattr(module, "_to_log", collect)  # Desktop installs it
    yield found
    qInstallMessageHandler(None)


@pytest.fixture
def clip(tmp_path_factory):
    """A real little video without sound."""
    if FFMPEG is None:
        return None
    path = tmp_path_factory.mktemp("clip") / "clip.mp4"
    subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc=size=180x320:rate=10:duration=2",
                    "-pix_fmt", "yuv420p", str(path)], check=True, timeout=60,
                   creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return path


@pytest.fixture
def filled(library, archive, clip, clock):
    """Three saved videos in a collection, and one each waiting, failed and unsupported."""
    ids = []
    for n, video_id in enumerate(("11111", "22222", "33333")):
        clock.now += 10
        path = archive / f"{video_id}.mp4"
        path.write_bytes(clip.read_bytes() if clip else b"x")
        ids.append(finish(library, video_id, title=f"Video {n}", creator="Ann", path=path, duration=2))
    library.file_under("facebook", "700001", "Cooking", ["11111", "22222"])
    add(library, "44444")
    library.fail(library.take_next()["id"], "It is private")
    add(library, "55555")
    library.add_item("facebook", "66666", "https://example.com/p", "A post", False)
    return ids


def grab(video, target, seconds):
    image = QImage(90, 160, QImage.Format.Format_RGB32)
    image.fill(0x336699)
    return image.save(str(target), "JPG")


@pytest.fixture
def window(qapp, library, monkeypatch, warnings):
    """Builds the Desktop when asked, so a test can fill the library first."""
    monkeypatch.setattr(module, "QSystemTrayIcon", FakeTray)
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    monkeypatch.setattr(pictures, "grab", grab)
    monkeypatch.setattr(tools, "FINDERS", {"ffmpeg": lambda: "", "deno": lambda: ""})  # not what this PC has
    built = []

    def build(show=True):
        made = module.Desktop(Hub(library, make_worker(library, FakeDownload()), Access(library)))
        built.append(made)
        if show:
            made.show()
        return made

    yield build
    for made in built:
        made._server.close()
        made.window.hide()
        settle(qapp, 0.05)
        made.engine.deleteLater()
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        made.pictures.stop()
        made.background.stop()


def settle(app, seconds=0.4):
    """Lets background answers arrive and animations finish."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        app.processEvents()
        time.sleep(0.005)


def run(item, script):
    expression = QQmlExpression(qmlContext(item), item, script)
    value = expression.evaluate()
    assert not expression.hasError(), expression.error().toString()
    return value[0] if isinstance(value, tuple) else value


def items(root, kind):
    """Every item on screen or not, by the name of its .qml file."""
    found, todo = [], [root]
    while todo:
        item = todo.pop(0)
        if item.metaObject().className().split("_QML")[0] == kind:
            found.append(item)
        todo += item.childItems()
    return found


def one(desktop, kind):
    [found] = items(desktop.window.contentItem(), kind)
    return found


def ready(qapp, desktop, count=3):
    videos = desktop.lists["videos"]
    pump(qapp, lambda: videos.loaded and videos.count == count and len(items(desktop.window.contentItem(), "Tile")) == count)
    settle(qapp)


def media(player):
    [found] = [child for child in player.children() if "MediaPlayer" in child.metaObject().className()]
    return found


def open_player(qapp, desktop, number):
    player = one(desktop, "Player")
    run(player, f"show({number})")
    settle(qapp)
    assert player.isVisible()
    return player


def test_every_screen_of_an_empty_library_loads_without_a_warning(qapp, window, warnings):
    desktop = window()
    ready(qapp, desktop, 0)
    for place in ("downloads", "settings", "library"):
        run(desktop.window.contentItem().childItems()[0], f"window.go('{place}')")
        settle(qapp, 0.2)
        assert desktop.window.property("place") == place
    assert warnings == []


def test_every_screen_of_a_filled_library_loads_without_a_warning(qapp, window, warnings, filled, library):
    library.add_client("Chrome", "made-up-hash")
    desktop = window()
    ready(qapp, desktop)
    sidebar = one(desktop, "Sidebar")
    run(sidebar, "window.go('library', 'videos', 'facebook')")
    ready(qapp, desktop)
    run(sidebar, "window.go('library', 'pictures', 'facebook')")
    ready(qapp, desktop, 0)
    for place in ("downloads", "settings"):
        run(sidebar, f"window.go('{place}')")
        settle(qapp)
    assert items(desktop.window.contentItem(), "DownloadRow")
    run(sidebar, "window.go('library')")
    ready(qapp, desktop)
    items(desktop.window.contentItem(), "Tile")[0].menuWanted.emit()
    settle(qapp, 0.2)
    player = open_player(qapp, desktop, filled[0])
    player.setProperty("info", True)
    settle(qapp)
    run(player, "hide()")
    settle(qapp, 0.2)
    assert warnings == []


def test_a_click_on_the_player_never_reaches_the_wall_behind_it(qapp, window, warnings, filled):
    desktop = window()
    ready(qapp, desktop)
    opened = []
    one(desktop, "Library").opened.connect(opened.append)
    tile = items(desktop.window.contentItem(), "Tile")[0]
    on_tile = tile.mapToScene(QPointF(tile.width() / 2, tile.height() / 2)).toPoint()
    QTest.mouseClick(desktop.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, on_tile)
    settle(qapp)
    assert len(opened) == 1 and one(desktop, "Player").isVisible()  # the point really is on a tile

    player = one(desktop, "Player")
    shown = player.property("itemId")
    opened.clear()
    for info in (False, True):
        player.setProperty("info", info)
        settle(qapp)
        for point in (on_tile, QPoint(60, 120), QPoint(60, 400), QPoint(640, 400), QPoint(1100, 500), QPoint(640, 5)):
            if point.x() < 90 and point.y() < 90:
                continue
            run(player, "wake()")
            QTest.mouseClick(desktop.window, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
            settle(qapp, 0.55)  # longer than a double click
    assert opened == [] and desktop.window.property("place") == "library"
    assert desktop.window.property("kind") == ""
    assert player.isVisible() and player.property("itemId") == shown
    assert warnings == []


@pytest.mark.parametrize("how", ["hide", "close"])
def test_closing_the_window_releases_the_video(qapp, window, warnings, filled, archive, how):
    desktop = window()
    ready(qapp, desktop)
    player = open_player(qapp, desktop, filled[0])
    assert media(player).property("source").toLocalFile() == (archive / "11111.mp4").as_posix()
    getattr(desktop.window, how)()
    pump(qapp, lambda: not player.property("visible"))
    assert media(player).property("source").isEmpty()
    settle(qapp, 0.2)
    (archive / "11111.mp4").unlink()  # nothing holds the file any more
    assert warnings == []


def test_stepping_stops_at_the_first_and_last_video(qapp, window, warnings, filled):
    desktop = window()
    ready(qapp, desktop)
    oldest, middle, newest = filled
    player = open_player(qapp, desktop, newest)
    seen = []
    for by in (-1, 1, 1, 1, -1):
        run(player, f"step({by})")
        settle(qapp, 0.15)
        seen.append(player.property("itemId"))
    assert seen == [newest, middle, oldest, oldest, middle]
    assert player.isVisible() and warnings == []


def test_showing_a_video_that_is_not_listed_does_nothing(qapp, window, filled):
    desktop = window()
    ready(qapp, desktop)
    player = one(desktop, "Player")
    run(player, "show(999)")
    assert not player.isVisible() and media(player).property("source").isEmpty()


@pytest.fixture
def qml(qapp, window, warnings):
    """Makes an object from a line of QML, with the window's engine."""
    desktop = window(show=False)
    made = []

    def make(body, **properties):
        component = QQmlComponent(desktop.engine)
        component.setData(f"import QtQuick\nimport Candy\n{body}".encode(), "")
        item = component.createWithInitialProperties(properties)
        assert item is not None, component.errorString()
        made.append((component, item))
        return item

    yield make
    for _, item in made:
        item.deleteLater()


def row(qml, **changed):
    properties = {"index": 0, "itemId": 1, "title": "T", "problem": "It broke", "link": "https://example.com",
                  "nextTry": 0, "again": False}
    return run(qml("DownloadRow {}", **{**properties, **changed}), "why()")


def test_a_row_without_a_problem_says_nothing(qml):
    assert row(qml, problem="") == ""


@pytest.mark.parametrize("problem, said", [("It broke", "It broke."), ("Why?", "Why?"), ("No.", "No.")])
def test_a_failed_row_gives_the_reason_as_a_sentence(qml, problem, said):
    assert row(qml, problem=problem, again=True) == said


def test_a_waiting_row_without_a_time_is_tried_after_the_others(qml):
    assert row(qml) == "It broke. It is tried again after the others."
    assert row(qml, nextTry=1) == "It broke. It is tried again after the others."


def test_a_waiting_row_names_the_next_try(qml):
    text = row(qml, nextTry=4_000_000_000)
    assert text.startswith("It broke. Next try ") and " 2096 at " in text


@pytest.mark.parametrize("seconds, shown", [
    (0, "0:00"), (-5, "0:00"), (59.4, "0:59"), (60, "1:00"), (3599, "59:59"), (3600, "1:00:00"), (36_061, "10:01:01")])
def test_clock(qml, seconds, shown):
    assert run(qml("Item {}"), f"Theme.clock({seconds})") == shown


def test_when_says_today_or_the_date(qml):
    item = qml("Item {}")
    assert run(item, "Theme.when(0)") == "" and run(item, "Theme.when(undefined)") == ""
    assert run(item, "Theme.when(Date.now() / 1000)").startswith("today at ")
    assert run(item, "Theme.when(new Date(2001, 2, 5, 7, 8).getTime() / 1000)") == "5 Mar 2001 at 07:08"


# Settings: needed programs
def buttons(desktop, page):
    """The words on the buttons of one screen that are switched on to show."""
    return [press.property("text") for press in items(one(desktop, page), "Press") if press.isVisible()]


def press(desktop, page, words):
    [found] = [p for p in items(one(desktop, page), "Press") if p.isVisible() and p.property("text") == words]
    run(found, "clicked()")


def labels(desktop, page):
    return [label.property("text") for label in items(one(desktop, page), "Label") if label.isVisible()]


def test_settings_offers_installs_cancels_and_tries_again(qapp, window, warnings, monkeypatch):
    there = {"ffmpeg": "", "deno": "Found on this PC."}
    monkeypatch.setattr(tools, "FINDERS", {key: lambda key=key: there[key] for key in there})
    outcome = {"go": threading.Event(), "ended": threading.Event(), "fail": True}

    def install(tool, on_progress, stop):
        on_progress(40)
        while not outcome["go"].wait(0.005):
            if stop.is_set():
                assert outcome["ended"].wait(10)
                raise tools.Cancelled
        if outcome["fail"]:
            raise ValueError("The drive is full.")
        there[tool.key] = "Installed by Candy Snatcher."

    monkeypatch.setattr(tools, "install", install)
    desktop = window()

    def shows(text):
        desktop.bridge.look()
        return text in labels(desktop, "Preferences")

    run(desktop.window.contentItem().childItems()[0], "window.go('settings')")
    pump(qapp, lambda: shows("Not installed."))
    assert "Ready. Found on this PC." in labels(desktop, "Preferences")
    # the programs only: the voice conversation further up is offered with an "Install (...)" button too
    offered = [p for p in items(one(desktop, "Preferences"), "Press") if p.isVisible() and run(p, "Accessible.name") in ("Install ffmpeg", "Install Deno")]
    assert [(p.property("text"), run(p, "Accessible.name")) for p in offered] == [("Install (178 MB)", "Install ffmpeg")]

    def bars():
        return [bar for bar in items(one(desktop, "Preferences"), "Meter") if bar.isVisible()]

    def colour(text):
        [label] = [l for l in items(one(desktop, "Preferences"), "Label") if l.isVisible() and l.property("text") == text]
        return "bad" if run(label, "Qt.colorEqual(color, Theme.bad)") else "soft" if run(label, "Qt.colorEqual(color, Theme.soft)") else "?"

    assert bars() == [] and colour("Not installed.") == "bad" and colour("Ready. Found on this PC.") == "soft"

    press(desktop, "Preferences", "Install (178 MB)")
    pump(qapp, lambda: shows("Installing, 40%"))
    assert len(bars()) == 1 and bars()[0].property("share") == 0.4 and colour("Installing, 40%") == "soft"
    assert "Cancel" in buttons(desktop, "Preferences") and "Install (178 MB)" not in buttons(desktop, "Preferences")
    press(desktop, "Preferences", "Cancel")
    pump(qapp, lambda: shows("Stopping…"))
    assert "Cancel" not in buttons(desktop, "Preferences") and "Install (178 MB)" not in buttons(desktop, "Preferences")
    outcome["ended"].set()
    pump(qapp, lambda: shows("Not installed."))
    assert "Cancel" not in buttons(desktop, "Preferences")

    outcome["go"].set()
    press(desktop, "Preferences", "Install (178 MB)")
    pump(qapp, lambda: shows("The drive is full."))
    assert bars() == [] and colour("The drive is full.") == "bad"
    outcome["fail"] = False
    press(desktop, "Preferences", "Try again")
    pump(qapp, lambda: shows("Ready. Installed by Candy Snatcher."))
    assert "Try again" not in buttons(desktop, "Preferences") and "Cancel" not in buttons(desktop, "Preferences")
    assert warnings == []


def test_downloads_sends_you_to_settings_when_ffmpeg_is_missing(qapp, window, warnings, archive):
    desktop = window()
    run(desktop.window.contentItem().childItems()[0], "window.go('downloads')")
    pump(qapp, lambda: "Open Settings" in buttons(desktop, "Downloads"))
    press(desktop, "Downloads", "Open Settings")
    settle(qapp, 0.2)
    assert desktop.window.property("place") == "settings" and warnings == []


def test_open_settings_brings_the_needed_programs_into_view(qapp, window, warnings, archive):
    desktop = window()
    desktop.window.resize(820, 560)
    root = desktop.window.contentItem().childItems()[0]

    def heading_is_in_view():
        [heading] = [i for i in texts(one(desktop, "Preferences")) if i.property("text") == "Needed programs"]
        top = heading.mapToScene(QPointF(0, 0)).y()
        return 0 <= top and top + heading.height() <= desktop.window.height()

    run(root, "window.go('downloads')")
    pump(qapp, lambda: "Open Settings" in buttons(desktop, "Downloads"))
    assert (desktop.window.width(), desktop.window.height()) == (820, 560)
    press(desktop, "Downloads", "Open Settings")
    pump(qapp, heading_is_in_view)
    settle(qapp, 0.3)
    assert heading_is_in_view() and warnings == []


def texts(root):
    """Every item with words, whatever its kind."""
    found, todo = [], [root]
    while todo:
        item = todo.pop(0)
        if isinstance(item.property("text"), str):
            found.append(item)
        todo += item.childItems()
    return found


def test_downloads_has_no_settings_button_for_other_reasons(qapp, window):
    desktop = window()  # no video folder chosen yet
    run(desktop.window.contentItem().childItems()[0], "window.go('downloads')")
    settle(qapp, 0.2)
    assert "Open Settings" not in buttons(desktop, "Downloads")
