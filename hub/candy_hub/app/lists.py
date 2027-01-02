"""The user's own lists, for the sidebar and the box that files a video."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Property, QObject, Signal, Slot

from ..agent.tools import LONGEST_NAME, line
from ..library import Library
from .background import Background
from .bridge import Bridge


class Lists(QObject):
    changed = Signal()
    filedChanged = Signal()
    asked = Signal(int, str)  # the window should open the box for this item

    def __init__(self, library: Library, background: Background, bridge: Bridge):
        super().__init__()
        self._library = library
        self._background = background
        self._bridge = bridge
        self._all = library.lists()
        self._item = 0  # the one in the box
        self._filed: list[int] = []
        self._question = 0  # so a slow answer can't replace a later one
        bridge.libraryChanged.connect(self.refresh)

    all = Property("QVariantList", lambda self: self._all, notify=changed)
    filed = Property("QVariantList", lambda self: self._filed, notify=filedChanged)
    longest = Property(int, lambda self: LONGEST_NAME, constant=True)

    @Slot()
    def refresh(self) -> None:
        self._question += 1
        question, item_id = self._question, self._item

        def then(found: tuple[list[dict], list[int]]) -> None:
            if question != self._question:
                return
            lists, filed = found
            if lists != self._all:
                self._all = lists
                self.changed.emit()
            if filed != self._filed:
                self._filed = filed
                self.filedChanged.emit()

        self._background.run(lambda: (self._library.lists(), self._library.lists_of(item_id) if item_id else []), then)

    def _do(self, work: Callable[[], object], said: str = "") -> None:
        def done(result: object) -> None:
            if said:
                self._bridge.said.emit(said, False)
            self.refresh()
            self._bridge.look()

        def failed(error: object) -> None:
            self._bridge.said.emit(str(error) if isinstance(error, ValueError) else "That did not work. The details are in the log.", True)
            self.refresh()

        self._background.run(work, done, failed)

    @Slot(int, str)
    def ask(self, item_id: int, title: str) -> None:
        """Opens the box. Its ticks come right after."""
        self._item = item_id
        self._filed = []
        self.filedChanged.emit()
        self.refresh()
        self.asked.emit(item_id, title)

    @Slot(str)
    @Slot(str, int)
    def make(self, name: str, item_id: int = 0) -> None:
        name = line(name, LONGEST_NAME).strip()
        self._do(lambda: self._library.make_list(name, [item_id] if item_id else []))

    @Slot(int, str)
    def rename(self, list_id: int, name: str) -> None:
        self._do(lambda: self._library.rename_list(list_id, line(name, LONGEST_NAME).strip()))

    @Slot(int)
    def remove(self, list_id: int) -> None:
        self._do(lambda: self._library.remove_list(list_id), "The list is gone. What was in it is still in your library.")

    @Slot(int, int, bool)
    def put(self, list_id: int, item_id: int, wanted: bool) -> None:
        self._do(lambda: (self._library.put_in_list if wanted else self._library.take_out_of_list)(list_id, [item_id]))
