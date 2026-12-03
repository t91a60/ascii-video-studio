"""Dark "phosphor terminal" theme: palette, style sheet, fonts and crisp SVG icons (HiDPI-safe)."""

from __future__ import annotations

import contextlib
import os
import tempfile
from functools import lru_cache

from PySide6.QtCore import QByteArray, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontDatabase, QIcon, QPainter, QPalette, QPixmap
from PySide6.QtSvg import QSvgRenderer
from PySide6.QtWidgets import QApplication

BG = "#090c0b"  # window / preview background
PANEL = "#0f1513"
CARD = "#141c19"
RAISED = "#1a2420"
HOVER = "#21302a"
BORDER = "#22312b"
BORDER_HI = "#2f4a3e"
TEXT = "#d5e6dc"
MUTED = "#7d958a"
FAINT = "#4f6359"
ACCENT = "#3dff8f"
ACCENT_DIM = "#1d6b43"
ACCENT_INK = "#04140b"  # text on accent
WARN = "#ffb547"
ERROR = "#ff5d6c"
INFO = "#5cc8ff"

UI_FONTS = ["Segoe UI Variable Text", "Segoe UI", "Inter", "SF Pro Text", "Fira Sans", "Noto Sans", "DejaVu Sans"]
MONO_FONTS = ["Cascadia Mono", "Cascadia Code", "JetBrains Mono", "Consolas", "Fira Code", "DejaVu Sans Mono"]


def _pick(candidates: list[str], fallback: QFontDatabase.SystemFont) -> QFont:
    families = set(QFontDatabase.families())
    for name in candidates:
        if name in families:
            return QFont(name)
    return QFontDatabase.systemFont(fallback)


@lru_cache(maxsize=1)
def ui_family() -> str:
    return _pick(UI_FONTS, QFontDatabase.SystemFont.GeneralFont).family()


@lru_cache(maxsize=1)
def mono_family() -> str:
    return _pick(MONO_FONTS, QFontDatabase.SystemFont.FixedFont).family()


def mono_font(point_size: float = 10, bold: bool = False) -> QFont:
    f = QFont(mono_family())
    f.setPointSizeF(point_size)
    f.setStyleHint(QFont.StyleHint.Monospace)
    f.setBold(bold)
    return f


def apply(app: QApplication) -> None:
    app.setStyle("Fusion")  # consistent look on every OS; the palette + style sheet do the rest
    font = QFont(ui_family())
    font.setPointSizeF(9.5)
    font.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    app.setFont(font)
    p = QPalette()
    for role, color in (
        (QPalette.ColorRole.Window, PANEL),
        (QPalette.ColorRole.WindowText, TEXT),
        (QPalette.ColorRole.Base, CARD),
        (QPalette.ColorRole.AlternateBase, RAISED),
        (QPalette.ColorRole.ToolTipBase, RAISED),
        (QPalette.ColorRole.ToolTipText, TEXT),
        (QPalette.ColorRole.Text, TEXT),
        (QPalette.ColorRole.Button, RAISED),
        (QPalette.ColorRole.ButtonText, TEXT),
        (QPalette.ColorRole.BrightText, ACCENT),
        (QPalette.ColorRole.Highlight, ACCENT_DIM),
        (QPalette.ColorRole.HighlightedText, "#ffffff"),
        (QPalette.ColorRole.Link, ACCENT),
        (QPalette.ColorRole.PlaceholderText, FAINT),
    ):
        p.setColor(role, QColor(color))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.WindowText, QPalette.ColorRole.ButtonText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(FAINT))
    app.setPalette(p)
    app.setStyleSheet(STYLE + _arrow_rules())


def _arrow_rules() -> str:
    """Style sheets can only load images from files: write the combo-box chevron once to a temp folder."""
    folder = os.path.join(tempfile.gettempdir(), "ascii-video-studio-icons")
    path = os.path.join(folder, "chevron-down.svg")
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke-width="2.4" '
        f'stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6" stroke="{MUTED}"/></svg>'
    )
    try:
        os.makedirs(folder, exist_ok=True)
        fd, tmp = tempfile.mkstemp(suffix=".svg", dir=folder)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(svg)
            os.replace(tmp, path)  # atomic: a second instance never reads half a file
        except OSError:
            with contextlib.suppress(OSError):
                os.remove(tmp)
            raise
    except OSError:
        return ""
    url = path.replace(os.sep, "/")
    return f"QComboBox::down-arrow {{ image: url({url}); width: 12px; height: 12px; }}\n"


