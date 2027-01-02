"""The list behind the grid and the download lists."""

from __future__ import annotations

from PySide6.QtCore import QAbstractListModel, QByteArray, QModelIndex, Property, Qt, QUrl, Signal, Slot

from ..library import SORTS, Library
from .background import Background

FIELDS = ("itemId", "title", "creator", "duration", "source", "link", "problem", "nextTry", "pictures")


def entry(row: dict, pictures: list[str] = ()) -> dict:
    return {
        "itemId": row["id"],
        "title": row["title"] or "Untitled video",
        "creator": row["creator"],
        "duration": row["duration"] or 0,
        "source": QUrl.fromLocalFile(row["file_path"]) if row["file_path"] else QUrl(),
        "link": row["source_url"],
        "problem": row["error"],
        "nextTry": row["next_try_at"] or 0,
        "pictures": [QUrl.fromLocalFile(path) for path in pictures],
    }


class VideoList(QAbstractListModel):
    countChanged = Signal()
    newerChanged = Signal()
    loadedChanged = Signal()

    def __init__(self, library: Library, background: Background, status: str = "done"):
        super().__init__()
        self._library = library
        self._background = background
        self._status = status
        self._wanted = {"search": "", "kind": "", "sort": "newest", "group": "", "ids": None, "in_list": 0}
        self._rows: list[dict] = []
        self._waiting: list[dict] | None = None  # a newer list, not shown yet
        self._question = 0  # so a slow answer can't replace a later one
        self._loaded = False
        self._at_once = False  # the question now open replaces the list
        self._leaving: set[int] = set()  # being deleted right now, so not shown

    # what QML asks a model
    def rowCount(self, parent=QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def roleNames(self) -> dict:
        return {Qt.ItemDataRole.UserRole + n: QByteArray(name.encode()) for n, name in enumerate(FIELDS)}

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        n = role - Qt.ItemDataRole.UserRole
        if not index.isValid() or not 0 <= index.row() < len(self._rows) or not 0 <= n < len(FIELDS):
            return None
        return self._rows[index.row()][FIELDS[n]]

    count = Property(int, lambda self: len(self._rows), notify=countChanged)
    loaded = Property(bool, lambda self: self._loaded, notify=loadedChanged)

    def _newer(self) -> int:
        known = {row["itemId"] for row in self._rows}
        return sum(row["itemId"] not in known for row in self._waiting or [])

    newer = Property(int, _newer, notify=newerChanged)

    # what the window does
    @Slot(str, str, str)
    @Slot(str, str, str, str)
    @Slot(str, str, str, str, "QVariantList")
    @Slot(str, str, str, str, "QVariantList", int)
    def show(self, search: str, kind: str, sort: str, group: str = "", ids: list | None = None, in_list: int = 0) -> None:
        """Another search, kind (videos, pictures or ""), order or site ("": all). ids: only these, when there are any. in_list: one of the user's lists."""
        wanted = {"search": search, "kind": kind, "sort": sort if sort in SORTS else "newest", "group": group, "ids": [int(one) for one in ids] if ids else None,
                  "in_list": in_list}
        if wanted != self._wanted or not self._loaded:
            self._wanted = wanted
            self._ask(at_once=True)

    @Slot(bool)
    def refresh(self, at_once: bool) -> None:
        """Something changed. at_once=False keeps the list still and only counts what is new."""
        self._ask(at_once)

    @Slot()
    def showNewer(self) -> None:
        if self._waiting is not None:
            self._apply(self._waiting)

    @Slot(int, result=int)
    def indexOf(self, item_id: int) -> int:
        return next((n for n, row in enumerate(self._rows) if row["itemId"] == item_id), -1)

    @Slot(int, result="QVariantMap")
    def at(self, n: int) -> dict:
        return dict(self._rows[n]) if 0 <= n < len(self._rows) else {}

    @Slot(int)
    def leave(self, item_id: int) -> None:
        """Hides one that is being deleted, so nothing opens it or deletes it twice."""
        self._leaving.add(item_id)
        self._drop_gone({row["itemId"] for row in self._rows} - {item_id})
        if self._waiting is not None:
            self._waiting = [row for row in self._waiting if row["itemId"] != item_id]
            self.newerChanged.emit()

    @Slot(int, bool)
    def left(self, item_id: int, gone: bool) -> None:
        """The deletion ended. When it did not work, the item comes back."""
        self._leaving.discard(item_id)
        self._ask(at_once=not gone)

    def _ask(self, at_once: bool) -> None:
        self._question += 1
        self._at_once |= at_once  # also when this question overtakes one that wanted it
        question, wanted = self._question, dict(self._wanted)

        def work() -> list[dict]:
            rows = self._library.items(self._status, search=wanted["search"], kind=wanted["kind"], group=wanted["group"], ids=wanted["ids"], in_list=wanted["in_list"])
            pictures = self._library.picture_files()
            return [entry(row, pictures.get(row["id"], [])) for row in SORTS[wanted["sort"]](rows)]

        def then(rows: list[dict]) -> None:
            if question != self._question:
                return
            rows = [row for row in rows if row["itemId"] not in self._leaving]
            if self._at_once or not self._loaded:
                self._at_once = False
                self._apply(rows)
            elif rows != self._rows:
                self._drop_gone({row["itemId"] for row in rows})
                self._waiting = rows
                self.newerChanged.emit()

        self._background.run(work, then)

    def _drop_gone(self, left: set[int]) -> None:
        """A deleted one leaves at once, also from a list that is kept still."""
        gone = [n for n, row in enumerate(self._rows) if row["itemId"] not in left]
        for n in reversed(gone):
            self.beginRemoveRows(QModelIndex(), n, n)
            del self._rows[n]
            self.endRemoveRows()
        if gone:
            self.countChanged.emit()

    def _only_added(self, rows: list[dict]) -> list[tuple[int, int]] | None:
        """Where new rows came in between, from the top down. None when anything else changed."""
        added: list[tuple[int, int]] = []
        old = 0
        for n, row in enumerate(rows):
            if old < len(self._rows) and row == self._rows[old]:
                old += 1
            elif added and added[-1][1] == n - 1:
                added[-1] = (added[-1][0], n)
            else:
                added.append((n, n))
        return added if old == len(self._rows) else None

    def _apply(self, rows: list[dict]) -> None:
        self._waiting = None
        if rows != self._rows:
            added = self._only_added(rows) if self._rows else None
            if added:
                for first, last in added:  # nothing blinks
                    self.beginInsertRows(QModelIndex(), first, last)
                    self._rows = self._rows[:first] + rows[first:last + 1] + self._rows[first:]
                    self.endInsertRows()
            else:
                self.beginResetModel()
                self._rows = rows
                self.endResetModel()
            self.countChanged.emit()
        if not self._loaded:
            self._loaded = True
            self.loadedChanged.emit()
        self.newerChanged.emit()
