"""Preset gallery: the current frame rendered with every preset, as clickable cards."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QImage, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QAbstractButton, QGridLayout, QHBoxLayout, QLabel, QScrollArea, QVBoxLayout, QWidget

from . import theme


class PresetCard(QAbstractButton):
    def __init__(self, name: str, tag: str) -> None:
        super().__init__()
        self.name, self.tag = name, tag
        self.image: QImage | None = None
        self.error = ""
        self.current = False
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip(f"Apply “{name}”")
        self.setMinimumSize(QSize(200, 150))

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(260, 190)

    def set_image(self, img: QImage | None, error: str = "") -> None:
        self.image, self.error = img, error
        self.update()

    def paintEvent(self, _e) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        hover = self.underMouse()
        p.setPen(QPen(QColor(theme.ACCENT if self.current else theme.BORDER_HI if hover else theme.BORDER),
                      2 if self.current else 1))  # fmt: skip
        p.setBrush(QColor(theme.RAISED if hover else theme.CARD))
        p.drawRoundedRect(r, 12, 12)
        img_area = QRectF(r.left() + 8, r.top() + 8, r.width() - 16, r.height() - 46)
        clip = QPainterPath()
        clip.addRoundedRect(img_area, 8, 8)
        p.fillPath(clip, QColor(theme.BG))
        if self.image is not None:
            p.save()
            p.setClipPath(clip)
            p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
            k = max(img_area.width() / self.image.width(), img_area.height() / self.image.height())
            ir = QRectF(0, 0, self.image.width() * k, self.image.height() * k)
            ir.moveCenter(img_area.center())
            p.drawImage(ir, self.image)
            p.restore()
        else:
            p.setPen(QColor(theme.ERROR if self.error else theme.FAINT))
            p.setFont(theme.mono_font(9))
            p.drawText(img_area, Qt.AlignmentFlag.AlignCenter | Qt.TextFlag.TextWordWrap, self.error or "rendering…")
        f = self.font()
        f.setWeight(f.Weight.DemiBold)
        p.setFont(f)
        p.setPen(QColor(theme.ACCENT if self.current else theme.TEXT))
        fm = QFontMetrics(f)
        y = img_area.bottom() + 10
        p.drawText(QRectF(r.left() + 12, y, r.width() - 100, fm.height() + 4), Qt.AlignmentFlag.AlignVCenter,
                   fm.elidedText(self.name, Qt.TextElideMode.ElideRight, int(r.width() - 110)))  # fmt: skip
        tf = theme.mono_font(7.5, bold=True)
        p.setFont(tf)
        tfm = QFontMetrics(tf)
        tag = "CURRENT" if self.current else self.tag.upper()
        tw = tfm.horizontalAdvance(tag) + 14
        chip = QRectF(r.right() - 12 - tw, y + 2, tw, tfm.height() + 4)
        c = QColor(theme.ACCENT if self.current else theme.MUTED)
        fill = QColor(c)
        fill.setAlpha(30)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(fill)
        p.drawRoundedRect(chip, chip.height() / 2, chip.height() / 2)
        p.setPen(c)
        p.drawText(chip, Qt.AlignmentFlag.AlignCenter, tag)


class PresetGallery(QWidget):
    chosen = Signal(str)
    closed = Signal()

    def __init__(self) -> None:
        super().__init__()
        self.setObjectName("PreviewArea")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.cards: dict[str, PresetCard] = {}
        outer = QVBoxLayout(self)
        outer.setContentsMargins(18, 8, 18, 12)
        outer.setSpacing(10)
        head = QHBoxLayout()
        title = QLabel("Presets")
        title.setProperty("role", "title")
        hint = QLabel("the current frame in every look — click one to apply it  (P or Esc to close)")
        hint.setProperty("role", "muted")
        head.addWidget(title)
        head.addSpacing(8)
        head.addWidget(hint, 1)
        outer.addLayout(head)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        body = QWidget()
        self.grid = QGridLayout(body)
        self.grid.setContentsMargins(0, 0, 4, 0)
        self.grid.setSpacing(12)
        self.scroll.setWidget(body)
        outer.addWidget(self.scroll, 1)
        self._columns = 0

    def set_presets(self, names: list[tuple[str, str]], current: str | None) -> None:
        """names: (preset name, tag such as 'built-in' or 'yours')."""
        for card in self.cards.values():
            card.setParent(None)
            card.deleteLater()
        self.cards = {}
        for name, tag in names:
            card = PresetCard(name, tag)
            card.current = name == current
            card.clicked.connect(lambda _=False, n=name: self.chosen.emit(n))
            self.cards[name] = card
        self._columns = 0
        self._regrid()

    def set_current(self, current: str | None) -> None:
        for name, card in self.cards.items():
            card.current = name == current
            card.update()

    def set_thumb(self, name: str, img: QImage | None, error: str = "") -> None:
        card = self.cards.get(name)
        if card is not None:
            card.set_image(img, error)

    def _regrid(self) -> None:
        cols = max(1, min(4, (self.scroll.viewport().width() + 12) // 252))
        if cols == self._columns:
            return
        self._columns = cols
        for k, card in enumerate(self.cards.values()):
            self.grid.addWidget(card, k // cols, k % cols)
        for c in range(4):
            self.grid.setColumnStretch(c, 1 if c < cols else 0)
        self.grid.setRowStretch(len(self.cards) // cols + 1, 1)

    def resizeEvent(self, e) -> None:  # noqa: N802
        super().resizeEvent(e)
        self._regrid()
        w = (self.scroll.viewport().width() - 12 * (self._columns - 1)) / max(1, self._columns)
        for card in self.cards.values():
            card.setFixedHeight(int(max(150, w * 0.62 + 46)))

    def keyPressEvent(self, e) -> None:  # noqa: N802
        if e.key() in (Qt.Key.Key_Escape, Qt.Key.Key_P):
            self.closed.emit()
        else:
            super().keyPressEvent(e)