STYLE = f"""
* {{ outline: none; }}
QMainWindow, QDialog {{ background: {PANEL}; }}
QToolTip {{ background: {RAISED}; color: {TEXT}; border: 1px solid {BORDER_HI}; padding: 6px 8px; border-radius: 6px; }}
QLabel {{ color: {TEXT}; }}
QLabel[role="muted"] {{ color: {MUTED}; }}
QLabel[role="faint"] {{ color: {FAINT}; }}
QLabel[role="title"] {{ font-size: 11pt; font-weight: 600; }}
QLabel[role="section"] {{ color: {MUTED}; font-size: 8pt; font-weight: 700; letter-spacing: 1px; }}
QLabel[role="estimate"] {{ color: {TEXT}; }}
QLabel[role="error"] {{ color: {ERROR}; }}
QLabel[role="warn"] {{ color: {WARN}; }}

QMenuBar {{ background: {PANEL}; color: {MUTED}; border-bottom: 1px solid {BORDER}; padding: 2px 4px; }}
QMenuBar::item {{ padding: 4px 10px; border-radius: 5px; background: transparent; }}
QMenuBar::item:selected {{ background: {RAISED}; color: {TEXT}; }}
QMenu {{ background: {CARD}; color: {TEXT}; border: 1px solid {BORDER_HI}; border-radius: 8px; padding: 5px; }}
QMenu::item {{ padding: 6px 26px 6px 22px; border-radius: 5px; }}
QMenu::item:selected {{ background: {HOVER}; }}
QMenu::item:disabled {{ color: {FAINT}; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 8px; }}
QMenu::icon {{ padding-left: 6px; }}

QStatusBar {{ background: {BG}; color: {MUTED}; border-top: 1px solid {BORDER}; }}
QStatusBar::item {{ border: none; }}

QSplitter::handle {{ background: {BG}; }}
QSplitter::handle:horizontal {{ width: 1px; }}
QSplitter::handle:vertical {{ height: 1px; }}

QFrame#Card, QWidget#Card {{ background: {CARD}; border: 1px solid {BORDER}; border-radius: 10px; }}
QWidget#SidePanel {{ background: {PANEL}; }}
QWidget#PreviewArea {{ background: {BG}; }}
QWidget#ExportBar {{ background: {PANEL}; border-top: 1px solid {BORDER}; }}
QWidget#Transport {{ background: {BG}; }}

QPushButton, QToolButton {{
    background: {RAISED}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 7px; padding: 6px 12px;
}}
QToolButton {{ padding: 5px; }}
QPushButton:hover, QToolButton:hover {{ background: {HOVER}; border-color: {BORDER_HI}; }}
QPushButton:pressed, QToolButton:pressed {{ background: {BORDER}; }}
QPushButton:disabled, QToolButton:disabled {{ color: {FAINT}; background: {CARD}; border-color: {CARD}; }}
QPushButton:focus, QToolButton:focus {{ border-color: {ACCENT_DIM}; }}
QPushButton[kind="primary"] {{
    background: {ACCENT}; color: {ACCENT_INK}; border: 1px solid {ACCENT}; font-weight: 700; padding: 7px 18px;
}}
QPushButton[kind="primary"]:hover {{ background: #6cffab; border-color: #6cffab; }}
QPushButton[kind="primary"]:pressed {{ background: #2bd975; }}
QPushButton[kind="primary"]:disabled {{ background: {ACCENT_DIM}; color: #0c2a1a; border-color: {ACCENT_DIM}; }}
QPushButton[kind="ghost"], QToolButton[kind="ghost"] {{ background: transparent; border-color: transparent; }}
QPushButton[kind="ghost"]:hover, QToolButton[kind="ghost"]:hover {{ background: {RAISED}; border-color: {BORDER}; }}
QToolButton:checked, QPushButton:checked {{ background: {ACCENT_DIM}; border-color: {ACCENT}; color: #eafff2; }}
QToolButton[kind="seg"] {{ border-radius: 0px; padding: 5px 10px; margin: 0px; }}
QToolButton[kind="seg"][pos="first"] {{ border-top-left-radius: 7px; border-bottom-left-radius: 7px; }}
QToolButton[kind="seg"][pos="last"] {{ border-top-right-radius: 7px; border-bottom-right-radius: 7px; }}
QToolButton[kind="section"] {{
    background: transparent; border: none; color: {TEXT}; font-weight: 600; padding: 8px 4px; text-align: left;
}}
QToolButton[kind="section"]:hover {{ color: {ACCENT}; }}
QToolButton::menu-indicator {{ image: none; width: 0px; }}

QLineEdit, QSpinBox, QDoubleSpinBox, QComboBox, QPlainTextEdit {{
    background: {BG}; color: {TEXT}; border: 1px solid {BORDER}; border-radius: 6px; padding: 4px 7px;
    selection-background-color: {ACCENT_DIM};
}}
QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover, QComboBox:hover {{ border-color: {BORDER_HI}; }}
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border-color: {ACCENT}; }}
QLineEdit[invalid="true"] {{ border-color: {ERROR}; }}
QSpinBox, QDoubleSpinBox {{ padding-right: 4px; min-width: 58px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{
    width: 0px; border: none;
}}
QComboBox {{ padding-right: 22px; }}
QComboBox::drop-down {{ border: none; width: 22px; }}
QComboBox::down-arrow {{ image: none; border: none; width: 0px; }}
QComboBox QAbstractItemView {{
    background: {CARD}; color: {TEXT}; border: 1px solid {BORDER_HI}; selection-background-color: {HOVER};
    border-radius: 6px; padding: 4px; outline: none;
}}

QCheckBox {{ color: {TEXT}; spacing: 8px; }}
QCheckBox::indicator {{
    width: 30px; height: 16px; border-radius: 8px; background: {BORDER}; border: 1px solid {BORDER_HI};
}}
QCheckBox::indicator:hover {{ border-color: {ACCENT_DIM}; }}
QCheckBox::indicator:checked {{ background: {ACCENT_DIM}; border-color: {ACCENT}; }}

QSlider {{ min-height: 22px; background: transparent; }}
QSlider::groove:horizontal {{ height: 4px; background: {BORDER}; border: none; border-radius: 2px; }}
QSlider::sub-page:horizontal {{ height: 4px; background: {ACCENT_DIM}; border: none; border-radius: 2px; }}
QSlider::add-page:horizontal {{ height: 4px; background: {BORDER}; border: none; border-radius: 2px; }}
QSlider::handle:horizontal {{
    background: {TEXT}; width: 12px; height: 12px; margin: -4px 0; border-radius: 6px; border: none;
}}
QSlider::handle:horizontal:hover {{ background: {ACCENT}; }}
QSlider::sub-page:horizontal:disabled {{ background: {BORDER}; }}
QSlider::handle:horizontal:disabled {{ background: {FAINT}; }}

QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}
QScrollBar:vertical {{ background: transparent; width: 10px; margin: 2px; }}
QScrollBar::handle:vertical {{ background: {BORDER}; border-radius: 3px; min-height: 30px; }}
QScrollBar::handle:vertical:hover {{ background: {BORDER_HI}; }}
QScrollBar:horizontal {{ background: transparent; height: 10px; margin: 2px; }}
QScrollBar::handle:horizontal {{ background: {BORDER}; border-radius: 3px; min-width: 30px; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0px; height: 0px; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

QListView {{ background: transparent; border: none; }}
QListView::item {{ border: none; }}

QProgressBar {{ background: {BORDER}; border: none; border-radius: 2px; height: 4px; color: transparent; }}
QProgressBar::chunk {{ background: {ACCENT}; border-radius: 2px; }}

QDockWidget {{ color: {MUTED}; titlebar-close-icon: none; }}
QDockWidget::title {{ background: {PANEL}; padding: 6px 10px; border-top: 1px solid {BORDER}; }}
QPlainTextEdit#Log {{ background: {BG}; border: none; border-radius: 0px; color: {MUTED}; }}

QMessageBox {{ background: {PANEL}; }}
QMessageBox QLabel {{ color: {TEXT}; }}
QTabBar::tab {{ background: transparent; color: {MUTED}; padding: 6px 12px; border-bottom: 2px solid transparent; }}
QTabBar::tab:selected {{ color: {TEXT}; border-bottom: 2px solid {ACCENT}; }}
"""

