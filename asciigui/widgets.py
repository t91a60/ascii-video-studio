"""Custom widgets: labelled slider+spin box, collapsible section, segmented buttons, colour swatches, the
animated drop zone, the preview canvas (ASCII / original / side by side / wipe), the scrubber and the queue
item delegate."""

from __future__ import annotations

import numpy as np
from PySide6.QtCore import QEvent, QPointF, QRect, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import (
    QBrush,
    QColor,
    QConicalGradient,
    QFontMetrics,
    QImage,
    QLinearGradient,
    QMouseEvent,
    QPainter,
    QPainterPath,
    QPen,
    QRadialGradient,
)
from PySide6.QtWidgets import (
    QAbstractButton,
    QApplication,
    QButtonGroup,
    QDoubleSpinBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSizePolicy,
    QSlider,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import theme
from .models import QueueItem, Status


# ----------------------------------------------------------------------------- slider + spin box
class SliderSpin(QWidget):
    """Label, slider and spin box bound together. Double-click the label to reset to the default."""

    valueChanged = Signal(float)  # noqa: N815 (Qt naming)

    def __init__(
        self,
        label: str,
        lo: float,
        hi: float,
        default: float,
        *,
        decimals: int = 2,
        step: float = 0.05,
        suffix: str = "",
        tooltip: str = "",
        slider_lo: float | None = None,
        slider_hi: float | None = None,
    ) -> None:
        super().__init__()
        self.default, self.decimals = default, decimals
        self.k = 10**decimals
        self.label = QLabel(label)
        self.label.setMinimumWidth(84)
        self.label.setToolTip((tooltip + "\n" if tooltip else "") + "Double-click to reset.")
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setMinimumWidth(70)
        self.slider.setRange(
            round((lo if slider_lo is None else slider_lo) * self.k),
            round((hi if slider_hi is None else slider_hi) * self.k),
        )
        self.slider.setSingleStep(max(1, round(step * self.k)))
        self.slider.setPageStep(max(1, round(step * 5 * self.k)))
        self.slider.setFocusPolicy(Qt.FocusPolicy.NoFocus)  # keyboard: use the spin box; wheel: see NoWheel
        self.spin = QDoubleSpinBox()
        self.spin.setRange(lo, hi)
        self.spin.setDecimals(decimals)
        self.spin.setSingleStep(step)
        self.spin.setSuffix(suffix)
        self.spin.setKeyboardTracking(False)
        self.spin.setButtonSymbols(QDoubleSpinBox.ButtonSymbols.NoButtons)
        self.spin.setAlignment(Qt.AlignmentFlag.AlignRight)
        self.spin.setFixedWidth(66)
        for w in (self.slider, self.spin):
            w.setToolTip(tooltip)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 2, 0, 2)
        lay.setSpacing(10)
        lay.addWidget(self.label)
        lay.addWidget(self.slider, 1)
        lay.addWidget(self.spin)
        self.slider.valueChanged.connect(self._from_slider)
        self.spin.valueChanged.connect(self._from_spin)
        self.label.installEventFilter(self)
        self.setValue(default)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.label and event.type() == QEvent.Type.MouseButtonDblClick:
            self.setValue(self.default, emit=True)
            return True
        return super().eventFilter(obj, event)

    def value(self) -> float:
        return round(self.spin.value(), self.decimals)

    def setValue(self, v: float, emit: bool = False) -> None:  # noqa: N802
        old = self.value()
        for w in (self.slider, self.spin):
            w.blockSignals(True)
        self.spin.setValue(v)
        self.slider.setValue(round(self.spin.value() * self.k))
        for w in (self.slider, self.spin):
            w.blockSignals(False)
        if emit and self.value() != old:
            self.valueChanged.emit(self.value())

    def _from_slider(self, raw: int) -> None:
        self.spin.blockSignals(True)
        self.spin.setValue(raw / self.k)
        self.spin.blockSignals(False)
        self.valueChanged.emit(self.value())

    def _from_spin(self, v: float) -> None:
        self.slider.blockSignals(True)
        self.slider.setValue(round(v * self.k))
        self.slider.blockSignals(False)
        self.valueChanged.emit(self.value())


