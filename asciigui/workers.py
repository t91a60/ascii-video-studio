"""Background work: probing files, rendering the live preview and exporting. Nothing here touches widgets;
results travel back to the GUI thread through Qt signals (queued connections), so the UI never blocks.

Cancellation is cooperative: every task owns a threading.Event that is checked between frames, and the
pipeline's writers delete their temporary files when a task stops early.
"""

from __future__ import annotations

import logging
import math
import threading
import time
import traceback
from collections import OrderedDict
from dataclasses import dataclass, replace
from fractions import Fraction

import numpy as np
from PySide6.QtCore import QObject, QRunnable, Qt, Signal
from PySide6.QtGui import QImage

import ascii_video as av

log = logging.getLogger("asciigui")

PREVIEW_MAX_SECONDS = 10.0  # the preview covers the first seconds of the trimmed clip
PREVIEW_BUDGET_BYTES = 320 * 2**20  # rendered + original frames kept for scrubbing
ORIGINAL_MAX_SIDE = 960
THUMB_SIZE = (128, 72)


def friendly(e: BaseException) -> str:
    """One readable sentence for the user; unexpected errors are logged with their traceback."""
    if isinstance(e, (av.MediaError, av.SettingsError)):
        return str(e).lstrip("-")
    if isinstance(e, MemoryError):
        return "not enough memory; lower the columns, font size, fps or duration"
    if isinstance(e, OSError):
        return f"file error: {e.strerror or e}" + (f" ({e.filename})" if getattr(e, "filename", None) else "")
    log.error("unexpected error\n%s", "".join(traceback.format_exception(type(e), e, e.__traceback__)))
    return f"unexpected error ({type(e).__name__}: {e}). Details are in the log."


def to_qimage(rgb: np.ndarray) -> QImage:
    rgb = np.ascontiguousarray(rgb, dtype=np.uint8)
    h, w = rgb.shape[:2]
    return QImage(rgb.data, w, h, 3 * w, QImage.Format.Format_RGB888).copy()  # copy: own the pixels


def fit(w: int, h: int, max_side: int) -> tuple[int, int]:
    k = min(1.0, max_side / max(w, h))
    return max(2, round(w * k)), max(2, round(h * k))


# ----------------------------------------------------------------------------- decode cache
@dataclass
class Decoded:
    cells: list  # numpy (rows*SUB, columns*SUB, 3)
    originals: list  # numpy, source aspect, at most ORIGINAL_MAX_SIDE
    complete: bool = False


class DecodeCache:
    """Decoded frames of recent (file, grid, timing) combinations, so look changes only re-render.
    Thread-safe; bounded by entry count (the per-entry size is bounded by the preview budget)."""

    def __init__(self, entries: int = 3) -> None:
        self.entries = entries
        self._lock = threading.Lock()
        self._data: OrderedDict[tuple, Decoded] = OrderedDict()

    def get(self, key: tuple) -> Decoded | None:
        with self._lock:
            d = self._data.get(key)
            if d is not None:
                self._data.move_to_end(key)
            return d

    def put(self, key: tuple, value: Decoded) -> None:
        with self._lock:
            self._data[key] = value
            self._data.move_to_end(key)
            while len(self._data) > self.entries:
                self._data.popitem(last=False)

    def drop(self, path: str) -> None:
        with self._lock:
            for key in [k for k in self._data if k[0] == path]:
                del self._data[key]

    def clear(self) -> None:
        with self._lock:
            self._data.clear()


# ----------------------------------------------------------------------------- base task
class Task(QRunnable):
    def __init__(self) -> None:
        super().__init__()
        self.setAutoDelete(True)
        self.cancel_event = threading.Event()

    def cancel(self) -> None:
        self.cancel_event.set()

    def cancelled(self) -> bool:
        return self.cancel_event.is_set()


# ----------------------------------------------------------------------------- probe
class ProbeSignals(QObject):
    done = Signal(int, object, object, float)  # item id, Media, thumbnail QImage | None, source seconds (-1 unknown)
    failed = Signal(int, str)


