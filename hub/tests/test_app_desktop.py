"""app.desktop: the window as a whole, the icon near the clock and one running copy. The tray icon is faked."""

import subprocess
import sys
import threading
from pathlib import Path

import pytest
from PySide6.QtCore import QEvent, QObject, QTimer, Signal
from PySide6.QtGui import QWindow
from PySide6.QtWidgets import QSystemTrayIcon

from candy_hub import autostart, config
from candy_hub.access import Access
from candy_hub.app import desktop as module
from candy_hub.service import Hub
from conftest import pump
from helpers import FakeDownload, make_worker

HUB_DIR = str(Path(__file__).resolve().parent.parent)

pytestmark = pytest.mark.usefixtures("free_space")
Reason = QSystemTrayIcon.ActivationReason


class FakeTray(QObject):
    """No icon ever appears near the clock."""

    ActivationReason = Reason
    activated = Signal(Reason)
    messageClicked = Signal()

    def __init__(self, icon):
        super().__init__()
        self.icon, self.tip, self.menu, self.visible = icon, "", None, False

    def setToolTip(self, tip):
        self.tip = tip

    def setContextMenu(self, menu):
        self.menu = menu

    def show(self):
        self.visible = True

    def showMessage(self, title, text, icon=None):
        pass

    def hide(self):
        self.visible = False


@pytest.fixture
def make(qapp, library, monkeypatch):
    """Builds a Desktop on the temporary library and takes it down afterwards."""
    monkeypatch.setattr(module, "QSystemTrayIcon", FakeTray)
    monkeypatch.setattr(config, "find_ffmpeg", lambda: None)
    built = []

    def make():
        made = module.Desktop(Hub(library, make_worker(library, FakeDownload()), Access(library)))
        built.append(made)
        return made

    yield make
    for made in built:
        made._server.close()
        made.window.hide()
        made.engine.deleteLater()
        qapp.sendPostedEvents(None, QEvent.Type.DeferredDelete.value)
        made.pictures.stop()
        made.background.stop()


@pytest.fixture
def desktop(make):
    return make()


def action(desktop, text):
    [found] = [a for a in desktop.menu.actions() if a.text() == text]
    return found


def test_building_shows_no_window_yet_but_the_icon(desktop):
    assert not desktop.window.isVisible()
    assert desktop.tray.visible and desktop.tray.tip == "Candy Snatcher" and desktop.tray.menu is desktop.menu
    assert not desktop.app.quitOnLastWindowClosed()


def test_the_menu_near_the_clock(desktop):
    assert [a.text() for a in desktop.menu.actions() if not a.isSeparator()] == [
        "Open", "Pause downloads", "Start with Windows", "Quit"]
    assert desktop.menu.defaultAction().text() == "Open"


def test_open_shows_the_window(desktop):
    action(desktop, "Open").trigger()
    assert desktop.window.isVisible()


@pytest.mark.parametrize("reason, shows", [
    (Reason.Trigger, True), (Reason.DoubleClick, True), (Reason.Context, False), (Reason.MiddleClick, False)])
def test_clicking_the_icon_shows_the_window(desktop, reason, shows):
    desktop.tray.activated.emit(reason)
    assert desktop.window.isVisible() is shows


def test_show_restores_a_minimised_window(desktop):
    desktop.show()
    desktop.window.showMinimized()
    desktop.show()
    assert desktop.window.visibility() == QWindow.Visibility.Windowed


def test_ring_from_another_thread_shows_the_window(qapp, desktop):
    thread = threading.Thread(target=desktop.ring)
    thread.start()
    thread.join(5)
    assert not desktop.window.isVisible()  # nothing happens in the caller's thread
    pump(qapp, desktop.window.isVisible)


def test_the_window_follows_the_hub_only_while_visible(qapp, desktop):
    desktop.show()
    pump(qapp, desktop.bridge._timer.isActive)
    desktop.window.hide()
    pump(qapp, lambda: not desktop.bridge._timer.isActive())