# ----------------------------------------------------------------------------- collapsible section
class Section(QWidget):
    toggled = Signal(bool)

    def __init__(self, title: str, icon_name: str, *, expanded: bool = True) -> None:
        super().__init__()
        self.setObjectName("Card")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.header = QToolButton()
        self.header.setProperty("kind", "section")
        self.header.setText(title)
        self.header.setCheckable(False)
        self.header.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.header.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.header.setCursor(Qt.CursorShape.PointingHandCursor)
        self.icon_name = icon_name
        self.summary = QLabel()
        self.summary.setProperty("role", "faint")
        self.chevron = QLabel()
        top = QHBoxLayout()
        top.setContentsMargins(8, 0, 10, 0)
        top.addWidget(self.header, 1)
        top.addWidget(self.summary)
        top.addSpacing(6)
        top.addWidget(self.chevron)
        self.body = QWidget()
        self.body_layout = QVBoxLayout(self.body)
        self.body_layout.setContentsMargins(14, 0, 14, 12)
        self.body_layout.setSpacing(6)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        lay.addLayout(top)
        lay.addWidget(self.body)
        self.header.clicked.connect(lambda: self.set_expanded(not self.expanded))
        self.expanded = True
        self.set_expanded(expanded)

    def add(self, w: QWidget) -> QWidget:
        self.body_layout.addWidget(w)
        return w

    def set_expanded(self, on: bool) -> None:
        self.expanded = on
        self.body.setVisible(on)
        self.header.setIcon(theme.icon(self.icon_name, theme.ACCENT if on else theme.MUTED, 16))
        self.chevron.setPixmap(theme.icon("chevron-down" if on else "chevron-right", theme.MUTED, 14).pixmap(14, 14))
        self.toggled.emit(on)

    def set_summary(self, text: str) -> None:
        self.summary.setText(text)


# ----------------------------------------------------------------------------- segmented buttons
class Segmented(QWidget):
    changed = Signal(str)

    def __init__(self, options: list[tuple[str, str, str]], *, icons: bool = False) -> None:
        """options: (value, text, tooltip); with icons=True `text` is an icon name."""
        super().__init__()
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.buttons: dict[str, QToolButton] = {}
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        for k, (value, text, tip) in enumerate(options):
            b = QToolButton()
            b.setCheckable(True)
            b.setProperty("kind", "seg")
            b.setProperty("pos", "first" if k == 0 else "last" if k == len(options) - 1 else "mid")
            if icons:
                b.setIcon(theme.icon(text, theme.TEXT, 16))
                b.setIconSize(QSize(16, 16))
            else:
                b.setText(text)
            b.setToolTip(tip)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            self.group.addButton(b)
            self.buttons[value] = b
            lay.addWidget(b)
            b.clicked.connect(lambda _=False, v=value: self.changed.emit(v))
        if not icons:
            lay.addStretch(1)

    def value(self) -> str:
        for v, b in self.buttons.items():
            if b.isChecked():
                return v
        return next(iter(self.buttons))

    def setValue(self, value: str) -> None:  # noqa: N802
        b = self.buttons.get(value)
        if b is not None:
            b.setChecked(True)


# ----------------------------------------------------------------------------- colour swatches
class Swatch(QAbstractButton):
    def __init__(self, value: str, color: str | None, tooltip: str) -> None:
        super().__init__()
        self.value_, self.color = value, color
        self.setCheckable(True)
        self.setToolTip(tooltip)
        self.setFixedSize(30, 30)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(4, 4, -4, -4)
        if self.isChecked():
            p.setPen(QPen(QColor(theme.ACCENT), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))
        elif self.underMouse():
            p.setPen(QPen(QColor(theme.BORDER_HI), 2))
            p.drawEllipse(QRectF(self.rect()).adjusted(1, 1, -1, -1))
        p.setPen(Qt.PenStyle.NoPen)
        if self.value_ == "source":
            g = QConicalGradient(r.center(), 90)
            for k, c in enumerate(("#ff5d6c", "#ffb547", "#e8ff5c", "#3dff8f", "#5cc8ff", "#a77bff", "#ff5d6c")):
                g.setColorAt(k / 6, QColor(c))
            p.setBrush(QBrush(g))
        else:
            p.setBrush(QColor(self.color or theme.MUTED))
        p.drawEllipse(r)
        if self.value_ == "custom" and not self.isChecked():
            p.setPen(QPen(QColor(theme.BG), 2))
            c = r.center()
            p.drawLine(QPointF(c.x() - 4, c.y()), QPointF(c.x() + 4, c.y()))
            p.drawLine(QPointF(c.x(), c.y() - 4), QPointF(c.x(), c.y() + 4))


# ----------------------------------------------------------------------------- drop zone
RAMP = " .:-=+*#%@"
LOGO = [
    " █████  ███████  ██████ ██ ██",
    "██   ██ ██      ██      ██ ██",
    "███████ ███████ ██      ██ ██",
    "██   ██      ██ ██      ██ ██",
    "██   ██ ███████  ██████ ██ ██",
]