class ProbeTask(Task):
    def __init__(self, item_id: int, path: str, max_file_mb: float) -> None:
        super().__init__()
        self.item_id, self.path, self.max_file_mb = item_id, path, max_file_mb
        self.signals = ProbeSignals()

    def run(self) -> None:
        try:
            media = av.probe(self.path, self.max_file_mb, av.HARD_MAX_SECONDS)
            seconds = av.source_seconds(media)
            thumb = None
            w, h = fit(media.width, media.height, 2 * THUMB_SIZE[0])
            start = min(1.0, (seconds or 0) * 0.25)
            for frame in av.scaled_frames(media, w, h, Fraction(1), 1.0, start):
                thumb = to_qimage(frame)
                break
            self.signals.done.emit(self.item_id, media, thumb, -1.0 if seconds is None else float(seconds))
        except Exception as e:  # noqa: BLE001  (every failure becomes a status line, never a crash)
            self.signals.failed.emit(self.item_id, friendly(e))


# ----------------------------------------------------------------------------- preview
class PreviewSignals(QObject):
    planned = Signal(int, object)  # generation, Plan
    frame = Signal(int, int, object, object)  # generation, index, ascii QImage, original QImage | None
    finished = Signal(int, int, bool, float)  # generation, frames rendered, covers the whole export?, seconds
    estimated = Signal(int, object)  # generation, {"gif": bytes, "mp4": bytes, "png": bytes}
    failed = Signal(int, str)


