"""The chat as the window shows it: a list of messages that grows while Claude writes. The chat itself is in ../agent/chat.py."""

from __future__ import annotations

from PySide6.QtCore import QAbstractListModel, QByteArray, QModelIndex, Property, Qt, QTimer, Signal, Slot

from ..agent.chat import LONGEST, Chat, Message
from .background import Background

FIELDS = ("who", "words", "items")


class ChatList(QAbstractListModel):
    stateChanged = Signal()
    countChanged = Signal()
    said = Signal(str)  # why something can't be done
    returned = Signal(str)  # a message that was not taken, so it is not lost
    _moved = Signal()  # from any thread

    def __init__(self, chat: Chat, background: Background):
        super().__init__()
        self._chat = chat
        self._background = background
        self._rows: list[Message] = []
        self._state = chat.state()
        self._sending = False  # on its way to the chat; the window counts as busy from the click on
        self._asking = False
        self._again = False
        self._timer = QTimer(self, interval=40, singleShot=True)  # words come faster than anyone reads
        self._timer.timeout.connect(self._look)
        self._moved.connect(self._soon, Qt.ConnectionType.QueuedConnection)
        chat.on_change = self._moved.emit

    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self) -> dict:
        return {Qt.ItemDataRole.UserRole + n: QByteArray(name.encode()) for n, name in enumerate(FIELDS)}

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self._rows):
            return None
        row = self._rows[index.row()]
        return {0: row.who, 1: row.text, 2: row.items}.get(role - Qt.ItemDataRole.UserRole)

    state = Property("QVariantMap", lambda self: self._state, notify=stateChanged)
    longest = Property(int, lambda self: LONGEST, constant=True)
    count = Property(int, lambda self: len(self._rows), notify=countChanged)

    @Slot()
    def _soon(self) -> None:
        if not self._timer.isActive():
            self._timer.start()

    def _look(self) -> None:
        if self._asking:
            self._again = True
            return
        self._asking = True

        def then(found: tuple[dict, list[Message]]) -> None:
            self._take(*found)
            done()

        def done(error: object = None) -> None:
            self._asking = False
            if self._again or error:
                self._again = False
                self._timer.start(1000 if error else 40)

        self._background.run(lambda: (self._chat.state(), self._chat.messages()), then, done)

    def _take(self, state: dict, rows: list[Message]) -> None:
        old = self._rows
        if len(rows) < len(old):
            self.beginResetModel()
            self._rows = rows
            self.endResetModel()
        else:
            self._rows = rows[: len(old)]
            for n, (before, now) in enumerate(zip(old, rows)):
                if before != now:
                    self.dataChanged.emit(self.index(n), self.index(n))
            if len(rows) > len(old):
                self.beginInsertRows(QModelIndex(), len(old), len(rows) - 1)
                self._rows = rows
                self.endInsertRows()
        if len(rows) != len(old):
            self.countChanged.emit()
        self._show_state(state)

    def _show_state(self, state: dict) -> None:
        state = state | {"busy": state["busy"] or self._sending}
        if state != self._state:
            self._state = state
            self.stateChanged.emit()

    def _do(self, work) -> None:
        self._background.run(work, failed=self._tell)

    def _tell(self, error: object) -> None:
        self.said.emit(str(error) if isinstance(error, ValueError) else "That did not work. The details are in the log.")

    # what the panel does
    @Slot()
    def opened(self) -> None:
        self._do(self._chat.warm)

    @Slot(str)
    def send(self, text: str) -> None:
        def taken(result: object) -> None:
            self._sending = False
            self._look()

        def refused(error: object) -> None:
            self._sending = False
            self._tell(error)
            self.returned.emit(text)
            self._look()

        self._sending = True
        self._show_state(self._state)
        self._background.run(lambda: self._chat.send(text), taken, refused)

    @Slot()
    def stop(self) -> None:
        self._do(self._chat.stop)

    @Slot()
    def fresh(self) -> None:
        self._do(self._chat.new)

    @Slot(str)
    def turnOn(self, key: str) -> None:
        self._do(lambda: self._chat.turn_on(key))

    @Slot(str)
    def turnOff(self, key: str) -> None:
        self._do(lambda: self._chat.turn_off(key))

    @Slot(str)
    def choose(self, key: str) -> None:
        self._do(lambda: self._chat.choose(key))