def glow_text(lines: list[str], font, color: str, scale: float = 1.0) -> QImage:
    """Lines of text drawn crisp on top of a soft bloom (like the renderer's glow), as a premultiplied image."""
    fm = QFontMetrics(font)
    step = fm.height()
    pad = int(step * 1.2)
    w = max(fm.horizontalAdvance(t) for t in lines) + 2 * pad
    h = step * len(lines) + 2 * pad
    dpr = max(1.0, scale)
    img = QImage(int(w * dpr), int(h * dpr), QImage.Format.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(dpr)
    img.fill(Qt.GlobalColor.transparent)
    text = QImage(img.size(), QImage.Format.Format_ARGB32_Premultiplied)
    text.setDevicePixelRatio(dpr)
    text.fill(Qt.GlobalColor.transparent)
    p = QPainter(text)
    p.setFont(font)
    p.setPen(QColor(color))
    for k, line in enumerate(lines):
        p.drawText(QPointF(pad, pad + k * step + fm.ascent()), line)
    p.end()
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    for div, alpha in ((14, 0.9), (5, 0.7)):  # wide + tight bloom, then the glyphs
        small = text.scaled(
            max(1, text.width() // div),
            max(1, text.height() // div),
            Qt.AspectRatioMode.IgnoreAspectRatio,
            Qt.TransformationMode.SmoothTransformation,
        )
        p.setOpacity(alpha)
        p.drawImage(QRectF(0, 0, w, h), small)
    p.setOpacity(1.0)
    p.drawImage(QRectF(0, 0, w, h), text)
    p.end()
    img.setText("pad", str(pad))
    return img


class DropZone(QWidget):
    """The empty state: an animated field of ASCII characters, the wordmark and a call to action."""

    browse = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("PreviewArea")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.hot = False
        self.t = 0.0
        self.timer = QTimer(self)
        self.timer.setInterval(83)  # ~12 fps; stopped while hidden
        self.timer.timeout.connect(self._tick)
        self.button = QPushButton("  Browse files…")
        self.button.setProperty("kind", "primary")
        self.button.setIcon(theme.icon("folder", theme.ACCENT_INK, 16))
        self.button.setCursor(Qt.CursorShape.PointingHandCursor)
        self.button.clicked.connect(self.browse.emit)
        self.button.setToolTip("Open video, GIF or image files (Ctrl+O)")
        lay = QVBoxLayout(self)
        lay.addStretch(58)
        lay.addWidget(self.button, 0, Qt.AlignmentFlag.AlignHCenter)
        lay.addStretch(30)

    def showEvent(self, e) -> None:  # noqa: N802
        self.timer.start()
        super().showEvent(e)

    def hideEvent(self, e) -> None:  # noqa: N802
        self.timer.stop()
        super().hideEvent(e)

    def _tick(self) -> None:
        self.t += 0.083
        self.update()

    def set_hot(self, on: bool) -> None:
        self.hot = on
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(theme.BG))
        w, h = self.width(), self.height()
        # background: slow interference pattern drawn with the character ramp, brighter near the centre
        f = theme.mono_font(9)
        p.setFont(f)
        fm = QFontMetrics(f)
        cw, ch = max(1, fm.horizontalAdvance("M")), max(1, fm.height())
        cols, rows = w // cw + 1, h // ch + 1
        t = self.t
        x = np.arange(cols)[None, :] / cols - 0.5
        yy = np.arange(rows)[:, None] / rows - 0.5
        v = np.sin(x * 9 + t * 0.9) + np.sin(yy * 7 - t * 0.6) + np.sin((x + yy) * 6 + t * 0.4)
        v = (v + 3) / 6 * np.exp(-(x * x * 2.2 + yy * yy * 3.0))
        idx = np.clip((v * len(RAMP) * 1.15).astype(int), 0, len(RAMP) - 1)
        chars = np.array(list(RAMP))[idx]
        fade = QColor(theme.ACCENT if self.hot else "#2a5a42")
        fade.setAlpha(90 if self.hot else 64)
        p.setPen(fade)
        for r in range(rows):
            p.drawText(0, r * ch + fm.ascent(), "".join(chars[r]))
        # vignette
        g = QRadialGradient(QPointF(w / 2, h / 2), max(w, h) * 0.65)
        g.setColorAt(0.0, QColor(9, 12, 11, 0))
        g.setColorAt(1.0, QColor(9, 12, 11, 235))
        p.fillRect(self.rect(), QBrush(g))

        # card
        card = QRectF(0, 0, min(580, w - 48), min(318, h - 48))
        card.moveCenter(QPointF(w / 2, h / 2))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(15, 21, 19, 225))
        p.drawRoundedRect(card, 18, 18)
        pen = QPen(QColor(theme.ACCENT if self.hot else theme.BORDER_HI), 1.5, Qt.PenStyle.DashLine)
        pen.setDashPattern([6, 5])
        p.setPen(pen)
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(card.adjusted(8, 8, -8, -8), 13, 13)

        # wordmark with bloom (cached; rebuilt when the screen scale or the drop state changes)
        key = (self.devicePixelRatioF(), self.hot)
        if getattr(self, "_logo_key", None) != key:
            lf = theme.mono_font(9, bold=True)
            self._logo = glow_text(LOGO, lf, theme.ACCENT if not self.hot else "#8dffbf", self.devicePixelRatioF())
            self._logo_key = key
        logo = self._logo
        lw, lh = logo.width() / logo.devicePixelRatio(), logo.height() / logo.devicePixelRatio()
        pad = float(logo.text("pad") or 0)
        y0 = card.top() + 34
        p.drawImage(QPointF(card.center().x() - lw / 2, y0 - pad), logo)
        p.setPen(QColor(theme.MUTED))
        sub = theme.mono_font(8.5)
        sub.setLetterSpacing(sub.SpacingType.AbsoluteSpacing, 5)
        p.setFont(sub)
        sy = y0 + (lh - 2 * pad) + 12
        p.drawText(QRectF(card.left(), sy, card.width(), 20), Qt.AlignmentFlag.AlignHCenter, "VIDEO STUDIO")
        title = self.font()
        title.setPointSizeF(15)
        title.setWeight(title.Weight.DemiBold)
        p.setFont(title)
        p.setPen(QColor(theme.TEXT))
        ty = sy + 34
        p.drawText(
            QRectF(card.left(), ty, card.width(), 30),
            Qt.AlignmentFlag.AlignHCenter,
            "Drop to convert" if self.hot else "Drop videos, GIFs or images here",
        )
        small = self.font()
        small.setPointSizeF(9)
        p.setFont(small)
        p.setPen(QColor(theme.MUTED))
        p.drawText(
            QRectF(card.left(), ty + 32, card.width(), 20),
            Qt.AlignmentFlag.AlignHCenter,
            "MP4 · MOV · WebM · MKV · GIF · WebP · PNG · JPEG   —   several files or a folder at once",
        )
        p.setPen(QColor(theme.FAINT))
        p.drawText(
            QRectF(card.left(), card.bottom() - 34, card.width(), 20),
            Qt.AlignmentFlag.AlignHCenter,
            "Ctrl+O open   ·   Space play   ·   1-4 view   ·   Ctrl+E export",
        )
        # place the button inside the card
        bh = self.button.sizeHint()
        self.button.setGeometry(QRect(int(card.center().x() - bh.width() / 2), int(ty + 66), bh.width(), bh.height()))


# ----------------------------------------------------------------------------- preview canvas
MODES = ("ascii", "original", "side", "wipe")
MODE_LABEL = {"ascii": "ASCII", "original": "ORIGINAL", "side": "SIDE BY SIDE", "wipe": "WIPE"}


class PreviewCanvas(QWidget):
    """Shows the current ASCII frame and/or the matching source frame. Fit or 1:1 (pan with the mouse)."""

    modeChanged = Signal(str)  # noqa: N815

    def __init__(self) -> None:
        super().__init__()
        self.setMinimumSize(320, 200)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setMouseTracking(True)
        self.ascii: QImage | None = None
        self.original: QImage | None = None
        self.mode = "ascii"
        self.fit = True
        self.wipe = 0.5
        self.pan = QPointF(0, 0)
        self._drag: tuple[str, QPointF] | None = None
        self.badge = ""  # e.g. "rendering 12/90"
        self.message = ""  # e.g. an error, drawn in the middle
        self.message_role = "muted"

    # ------------------------------------------------------------------ state
    def set_frame(self, ascii_img: QImage | None, original: QImage | None) -> None:
        self.ascii, self.original = ascii_img, original
        self.update()

    def set_mode(self, mode: str) -> None:
        if mode in MODES and mode != self.mode:
            self.mode = mode
            self.modeChanged.emit(mode)
            self.update()

    def set_fit(self, fit: bool) -> None:
        self.fit = fit
        self.pan = QPointF(0, 0)
        self.update()

    def set_badge(self, text: str) -> None:
        if text != self.badge:
            self.badge = text
            self.update()

    def set_message(self, text: str, role: str = "muted") -> None:
        self.message, self.message_role = text, role
        self.update()

    # ------------------------------------------------------------------ geometry
    def _target(self, img_w: int, img_h: int, area: QRectF) -> QRectF:
        # fit: scale to the area; 1:1: one image pixel = one physical screen pixel
        k = min(area.width() / img_w, area.height() / img_h) if self.fit else 1.0 / self.devicePixelRatioF()
        r = QRectF(0, 0, img_w * k, img_h * k)
        r.moveCenter(area.center() + (QPointF(0, 0) if self.fit else self.pan))
        return r

    def _main_rect(self) -> QRectF | None:
        img = self.ascii or self.original
        if img is None:
            return None
        return self._target(img.width(), img.height(), QRectF(self.rect()).adjusted(16, 16, -16, -16))

    # ------------------------------------------------------------------ painting
    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.BG))
        self._grid(p)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self.fit)
        area = QRectF(self.rect()).adjusted(16, 16, -16, -16)
        a, o = self.ascii, self.original
        if self.mode == "side" and a is not None:
            gap = 12
            left = QRectF(area.left(), area.top(), (area.width() - gap) / 2, area.height())
            right = QRectF(left.right() + gap, area.top(), left.width(), area.height())
            ra = self._target(a.width(), a.height(), right if self.fit else right)
            if o is not None:
                ro = self._target_like(o, ra, left)
                p.drawImage(ro, o)
                self._pill(p, ro.topLeft() + QPointF(10, 10), "ORIGINAL")
            p.drawImage(ra, a)
            self._pill(p, ra.topLeft() + QPointF(10, 10), "ASCII", accent=True)
        elif self.mode == "wipe" and a is not None:
            r = self._target(a.width(), a.height(), area)
            p.drawImage(r, a)
            if o is not None:
                x = r.left() + r.width() * self.wipe
                p.save()
                p.setClipRect(QRectF(r.left(), r.top(), x - r.left(), r.height()))
                p.drawImage(r, o)
                p.restore()
                p.setRenderHint(QPainter.RenderHint.Antialiasing)
                p.setPen(QPen(QColor(theme.ACCENT), 2))
                p.drawLine(QPointF(x, r.top()), QPointF(x, r.bottom()))
                p.setBrush(QColor(theme.ACCENT))
                p.setPen(Qt.PenStyle.NoPen)
                c = QPointF(x, r.center().y())
                p.drawEllipse(c, 13, 13)
                p.setPen(QPen(QColor(theme.ACCENT_INK), 2))
                p.drawLine(c + QPointF(-6, 0), c + QPointF(-2, -4))
                p.drawLine(c + QPointF(-6, 0), c + QPointF(-2, 4))
                p.drawLine(c + QPointF(6, 0), c + QPointF(2, -4))
                p.drawLine(c + QPointF(6, 0), c + QPointF(2, 4))
                self._pill(p, r.topLeft() + QPointF(10, 10), "ORIGINAL")
                self._pill(p, QPointF(r.right() - 10, r.top() + 10), "ASCII", accent=True, right=True)
        else:
            img = o if self.mode == "original" else a
            if img is None and self.mode == "original":
                img = a
            if img is not None:
                r = self._target(img.width(), img.height(), area)
                if not self.fit and img is a:
                    r = QRectF(r.topLeft().toPoint(), r.size())  # whole pixels: crisp glyphs at 1:1
                p.drawImage(r, img)
                if self.mode == "original" and o is not None:
                    self._pill(p, r.topLeft() + QPointF(10, 10), "ORIGINAL")
        if self.message:
            self._center_text(p, self.message, self.message_role)
        if self.badge:
            self._pill(p, QPointF(self.width() - 14, 14), self.badge, right=True, live=True)

    def _target_like(self, img: QImage, like: QRectF, area: QRectF) -> QRectF:
        """Original next to the ASCII frame: same height, centred in its half."""
        k = like.height() / img.height()
        r = QRectF(0, 0, img.width() * k, like.height())
        if r.width() > area.width():
            k = area.width() / img.width()
            r = QRectF(0, 0, area.width(), img.height() * k)
        r.moveCenter(QPointF(area.center().x(), like.center().y()))
        return r

    def _grid(self, p: QPainter) -> None:
        c = QColor(theme.BORDER)
        c.setAlpha(70)
        p.setPen(QPen(c, 1))
        step = 24
        for x in range(0, self.width(), step):
            for y in range(0, self.height(), step):
                p.drawPoint(x, y)

    def _pill(
        self, p: QPainter, at: QPointF, text: str, *, accent: bool = False, right: bool = False, live: bool = False
    ) -> None:
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = theme.mono_font(8, bold=True)
        p.setFont(f)
        fm = QFontMetrics(f)
        w = fm.horizontalAdvance(text) + (30 if live else 18)
        h = fm.height() + 8
        r = QRectF(at.x() - w if right else at.x(), at.y(), w, h)
        p.setPen(QPen(QColor(theme.ACCENT_DIM if accent else theme.BORDER_HI), 1))
        p.setBrush(QColor(9, 12, 11, 210))
        p.drawRoundedRect(r, h / 2, h / 2)
        x = r.left() + 9
        if live:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.ACCENT))
            p.drawEllipse(QPointF(x + 3, r.center().y()), 3, 3)
            x += 12
        p.setPen(QColor(theme.ACCENT if accent else theme.TEXT))
        p.drawText(QRectF(x, r.top(), w, h), Qt.AlignmentFlag.AlignVCenter, text)
        p.restore()

    def _center_text(self, p: QPainter, text: str, role: str) -> None:
        p.save()
        f = self.font()
        f.setPointSizeF(10.5)
        p.setFont(f)
        color = {"error": theme.ERROR, "warn": theme.WARN}.get(role, theme.MUTED)
        box = QRectF(self.rect()).adjusted(60, 0, -60, 0)
        fm = QFontMetrics(f)
        br = fm.boundingRect(box.toRect(), int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), text)
        bg = QRectF(br).adjusted(-18, -12, 18, 12)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QPen(QColor(color), 1))
        p.setBrush(QColor(15, 21, 19, 235))
        p.drawRoundedRect(bg, 10, 10)
        p.setPen(QColor(color if role != "muted" else theme.TEXT))
        p.drawText(box, int(Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap), text)
        p.restore()

    # ------------------------------------------------------------------ mouse
    def _near_wipe(self, pos: QPointF) -> bool:
        r = self._main_rect()
        if self.mode != "wipe" or r is None or self.original is None:
            return False
        return abs(pos.x() - (r.left() + r.width() * self.wipe)) < 16 and r.top() <= pos.y() <= r.bottom()

    def mousePressEvent(self, e: QMouseEvent) -> None:  # noqa: N802
        pos = e.position()
        if e.button() == Qt.MouseButton.LeftButton:
            if self.mode == "wipe" and self.original is not None:
                self._drag = ("wipe", pos)
                self._move_wipe(pos)
            elif not self.fit:
                self._drag = ("pan", pos)
                self.setCursor(Qt.CursorShape.ClosedHandCursor)
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e: QMouseEvent) -> None:  # noqa: N802
        pos = e.position()
        if self._drag and self._drag[0] == "wipe":
            self._move_wipe(pos)
        elif self._drag and self._drag[0] == "pan":
            self.pan += pos - self._drag[1]
            self._drag = ("pan", pos)
            self.update()
        elif self._near_wipe(pos) or self.mode == "wipe":
            self.setCursor(Qt.CursorShape.SplitHCursor)
        elif not self.fit:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        else:
            self.unsetCursor()
        super().mouseMoveEvent(e)

    def mouseReleaseEvent(self, e: QMouseEvent) -> None:  # noqa: N802
        self._drag = None
        if not self.fit:
            self.setCursor(Qt.CursorShape.OpenHandCursor)
        super().mouseReleaseEvent(e)

    def mouseDoubleClickEvent(self, e: QMouseEvent) -> None:  # noqa: N802
        self.set_fit(not self.fit)
        super().mouseDoubleClickEvent(e)

    def _move_wipe(self, pos: QPointF) -> None:
        r = self._main_rect()
        if r is None or r.width() <= 0:
            return
        self.wipe = min(1.0, max(0.0, (pos.x() - r.left()) / r.width()))
        self.update()