class PreviewTask(Task):
    """Plans the conversion, decodes (or reuses) the first seconds, renders them with the current look and
    streams every frame to the GUI as soon as it exists; finally encodes a few frames to estimate sizes."""

    def __init__(self, generation: int, media: av.Media, settings: av.Settings, cache: DecodeCache) -> None:
        super().__init__()
        self.generation, self.media, self.settings, self.cache = generation, media, settings, cache
        self.signals = PreviewSignals()

    def run(self) -> None:
        g = self.generation
        try:
            self._run(g)
        except av.Stop:
            pass
        except Exception as e:  # noqa: BLE001
            if not self.cancelled():
                self.signals.failed.emit(g, friendly(e))

    def _run(self, g: int) -> None:
        t0 = time.perf_counter()
        plan = av.plan_conversion(self.media, self.settings)
        if plan.frames == 0:
            raise av.MediaError("the start time is past the end of the clip")
        self.signals.planned.emit(g, plan)
        frame_bytes = plan.width * plan.height * 3
        ow, oh = fit(self.media.width, self.media.height, min(ORIGINAL_MAX_SIDE, max(plan.width, plan.height)))
        budget_frames = max(1, PREVIEW_BUDGET_BYTES // (frame_bytes + ow * oh * 3))
        seconds = min(plan.seconds or PREVIEW_MAX_SECONDS, PREVIEW_MAX_SECONDS) if not plan.still else 1.0
        max_frames = max(1, min(budget_frames, plan.frames, math.ceil(seconds * plan.fps - 1e-9)))
        preview_seconds = max_frames / float(plan.fps)
        s = self.settings
        key = (self.media.path, plan.columns, plan.rows, plan.fps, s.start, preview_seconds, ow, oh)
        decoded = self.cache.get(key)
        if decoded is None or not decoded.complete:
            decoded = Decoded([], [])
            cells_src = av.cell_frames(self.media, plan.columns, plan.rows, plan.fps, preview_seconds, s.start)
            orig_src = av.scaled_frames(self.media, ow, oh, plan.fps, preview_seconds, s.start)

            def cells_iter():
                try:
                    for cells, orig in zip(cells_src, orig_src, strict=False):
                        decoded.cells.append(cells)
                        decoded.originals.append(orig)
                        yield cells
                    decoded.complete = True
                    self.cache.put(key, decoded)
                finally:
                    cells_src.close()
                    orig_src.close()

            source = cells_iter()
        else:
            source = iter(decoded.cells)
        renderer = av.make_renderer(plan)
        runs = av.estimate_runs(max_frames)
        wanted = {i for r in runs for i in r}
        kept: dict[int, np.ndarray] = {}
        n = 0
        try:
            for k, (_, rgb) in enumerate(av.render_frames(plan, renderer, source, cancel=self.cancelled)):
                original = decoded.originals[k] if k < len(decoded.originals) else None
                self.signals.frame.emit(g, k, to_qimage(rgb), None if original is None else to_qimage(original))
                if k in wanted:
                    kept[k] = rgb
                n = k + 1
        finally:
            close = getattr(source, "close", None)
            if close is not None:
                close()  # stop the decoders now, not when the generator is garbage collected
        if self.cancelled():
            return
        whole = n >= plan.frames
        self.signals.finished.emit(g, n, whole, time.perf_counter() - t0)
        sizes = av.estimate_sizes(plan, [[kept[i] for i in r if i in kept] for r in runs])
        if not self.cancelled():
            self.signals.estimated.emit(g, sizes)


# ----------------------------------------------------------------------------- export
class ExportSignals(QObject):
    started = Signal(int)
    progress = Signal(int, int, int, str)  # item id, done, total, phase
    done = Signal(int, list)  # item id, written files
    failed = Signal(int, str)
    cancelled = Signal(int)


class ExportTask(Task):
    def __init__(self, item_id: int, media: av.Media, settings: av.Settings, targets: av.Targets) -> None:
        super().__init__()
        self.item_id, self.media, self.targets = item_id, media, targets
        self.settings = replace(settings)  # a snapshot: later edits in the panel do not affect this export
        self.signals = ExportSignals()

    def run(self) -> None:
        i = self.item_id
        if self.cancelled():
            self.signals.cancelled.emit(i)
            return
        self.signals.started.emit(i)
        last = [0.0]

        def progress(done: int, total: int, phase: str) -> None:
            now = time.monotonic()
            if phase != "render" or now - last[0] > 0.05 or done == total:  # at most ~20 updates/s
                last[0] = now
                self.signals.progress.emit(i, done, total, phase)

        try:
            plan = av.plan_conversion(self.media, self.settings)
            written = av.export(
                plan, self.targets, progress=progress, cancel=self.cancelled, log=lambda m: log.info("%s", m.strip())
            )
        except av.Stop:
            self.signals.cancelled.emit(i)
            return
        except Exception as e:  # noqa: BLE001
            if self.cancelled():
                self.signals.cancelled.emit(i)
            else:
                self.signals.failed.emit(i, friendly(e))
            return
        if self.cancelled() and not written:
            self.signals.cancelled.emit(i)
        else:
            self.signals.done.emit(i, written)


# ----------------------------------------------------------------------------- preset gallery
class GallerySignals(QObject):
    thumb = Signal(int, str, object)  # generation, preset name, QImage
    failed = Signal(int, str, str)  # generation, preset name, message


class GalleryTask(Task):
    """Renders one source frame with every preset (no glitch intro, no temporal state) for the gallery."""

    def __init__(
        self, generation: int, media: av.Media, frame: np.ndarray, base: av.Settings, presets: list[tuple[str, dict]]
    ) -> None:
        super().__init__()
        self.generation, self.media, self.frame, self.base, self.presets = generation, media, frame, base, presets
        self.signals = GallerySignals()

    def run(self) -> None:
        from PIL import Image

        from .presets import apply_preset

        src = Image.fromarray(self.frame)
        for name, values in self.presets:
            if self.cancelled():
                return
            try:
                s = replace(apply_preset(self.base, values), intro=0.0)
                plan = av.plan_conversion(self.media, s)
                w, h = plan.columns * av.SUB, plan.rows * av.SUB
                cells = np.asarray(src.resize((w, h), Image.Resampling.BOX))
                renderer = av.make_renderer(plan)
                _, rgb = next(av.render_frames(plan, renderer, iter([cells])))
                img = to_qimage(rgb)
                tw = 420
                if img.width() > tw:
                    img = img.scaledToWidth(tw, Qt.TransformationMode.SmoothTransformation)
                self.signals.thumb.emit(self.generation, name, img)
            except Exception as e:  # noqa: BLE001, PERF203
                self.signals.failed.emit(self.generation, name, friendly(e))
