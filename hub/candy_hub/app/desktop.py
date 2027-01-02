"""The window, the icon near the clock, and one running copy per library."""

from __future__ import annotations

import ctypes
import hashlib
import logging
import sys
from pathlib import Path

from PySide6.QtCore import QtMsgType, qInstallMessageHandler
from PySide6.QtGui import QIcon
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtQml import QQmlApplicationEngine
from PySide6.QtQuickControls2 import QQuickStyle
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from .. import autostart, config, extension_folder
from ..service import Hub
from .background import Background
from .bridge import Bridge
from .chat import ChatList
from .lists import Lists
from .pictures import PictureProvider, Pictures
from .videos import VideoList
from .voice import VoiceLink

log = logging.getLogger(__name__)

NAME = "Candy Snatcher"
QML = Path(__file__).parent / "qml"


def _doorbell() -> str:
    """The name under which the running copy of this library can be reached, by this Windows user only."""
    return "candy-snatcher-" + hashlib.sha256(str(config.data_dir().resolve()).encode()).hexdigest()[:16]


def ask_to_show() -> bool:
    """A second start: the running copy shows its window instead."""
    return _ask(b"show")


def ask_to_quit() -> bool:
    """Before an update or removal: the running copy ends its download and stops."""
    return _ask(b"quit")


def _ask(what: bytes) -> bool:
    if sys.platform == "win32":
        ctypes.windll.user32.AllowSetForegroundWindow(-1)  # let the other copy come to the front
    socket = QLocalSocket()
    socket.connectToServer(_doorbell())
    if not socket.waitForConnected(2000):
        return False
    socket.write(what)
    sent = socket.waitForBytesWritten(2000)
    socket.disconnectFromServer()
    return sent


def _calm() -> bool:
    """Whether Windows is set to show no animations."""
    if sys.platform != "win32":
        return False
    wanted = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(wanted), 0)  # SPI_GETCLIENTAREAANIMATION
    return not wanted.value


def _to_log(kind: QtMsgType, context, text: str) -> None:
    level = logging.ERROR if kind in (QtMsgType.QtCriticalMsg, QtMsgType.QtFatalMsg) else logging.INFO
    log.log(level, "Qt: %s", text)


class Desktop:
    def __init__(self, hub: Hub):
        qInstallMessageHandler(_to_log)
        if sys.platform == "win32":
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("CandySnatcher.Hub")  # own taskbar button
        QQuickStyle.setStyle("Basic")
        self.app = QApplication.instance() or QApplication([NAME])
        self.app.setApplicationName(NAME)
        self.app.setApplicationDisplayName(NAME)
        self.app.setQuitOnLastWindowClosed(False)
        self.app.setWindowIcon(QIcon(str(QML / "Candy" / "candy.svg")))

        self.hub = hub
        self.background = Background()
        self.pictures = Pictures(hub.library)
        self.bridge = Bridge(hub, self.background)
        self.chat = ChatList(hub.chat, self.background)
        self.voice = VoiceLink(hub.voice, self.background)
        self.own_lists = Lists(hub.library, self.background, self.bridge)
        self.lists = {
            name: VideoList(hub.library, self.background, status)
            for name, status in {"videos": "done", "queued": "queued", "failed": "failed", "unsupported": "unsupported", "skipped": "skipped"}.items()
        }
        self.bridge.libraryChanged.connect(self.pictures.fill)

        self.engine = QQmlApplicationEngine()
        self.engine.addImportPath(str(QML))
        self.engine.addImageProvider("pictures", PictureProvider(self.pictures))
        context = self.engine.rootContext()
        context.setContextProperty("hub", self.bridge)
        context.setContextProperty("chat", self.chat)
        context.setContextProperty("voice", self.voice)
        context.setContextProperty("lists", self.own_lists)
        context.setContextProperty("calm", _calm())
        for name, model in self.lists.items():
            context.setContextProperty(name, model)
        self.engine.loadFromModule("Candy", "Main")
        if not self.engine.rootObjects():
            raise RuntimeError("The window could not be loaded")
        self.window = self.engine.rootObjects()[0]
        self.bridge.showRequested.connect(self.show)
        self.bridge.agentAsked.connect(self._tell)
        self.background.run(extension_folder.prepare)
        self._listen()
        self._make_tray()

    # another part of the program wants the window; safe from any thread
    def ring(self) -> None:
        self.bridge.showRequested.emit()

    def show(self) -> None:
        if self.window.visibility().name == "Minimized":
            self.window.showNormal()
        self.window.show()
        self.window.raise_()
        self.window.requestActivate()

    def _tell(self) -> None:
        """An agent waits for an answer, but the user may be elsewhere."""
        waiting = self.hub.agents.requests.waiting()
        if waiting and not self.window.isActive():
            self.tray.showMessage(f"{waiting[-1]['agent']} asks", f"{waiting[-1]['title']}? Click to answer.", self.app.windowIcon())

    def _listen(self) -> None:
        self._server = QLocalServer()
        self._server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)

        def rung() -> None:
            visitor = self._server.nextPendingConnection()
            visitor.disconnected.connect(visitor.deleteLater)

            def heard() -> None:
                self.app.quit() if bytes(visitor.readAll()) == b"quit" else self.show()

            visitor.readyRead.connect(heard)
            if visitor.bytesAvailable():
                heard()

        self._server.newConnection.connect(rung)
        if not self._server.listen(_doorbell()):
            log.warning("A second start can't show this window: %s", self._server.errorString())

    def _make_tray(self) -> None:
        self.menu = QMenu()
        self.menu.addAction("Open", self.show)
        self.menu.setDefaultAction(self.menu.actions()[0])
        pause = self.menu.addAction("Pause downloads")
        pause.setCheckable(True)
        pause.triggered.connect(self.bridge.setPaused)
        start = self.menu.addAction("Start with Windows")
        start.setCheckable(True)
        start.triggered.connect(self.bridge.setAutostart)
        self.menu.addSeparator()
        self.menu.addAction("Quit", self.app.quit)

        def update() -> None:
            pause.setChecked(self.hub.worker.paused)
            start.setChecked(autostart.enabled())

        self.menu.aboutToShow.connect(update)
        self.tray = QSystemTrayIcon(self.app.windowIcon())
        self.tray.setToolTip(NAME)
        self.tray.setContextMenu(self.menu)
        clicks = (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick)
        self.tray.activated.connect(lambda reason: self.show() if reason in clicks else None)
        self.tray.messageClicked.connect(self.show)
        self.tray.show()

    def run(self, *, hidden: bool) -> None:
        """Blocks until Quit."""
        self.pictures.fill()
        if not hidden:
            self.show()
        try:
            self.app.exec()
        finally:
            self.window.hide()
            self.tray.hide()
            self.pictures.stop()
            self.background.stop()