# ----------------------------------------------------------------------------- scrubber
class Scrubber(QWidget):
    """Timeline: total frames, the part already rendered (buffered) and the playhead."""

    seek = Signal(int)

    def __init__(self) -> None:
        super().__init__()
        self.total, self.buffered, self.position = 0, 0, 0
        self.setFixedHeight(26)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Drag to scrub through the preview (← → step one frame)")
        self._down = False

    def set_state(self, total: int, buffered: int, position: int) -> None:
        state = (max(0, total), max(0, buffered), max(0, position))
        if state != (self.total, self.buffered, self.position):
            self.total, self.buffered, self.position = state
            self.update()

    def _x(self, frame: float) -> float:
        span = max(1, self.total - 1)
        return 8 + (self.width() - 16) * min(1.0, frame / span)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        y = self.height() / 2
        track = QRectF(8, y - 2, self.width() - 16, 4)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(theme.BORDER))
        p.drawRoundedRect(track, 2, 2)
        if self.total:
            if self.buffered:
                b = QRectF(track.left(), track.top(), self._x(self.buffered - 1) - track.left(), 4)
                p.setBrush(QColor(theme.ACCENT_DIM))
                p.drawRoundedRect(b, 2, 2)
            x = self._x(self.position)
            p.setBrush(QColor(theme.ACCENT))
            p.drawRoundedRect(QRectF(track.left(), track.top(), x - track.left(), 4), 2, 2)
            glow = QColor(theme.ACCENT)
            glow.setAlpha(50)
            p.setBrush(glow)
            p.drawEllipse(QPointF(x, y), 10, 10)
            p.setBrush(QColor("#eafff2"))
            p.drawEllipse(QPointF(x, y), 6, 6)

    def _seek_to(self, x: float) -> None:
        if not self.total or not self.buffered:
            return
        span = max(1, self.total - 1)
        frame = round((x - 8) / max(1, self.width() - 16) * span)
        self.seek.emit(int(min(max(0, frame), self.buffered - 1)))

    def mousePressEvent(self, e: QMouseEvent) -> None:  # noqa: N802
        self._down = True
        self._seek_to(e.position().x())

    def mouseMoveEvent(self, e: QMouseEvent) -> None:  # noqa: N802
        if self._down:
            self._seek_to(e.position().x())

    def mouseReleaseEvent(self, _e: QMouseEvent) -> None:  # noqa: N802
        self._down = False