def test_pause_in_the_menu_pauses_the_downloads(qapp, desktop):
    action(desktop, "Pause downloads").trigger()
    pump(qapp, lambda: desktop.hub.worker.paused)


def test_start_with_windows_in_the_menu(qapp, desktop, registry, monkeypatch):
    monkeypatch.setattr(autostart.sys, "platform", "win32")
    action(desktop, "Start with Windows").trigger()
    pump(qapp, lambda: autostart.NAME in registry.values)


def test_the_menu_ticks_are_current_when_it_opens(desktop, monkeypatch):
    desktop.hub.worker.set_paused(True)
    monkeypatch.setattr(autostart, "enabled", lambda: True)
    desktop.menu.aboutToShow.emit()
    assert action(desktop, "Pause downloads").isChecked() and action(desktop, "Start with Windows").isChecked()


def test_a_change_of_the_library_fills_in_pictures(desktop, monkeypatch):
    # connected to the object's bound method at build time, so watch its wake-up flag
    woken = []
    monkeypatch.setattr(desktop.pictures._wake, "set", lambda: woken.append(True))
    desktop.bridge.libraryChanged.emit()
    assert woken == [True]


@pytest.mark.parametrize("hidden", [False, True])
def test_run_until_quit_then_everything_is_put_away(desktop, hidden):
    seen = []

    def quit_from_the_menu():
        seen.append(desktop.window.isVisible())
        action(desktop, "Quit").trigger()

    QTimer.singleShot(0, quit_from_the_menu)
    guard = QTimer(singleShot=True, interval=10_000)
    guard.timeout.connect(lambda: (seen.append("stuck"), desktop.app.quit()))
    guard.start()
    desktop.run(hidden=hidden)
    guard.stop()
    assert seen == [not hidden]
    assert not desktop.window.isVisible() and not desktop.tray.visible and desktop.pictures._stop.is_set()
    with pytest.raises(RuntimeError):
        desktop.background.run(lambda: 1)


def test_a_window_that_does_not_load_raises(make, monkeypatch, tmp_path):
    monkeypatch.setattr(module, "QML", tmp_path / "nothing here")
    with pytest.raises(RuntimeError, match="could not be loaded"):
        make()


# one running copy per library
def test_each_library_folder_has_its_own_doorbell(monkeypatch, tmp_path):
    monkeypatch.setenv("CANDY_HOME", str(tmp_path / "a"))
    first = module._doorbell()
    assert module._doorbell() == first and first.startswith("candy-snatcher-")
    monkeypatch.setenv("CANDY_HOME", str(tmp_path / "b"))
    assert module._doorbell() != first


def test_asking_when_nobody_runs_says_so():
    assert module.ask_to_show() is False


def test_a_second_start_brings_up_the_running_window(qapp, desktop):
    # a real second process, with the same (temporary) library folder
    second = subprocess.Popen(
        [sys.executable, "-c",
         "from PySide6.QtCore import QCoreApplication; app = QCoreApplication([]);"
         "from candy_hub.app import desktop; print(desktop.ask_to_show())"],
        cwd=HUB_DIR, stdout=subprocess.PIPE, text=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    try:
        pump(qapp, lambda: second.poll() is not None and desktop.window.isVisible(), 20)
        assert second.communicate(timeout=5)[0].strip() == "True"
    finally:
        if second.poll() is None:
            second.kill()


def test_a_copy_with_another_library_is_not_rung(qapp, desktop, monkeypatch, tmp_path):
    monkeypatch.setenv("CANDY_HOME", str(tmp_path / "other"))
    assert module.ask_to_show() is False
    qapp.processEvents()
    assert not desktop.window.isVisible()


@pytest.mark.parametrize("kind, level", [
    (module.QtMsgType.QtWarningMsg, "INFO"), (module.QtMsgType.QtCriticalMsg, "ERROR")])
def test_qt_messages_go_to_the_log(caplog, kind, level):
    caplog.set_level("INFO")
    module._to_log(kind, None, "hello")
    assert [(r.levelname, r.getMessage()) for r in caplog.records] == [(level, "Qt: hello")]
