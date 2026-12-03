"""The batch queue: one QueueItem per input file, exposed to the list view through QueueModel."""

from __future__ import annotations

import itertools
import os
from dataclasses import dataclass, field
from enum import Enum

from PySide6.QtCore import QAbstractListModel, QModelIndex, QObject, Qt, Signal
from PySide6.QtGui import QImage

import ascii_video as av

MAX_ITEMS = 500
EXTENSIONS = (".mp4", ".mov", ".m4v", ".webm", ".mkv", ".gif", ".webp", ".png", ".jpg", ".jpeg")


class Status(Enum):
    PROBING = "Reading"
    READY = "Ready"
    INVALID = "Unsupported"
    QUEUED = "Queued"
    EXPORTING = "Exporting"
    DONE = "Done"
    FAILED = "Failed"
    CANCELLED = "Cancelled"

    @property
    def busy(self) -> bool:
        return self in (Status.QUEUED, Status.EXPORTING)

    @property
    def exportable(self) -> bool:
        return self in (Status.READY, Status.DONE, Status.FAILED, Status.CANCELLED)


_ids = itertools.count(1)


@dataclass
class QueueItem:
    path: str
    settings: av.Settings
    id: int = field(default_factory=lambda: next(_ids))
    status: Status = Status.PROBING
    message: str = ""
    progress: float = 0.0  # 0-1 while exporting
    phase: str = ""
    media: av.Media | None = None
    seconds: float | None = None  # source length; 0 = still image
    thumb: QImage | None = None
    outputs: list[str] = field(default_factory=list)
    frames_total: int = 0

    @property
    def name(self) -> str:
        return os.path.basename(self.path)

    @property
    def info(self) -> str:
        m = self.media
        if m is None:
            return ""
        kind = {"mov": "MP4", "matroska": "WebM"}.get(m.fmt, m.fmt)
        if self.seconds == 0:
            length = "still image"
        elif self.seconds:
            length = f"{self.seconds:.1f} s"
        else:
            length = "animated"
        return f"{kind} · {m.width}×{m.height} · {length}"


class QueueModel(QAbstractListModel):
    ItemRole = Qt.ItemDataRole.UserRole + 1
    changed = Signal()  # anything about the queue changed (count, statuses)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self.items: list[QueueItem] = []

    # ------------------------------------------------------------------ Qt model
    def rowCount(self, parent: QModelIndex | None = None) -> int:  # noqa: N802 (Qt API)
        return 0 if parent is not None and parent.isValid() else len(self.items)

    def data(self, index: QModelIndex, role: int = Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or not 0 <= index.row() < len(self.items):
            return None
        item = self.items[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return item.name
        if role == Qt.ItemDataRole.ToolTipRole:
            tip = item.path
            if item.message:
                tip += "\n" + item.message
            for out in item.outputs:
                tip += "\n→ " + out
            return tip
        if role == self.ItemRole:
            return item
        return None

    # ------------------------------------------------------------------ queue operations
    def find(self, item_id: int) -> QueueItem | None:
        return next((it for it in self.items if it.id == item_id), None)

    def row_of(self, item_id: int) -> int:
        return next((r for r, it in enumerate(self.items) if it.id == item_id), -1)

    def add(self, path: str, settings: av.Settings) -> QueueItem | None:
        """Append a file (absolute path); returns None if it is already queued or the queue is full."""
        full = os.path.abspath(path)
        key = os.path.normcase(full)
        if any(os.path.normcase(it.path) == key for it in self.items) or len(self.items) >= MAX_ITEMS:
            return None
        item = QueueItem(full, settings)
        self.beginInsertRows(QModelIndex(), len(self.items), len(self.items))
        self.items.append(item)
        self.endInsertRows()
        self.changed.emit()
        return item

    def remove(self, item_ids: list[int]) -> list[QueueItem]:
        removed = []
        for item_id in item_ids:
            row = self.row_of(item_id)
            if row < 0:
                continue
            self.beginRemoveRows(QModelIndex(), row, row)
            removed.append(self.items.pop(row))
            self.endRemoveRows()
        if removed:
            self.changed.emit()
        return removed

    def update(self, item_id: int, **values) -> QueueItem | None:
        item = self.find(item_id)
        if item is None:
            return None
        for k, v in values.items():
            setattr(item, k, v)
        idx = self.index(self.row_of(item_id))
        self.dataChanged.emit(idx, idx)
        if "status" in values:
            self.changed.emit()
        return item

    def counts(self) -> dict[Status, int]:
        out = dict.fromkeys(Status, 0)
        for it in self.items:
            out[it.status] += 1
        return out


def expand_paths(paths: list[str], limit: int = MAX_ITEMS) -> list[str]:
    """Files as given, plus supported files directly inside given folders (not recursive), sorted by name."""
    out: list[str] = []
    for p in paths:
        if os.path.isdir(p):
            try:
                names = sorted(os.listdir(p), key=str.casefold)
            except OSError:
                continue
            out += [os.path.join(p, n) for n in names if n.lower().endswith(EXTENSIONS)]
            out = [q for q in out if os.path.isfile(q)]
        elif os.path.isfile(p):
            out.append(p)
        if len(out) >= limit:
            break
    return out[:limit]


def output_path(item_path: str, folder: str | None, ext: str) -> str:
    """<stem>_ascii.<ext> next to the input, or in `folder`."""
    stem = os.path.splitext(os.path.basename(item_path))[0]
    base = folder or os.path.dirname(item_path)
    return os.path.join(base, f"{stem}_ascii{ext}")


def unique_path(path: str, taken: set[str] | None = None) -> str:
    """`path`, or `name (2).ext`, `name (3).ext` ... if it exists or is already planned in this batch."""
    taken = taken or set()
    stem, ext = os.path.splitext(path)
    candidate, k = path, 2
    while os.path.exists(candidate) or os.path.normcase(candidate) in taken:
        candidate = f"{stem} ({k}){ext}"
        k += 1
    return candidate