# ----------------------------------------------------------------------------- queue delegate
STATUS_COLOR = {
    Status.PROBING: theme.MUTED,
    Status.READY: theme.INFO,
    Status.INVALID: theme.ERROR,
    Status.QUEUED: theme.WARN,
    Status.EXPORTING: theme.ACCENT,
    Status.DONE: theme.ACCENT,
    Status.FAILED: theme.ERROR,
    Status.CANCELLED: theme.MUTED,
}


class QueueDelegate(QStyledItemDelegate):
    HEIGHT = 74

    def sizeHint(self, option: QStyleOptionViewItem, index) -> QSize:  # noqa: N802
        return QSize(option.rect.width(), self.HEIGHT)

    def paint(self, p: QPainter, option: QStyleOptionViewItem, index) -> None:
        item: QueueItem = index.data(Qt.ItemDataRole.UserRole + 1)
        if item is None:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect).adjusted(6, 3, -6, -3)
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        p.setPen(QPen(QColor(theme.ACCENT_DIM if selected else theme.BORDER), 1))
        p.setBrush(QColor(theme.RAISED if selected else theme.HOVER if hover else theme.CARD))
        p.drawRoundedRect(r, 9, 9)
        if selected:
            bar = QPainterPath()
            bar.addRoundedRect(QRectF(r.left(), r.top() + 10, 3, r.height() - 20), 1.5, 1.5)
            p.fillPath(bar, QColor(theme.ACCENT))

        # thumbnail
        th = QRectF(r.left() + 10, r.top() + 9, 82, r.height() - 18)
        clip = QPainterPath()
        clip.addRoundedRect(th, 6, 6)
        p.fillPath(clip, QColor(theme.BG))
        if item.thumb is not None and not item.thumb.isNull():
            p.save()
            p.setClipPath(clip)
            img = item.thumb
            k = max(th.width() / img.width(), th.height() / img.height())
            tr = QRectF(0, 0, img.width() * k, img.height() * k)
            tr.moveCenter(th.center())
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            p.drawImage(tr, img)
            p.restore()
        else:
            p.setPen(QColor(theme.FAINT))
            p.setFont(theme.mono_font(9))
            p.drawText(th, Qt.AlignmentFlag.AlignCenter, "···" if item.status == Status.PROBING else "?")

        # texts
        x = th.right() + 12
        right = r.right() - 10
        name_font = QApplication.font()
        name_font.setWeight(name_font.Weight.DemiBold)
        p.setFont(name_font)
        fm = QFontMetrics(name_font)
        chip_font = theme.mono_font(7.5, bold=True)
        cfm = QFontMetrics(chip_font)
        status = item.status.value.upper()
        if item.status == Status.EXPORTING:
            status = f"{int(item.progress * 100)}%" if item.phase != "save" else "SAVING"
        cw = cfm.horizontalAdvance(status) + 14
        name = fm.elidedText(item.name, Qt.TextElideMode.ElideMiddle, int(right - x))
        p.setPen(QColor(theme.TEXT))
        p.drawText(QPointF(x, r.top() + 11 + fm.ascent()), name)

        color = QColor(STATUS_COLOR[item.status])
        chip = QRectF(right - cw, r.top() + 33, cw, cfm.height() + 4)
        fill = QColor(color)
        fill.setAlpha(34)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawRoundedRect(chip, chip.height() / 2, chip.height() / 2)
        p.setPen(color)
        p.setFont(chip_font)
        p.drawText(chip, Qt.AlignmentFlag.AlignCenter, status)

        small = QApplication.font()
        small.setPointSizeF(max(7.5, small.pointSizeF() - 1))
        p.setFont(small)
        sfm = QFontMetrics(small)
        line2 = item.info or ("reading…" if item.status == Status.PROBING else "")
        sub_color = theme.MUTED
        if item.status in (Status.FAILED, Status.INVALID) and item.message:
            line2, sub_color = item.message, theme.ERROR
        elif item.status == Status.DONE and item.outputs:
            line2 = "→ " + " + ".join(o.rsplit(".", 1)[-1].upper() for o in item.outputs) + " saved"
            sub_color = theme.ACCENT
        elif item.status == Status.CANCELLED:
            line2 = "cancelled · nothing written"
        p.setPen(QColor(sub_color))
        p.drawText(
            QPointF(x, chip.center().y() - sfm.height() / 2 + sfm.ascent()),
            sfm.elidedText(line2, Qt.TextElideMode.ElideRight, int(right - x - cw - 8)),
        )

        if item.status in (Status.EXPORTING, Status.QUEUED):
            bar = QRectF(x, r.bottom() - 13, right - x, 4)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(theme.BORDER))
            p.drawRoundedRect(bar, 2, 2)
            if item.status == Status.EXPORTING:
                done = QRectF(bar.left(), bar.top(), bar.width() * max(0.02, item.progress), 4)
                g = QLinearGradient(done.topLeft(), done.topRight())
                g.setColorAt(0, QColor(theme.ACCENT_DIM))
                g.setColorAt(1, QColor(theme.ACCENT))
                p.setBrush(QBrush(g))
                p.drawRoundedRect(done, 2, 2)
        p.restore()


