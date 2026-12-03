"""The main window: queue (left), preview + transport + export bar (centre), settings (right)."""

from __future__ import annotations

import json
import logging
import os
from dataclasses import replace

import numpy as np
from PySide6.QtCore import QByteArray, QItemSelectionModel, QSettings, QSize, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QCloseEvent, QDesktopServices, QImage, QKeySequence
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QComboBox,
    QDialog,
    QDockWidget,
    QFileDialog,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QListView,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import ascii_video as av

from . import APP_NAME, __version__, theme
from .gallery import PresetGallery
from .models import EXTENSIONS, QueueItem, QueueModel, Status, expand_paths, output_path, unique_path
from .presets import PresetError, PresetStore, apply_preset, preset_values
from .settings_panel import SettingsPanel
from .widgets import (
    MODE_LABEL,
    DropOverlay,
    DropZone,
    NoWheelFilter,
    PreviewCanvas,
    QueueDelegate,
    Scrubber,
    Segmented,
)
from .workers import DecodeCache, ExportTask, GalleryTask, PreviewTask, ProbeTask

log = logging.getLogger("asciigui")
DEBOUNCE_MS = 220
FORMATS = (("gif", "GIF", ".gif"), ("mp4", "MP4", ".mp4"), ("png", "PNG", ".png"))
FILE_FILTER = "Videos, GIFs and images (" + " ".join("*" + e for e in EXTENSIONS) + ");;All files (*)"


def human_bytes(n: float) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} GB"


def clock(seconds: float) -> str:
    m, s = divmod(max(0.0, seconds), 60)
    return f"{int(m):02d}:{s:05.2f}"


class LogBridge(logging.Handler):
    """Forwards log records to the log panel (thread-safe through a queued signal)."""

    def __init__(self, sink: Signal) -> None:
        super().__init__(logging.INFO)
        self.sink = sink
        self.setFormatter(logging.Formatter("%(asctime)s  %(levelname)-7s %(message)s", "%H:%M:%S"))

    def emit(self, record: logging.LogRecord) -> None:
        try:
            msg = self.format(record)
            if record.exc_info:  # keep tracebacks in the log file, the panel shows the first line only
                msg = msg.splitlines()[0]
            self.sink.emit(msg)
        except Exception:  # noqa: BLE001
            self.handleError(record)


