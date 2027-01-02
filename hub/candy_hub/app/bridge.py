"""What the window's screens can see and do. The work itself is in ../service.py."""

from __future__ import annotations

import subprocess
from pathlib import Path

from PySide6.QtCore import Property, QObject, Qt, QTimer, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices, QGuiApplication

from .. import autostart, config, extension_folder
from ..service import Hub
from .background import Background


class Bridge(QObject):
    stateChanged = Signal()
    groupsChanged = Signal()  # apart from the state, which changes every second during a download
    detailsChanged = Signal()
    libraryChanged = Signal()  # something was added, finished or put in another place
    said = Signal(str, bool)  # a short message for the user; True: something went wrong
    showRequested = Signal()  # may come from another thread
    viewWanted = Signal("QVariantMap")  # an agent shows something in the library
    playWanted = Signal(int)
    deleteEnded = Signal(int, bool)  # whether the item is gone
    agentAsked = Signal()  # a new question from an agent; may come from another thread
    _fromAgent = Signal(object)

    def __init__(self, hub: Hub, background: Background):
        super().__init__()
        self._hub = hub
        self._background = background
        self._state = self._tidy(hub.state())
        self._details: dict = {}
        self._asking = False
        self._seeking: set[int] = set()  # videos whose creator is being looked up
        self._timer = QTimer(self, interval=1000)
        self._timer.timeout.connect(self.look)
        self._fromAgent.connect(self._doForAgent, Qt.ConnectionType.QueuedConnection)
        self.agentAsked.connect(self.look, Qt.ConnectionType.QueuedConnection)
        hub.agents.window = self
        hub.agents.on_request = self.agentAsked.emit

    state = Property("QVariantMap", lambda self: self._state, notify=stateChanged)
    groups = Property("QVariantList", lambda self: self._state["groups"], notify=groupsChanged)
    details = Property("QVariantMap", lambda self: self._details, notify=detailsChanged)
    settingsFile = Property(QUrl, lambda self: QUrl.fromLocalFile(str(config.data_dir() / "window.ini")), constant=True)

    @staticmethod
    def _tidy(state: dict) -> dict:
        """For QML: no None in the maps, and free space only as exact as it is shown."""
        return {
            **state,
            "free": round((state["free"] or 0) / 1e9),
            "current": state["current"] or {},
            "waiting": state["waiting"] or {},
            "report": state["report"] or {},
            "instagram_report": state["instagram_report"] or {},
            "backup_reported": state["backup_reported"] or 0,
            "agents": state["agents"] | {"connected": [one | {"used_at": one["used_at"] or 0} for one in state["agents"]["connected"]]},
        }

    @staticmethod
    def _ready(state: dict) -> list[str]:
        """The programs that are there. A new ffmpeg means missing pictures can be made."""
        return [tool["key"] for tool in state["tools"] if tool["found"]]

    @Slot(bool)
    def watch(self, wanted: bool) -> None:
        """Follow the hub only while the window is visible."""
        if wanted:
            self.look()
            self._timer.start()
        else:
            self._timer.stop()

    @Slot()
    def look(self) -> None:
        if self._asking:
            return
        self._asking = True

        def then(state: dict) -> None:
            self._asking = False
            state = self._tidy(state)
            if state != self._state:
                moved = any(state[part] != self._state[part] for part in ("version", "counts")) or self._ready(state) != self._ready(self._state)
                regrouped = state["groups"] != self._state["groups"]
                self._state = state
                self.stateChanged.emit()
                if regrouped:
                    self.groupsChanged.emit()
                if moved:
                    self.libraryChanged.emit()

        def failed(error: object) -> None:
            self._asking = False

        self._background.run(self._hub.state, then, failed)

    def _do(self, work, then=lambda result: None) -> None:
        """Does it in the background, then shows the new state."""

        def done(result: object) -> None:
            then(result)
            self.look()

        self._background.run(work, done, lambda error: self.said.emit(self._reason(error), True))

    @staticmethod
    def _reason(error: object) -> str:
        return str(error) if isinstance(error, ValueError) else "That did not work. The details are in the log."

    # one video
    @Slot(int)
    def inspect(self, item_id: int) -> None:
        def then(details: dict | None) -> None:
            self._details = {key: "" if value is None else value for key, value in (details or {}).items()}
            self.detailsChanged.emit()

        self._background.run(lambda: self._hub.details(item_id), then)

    @Slot(int)
    def showInFolder(self, item_id: int) -> None:
        def then(item: dict | None) -> None:
            path = Path(item["file_path"]) if item and item["file_path"] else None
            if path is None or not item["present"]:
                self.said.emit("The file is no longer in the archive folder.", True)
            else:  # Explorer has its own rules for quotes, so this is one ready-made line
                subprocess.Popen(f'explorer /select,"{path}"')

        self._background.run(lambda: self._hub.details(item_id), then)

    @Slot(int)
    def deleteItem(self, item_id: int) -> None:
        """videos.leave() has hidden it already; deleteEnded tells whether it stays away."""

        def then(moved: bool) -> None:
            self.deleteEnded.emit(item_id, True)
            where = "Moved to the Recycle Bin." if moved else "The file was already gone, so it only left the library."
            self.said.emit(f"{where} Downloads, Skipped can bring it back.", False)
            self.look()

        def failed(error: object) -> None:
            self.deleteEnded.emit(item_id, False)
            self.said.emit(self._reason(error), True)

        self._background.run(lambda: self._hub.delete(item_id), then, failed)

    @Slot(str)
    def openLink(self, link: str) -> None:
        if link.startswith(("https://", "http://")):
            QDesktopServices.openUrl(QUrl(link))

    @Slot(int)
    def openCreator(self, item_id: int) -> None:
        """Opens the page of who posted the video. It may have to be looked up first."""
        if item_id in self._seeking:
            return
        if len(self._seeking) >= 2:  # leaves room for the rest of the window
            self.said.emit("Two creators are still being looked up. Try again in a moment.", True)
            return
        self._seeking.add(item_id)
        self.said.emit("Opening the creator's page…", False)

        def then(url: str) -> None:
            self._seeking.discard(item_id)
            self.openLink(url)

        def failed(error: object) -> None:
            self._seeking.discard(item_id)
            self.said.emit(self._reason(error), True)

        self._background.run(lambda: self._hub.creator_page(item_id), then, failed)

    # an own name in the sidebar; an empty one brings the site's name back
    @Slot(str, str)
    def nameSite(self, site: str, name: str) -> None:
        self._do(lambda: self._hub.name_site(site, name))

    @Slot(str)
    def copyLink(self, link: str) -> None:
        self.copyText(link, "Link copied")

    @Slot(str, str)
    def copyText(self, text: str, done: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self.said.emit(done, False)

    # the browser
    extensionFolder = Property(str, lambda self: str(extension_folder.folder()), constant=True)

    @Slot()
    def openExtensionFolder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(extension_folder.folder())))

    @Slot(str)
    @Slot(str, str)
    def tellBrowser(self, command: str, site: str = "facebook") -> None:
        if command in ("check", "import", "stop", "pictures") and site in ("facebook", "instagram"):
            self._do(lambda: self._hub.tell_browser(command, site))

    # downloads
    @Slot(bool)
    def setPaused(self, paused: bool) -> None:
        self._do(lambda: self._hub.worker.set_paused(paused))

    @Slot(int)
    def retry(self, item_id: int) -> None:
        self._do(lambda: self._hub.retry([item_id]))

    @Slot()
    def retryAll(self) -> None:
        self._do(self._hub.retry_all)

    @Slot(int)
    def skip(self, item_id: int) -> None:
        self._do(lambda: self._hub.skip(item_id), lambda _: self.said.emit("Removed. It is under Skipped if you want it back.", False))

    @Slot()
    def skipFailed(self) -> None:
        self._do(
            self._hub.library.skip_failed,
            lambda count: self.said.emit(f"{count} removed. They are under Skipped if you want them back.", False),
        )

    @Slot(int)
    def bringBack(self, item_id: int) -> None:
        self._do(lambda: self._hub.bring_back(item_id))

    # settings
    @Slot(QUrl)
    def setArchive(self, folder: QUrl) -> None:
        self._do(
            lambda: self._hub.set_archive(str(Path(folder.toLocalFile()))),
            lambda path: self.said.emit(f"New videos go to {path}", False),
        )

    @Slot()
    def openArchive(self) -> None:
        if self._state["archive"]:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._state["archive"]))

    @Slot(result="QVariantMap")
    def newCode(self) -> dict:
        return self._hub.access.new_code()

    @Slot(int)
    def removeClient(self, client_id: int) -> None:
        self._do(lambda: self._hub.library.remove_client(client_id))

    # AI agents. The first two are for them (agent/tools.py) and may be called from any thread.
    def present(self, view: dict) -> None:
        self._fromAgent.emit(lambda: self.viewWanted.emit(view))

    def play(self, item_id: int) -> None:
        self._fromAgent.emit(lambda: self.playWanted.emit(item_id))

    @Slot(object)
    def _doForAgent(self, work) -> None:
        self.showRequested.emit()
        work()

    @Slot(str, result=str)
    def connectAgent(self, kind: str) -> str:
        """Copies the setup for that kind of agent. Returns what to do with it."""
        setup = self._hub.agents.connect(kind)
        QGuiApplication.clipboard().setText(setup["text"])
        self.look()
        return setup["how"]

    @Slot(int)
    def disconnectAgent(self, agent_id: int) -> None:
        self._do(lambda: self._hub.agents.disconnect(agent_id))

    @Slot(str, bool)
    def answerAgent(self, request_id: str, allow: bool) -> None:
        self._do(lambda: self._hub.agents.answer(request_id, allow), lambda result: self.said.emit(result, False))

    # programs the hub needs
    @Slot()
    def checkTools(self) -> None:
        self._do(self._hub.tools.look)

    @Slot(str)
    def installTool(self, key: str) -> None:
        self._do(lambda: self._hub.tools.install(key))

    @Slot(str)
    def cancelTool(self, key: str) -> None:
        self._do(lambda: self._hub.tools.cancel(key))

    @Slot(bool)
    def setAutostart(self, wanted: bool) -> None:
        def work() -> None:
            try:
                autostart.set_enabled(wanted)
            except OSError as error:
                raise ValueError(f"Windows refused the change: {error.strerror or error}") from error

        self._do(work)