# ----------------------------------------------------------------------------- icons
# 24x24 stroke icons (Lucide-style paths, ISC licence). "C" is replaced by the colour.
_ICONS = {
    "play": '<path d="M7 4.5v15l12.5-7.5z" fill="C" stroke="C" stroke-linejoin="round"/>',
    "pause": '<rect x="6" y="4.5" width="4" height="15" rx="1" fill="C"/>'
    '<rect x="14" y="4.5" width="4" height="15" rx="1" fill="C"/>',
    "prev": '<path d="M18 5v14L8 12z" fill="C" stroke="C" stroke-linejoin="round"/><path d="M6 5v14" stroke="C"/>',
    "next": '<path d="M6 5v14l10-7z" fill="C" stroke="C" stroke-linejoin="round"/><path d="M18 5v14" stroke="C"/>',
    "loop": '<path d="M17 2l4 4-4 4" stroke="C"/><path d="M3 11v-1a4 4 0 0 1 4-4h14" stroke="C"/>'
    '<path d="M7 22l-4-4 4-4" stroke="C"/><path d="M21 13v1a4 4 0 0 1-4 4H3" stroke="C"/>',
    "plus": '<path d="M12 5v14M5 12h14" stroke="C"/>',
    "folder": '<path d="M4 20h16a2 2 0 0 0 2-2V8a2 2 0 0 0-2-2h-7.9a2 2 0 0 1-1.69-.9L9.6 3.9A2 2 0 0 0 7.93 3H4'
    'a2 2 0 0 0-2 2v13c0 1.1.9 2 2 2z" stroke="C"/>',
    "film": '<rect x="3" y="3" width="18" height="18" rx="2" stroke="C"/><path d="M7 3v18M17 3v18M3 7.5h4M3 12h18'
    'M3 16.5h4M17 7.5h4M17 16.5h4" stroke="C"/>',
    "upload": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" stroke="C"/><path d="M17 8l-5-5-5 5M12 3v12"'
    ' stroke="C"/>',
    "download": '<path d="M21 15v4a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2v-4" stroke="C"/><path d="M7 10l5 5 5-5M12 15V3"'
    ' stroke="C"/>',
    "x": '<path d="M18 6L6 18M6 6l12 12" stroke="C"/>',
    "stop": '<rect x="6" y="6" width="12" height="12" rx="2" fill="C"/>',
    "retry": '<path d="M3 12a9 9 0 1 0 3-6.7L3 8" stroke="C"/><path d="M3 3v5h5" stroke="C"/>',
    "trash": '<path d="M3 6h18M8 6V4h8v2M19 6l-1 14H6L5 6" stroke="C"/>',
    "check": '<path d="M20 6L9 17l-5-5" stroke="C"/>',
    "alert": '<circle cx="12" cy="12" r="9" stroke="C"/><path d="M12 7.5v5.5M12 16.5h.01" stroke="C"/>',
    "clock": '<circle cx="12" cy="12" r="9" stroke="C"/><path d="M12 7v5l3 2" stroke="C"/>',
    "save": '<path d="M19 21H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11l5 5v11a2 2 0 0 1-2 2z" stroke="C"/>'
    '<path d="M17 21v-8H7v8M7 3v5h8" stroke="C"/>',
    "more": '<circle cx="5" cy="12" r="1.6" fill="C"/><circle cx="12" cy="12" r="1.6" fill="C"/>'
    '<circle cx="19" cy="12" r="1.6" fill="C"/>',
    "chevron-right": '<path d="M9 6l6 6-6 6" stroke="C"/>',
    "chevron-down": '<path d="M6 9l6 6 6-6" stroke="C"/>',
    "reset": '<path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8" stroke="C"/><path d="M3 3v5h5" stroke="C"/>',
    "split": '<rect x="3" y="4" width="18" height="16" rx="2" stroke="C"/><path d="M12 4v16" stroke="C"/>',
    "wipe": '<rect x="3" y="4" width="18" height="16" rx="2" stroke="C"/><path d="M12 2v20" stroke="C"/>'
    '<path d="M9 12h-3M18 12h-3" stroke="C"/>',
    "ascii": '<path d="M4 17l6-6-6-6M12 19h8" stroke="C"/>',
    "image": '<rect x="3" y="3" width="18" height="18" rx="2" stroke="C"/><circle cx="9" cy="9" r="2" stroke="C"/>'
    '<path d="M21 15l-5-5L5 21" stroke="C"/>',
    "zoom": '<circle cx="11" cy="11" r="7" stroke="C"/><path d="M21 21l-4.3-4.3M8 11h6M11 8v6" stroke="C"/>',
    "fit": '<path d="M15 3h6v6M9 21H3v-6M21 3l-7 7M3 21l7-7" stroke="C"/>',
    "log": '<path d="M4 6h16M4 12h16M4 18h10" stroke="C"/>',
    "sparkle": '<path d="M12 3l1.9 5.6L19.5 10.5 13.9 12.4 12 18l-1.9-5.6L4.5 10.5l5.6-1.9z" stroke="C"/>',
    "palette": '<circle cx="13.5" cy="6.5" r="1.2" fill="C"/><circle cx="17.5" cy="10.5" r="1.2" fill="C"/>'
    '<circle cx="8.5" cy="7.5" r="1.2" fill="C"/><circle cx="6.5" cy="12.5" r="1.2" fill="C"/>'
    '<path d="M12 2a10 10 0 0 0 0 20c.9 0 1.7-.7 1.7-1.7 0-.4-.2-.8-.4-1.1-.3-.3-.4-.7-.4-1.1 0-.9.8-1.7 1.7-1.7'
    'h2A5.6 5.6 0 0 0 22 11 10 10 0 0 0 12 2z" stroke="C"/>',
}