class MainWindow(QMainWindow):
    logLine = Signal(str)  # noqa: N815

    def __init__(self, config_dir: str, *, settings: QSettings | None = None) -> None:
        super().__init__()
        self.config_dir = config_dir
        self.qs = settings or QSettings(os.path.join(config_dir, "gui.ini"), QSettings.Format.IniFormat)
        self.presets = PresetStore(os.path.join(config_dir, "presets.json"))
        self.preset_warnings: list[str] = []
        try:
            report = self.presets.load()
            self.preset_warnings = report.skipped or []
        except PresetError as e:
            self.preset_warnings = [str(e)]
        self.model = QueueModel(self)
        self.cache = DecodeCache()
        self.probe_pool = QThreadPool(self)
        self.probe_pool.setMaxThreadCount(2)
        self.preview_pool = QThreadPool(self)
        self.preview_pool.setMaxThreadCount(1)
        self.export_pool = QThreadPool(self)
        self.export_pool.setMaxThreadCount(1)  # one export at a time: predictable memory, fair progress
        self.gallery_pool = QThreadPool(self)
        self.gallery_pool.setMaxThreadCount(1)
        self.gallery_task: GalleryTask | None = None
        self.gallery_gen = 0
        self.export_tasks: dict[int, ExportTask] = {}
        self.probe_tasks: dict[int, ProbeTask] = {}
        self.preview_task: PreviewTask | None = None
        self.generation = 0
        self.frames: list = []  # (ascii QImage, original QImage | None) of the current preview
        self.frames_total = 0
        self.preview_done = False
        self.preview_plan: av.Plan | None = None
        self.estimate: dict | None = None
        self.stale = False  # showing frames of the previous settings until the new ones catch up
        self.pos = 0
        self.playing = True
        self.current: QueueItem | None = None
        self.defaults = av.Settings()
        self.batch_total = 0

        self.setWindowTitle(APP_NAME)
        self.setWindowIcon(theme.app_icon())
        self.setAcceptDrops(True)
        self.setMinimumSize(1180, 680)
        self._build()
        self._menus()
        self.logLine.connect(self._append_log)
        self.log_bridge = LogBridge(self.logLine)
        if logging.getLogger("asciigui").level == logging.NOTSET:
            logging.getLogger("asciigui").setLevel(logging.INFO)
        logging.getLogger("asciigui").addHandler(self.log_bridge)

        self.debounce = QTimer(self)
        self.debounce.setSingleShot(True)
        self.debounce.setInterval(DEBOUNCE_MS)
        self.debounce.timeout.connect(self.start_preview)
        self.player = QTimer(self)
        self.player.timeout.connect(self._tick)
        self.model.changed.connect(self._queue_changed)
        self.restore_state()
        self._queue_changed()
        self._update_export_bar()
        if self.preset_warnings:
            QTimer.singleShot(400, self._show_preset_warnings)
        warning = av.pillow_warning()
        if warning:
            self.status_right.setText("⚠ Pillow < 13: only convert files you trust")
            self.status_right.setToolTip(warning)
            self.status_right.setProperty("role", "warn")

    # ================================================================== layout
    def _build(self) -> None:
        self.nowheel = NoWheelFilter(self)
        root = QSplitter(Qt.Orientation.Horizontal)
        root.setChildrenCollapsible(False)
        root.setHandleWidth(1)
        self.splitter = root
        self.setCentralWidget(root)

        # ---------------- queue panel
        self.queue_panel = QWidget()
        self.queue_panel.setMinimumWidth(240)
        self.queue_panel.setObjectName("SidePanel")
        self.queue_panel.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        ql = QVBoxLayout(self.queue_panel)
        ql.setContentsMargins(8, 12, 8, 10)
        ql.setSpacing(8)
        head = QHBoxLayout()
        head.setContentsMargins(8, 0, 4, 0)
        t = QLabel("QUEUE")
        t.setProperty("role", "section")
        self.queue_count = QLabel()
        self.queue_count.setProperty("role", "faint")
        add = QToolButton()
        add.setIcon(theme.icon("plus", theme.TEXT, 16))
        add.setToolTip("Add files (Ctrl+O)")
        add.setProperty("kind", "ghost")
        add.clicked.connect(self.open_files)
        head.addWidget(t)
        head.addWidget(self.queue_count)
        head.addStretch(1)
        head.addWidget(add)
        ql.addLayout(head)
        self.list = QListView()
        self.list.setModel(self.model)
        self.list.setItemDelegate(QueueDelegate(self.list))
        self.list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.list.setMouseTracking(True)
        self.list.setUniformItemSizes(True)
        self.list.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._queue_menu)
        self.list.selectionModel().currentChanged.connect(lambda cur, _prev: self._select_row(cur.row()))
        self.list.selectionModel().selectionChanged.connect(lambda *_: self._update_queue_buttons())
        self.list.doubleClicked.connect(lambda idx: self.open_output_folder(self.model.items[idx.row()]))
        ql.addWidget(self.list, 1)
        qb = QHBoxLayout()
        qb.setSpacing(6)
        self.btn_cancel = self._tool("stop", "Cancel selected exports (Esc)", self.cancel_selected)
        self.btn_retry = self._tool("retry", "Retry / export again", self.retry_selected)
        self.btn_folder = self._tool("folder", "Open output folder", lambda: self.open_output_folder(self.current))
        self.btn_remove = self._tool("trash", "Remove from queue (Delete)", self.remove_selected)
        self.btn_clear = self._tool("check", "Remove done, failed and cancelled items", self.clear_finished)
        for b in (self.btn_cancel, self.btn_retry, self.btn_folder, self.btn_remove):
            qb.addWidget(b)
        qb.addStretch(1)
        qb.addWidget(self.btn_clear)
        self.btn_clear.setText(" Clear")
        self.btn_clear.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.btn_clear.setProperty("kind", "ghost")
        ql.addLayout(qb)
        root.addWidget(self.queue_panel)

        # ---------------- centre
        centre = QWidget()
        centre.setObjectName("PreviewArea")
        centre.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        cl = QVBoxLayout(centre)
        cl.setContentsMargins(0, 0, 0, 0)
        cl.setSpacing(0)
        self.stack = QStackedWidget()
        self.dropzone = DropZone()
        self.dropzone.browse.connect(self.open_files)
        self.stack.addWidget(self.dropzone)
        viewer = QWidget()
        vl = QVBoxLayout(viewer)
        vl.setContentsMargins(0, 0, 0, 0)
        vl.setSpacing(0)
        top = QWidget()
        top.setObjectName("Transport")
        top.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        tl = QHBoxLayout(top)
        tl.setContentsMargins(14, 10, 14, 4)
        tl.setSpacing(8)
        self.view_mode = Segmented(
            [
                ("ascii", "ascii", "ASCII result (1)"),
                ("original", "image", "Original clip (2)"),
                ("side", "split", "Side by side (3)"),
                ("wipe", "wipe", "Wipe: drag the divider to compare (4)"),
            ],
            icons=True,
        )
        self.view_mode.changed.connect(self.set_view_mode)
        self.fit_btn = self._tool("fit", "Fit to window / 1:1 pixels (Z, or double-click the preview)", None)
        self.fit_btn.setCheckable(True)
        self.fit_btn.toggled.connect(lambda on: self.canvas.set_fit(not on))
        self.title_label = QLabel()
        self.title_label.setProperty("role", "title")
        self.geom_label = QLabel()
        self.geom_label.setProperty("role", "muted")
        self.geom_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.title_label.setMaximumWidth(320)
        tl.addWidget(self.title_label, 0)
        tl.addSpacing(6)
        tl.addWidget(self.geom_label, 1)
        self.gallery_btn = QToolButton()
        self.gallery_btn.setText(" Presets")
        self.gallery_btn.setIcon(theme.icon("palette", theme.TEXT, 16))
        self.gallery_btn.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.gallery_btn.setCheckable(True)
        self.gallery_btn.setToolTip("Preset gallery: this frame in every look (P)")
        self.gallery_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.gallery_btn.toggled.connect(self.show_gallery)
        tl.addWidget(self.gallery_btn)
        tl.addSpacing(6)
        tl.addWidget(self.view_mode)
        tl.addWidget(self.fit_btn)
        vl.addWidget(top)
        self.canvas = PreviewCanvas()
        self.canvas.modeChanged.connect(self.view_mode.setValue)
        self.gallery = PresetGallery()
        self.gallery.chosen.connect(self._gallery_chosen)
        self.gallery.closed.connect(lambda: self.show_gallery(False))
        self.view_stack = QStackedWidget()
        self.view_stack.addWidget(self.canvas)
        self.view_stack.addWidget(self.gallery)
        vl.addWidget(self.view_stack, 1)
        tr = QWidget()
        tr.setObjectName("Transport")
        tr.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        trl = QHBoxLayout(tr)
        trl.setContentsMargins(14, 2, 14, 10)
        trl.setSpacing(6)
        self.btn_prev = self._tool("prev", "Previous frame (←)", lambda: self.step(-1), kind="ghost")
        self.btn_play = self._tool("pause", "Play / pause (Space)", self.toggle_play)
        self.btn_play.setIconSize(QSize(18, 18))
        self.btn_next = self._tool("next", "Next frame (→)", lambda: self.step(1), kind="ghost")
        self.scrubber = Scrubber()
        self.scrubber.seek.connect(self.seek)
        self.time_label = QLabel("00:00.00 / 00:00.00")
        self.time_label.setFont(theme.mono_font(9))
        self.time_label.setProperty("role", "muted")
        self.btn_loop = self._tool("loop", "Loop playback (L)", None, kind="ghost")
        self.btn_loop.setCheckable(True)
        self.btn_loop.setChecked(True)
        for w in (self.btn_prev, self.btn_play, self.btn_next):
            trl.addWidget(w)
        trl.addWidget(self.scrubber, 1)
        trl.addWidget(self.time_label)
        trl.addWidget(self.btn_loop)
        vl.addWidget(tr)
        self.stack.addWidget(viewer)
        cl.addWidget(self.stack, 1)

        # ---------------- export bar
        bar = QWidget()
        bar.setObjectName("ExportBar")
        bar.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        bl = QHBoxLayout(bar)
        bl.setContentsMargins(14, 8, 14, 8)
        bl.setSpacing(8)
        left = QVBoxLayout()
        left.setSpacing(5)
        controls = QHBoxLayout()
        controls.setSpacing(8)
        self.format_btns: dict[str, QToolButton] = {}
        fmt_box = QHBoxLayout()
        fmt_box.setSpacing(0)
        for k, (key, label, _ext) in enumerate(FORMATS):
            b = QToolButton()
            b.setText(label)
            b.setCheckable(True)
            b.setProperty("kind", "seg")
            b.setProperty("pos", "first" if k == 0 else "last" if k == len(FORMATS) - 1 else "mid")
            b.setToolTip(
                {
                    "gif": "Animated GIF (per-frame palette, small delta frames)",
                    "mp4": "H.264 MP4 (much smaller, plays everywhere)",
                    "png": "One full-quality frame as PNG poster (see 'Poster at')",
                }[key]
            )
            b.setMinimumWidth(b.sizeHint().width() + 6)
            b.toggled.connect(lambda _on: self._update_export_bar())
            self.format_btns[key] = b
            fmt_box.addWidget(b)
        self.format_btns["gif"].setChecked(True)
        controls.addLayout(fmt_box)
        self.dest = QComboBox()
        self.dest.addItem("Next to each source file", "")
        self.dest.addItem("Choose folder…", "__choose__")
        self.dest.setToolTip("Where exported files are saved")
        self.dest.activated.connect(self._dest_picked)
        self.dest.setMinimumWidth(150)
        self.dest.setMaximumWidth(280)
        controls.addWidget(self.dest)
        controls.addStretch(1)
        left.addLayout(controls)
        self.estimate_label = QLabel()
        self.estimate_label.setProperty("role", "estimate")
        self.estimate_label.setTextFormat(Qt.TextFormat.RichText)
        self.estimate_label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.estimate_label.setMinimumWidth(60)
        left.addWidget(self.estimate_label)
        bl.addLayout(left, 1)
        self.btn_export_all = QPushButton("Export all")
        self.btn_export_all.setToolTip("Export every ready item in the queue (Ctrl+Shift+E)")
        self.btn_export_all.clicked.connect(self.export_all)
        self.btn_export = QPushButton("  Export")
        self.btn_export.setProperty("kind", "primary")
        self.btn_export.setIcon(theme.icon("download", theme.ACCENT_INK, 16))
        self.btn_export.setToolTip("Export the selected item(s) (Ctrl+E)")
        self.btn_export.clicked.connect(self.export_selected)
        bl.addWidget(self.btn_export_all)
        bl.addWidget(self.btn_export)
        cl.addWidget(bar)
        root.addWidget(centre)

        # ---------------- settings
        self.panel = SettingsPanel(self.presets)
        self.panel.changed.connect(self._settings_edited)
        self.panel.presetChosen.connect(self.apply_preset)
        self.panel.presetAction.connect(self._preset_action)
        root.addWidget(self.panel)
        for w in self.panel.findChildren(QWidget):
            w.installEventFilter(self.nowheel)
        root.setStretchFactor(0, 0)
        root.setStretchFactor(1, 1)
        root.setStretchFactor(2, 0)
        root.setSizes([270, 900, self.panel.minimumWidth() + 16])

        # ---------------- log dock + status bar
        self.log_view = QPlainTextEdit()
        self.log_view.setObjectName("Log")
        self.log_view.setReadOnly(True)
        self.log_view.setMaximumBlockCount(3000)
        self.log_view.setFont(theme.mono_font(8.5))
        self.log_dock = QDockWidget("Log", self)
        self.log_dock.setObjectName("LogDock")
        self.log_dock.setWidget(self.log_view)
        self.log_dock.setFeatures(QDockWidget.DockWidgetFeature.DockWidgetClosable)
        self.addDockWidget(Qt.DockWidgetArea.BottomDockWidgetArea, self.log_dock)
        self.log_dock.hide()
        self.log_dock.visibilityChanged.connect(
            lambda on: on and self.resizeDocks([self.log_dock], [170], Qt.Orientation.Vertical)
        )
        self.status_right = QLabel()
        self.status_right.setProperty("role", "faint")
        self.statusBar().addPermanentWidget(self.status_right)
        self.overlay = DropOverlay(self.centralWidget())

    def _tool(self, icon_name: str, tip: str, slot, kind: str | None = None) -> QToolButton:
        b = QToolButton()
        b.setIcon(theme.icon(icon_name, theme.TEXT, 16))
        b.setIconSize(QSize(16, 16))
        b.setToolTip(tip)
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        if kind:
            b.setProperty("kind", kind)
        if slot is not None:
            b.clicked.connect(slot)
        return b

    def _menus(self) -> None:
        mb = self.menuBar()

        def act(menu: QMenu, text: str, keys, slot, *, icon_name: str | None = None, checkable=False) -> QAction:
            a = QAction(text, self)
            if keys:
                a.setShortcuts([QKeySequence(k) for k in (keys if isinstance(keys, (list, tuple)) else [keys])])
                a.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            if icon_name:
                a.setIcon(theme.icon(icon_name, theme.TEXT, 16))
            a.setCheckable(checkable)
            a.triggered.connect(slot)
            menu.addAction(a)
            self.addAction(a)
            return a

        f = mb.addMenu("&File")
        act(f, "Open files…", QKeySequence.StandardKey.Open, self.open_files, icon_name="plus")
        act(f, "Open folder…", "Ctrl+Shift+O", self.open_folder, icon_name="folder")
        f.addSeparator()
        self.act_export = act(f, "Export selected", "Ctrl+E", self.export_selected, icon_name="download")
        self.act_export_all = act(f, "Export all", "Ctrl+Shift+E", self.export_all)
        self.act_cancel = act(f, "Cancel selected export", "Esc", self._escape, icon_name="stop")
        self.act_cancel_all = act(f, "Cancel all exports", "Ctrl+Shift+Esc", self.cancel_all)
        f.addSeparator()
        act(f, "Open output folder", "Ctrl+Shift+F", lambda: self.open_output_folder(self.current))
        act(f, "Remove from queue", QKeySequence.StandardKey.Delete, self.remove_selected, icon_name="trash")
        f.addSeparator()
        act(f, "Quit", QKeySequence.StandardKey.Quit, self.close)

        p = mb.addMenu("&Presets")
        act(p, "Save look as preset…", QKeySequence.StandardKey.Save, lambda: self._preset_action("save"),
            icon_name="save")  # fmt: skip
        act(p, "Reset look to defaults", "Ctrl+R", lambda: self._preset_action("reset"), icon_name="reset")
        act(p, "Apply look to all queued files", "Ctrl+Shift+A", self.apply_to_all)
        p.addSeparator()
        act(p, "Import preset…", None, lambda: self._preset_action("import"), icon_name="download")
        act(p, "Export preset…", None, lambda: self._preset_action("export"), icon_name="upload")
        act(p, "Open presets folder", None, lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(self.config_dir)))

        v = mb.addMenu("&View")
        for k, mode in enumerate(("ascii", "original", "side", "wipe"), 1):
            act(v, MODE_LABEL[mode].title(), str(k), lambda _=False, m=mode: self.set_view_mode(m))
        act(v, "Toggle ASCII / original", "T", self.toggle_original)
        act(v, "Preset gallery", "P", lambda: self.gallery_btn.toggle(), icon_name="palette")
        act(v, "Fit / 1:1 pixels", "Z", lambda: self.fit_btn.toggle(), icon_name="fit")
        v.addSeparator()
        self.act_log = act(v, "Log panel", "Ctrl+L", lambda on: self.log_dock.setVisible(on), checkable=True,
                           icon_name="log")  # fmt: skip
        self.log_dock.visibilityChanged.connect(self.act_log.setChecked)
        act(v, "Full screen", "F11", self.toggle_fullscreen)

        pl = mb.addMenu("P&layback")
        act(pl, "Play / pause", "Space", self.toggle_play)
        act(pl, "Next frame", "Right", lambda: self.step(1))
        act(pl, "Previous frame", "Left", lambda: self.step(-1))
        act(pl, "First frame", "Home", lambda: self.seek(0))
        act(pl, "Last frame", "End", lambda: self.seek(len(self.frames) - 1))
        act(pl, "Loop", "L", lambda: self.btn_loop.toggle())

        h = mb.addMenu("&Help")
        act(h, "Keyboard shortcuts", "F1", self.show_shortcuts)
        act(h, "Show log file", None, self._open_log_file)
        act(h, f"About {APP_NAME}", None, self.show_about)

    # ================================================================== files and queue
    def open_files(self) -> None:
        paths, _ = QFileDialog.getOpenFileNames(self, "Add videos, GIFs or images", self._last_dir(), FILE_FILTER)
        if paths:
            self.qs.setValue("last_dir", os.path.dirname(paths[0]))
            self.add_paths(paths)

    def open_folder(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Add every video/GIF/image in a folder", self._last_dir())
        if folder:
            self.qs.setValue("last_dir", folder)
            self.add_paths([folder])

    def _last_dir(self) -> str:
        d = self.qs.value("last_dir", "", str)
        return d if d and os.path.isdir(d) else os.path.expanduser("~")

    def add_paths(self, paths: list[str]) -> list[QueueItem]:
        files = expand_paths([p for p in paths if p])
        added: list[QueueItem] = []
        for path in files:
            item = self.model.add(path, replace(self.defaults, start=0.0))
            if item is None:
                continue
            added.append(item)
            task = ProbeTask(item.id, item.path, item.settings.max_file_mb)
            task.signals.done.connect(self._probed)
            task.signals.failed.connect(self._probe_failed)
            self.probe_tasks[item.id] = task
            self.probe_pool.start(task)
        skipped = len(files) - len(added)
        if not files:
            self.notify("No supported files found (MP4, MOV, WebM, MKV, GIF, WebP, PNG, JPEG).", warn=True)
        else:
            self.notify(f"Added {len(added)} file{'s' if len(added) != 1 else ''}" +
                        (f", {skipped} already in the queue" if skipped else ""))  # fmt: skip
        if added and self.current is None:
            self.select_item(added[0])
        return added

    def _probed(self, item_id: int, media, thumb, seconds: float) -> None:
        self.probe_tasks.pop(item_id, None)
        item = self.model.update(
            item_id, media=media, thumb=thumb, seconds=None if seconds < 0 else seconds, status=Status.READY
        )
        if item is None:
            return
        log.info("%s: %s", item.name, item.info)
        if item is self.current:
            self._show_item_header()
            self.start_preview()
        self._update_export_bar()

    def _probe_failed(self, item_id: int, message: str) -> None:
        self.probe_tasks.pop(item_id, None)
        item = self.model.update(item_id, status=Status.INVALID, message=message)
        if item is not None:
            log.warning("%s: %s", item.name, message)
            if item is self.current:
                self._show_item_header()
                self._preview_error(message)

    def select_item(self, item: QueueItem) -> None:
        row = self.model.row_of(item.id)
        if row >= 0:
            idx = self.model.index(row)
            self.list.selectionModel().setCurrentIndex(idx, QItemSelectionModel.SelectionFlag.ClearAndSelect)

    def _select_row(self, row: int) -> None:
        item = self.model.items[row] if 0 <= row < len(self.model.items) else None
        if item is self.current:
            return
        self.current = item
        self.cancel_preview()
        self.frames, self.frames_total, self.pos, self.estimate = [], 0, 0, None
        self.preview_plan = None
        self.canvas.set_frame(None, None)
        self.canvas.set_message("")
        if item is not None:
            self.panel.set_settings(item.settings)
            self._show_item_header()
            if item.status == Status.INVALID:
                self._preview_error(item.message)
            elif item.media is not None:
                self.start_preview()
            else:
                self.canvas.set_message("Reading file…")
        self._update_export_bar()
        self._update_queue_buttons()
        self._update_transport()

    def selected_items(self) -> list[QueueItem]:
        rows = sorted({i.row() for i in self.list.selectionModel().selectedIndexes()})
        items = [self.model.items[r] for r in rows if 0 <= r < len(self.model.items)]
        if not items and self.current is not None:
            items = [self.current]
        return items

    def remove_selected(self) -> None:
        items = self.selected_items()
        if not items:
            return
        busy = [it for it in items if it.status.busy]
        if busy and not self.confirm(
            "Remove items?", f"{len(busy)} of them {'is' if len(busy) == 1 else 'are'} exporting. Cancel and remove?"
        ):
            return
        for it in items:
            self._cancel_export(it)
            task = self.probe_tasks.pop(it.id, None)
            if task is not None:
                task.cancel()
            self.cache.drop(it.path)
        row = self.model.row_of(items[0].id)
        self.model.remove([it.id for it in items])
        if self.current in items:
            self.current = None
            if self.model.items:
                self.select_item(self.model.items[min(row, len(self.model.items) - 1)])
            else:
                self._select_row(-1)

    def clear_finished(self) -> None:
        done = [it.id for it in self.model.items if it.status in (Status.DONE, Status.FAILED, Status.CANCELLED,
                                                                  Status.INVALID)]  # fmt: skip
        if self.current is not None and self.current.id in done:
            self.current = None
        self.model.remove(done)
        if self.current is None:
            if self.model.items:
                self.select_item(self.model.items[0])
            else:
                self._select_row(-1)

    def _queue_changed(self) -> None:
        n = len(self.model.items)
        if n and not self.queue_panel.isVisible() and self.splitter.sizes()[0] == 0:
            total = sum(self.splitter.sizes())
            self.queue_panel.setVisible(True)
            side = self.panel.minimumWidth() + 16
            self.splitter.setSizes([270, max(400, total - 270 - side), side])
        self.queue_panel.setVisible(n > 0)
        self.stack.setCurrentIndex(1 if n else 0)
        c = self.model.counts()
        busy = c[Status.QUEUED] + c[Status.EXPORTING]
        parts = [f"{n} file{'s' if n != 1 else ''}"]
        if busy:
            parts.append(f"{busy} exporting")
        self.queue_count.setText("  ·  ".join(parts) if n else "")
        self._update_queue_buttons()
        self._update_export_bar()
        if busy == 0 and self.batch_total:
            done = c[Status.DONE]
            self.notify(f"Batch finished: {done} exported" + (f", {c[Status.FAILED]} failed" if c[Status.FAILED]
                                                              else ""))  # fmt: skip
            self.batch_total = 0
            QApplication.alert(self)

    def _update_queue_buttons(self) -> None:
        items = self.selected_items()
        self.btn_cancel.setEnabled(any(it.status.busy for it in items))
        self.btn_retry.setEnabled(any(it.status in (Status.FAILED, Status.CANCELLED, Status.DONE) for it in items))
        self.btn_folder.setEnabled(self.current is not None)
        self.btn_remove.setEnabled(bool(items))
        self.btn_clear.setEnabled(
            any(it.status in (Status.DONE, Status.FAILED, Status.CANCELLED, Status.INVALID) for it in self.model.items)
        )

    def _queue_menu(self, pos) -> None:
        idx = self.list.indexAt(pos)
        if idx.isValid() and not self.list.selectionModel().isSelected(idx):
            self.select_item(self.model.items[idx.row()])
        items = self.selected_items()
        if not items:
            return
        m = QMenu(self)
        m.addAction(theme.icon("download", theme.TEXT, 16), "Export", self.export_selected).setEnabled(
            any(it.status.exportable for it in items)
        )
        m.addAction(theme.icon("stop", theme.TEXT, 16), "Cancel export", self.cancel_selected).setEnabled(
            any(it.status.busy for it in items)
        )
        m.addAction(theme.icon("retry", theme.TEXT, 16), "Retry", self.retry_selected).setEnabled(
            any(it.status in (Status.FAILED, Status.CANCELLED, Status.DONE) for it in items)
        )
        m.addSeparator()
        m.addAction(theme.icon("folder", theme.TEXT, 16), "Open output folder", lambda: self.open_output_folder(
            items[0]))  # fmt: skip
        m.addAction("Apply current look to selected", lambda: self.apply_to(items))
        m.addSeparator()
        m.addAction(theme.icon("trash", theme.TEXT, 16), "Remove", self.remove_selected)
        m.exec(self.list.viewport().mapToGlobal(pos))

    # ================================================================== settings and presets
    def _settings_edited(self) -> None:
        try:
            s = self.panel.settings()
        except av.SettingsError:
            return
        self.defaults = s
        if self.current is not None:
            self.current.settings = s
            if self.current.status in (Status.DONE, Status.CANCELLED, Status.FAILED):
                pass  # keep the status; retry exports with the new settings
        self.debounce.start()
        self._update_export_bar(estimating=True)

    def apply_preset(self, name: str) -> None:
        try:
            s = apply_preset(self.panel.settings(), self.presets.get(name))
        except (PresetError, av.SettingsError) as e:
            self.error("Preset could not be applied", str(e))
            return
        self.panel.set_settings(s)
        self.panel.show_preset(name)
        self._settings_edited()
        self.notify(f"Preset “{name}” applied")
        self.gallery.set_current(name)

    def apply_to_all(self) -> None:
        self.apply_to(self.model.items)

    def apply_to(self, items: list[QueueItem]) -> None:
        look = preset_values(self.panel.settings())
        n = 0
        for it in items:
            if it.status.busy:
                continue
            it.settings = replace(it.settings, **look)
            n += 1
        self.notify(f"Look applied to {n} item{'s' if n != 1 else ''}")

    def _preset_action(self, action: str) -> None:
        try:
            if action == "save":
                current = self.panel.current_preset()
                suggestion = current if current and not self.presets.is_builtin(current) else "My look"
                name, ok = QInputDialog.getText(self, "Save preset", "Preset name:", text=suggestion)
                if not ok or not name.strip():
                    return
                if name.strip() in self.presets.user and not self.confirm(
                    "Replace preset?", f"A preset called “{name.strip()}” exists. Replace it?"
                ):
                    return
                saved = self.presets.put(name, self.panel.settings())
                self.panel.refresh_presets(saved)
                self.notify(f"Preset “{saved}” saved")
            elif action == "delete":
                name = self.panel.current_preset()
                if (
                    name
                    and not self.presets.is_builtin(name)
                    and self.confirm("Delete preset?", f"Delete the preset “{name}”?")
                ):
                    self.presets.delete(name)
                    self.panel.refresh_presets()
            elif action == "reset":
                self.apply_preset("Default")
            elif action == "import":
                path, _ = QFileDialog.getOpenFileName(self, "Import preset", self._last_dir(), "Presets (*.json)")
                if path:
                    names = self.presets.import_file(path)
                    self.panel.refresh_presets(names[0] if len(names) == 1 else None)
                    if len(names) == 1:
                        self.apply_preset(names[0])
                    self.notify(f"Imported {len(names)} preset{'s' if len(names) != 1 else ''}")
            elif action == "export":
                name = self.panel.current_preset()
                if not name:
                    name, ok = QInputDialog.getText(self, "Export look", "Preset name:", text="My look")
                    if not ok:
                        return
                    name = self.presets.put(name, self.panel.settings())
                    self.panel.refresh_presets(name)
                default = os.path.join(self._last_dir(), f"{name}.json".replace(os.sep, "_"))
                path, _ = QFileDialog.getSaveFileName(self, "Export preset", default, "Presets (*.json)")
                if path:
                    self.presets.export_file(name, path)
                    self.notify(f"Preset exported to {path}")
        except PresetError as e:
            self.error("Preset", str(e))
        except OSError as e:
            self.error("Preset file could not be written", e.strerror or str(e))

    def _show_preset_warnings(self) -> None:
        self.warn(
            "Some presets were skipped",
            "Your presets file contained entries that are not valid and were ignored.",
            "\n".join(self.preset_warnings[:30]),
        )

    # ================================================================== preview
    def cancel_preview(self) -> None:
        self.debounce.stop()
        if self.preview_task is not None:
            self.preview_task.cancel()
            self.preview_task = None

    def start_preview(self) -> None:
        item = self.current
        self.debounce.stop()
        if item is None or item.media is None:
            return
        try:
            settings = av.check_settings(replace(item.settings))
        except av.SettingsError as e:
            self._preview_error(str(e).lstrip("-"))
            return
        self.cancel_preview()
        self.generation += 1
        self.stale = bool(self.frames)
        self.preview_done = False
        self.estimate = None
        task = PreviewTask(self.generation, item.media, settings, self.cache)
        task.signals.planned.connect(self._preview_planned)
        task.signals.frame.connect(self._preview_frame)
        task.signals.finished.connect(self._preview_finished)
        task.signals.estimated.connect(self._preview_estimated)
        task.signals.failed.connect(self._preview_failed)
        self.preview_task = task
        self.canvas.set_badge("rendering…")
        self.preview_pool.start(task)

    def _preview_planned(self, gen: int, plan: av.Plan) -> None:
        if gen != self.generation:
            return
        self.preview_plan = plan
        self.canvas.set_message("")
        self._show_item_header()
        self._update_export_bar(estimating=True)

    def _preview_frame(self, gen: int, index: int, img, original) -> None:
        if gen != self.generation:
            return
        if index == 0:
            self.new_frames = []
        self.new_frames.append((img, original))
        plan = self.preview_plan
        expected = min(plan.frames, 10**6) if plan else index + 1
        self.canvas.set_badge(f"rendering {index + 1}/{expected}")
        if self.stale and len(self.new_frames) <= min(self.pos, len(self.frames) - 1):
            return  # keep showing the previous look at the playhead until the new one reaches it
        self.stale = False
        self.frames = self.new_frames
        self.frames_total = expected
        if not self.playing or index == 0:
            self.pos = min(self.pos, len(self.frames) - 1)
            self._show_pos()
        if self.playing and not self.player.isActive():
            self._start_player()
        self._update_transport()

    def _preview_finished(self, gen: int, count: int, whole: bool, seconds: float) -> None:
        if gen != self.generation:
            return
        self.preview_done = True
        self.stale = False
        self.frames = getattr(self, "new_frames", self.frames)
        self.frames_total = len(self.frames)
        self.canvas.set_badge("")
        plan = self.preview_plan
        if plan is not None and not whole:
            self.canvas.set_badge(f"preview: first {count / float(plan.fps):.1f} s of {plan.seconds:.1f} s")
        log.info("preview: %d frames in %.2f s", count, seconds)
        self.pos = min(self.pos, len(self.frames) - 1)
        self._show_pos()
        self._update_transport()

    def _preview_estimated(self, gen: int, sizes: dict) -> None:
        if gen != self.generation:
            return
        self.estimate = sizes
        self._update_export_bar()

    def _preview_failed(self, gen: int, message: str) -> None:
        if gen != self.generation:
            return
        self._preview_error(message)

    def _preview_error(self, message: str) -> None:
        self.canvas.set_badge("")
        self.frames, self.frames_total = [], 0
        self.canvas.set_frame(None, None)
        self.canvas.set_message(message, "error")
        self.estimate_label.setText(f'<span style="color:{theme.ERROR}">{_esc(message)}</span>')
        self._update_transport()

    # ================================================================== playback
    def _start_player(self) -> None:
        plan = self.preview_plan
        fps = float(plan.fps) if plan else 15.0
        self.player.start(max(10, round(1000 / fps)))

    def _tick(self) -> None:
        if not self.frames or self.stale:
            return
        if self.pos + 1 < len(self.frames):
            self.pos += 1
        elif self.preview_done:
            if self.btn_loop.isChecked() and len(self.frames) > 1:
                self.pos = 0
            else:
                self.set_playing(False)
                return
        else:
            return  # waiting for the renderer
        self._show_pos()
        self._update_transport()

    def _show_pos(self) -> None:
        if not self.frames:
            return
        self.pos = max(0, min(self.pos, len(self.frames) - 1))
        a, o = self.frames[self.pos]
        self.canvas.set_frame(a, o)

    def set_playing(self, on: bool) -> None:
        self.playing = on
        self.btn_play.setIcon(theme.icon("pause" if on else "play", theme.TEXT, 18))
        if on:
            if self.preview_done and self.pos >= len(self.frames) - 1:
                self.pos = 0
            self._start_player()
        else:
            self.player.stop()

    def toggle_play(self) -> None:
        self.set_playing(not self.playing)

    def step(self, delta: int) -> None:
        if not self.frames:
            return
        self.set_playing(False)
        self.pos = (self.pos + delta) % len(self.frames) if self.preview_done else max(
            0, min(len(self.frames) - 1, self.pos + delta))  # fmt: skip
        self._show_pos()
        self._update_transport()

    def seek(self, frame: int) -> None:
        if not self.frames:
            return
        self.pos = max(0, min(frame, len(self.frames) - 1))
        self._show_pos()
        self._update_transport()

    def _update_transport(self) -> None:
        plan = self.preview_plan
        fps = float(plan.fps) if plan else 15.0
        total = max(self.frames_total, len(self.frames))
        self.scrubber.set_state(total, len(self.frames), self.pos)
        self.time_label.setText(f"{clock(self.pos / fps)} / {clock(max(0, total) / fps)}   #{self.pos + 1:>3}")
        enabled = bool(self.frames)
        for w in (self.btn_prev, self.btn_next, self.btn_play, self.scrubber):
            w.setEnabled(enabled)

    def set_view_mode(self, mode: str) -> None:
        self.canvas.set_mode(mode)
        self.view_mode.setValue(mode)

    def toggle_original(self) -> None:
        self.set_view_mode("original" if self.canvas.mode == "ascii" else "ascii")

    def toggle_fullscreen(self) -> None:
        self.showNormal() if self.isFullScreen() else self.showFullScreen()

    def _escape(self) -> None:
        if self.view_stack.currentIndex() == 1:
            self.show_gallery(False)
        elif self.isFullScreen():
            self.showNormal()
        else:
            self.cancel_selected()

    # ================================================================== preset gallery
    def show_gallery(self, on: bool) -> None:
        if on and (self.current is None or self.current.media is None or not self.frames):
            self.notify("Add a file first: the gallery shows its current frame in every preset.", warn=True)
            on = False
        self.gallery_btn.blockSignals(True)
        self.gallery_btn.setChecked(on)
        self.gallery_btn.blockSignals(False)
        self.view_stack.setCurrentIndex(1 if on else 0)
        if on:
            self.refresh_gallery()
            self.gallery.setFocus()
        elif self.gallery_task is not None:
            self.gallery_task.cancel()
            self.gallery_task = None

    def refresh_gallery(self) -> None:
        if self.view_stack.currentIndex() != 1 or self.current is None or not self.frames:
            return
        a, original = self.frames[self.pos]
        src = original or a
        names = [(n, "built-in" if self.presets.is_builtin(n) else "yours") for n in self.presets.names()]
        self.gallery.set_presets(names, self.panel.current_preset() or None)
        if self.gallery_task is not None:
            self.gallery_task.cancel()
        self.gallery_gen += 1
        task = GalleryTask(
            self.gallery_gen,
            self.current.media,
            qimage_to_rgb(src),
            self.current.settings,
            [(n, self.presets.get(n)) for n, _tag in names],
        )
        task.signals.thumb.connect(self._gallery_thumb)
        task.signals.failed.connect(lambda g, n, m: g == self.gallery_gen and self.gallery.set_thumb(n, None, m))
        self.gallery_task = task
        self.gallery_pool.start(task)

    def _gallery_thumb(self, gen: int, name: str, img) -> None:
        if gen == self.gallery_gen:
            self.gallery.set_thumb(name, img)

    def _gallery_chosen(self, name: str) -> None:
        self.apply_preset(name)
        self.gallery.set_current(name)
        self.show_gallery(False)

    # ================================================================== export
    def _formats(self) -> list[str]:
        return [k for k, b in self.format_btns.items() if b.isChecked()]

    def _dest_folder(self) -> str | None:
        return self.dest.currentData() or None

    def _dest_picked(self, _index: int) -> None:
        if self.dest.currentData() == "__choose__":
            folder = QFileDialog.getExistingDirectory(self, "Save exports to", self._last_dir())
            if folder:
                self._set_dest(folder)
            else:
                self.dest.setCurrentIndex(0 if self.dest.count() <= 2 else 2)

    def _set_dest(self, folder: str) -> None:
        while self.dest.count() > 2:
            self.dest.removeItem(2)
        if folder:
            label = os.path.basename(folder.rstrip("/\\")) or folder
            self.dest.addItem(theme.icon("folder", theme.TEXT, 14), label, folder)
            self.dest.setItemData(2, folder, Qt.ItemDataRole.ToolTipRole)
            self.dest.setCurrentIndex(2)
        else:
            self.dest.setCurrentIndex(0)

    def export_selected(self) -> None:
        self.export_items([it for it in self.selected_items() if it.status.exportable])

    def export_all(self) -> None:
        self.export_items([it for it in self.model.items if it.status in (Status.READY, Status.CANCELLED,
                                                                          Status.FAILED)])  # fmt: skip

    def retry_selected(self) -> None:
        self.export_items([it for it in self.selected_items() if it.status in (Status.FAILED, Status.CANCELLED,
                                                                               Status.DONE)])  # fmt: skip

    def export_items(self, items: list[QueueItem]) -> int:
        """Resolve and confirm the output files, then queue one export task per item. Returns tasks started."""
        items = [it for it in items if it.media is not None and not it.status.busy]
        if not items:
            self.notify("Nothing to export: add files first, or wait until they are read.", warn=True)
            return 0
        formats = self._formats()
        if not formats:
            self.warn("Nothing to export", "Choose at least one output format: GIF, MP4 or PNG.")
            return 0
        folder = self._dest_folder()
        if folder and not os.path.isdir(folder):
            self.error("Export folder missing", f"The folder “{folder}” does not exist any more.")
            return 0
        jobs: list[tuple[QueueItem, dict[str, str]]] = []
        problems: list[str] = []
        for it in items:
            try:
                plan = av.plan_conversion(it.media, av.check_settings(replace(it.settings)))
                if plan.frames == 0:
                    raise av.MediaError("the start time is past the end of the clip")
                if "gif" in formats and plan.gif_memory > av.MAX_GIF_BYTES:
                    raise av.MediaError("the GIF would be too large; lower columns, glyph size, fps or duration")
            except (av.MediaError, av.SettingsError) as e:
                msg = str(e).lstrip("-")
                self.model.update(it.id, status=Status.FAILED, message=msg)
                problems.append(f"{it.name}: {msg}")
                continue
            paths = {k: output_path(it.path, folder, ext) for k, _label, ext in FORMATS if k in formats}
            jobs.append((it, paths))
        # same output name planned twice in this batch (e.g. clip.mp4 and clip.gif into one folder)
        seen: set[str] = set()
        for _it, paths in jobs:
            for k, p in paths.items():
                if os.path.normcase(p) in seen:
                    paths[k] = unique_path(p, seen)
                seen.add(os.path.normcase(paths[k]))
        existing = [p for _it, paths in jobs for p in paths.values() if os.path.exists(p)]
        if existing:
            choice = self._ask_overwrite(existing)
            if choice == "cancel":
                return 0
            if choice == "keep":
                taken: set[str] = set()
                for _it, paths in jobs:
                    for k, p in paths.items():
                        if os.path.exists(p) or os.path.normcase(p) in taken:
                            paths[k] = unique_path(p, taken)
                        taken.add(os.path.normcase(paths[k]))
        started = 0
        for it, paths in jobs:
            try:
                targets = av.Targets(
                    gif=av.check_output(paths["gif"], ".gif", it.media.path, True) if "gif" in paths else None,
                    mp4=av.check_output(paths["mp4"], ".mp4", it.media.path, True) if "mp4" in paths else None,
                    poster=av.check_output(paths["png"], ".png", it.media.path, True) if "png" in paths else None,
                )
            except av.MediaError as e:
                self.model.update(it.id, status=Status.FAILED, message=str(e))
                problems.append(f"{it.name}: {e}")
                continue
            task = ExportTask(it.id, it.media, it.settings, targets)
            task.signals.started.connect(self._export_started)
            task.signals.progress.connect(self._export_progress)
            task.signals.done.connect(self._export_done)
            task.signals.failed.connect(self._export_failed)
            task.signals.cancelled.connect(self._export_cancelled)
            self.export_tasks[it.id] = task
            self.model.update(it.id, status=Status.QUEUED, progress=0.0, phase="", message="", outputs=[])
            log.info("queued %s -> %s", it.name, ", ".join(targets.paths()))
            self.export_pool.start(task)
            started += 1
        self.batch_total += started
        if problems:
            self.error(
                "Some files cannot be exported",
                f"{len(problems)} file{'s' if len(problems) != 1 else ''} could not be queued.",
                "\n".join(problems),
            )
        if started:
            self.notify(f"Exporting {started} file{'s' if started != 1 else ''}…")
        return started

    def _ask_overwrite(self, existing: list[str]) -> str:
        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Warning)
        box.setWindowTitle("Files already exist")
        n = len(existing)
        box.setText(f"{n} output file{'s' if n != 1 else ''} already exist{'s' if n == 1 else ''}.")
        box.setInformativeText("Replace them, or keep both and save the new ones with a number added?")
        box.setDetailedText("\n".join(existing))
        replace_btn = box.addButton("Replace", QMessageBox.ButtonRole.DestructiveRole)
        keep_btn = box.addButton("Keep both", QMessageBox.ButtonRole.AcceptRole)
        box.addButton(QMessageBox.StandardButton.Cancel)
        box.setDefaultButton(keep_btn)
        box.exec()
        clicked = box.clickedButton()
        return "replace" if clicked is replace_btn else "keep" if clicked is keep_btn else "cancel"

    def _export_started(self, item_id: int) -> None:
        item = self.model.update(item_id, status=Status.EXPORTING, progress=0.0, phase="render")
        if item is not None:
            log.info("exporting %s", item.name)

    def _export_progress(self, item_id: int, done: int, total: int, phase: str) -> None:
        frac = 0.97 * done / max(1, total) if phase == "render" else 0.98
        self.model.update(item_id, progress=frac, phase=phase, frames_total=total)

    def _export_done(self, item_id: int, written: list) -> None:
        self.export_tasks.pop(item_id, None)
        item = self.model.update(item_id, status=Status.DONE, progress=1.0, outputs=list(written), message="")
        if item is not None:
            sizes = ", ".join(f"{os.path.basename(p)} ({human_bytes(os.path.getsize(p))})" for p in written
                              if os.path.exists(p))  # fmt: skip
            log.info("done %s: %s", item.name, sizes)
            self.notify(f"Saved {sizes}")
        self._update_queue_buttons()

    def _export_failed(self, item_id: int, message: str) -> None:
        self.export_tasks.pop(item_id, None)
        item = self.model.update(item_id, status=Status.FAILED, message=message, progress=0.0)
        if item is not None:
            log.error("%s: %s", item.name, message)
            self.notify(f"{item.name}: {message}", warn=True)
        self._update_queue_buttons()

    def _export_cancelled(self, item_id: int) -> None:
        self.export_tasks.pop(item_id, None)
        item = self.model.update(item_id, status=Status.CANCELLED, progress=0.0)
        if item is not None:
            log.info("cancelled %s", item.name)
        self._update_queue_buttons()

    def _cancel_export(self, item: QueueItem) -> None:
        task = self.export_tasks.get(item.id)
        if task is None:
            return
        task.cancel()
        if item.status == Status.QUEUED and self.export_pool.tryTake(task):
            self._export_cancelled(item.id)  # never started: nothing to clean up

    def cancel_selected(self) -> None:
        for it in self.selected_items():
            if it.status.busy:
                self._cancel_export(it)

    def cancel_all(self) -> None:
        for it in list(self.model.items):
            if it.status.busy:
                self._cancel_export(it)

    def open_output_folder(self, item: QueueItem | None) -> None:
        if item is None:
            return
        target = item.outputs[0] if item.outputs else output_path(item.path, self._dest_folder(), ".gif")
        folder = os.path.dirname(target)
        if os.path.isdir(folder):
            QDesktopServices.openUrl(QUrl.fromLocalFile(folder))

    def _update_export_bar(self, estimating: bool = False) -> None:
        if not hasattr(self, "btn_export"):
            return  # still building the window
        item = self.current
        formats = self._formats()
        ready = [it for it in self.model.items if it.status in (Status.READY, Status.CANCELLED, Status.FAILED)]
        self.btn_export_all.setEnabled(bool(ready) and bool(formats))
        self.btn_export_all.setText(f"Export all ({len(ready)})" if len(ready) > 1 else "Export all")
        sel = [it for it in self.selected_items() if it.status.exportable and it.media is not None]
        self.btn_export.setEnabled(bool(sel) and bool(formats))
        self.btn_export.setText(f"  Export {len(sel)}" if len(sel) > 1 else "  Export")
        plan = self.preview_plan
        if item is None or plan is None:
            self.estimate_label.setText(
                f'<span style="color:{theme.FAINT}">Add a file to see frame count and size estimates</span>'
                if not self.model.items
                else ""
            )
            return
        if not formats:
            self.estimate_label.setText(f'<span style="color:{theme.WARN}">Choose GIF, MP4 or PNG</span>')
            return
        frames = plan.frames
        parts = [f"<b>{frames}</b> frame{'s' if frames != 1 else ''}"]
        sizes = self.estimate or {}
        for key, label, _ext in FORMATS:
            if key not in formats:
                continue
            k = "png" if key == "png" else key
            if k in sizes and not estimating:
                parts.append(f'{label} <span style="color:{theme.ACCENT}">≈ {human_bytes(sizes[k])}</span>')
            else:
                parts.append(f'{label} <span style="color:{theme.FAINT}">estimating…</span>')
        if "gif" in formats and plan.gif_memory > av.MAX_GIF_BYTES:
            parts.append(f'<span style="color:{theme.ERROR}">too long for GIF</span>')
        where = self._dest_folder() or "next to the source"
        self.estimate_label.setText(
            f'<span style="color:{theme.FAINT}">OUTPUT</span>&nbsp;&nbsp; '
            + " &nbsp;·&nbsp; ".join(parts)
            + f' <span style="color:{theme.FAINT}">&nbsp;·&nbsp; {plan.width}×{plan.height} → {_esc(where)}</span>'
        )
        self.estimate_label.setToolTip(
            "Estimated by encoding the first preview frames with the current settings; the real size depends on "
            "how much the picture changes."
        )

    def _show_item_header(self) -> None:
        item = self.current
        if item is None:
            self.title_label.setText("")
            self.geom_label.setText("")
            return
        self.title_label.setText(item.name)
        plan = self.preview_plan
        if plan is not None:
            self.geom_label.setText(
                f"{plan.columns}×{plan.rows} chars  ·  {plan.width}×{plan.height} px  ·  {float(plan.fps):.3g} fps"
                f"  ·  {plan.seconds:.1f} s"
                if not plan.still
                else f"{plan.columns}×{plan.rows} chars  ·  {plan.width}×{plan.height} px  ·  still image"
            )
        else:
            self.geom_label.setText(item.info)

    # ================================================================== drag and drop
    @staticmethod
    def _drop_paths(mime) -> list[str]:
        if not mime.hasUrls():
            return []
        return [u.toLocalFile() for u in mime.urls() if u.isLocalFile() and u.toLocalFile()]

    def dragEnterEvent(self, e) -> None:  # noqa: N802
        paths = self._drop_paths(e.mimeData())
        if paths:
            e.acceptProposedAction()
            if self.model.items:
                self.overlay.show_for(len(paths))
            else:
                self.dropzone.set_hot(True)
        else:
            e.ignore()

    def dragMoveEvent(self, e) -> None:  # noqa: N802
        if self._drop_paths(e.mimeData()):
            e.acceptProposedAction()

    def dragLeaveEvent(self, e) -> None:  # noqa: N802
        self.overlay.hide()
        self.dropzone.set_hot(False)
        super().dragLeaveEvent(e)

    def dropEvent(self, e) -> None:  # noqa: N802
        self.overlay.hide()
        self.dropzone.set_hot(False)
        paths = self._drop_paths(e.mimeData())
        if paths:
            e.acceptProposedAction()
            self.add_paths(paths)
            self.activateWindow()

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        if self.overlay.isVisible():
            self.overlay.setGeometry(self.centralWidget().rect())

    # ================================================================== dialogs and messages
    def notify(self, text: str, warn: bool = False) -> None:
        self.statusBar().showMessage(("⚠  " if warn else "") + text, 8000)
        (log.warning if warn else log.info)("%s", text)

    def error(self, title: str, text: str, details: str | None = None) -> None:
        self._box(QMessageBox.Icon.Critical, title, text, details)

    def warn(self, title: str, text: str, details: str | None = None) -> None:
        self._box(QMessageBox.Icon.Warning, title, text, details)

    def _box(self, icon, title: str, text: str, details: str | None) -> None:
        box = QMessageBox(icon, title, text[:1].upper() + text[1:] if text else text, QMessageBox.StandardButton.Ok,
                          self)  # fmt: skip
        if details:
            box.setDetailedText(details)
        box.exec()

    def confirm(self, title: str, text: str) -> bool:
        return (
            QMessageBox.question(self, title, text, QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
            == QMessageBox.StandardButton.Yes
        )

    def show_shortcuts(self) -> None:
        rows = [
            ("Ctrl+O", "Add files"), ("Ctrl+Shift+O", "Add a folder"), ("Drag & drop", "Add files or folders"),
            ("Space", "Play / pause"), ("← / →", "Previous / next frame"), ("Home / End", "First / last frame"),
            ("1 2 3 4", "ASCII · original · side by side · wipe"), ("T", "Toggle ASCII / original"),
            ("Z / double-click", "Fit / 1:1 pixels"), ("L", "Loop"), ("Ctrl+E", "Export selected"),
            ("Ctrl+Shift+E", "Export all"), ("Esc", "Cancel selected export"), ("Delete", "Remove from queue"),
            ("Ctrl+S", "Save look as preset"), ("Ctrl+R", "Reset look"), ("Ctrl+L", "Log panel"),
            ("F11", "Full screen"),
        ]  # fmt: skip
        html = (
            "<table cellspacing='0' cellpadding='4'>"
            + "".join(
                f"<tr><td style='color:{theme.ACCENT};font-family:monospace;padding-right:18px'>{k}</td>"
                f"<td>{v}</td></tr>"
                for k, v in rows
            )
            + "</table>"
        )
        d = QDialog(self)
        d.setWindowTitle("Keyboard shortcuts")
        lay = QVBoxLayout(d)
        lab = QLabel(html)
        lab.setTextFormat(Qt.TextFormat.RichText)
        lay.addWidget(lab)
        ok = QPushButton("Close")
        ok.clicked.connect(d.accept)
        lay.addWidget(ok, 0, Qt.AlignmentFlag.AlignRight)
        d.exec()

    def show_about(self) -> None:
        QMessageBox.about(
            self,
            f"About {APP_NAME}",
            f"<b>{APP_NAME}</b> {__version__}<br>Turns videos, GIFs and images into ASCII-art animations and "
            "exports them as GIF, MP4 or PNG.<br><br>Uses the same renderer as butterfly.py, flower.py and hand.py."
            f"<br><br>Settings and presets: <code>{_esc(self.config_dir)}</code>",
        )

    def _open_log_file(self) -> None:
        path = os.path.join(self.config_dir, "ascii_gui.log")
        if os.path.exists(path):
            QDesktopServices.openUrl(QUrl.fromLocalFile(path))
        else:
            self.notify("No log file yet.")

    def _append_log(self, line: str) -> None:
        self.log_view.appendPlainText(line)

    # ================================================================== state
    def save_state(self) -> None:
        qs = self.qs
        qs.setValue("geometry", self.saveGeometry())
        qs.setValue("window_state", self.saveState())
        qs.setValue("splitter", self.splitter.saveState())
        qs.setValue("settings", json.dumps(self.defaults.to_dict()))
        qs.setValue("formats", ",".join(self._formats()))
        qs.setValue("dest", self._dest_folder() or "")
        qs.setValue("view_mode", self.canvas.mode)
        qs.setValue("fit", self.canvas.fit)
        qs.setValue("loop", self.btn_loop.isChecked())
        qs.setValue("sections", json.dumps(self.panel.expanded_sections()))
        qs.sync()

    def restore_state(self) -> None:
        qs = self.qs
        geom = qs.value("geometry")
        if isinstance(geom, QByteArray) and not geom.isEmpty():
            self.restoreGeometry(geom)
        else:
            self.resize(1440, 860)
        state = qs.value("window_state")
        if isinstance(state, QByteArray):
            self.restoreState(state)
        split = qs.value("splitter")
        if isinstance(split, QByteArray):
            self.splitter.restoreState(split)
        try:
            data = json.loads(qs.value("settings", "{}", str) or "{}")
            self.defaults = replace(av.Settings.from_dict(data), start=0.0)
        except (ValueError, TypeError):  # corrupt or from an older version: start from the defaults
            self.defaults = av.Settings()
        self.panel.set_settings(self.defaults)
        formats = (qs.value("formats", "gif", str) or "").split(",")
        for k, b in self.format_btns.items():
            b.setChecked(k in formats)
        dest = qs.value("dest", "", str)
        self._set_dest(dest if dest and os.path.isdir(dest) else "")
        self.set_view_mode(qs.value("view_mode", "ascii", str) or "ascii")
        fit = qs.value("fit", True, bool)
        self.fit_btn.setChecked(not fit)
        self.btn_loop.setChecked(qs.value("loop", True, bool))
        try:
            sections = json.loads(qs.value("sections", "{}", str) or "{}")
            if isinstance(sections, dict):
                self.panel.set_expanded_sections(sections)
        except ValueError:
            pass
        self.set_playing(True)

    def closeEvent(self, e: QCloseEvent) -> None:  # noqa: N802
        busy = [it for it in self.model.items if it.status.busy]
        if busy and not self.confirm(
            "Quit?", f"{len(busy)} export{'s are' if len(busy) != 1 else ' is'} still running. Cancel and quit?"
        ):
            e.ignore()
            return
        self.save_state()
        self.cancel_all()
        self.cancel_preview()
        for task in list(self.probe_tasks.values()):
            task.cancel()
        self.player.stop()
        for pool in (self.preview_pool, self.export_pool, self.probe_pool):
            pool.clear()
            pool.waitForDone(5000)
        logging.getLogger("asciigui").removeHandler(self.log_bridge)
        e.accept()


def qimage_to_rgb(img) -> np.ndarray:
    """QImage -> (h, w, 3) uint8 array (a copy)."""
    img = img.convertToFormat(QImage.Format.Format_RGB888)
    w, h, bpl = img.width(), img.height(), img.bytesPerLine()
    raw = np.frombuffer(img.constBits(), np.uint8, count=bpl * h).reshape(h, bpl)
    return raw[:, : w * 3].reshape(h, w, 3).copy()


def _esc(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
