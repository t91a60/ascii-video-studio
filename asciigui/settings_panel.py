"""The grouped settings panel. It edits an ascii_video.Settings; every widget range matches the CLI limits, and
the result is always passed through check_settings before it reaches a worker."""

from __future__ import annotations

from dataclasses import replace

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMenu,
    QScrollArea,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

import ascii_video as av

from . import theme
from .presets import PresetStore
from .widgets import Section, Segmented, SliderSpin, Swatch

CHARSET_LABEL = {
    "classic": "Classic",
    "simple": "Simple",
    "dense": "Dense (70 levels)",
    "blocks": "Blocks ░▒▓█",
    "binary": "Binary 01",
    "dots": "Dots ·•oO",
}
SWATCHES = [
    ("source", None, "Source colours (keeps the clip's colours)"),
    ("mono", "#ebf2ff", "Mono – cool white"),
    ("green", "#59ff73", "Phosphor green"),
    ("amber", "#ffb840", "Amber terminal"),
    ("cyan", "#59d9ff", "Cyan"),
    ("pink", "#ff73bf", "Pink"),
]
DEFAULTS = av.Settings()


def _row(label: str, widget: QWidget, tooltip: str = "") -> QWidget:
    w = QWidget()
    lay = QHBoxLayout(w)
    lay.setContentsMargins(0, 2, 0, 2)
    lay.setSpacing(10)
    lab = QLabel(label)
    lab.setMinimumWidth(88)
    lab.setToolTip(tooltip)
    widget.setToolTip(tooltip)
    lay.addWidget(lab)
    lay.addWidget(widget, 1)
    return w