@lru_cache(maxsize=256)
def icon(name: str, color: str = TEXT, size: int = 18) -> QIcon:
    """A crisp icon rendered from SVG at 1x, 2x and 3x so it stays sharp on HiDPI screens."""
    body = _ICONS[name].replace('"C"', f'"{color}"')
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke-width="2" '
        f'stroke-linecap="round" stroke-linejoin="round">{body}</svg>'
    )
    renderer = QSvgRenderer(QByteArray(svg.encode()))
    result = QIcon()
    for scale in (1, 2, 3):
        pm = QPixmap(size * scale, size * scale)
        pm.fill(Qt.GlobalColor.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        renderer.render(painter, QRectF(0, 0, size * scale, size * scale))
        painter.end()
        pm.setDevicePixelRatio(scale)
        result.addPixmap(pm)
    return result


def app_icon() -> QIcon:
    """The window icon: a glowing '@' on an ASCII texture (icon.png; drawn here if the file is missing)."""
    png = os.path.join(os.path.dirname(os.path.abspath(__file__)), "icon.png")
    if os.path.isfile(png):
        icon = QIcon(png)
        if not icon.isNull():
            return icon
    result = QIcon()
    for size in (16, 24, 32, 48, 64, 128, 256):
        pm = QPixmap(size, size)
        pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(CARD))
        r = size * 0.22
        p.drawRoundedRect(QRectF(0, 0, size, size), r, r)
        f = mono_font(1, bold=True)
        f.setPixelSize(max(8, int(size * 0.78)))
        p.setFont(f)
        for spread, alpha in ((size * 0.04, 70), (0, 255)):
            c = QColor(ACCENT)
            c.setAlpha(alpha)
            p.setPen(c)
            p.drawText(QRectF(-spread, -size * 0.04 - spread, size, size), Qt.AlignmentFlag.AlignCenter, "@")
        p.end()
        result.addPixmap(pm)
    return result


def tint_preview(color: str) -> str:
    """CSS colour that represents an ascii_video colour mode in the UI."""
    named = {"source": "#c8f5dc", "mono": "#ebf2ff", "green": "#59ff73", "amber": "#ffb840", "cyan": "#59d9ff"}
    return named.get(color, "#ff73bf" if color == "pink" else color)