class NoWheelFilter(QWidget):
    """Event filter: inputs inside a scroll area only react to the mouse wheel when focused, so scrolling the
    settings panel never changes a value by accident."""

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        inputs = ("QAbstractSlider", "QAbstractSpinBox", "QComboBox")
        if (
            event.type() == QEvent.Type.Wheel
            and isinstance(obj, QWidget)
            and not obj.hasFocus()
            and any(obj.inherits(k) for k in inputs)
        ):
            event.ignore()
            return True
        return False


class DropOverlay(QWidget):
    """Shown over the window while files are dragged over it."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.text = ""
        self.hide()

    def show_for(self, count: int) -> None:
        self.text = f"Drop to add {count} file{'s' if count != 1 else ''}" if count else "Drop to add"
        self.setGeometry(self.parentWidget().rect())
        self.raise_()
        self.show()
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.fillRect(self.rect(), QColor(9, 12, 11, 200))
        r = QRectF(self.rect()).adjusted(18, 18, -18, -18)
        pen = QPen(QColor(theme.ACCENT), 2, Qt.PenStyle.DashLine)
        pen.setDashPattern([6, 4])
        p.setPen(pen)
        p.setBrush(QColor(61, 255, 143, 14))
        p.drawRoundedRect(r, 18, 18)
        f = self.font()
        f.setPointSizeF(17)
        f.setWeight(f.Weight.DemiBold)
        p.setFont(f)
        p.setPen(QColor(theme.ACCENT))
        p.drawText(r.adjusted(0, -30, 0, 0), Qt.AlignmentFlag.AlignCenter, self.text)
        f.setPointSizeF(10)
        f.setWeight(f.Weight.Normal)
        p.setFont(f)
        p.setPen(QColor(theme.MUTED))
        p.drawText(
            r.adjusted(0, 40, 0, 0),
            Qt.AlignmentFlag.AlignCenter,
            "videos, GIFs, images or a folder — they are added to the queue",
        )