class SettingsPanel(QWidget):
    changed = Signal()  # any setting edited by the user
    presetChosen = Signal(str)  # noqa: N815
    presetAction = Signal(str)  # noqa: N815  ("save", "delete", "import", "export", "reset")

    def __init__(self, presets: PresetStore) -> None:
        super().__init__()
        self.presets = presets
        self._loading = False
        self._custom_color = "#ff3df0"
        self._settings = av.Settings()

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        outer.addWidget(scroll)
        body = QWidget()
        scroll.setWidget(body)
        self.lay = QVBoxLayout(body)
        self.lay.setContentsMargins(12, 12, 12, 12)
        self.lay.setSpacing(10)

        self._build_presets()
        self._build_size()
        self._build_chars()
        self._build_color()
        self._build_effects()
        self._build_output()
        self.lay.addStretch(1)
        self._scroll, self._body = scroll, body
        self.sections = {
            "size": self.sec_size,
            "chars": self.sec_chars,
            "color": self.sec_color,
            "effects": self.sec_fx,
            "output": self.sec_out,
        }
        self.set_settings(av.Settings())
        # never narrower than the controls: the spin boxes on the right must stay fully visible
        self.setMinimumWidth(body.minimumSizeHint().width() + scroll.verticalScrollBar().sizeHint().width() + 6)

    # ------------------------------------------------------------------ building
    def _build_presets(self) -> None:
        card = QWidget()
        card.setObjectName("Card")
        card.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        head = QLabel("PRESET")
        head.setProperty("role", "section")
        lay.addWidget(head)
        row = QHBoxLayout()
        row.setSpacing(6)
        self.preset_box = QComboBox()
        self.preset_box.setToolTip(
            "Named looks. Pick one to apply it; your own presets are listed below the built-ins."
        )
        self.preset_box.setMinimumWidth(150)
        self.preset_box.activated.connect(self._preset_picked)
        row.addWidget(self.preset_box, 1)
        save = QToolButton()
        save.setIcon(theme.icon("save", theme.TEXT, 16))
        save.setToolTip("Save the current look as a preset (Ctrl+S)")
        save.clicked.connect(lambda: self.presetAction.emit("save"))
        row.addWidget(save)
        more = QToolButton()
        more.setIcon(theme.icon("more", theme.TEXT, 16))
        more.setToolTip("More preset actions")
        more.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        menu = QMenu(more)
        for key, text, icon_name in (
            ("reset", "Reset look to defaults", "reset"),
            ("import", "Import preset file…", "download"),
            ("export", "Export this preset…", "upload"),
            ("delete", "Delete this preset", "trash"),
        ):
            act = menu.addAction(theme.icon(icon_name, theme.TEXT, 16), text)
            act.triggered.connect(lambda _=False, k=key: self.presetAction.emit(k))
            if key == "delete":
                self.delete_action = act
            if key == "export":
                self.export_action = act
        more.setMenu(menu)
        row.addWidget(more)
        lay.addLayout(row)
        self.lay.addWidget(card)
        self.refresh_presets()

    def _build_size(self) -> None:
        s = self.sec_size = Section("Size && timing", "film")
        self.columns = s.add(
            SliderSpin(
                "Columns",
                av.MIN_COLUMNS,
                av.MAX_COLUMNS,
                DEFAULTS.columns,
                decimals=0,
                step=1,
                tooltip="Characters per line. More columns = more detail and a bigger output.",
            )
        )
        self.font_size = s.add(
            SliderSpin(
                "Glyph size",
                4,
                64,
                DEFAULTS.font_size,
                decimals=0,
                step=1,
                suffix=" px",
                slider_hi=32,
                tooltip="Size of one character in pixels. Output width ≈ columns × glyph width.",
            )
        )
        self.fps = s.add(
            SliderSpin(
                "Frame rate",
                1,
                av.MAX_FPS,
                DEFAULTS.fps,
                decimals=0,
                step=1,
                suffix=" fps",
                tooltip="Output frame rate. GIF delays are in 1/100 s, so 15 fps plays at exactly 14.3 fps.",
            )
        )
        self.start = s.add(
            SliderSpin(
                "Start",
                0,
                24 * 3600,
                0,
                decimals=2,
                step=0.1,
                suffix=" s",
                slider_hi=60,
                tooltip="Skip this many seconds at the beginning of the clip.",
            )
        )
        self.duration = s.add(
            SliderSpin(
                "Duration",
                0.1,
                av.HARD_MAX_SECONDS,
                DEFAULTS.max_seconds,
                decimals=1,
                step=0.5,
                suffix=" s",
                slider_hi=60,
                tooltip=f"Convert at most this many seconds (limit {av.HARD_MAX_SECONDS:g} s, like the CLI).",
            )
        )
        self.fps_note = QLabel()
        self.fps_note.setProperty("role", "faint")
        s.add(self.fps_note)
        # font file
        frow = QWidget()
        fl = QHBoxLayout(frow)
        fl.setContentsMargins(0, 2, 0, 2)
        fl.setSpacing(6)
        lab = QLabel("Font file")
        lab.setMinimumWidth(88)
        self.font_edit = QLineEdit()
        self.font_edit.setPlaceholderText("default monospace")
        self.font_edit.setReadOnly(True)
        self.font_edit.setToolTip("Optional monospaced .ttf/.otf. Empty = Consolas / DejaVu Sans Mono.")
        pick = QToolButton()
        pick.setIcon(theme.icon("folder", theme.TEXT, 15))
        pick.setToolTip("Choose a monospaced font file")
        pick.clicked.connect(self._pick_font)
        clear = QToolButton()
        clear.setIcon(theme.icon("x", theme.TEXT, 15))
        clear.setToolTip("Use the default font")
        clear.clicked.connect(lambda: self._set_font(None))
        fl.addWidget(lab)
        fl.addWidget(self.font_edit, 1)
        fl.addWidget(pick)
        fl.addWidget(clear)
        s.add(frow)
        self.lay.addWidget(s)
        for w in (self.columns, self.font_size, self.fps, self.start, self.duration):
            w.valueChanged.connect(self._edited)

    def _build_chars(self) -> None:
        s = self.sec_chars = Section("Characters", "ascii")
        self.charset = QComboBox()
        for key, label in CHARSET_LABEL.items():
            self.charset.addItem(label, key)
        self.charset.addItem("Custom…", "custom")
        self.charset.currentIndexChanged.connect(self._charset_changed)
        s.add(_row("Character set", self.charset, "Characters from dark to bright."))
        self.custom = QLineEdit()
        self.custom.setPlaceholderText("your characters, dark → bright, e.g.  .:-=+*#%@")
        self.custom.setFont(theme.mono_font(10))
        self.custom.setMaxLength(128)
        self.custom.textEdited.connect(self._custom_edited)
        self.custom_row = s.add(_row("Custom", self.custom, "2-128 printable characters, darkest first."))
        self.ramp_view = QLabel()
        self.ramp_view.setFont(theme.mono_font(13, bold=True))
        self.ramp_view.setStyleSheet(
            f"background:{theme.BG}; border:1px solid {theme.BORDER}; border-radius:6px; padding:6px 8px;"
        )
        self.ramp_view.setToolTip("The ramp as it will be used: darkest cells on the left, brightest on the right.")
        s.add(self.ramp_view)
        self.message = QLineEdit()
        self.message.setPlaceholderText("optional text written over the brightest parts")
        self.message.setMaxLength(256)
        self.message.textEdited.connect(self._edited)
        s.add(_row("Message", self.message, "Text tiled over cells brighter than 'Message level'."))
        self.message_level = s.add(
            SliderSpin(
                "Message level",
                0,
                1.5,
                DEFAULTS.message_level,
                step=0.05,
                tooltip="Brightness above which the message replaces the characters (above 1 = never).",
            )
        )
        self.intro = s.add(
            SliderSpin(
                "Glitch intro",
                0,
                av.HARD_MAX_SECONDS,
                0,
                decimals=1,
                step=0.1,
                suffix=" s",
                slider_hi=5,
                tooltip="Cells appear with a glitch effect during the first seconds.",
            )
        )
        self.message_level.valueChanged.connect(self._edited)
        self.intro.valueChanged.connect(self._edited)
        self.lay.addWidget(s)

    def _build_color(self) -> None:
        s = self.sec_color = Section("Colour && tone", "palette")
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 2, 0, 6)
        rl.setSpacing(4)
        lab = QLabel("Colour")
        lab.setMinimumWidth(88)
        rl.addWidget(lab)
        self.swatch_group = QButtonGroup(self)
        self.swatches: dict[str, Swatch] = {}
        for value, color, tip in [*SWATCHES, ("custom", self._custom_color, "Custom tint… (click to pick)")]:
            sw = Swatch(value, color, tip)
            self.swatch_group.addButton(sw)
            self.swatches[value] = sw
            rl.addWidget(sw)
            sw.clicked.connect(lambda _=False, v=value: self._swatch(v))
        rl.addStretch(1)
        s.add(row)
        self.saturation = s.add(
            SliderSpin(
                "Saturation",
                0,
                4,
                DEFAULTS.saturation,
                step=0.05,
                tooltip="Colour strength (source colours only).",
            )
        )
        self.brightness = s.add(
            SliderSpin("Brightness", 0.05, 4, DEFAULTS.brightness, step=0.05, slider_hi=3, tooltip="Overall gain.")
        )
        self.gamma = s.add(
            SliderSpin(
                "Gamma",
                0.1,
                4,
                DEFAULTS.gamma,
                step=0.05,
                slider_hi=2.5,
                tooltip="Below 1 brightens mid-tones, above 1 darkens them.",
            )
        )
        self.black = s.add(
            SliderSpin(
                "Black level",
                0,
                0.9,
                DEFAULTS.black,
                step=0.01,
                tooltip="Cells darker than this stay empty (cleaner background).",
            )
        )
        self.detail = s.add(
            SliderSpin(
                "Detail",
                0,
                1,
                DEFAULTS.detail,
                step=0.05,
                tooltip="0 = average of each cell, 1 = its brightest spot (keeps thin lines and sparks).",
            )
        )
        checks = QWidget()
        cl = QHBoxLayout(checks)
        cl.setContentsMargins(0, 4, 0, 0)
        cl.setSpacing(18)
        self.auto_levels = QCheckBox("Auto levels")
        self.auto_levels.setToolTip("Brighten dim clips automatically (smoothly, never darkens).")
        self.invert = QCheckBox("Invert")
        self.invert.setToolTip("For dark subjects on a bright background.")
        cl.addWidget(self.auto_levels)
        cl.addWidget(self.invert)
        cl.addStretch(1)
        s.add(checks)
        for w in (self.saturation, self.brightness, self.gamma, self.black, self.detail):
            w.valueChanged.connect(self._edited)
        self.auto_levels.toggled.connect(self._edited)
        self.invert.toggled.connect(self._edited)
        self.lay.addWidget(s)

    def _build_effects(self) -> None:
        s = self.sec_fx = Section("Effects", "sparkle")
        self.bloom = Segmented(
            [
                ("off", "Off", "No glow (fastest, crisp)"),
                ("soft", "Soft", "Gentle glow around bright characters"),
                ("strong", "Strong", "Neon glow"),
            ]
        )
        self.bloom.changed.connect(self._edited)
        s.add(_row("Bloom", self.bloom, "Glow pass over the characters."))
        self.smooth = s.add(
            SliderSpin(
                "Smoothing",
                0,
                0.9,
                DEFAULTS.smooth,
                step=0.05,
                tooltip="Temporal smoothing: less flicker, slightly softer motion.",
            )
        )
        self.smooth.valueChanged.connect(self._edited)
        self.edges = QCheckBox("Edge characters  - / | \\")
        self.edges.setToolTip("Draw line characters along strong brightness contours.")
        self.edges.toggled.connect(self._edited)
        s.add(self.edges)
        self.lay.addWidget(s)

    def _build_output(self) -> None:
        s = self.sec_out = Section("GIF && poster", "image", expanded=False)
        self.colors = s.add(
            SliderSpin(
                "GIF colours",
                2,
                256,
                DEFAULTS.colors,
                decimals=0,
                step=1,
                tooltip="Palette size per frame. Fewer colours = smaller file, more banding.",
            )
        )
        self.tolerance = s.add(
            SliderSpin(
                "Reuse tolerance",
                0,
                64,
                DEFAULTS.gif_tolerance,
                decimals=0,
                step=1,
                tooltip="Pixels that changed less than this (per channel) are reused from the previous frame.\n"
                "0 = exact, higher = smaller GIF.",
            )
        )
        self.dither = QCheckBox("Dither GIF palette")
        self.dither.setToolTip("Smoother glow gradients, bigger file.")
        s.add(self.dither)
        self.poster_at = s.add(
            SliderSpin(
                "Poster at",
                0,
                24 * 3600,
                DEFAULTS.poster_at,
                decimals=2,
                step=0.1,
                suffix=" s",
                slider_hi=30,
                tooltip="Time (from the start of the trimmed clip) of the frame saved as PNG poster.",
            )
        )
        self.max_mb = s.add(
            SliderSpin(
                "Input limit",
                1,
                av.HARD_MAX_FILE_MB,
                DEFAULTS.max_file_mb,
                decimals=0,
                step=50,
                suffix=" MB",
                slider_hi=2048,
                tooltip="Largest accepted input file (same safety limit as --max-file-mb).",
            )
        )
        for w in (self.colors, self.tolerance, self.poster_at, self.max_mb):
            w.valueChanged.connect(self._edited)
        self.dither.toggled.connect(self._edited)
        self.lay.addWidget(s)

    # ------------------------------------------------------------------ presets
    def refresh_presets(self, select: str | None = None) -> None:
        self.preset_box.blockSignals(True)
        self.preset_box.clear()
        for name in self.presets.names():
            self.preset_box.addItem(name, name)
            if not self.presets.is_builtin(name):
                self.preset_box.setItemData(self.preset_box.count() - 1, "Your preset", Qt.ItemDataRole.ToolTipRole)
        builtins = sum(1 for n in self.presets.names() if self.presets.is_builtin(n))
        if builtins < self.preset_box.count():
            self.preset_box.insertSeparator(builtins)
        self.preset_box.addItem("— custom —", "")
        self.preset_box.blockSignals(False)
        self.show_preset(select if select is not None else self.presets.match(self._settings))

    def show_preset(self, name: str | None) -> None:
        idx = self.preset_box.findData(name or "")
        self.preset_box.blockSignals(True)
        self.preset_box.setCurrentIndex(idx if idx >= 0 else self.preset_box.count() - 1)
        self.preset_box.blockSignals(False)
        user = bool(name) and not self.presets.is_builtin(name)
        self.delete_action.setEnabled(user)
        self.export_action.setEnabled(bool(name))

    def current_preset(self) -> str:
        return self.preset_box.currentData() or ""

    def _preset_picked(self, _index: int) -> None:
        name = self.preset_box.currentData()
        if name:
            self.presetChosen.emit(name)

    # ------------------------------------------------------------------ values
    def settings(self) -> av.Settings:
        """The settings shown in the panel (validated)."""
        key = self.charset.currentData()
        charset = self.custom.text() if key == "custom" else key
        color = self._color_value()
        s = replace(
            self._settings,
            columns=int(self.columns.value()),
            font_size=int(self.font_size.value()),
            fps=float(self.fps.value()),
            start=float(self.start.value()),
            max_seconds=float(self.duration.value()),
            font=self.font_edit.text() or None,
            charset=charset,
            message=self.message.text(),
            message_level=self.message_level.value(),
            intro=self.intro.value(),
            color=color,
            saturation=self.saturation.value(),
            brightness=self.brightness.value(),
            gamma=self.gamma.value(),
            black=self.black.value(),
            detail=self.detail.value(),
            auto_levels=self.auto_levels.isChecked(),
            invert=self.invert.isChecked(),
            bloom=self.bloom.value(),
            smooth=self.smooth.value(),
            edges=self.edges.isChecked(),
            colors=int(self.colors.value()),
            gif_tolerance=int(self.tolerance.value()),
            dither=self.dither.isChecked(),
            poster_at=self.poster_at.value(),
            max_file_mb=self.max_mb.value(),
        )
        return av.check_settings(s)

    def set_settings(self, s: av.Settings) -> None:
        self._loading = True
        try:
            self._settings = s
            self.columns.setValue(s.columns)
            self.font_size.setValue(s.font_size)
            self.fps.setValue(s.fps)
            self.start.setValue(s.start)
            self.duration.setValue(s.max_seconds)
            self.font_edit.setText(s.font or "")
            self.font_edit.setToolTip(s.font or "default monospace font")
            idx = self.charset.findData(s.charset)
            if idx < 0:
                idx = self.charset.findData("custom")
                self.custom.setText(s.charset)
            self.charset.setCurrentIndex(idx)
            self.custom_row.setVisible(self.charset.currentData() == "custom")
            self.message.setText(s.message)
            self.message_level.setValue(s.message_level)
            self.intro.setValue(s.intro)
            if s.color.startswith("#"):
                self._custom_color = s.color
                self.swatches["custom"].color = s.color
                self.swatches["custom"].setChecked(True)
            else:
                self.swatches[s.color].setChecked(True)
            self.saturation.setValue(s.saturation)
            self.brightness.setValue(s.brightness)
            self.gamma.setValue(s.gamma)
            self.black.setValue(s.black)
            self.detail.setValue(s.detail)
            self.auto_levels.setChecked(s.auto_levels)
            self.invert.setChecked(s.invert)
            self.bloom.setValue(s.bloom)
            self.smooth.setValue(s.smooth)
            self.edges.setChecked(s.edges)
            self.colors.setValue(s.colors)
            self.tolerance.setValue(s.gif_tolerance)
            self.dither.setChecked(s.dither)
            self.poster_at.setValue(s.poster_at)
            self.max_mb.setValue(s.max_file_mb)
        finally:
            self._loading = False
        self._refresh_derived()
        self.show_preset(self.presets.match(s))

    # ------------------------------------------------------------------ reactions
    def _edited(self, *_args) -> None:
        if self._loading:
            return
        try:
            self._settings = self.settings()
        except av.SettingsError:
            self._refresh_derived()
            return  # an invalid custom charset: wait until it is fixed
        self._refresh_derived()
        self.show_preset(self.presets.match(self._settings))
        self.changed.emit()

    def _refresh_derived(self) -> None:
        key = self.charset.currentData()
        ramp = self.custom.text() if key == "custom" else av.CHARSETS.get(key, "")
        ok = 2 <= len(ramp) <= 128 and ramp.isprintable()
        self.custom.setProperty("invalid", key == "custom" and not ok)
        self.custom.style().unpolish(self.custom)
        self.custom.style().polish(self.custom)
        fm = QFontMetrics(self.ramp_view.font())
        shown = fm.elidedText(ramp, Qt.TextElideMode.ElideRight, max(60, self.ramp_view.width() - 20))
        color = theme.tint_preview(self._color_value())
        self.ramp_view.setText(
            f'<span style="color:{color}">{_html(shown)}</span>'
            if ok
            else f'<span style="color:{theme.ERROR}">needs 2-128 printable characters</span>'
        )
        delay = av.gif_delay_cs(self.fps.value())
        self.fps_note.setText(f"GIF plays at {100 / delay:.3g} fps (frame delay {delay * 10} ms)")
        s = self._settings
        self.sec_size.set_summary(f"{int(self.columns.value())} col · {self.fps.value():g} fps")
        self.sec_chars.set_summary(CHARSET_LABEL.get(key, "custom").split(" ")[0])
        self.sec_color.set_summary(s.color if not s.color.startswith("#") else s.color.upper())
        self.sec_fx.set_summary(f"bloom {self.bloom.value()}" + (" · edges" if self.edges.isChecked() else ""))
        self.sec_out.set_summary(f"{int(self.colors.value())} colours")

    def _color_value(self) -> str:
        for value, sw in self.swatches.items():
            if sw.isChecked():
                return self._custom_color if value == "custom" else value
        return "source"

    def _swatch(self, value: str) -> None:
        if value == "custom":
            c = QColorDialog.getColor(QColor(self._custom_color), self, "Custom tint")
            if c.isValid():
                self._custom_color = c.name()
                self.swatches["custom"].color = self._custom_color
            self.swatches["custom"].setChecked(True)
            self.swatches["custom"].update()
        self._edited()

    def _charset_changed(self, _index: int) -> None:
        custom = self.charset.currentData() == "custom"
        self.custom_row.setVisible(custom)
        if custom and not self.custom.text():
            self.custom.setText(self._settings.ramp)
        self._edited()

    def _custom_edited(self, _text: str) -> None:
        self._edited()

    def _pick_font(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Monospaced font", "", "Fonts (*.ttf *.otf *.ttc);;All files (*)")
        if path:
            self._set_font(path)

    def _set_font(self, path: str | None) -> None:
        self.font_edit.setText(path or "")
        self.font_edit.setToolTip(path or "default monospace font")
        self._edited()

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        self._refresh_derived()

    def expanded_sections(self) -> dict[str, bool]:
        return {k: s.expanded for k, s in self.sections.items()}

    def set_expanded_sections(self, state: dict) -> None:
        for k, on in state.items():
            if k in self.sections and isinstance(on, bool):
                self.sections[k].set_expanded(on)


def _html(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace(" ", "&nbsp;")
