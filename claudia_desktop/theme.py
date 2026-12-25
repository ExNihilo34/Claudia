"""Colours, type and the style sheet. One place, two themes, and a text size that scales everything.

The hues are the ones Claudia's window has always had: violet for actions, amber and cyan beside it (the three
bars of the logo). Where the old shades were too faint to read as text or as an outline they are a step stronger;
tests/unit/test_desktop_theme.py holds every pair to the WCAG AA ratios.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from PySide6.QtGui import QColor, QFont, QFontDatabase, QPalette
from PySide6.QtWidgets import QApplication

DARK = {
    "bg": "#111215", "rail": "#0c0d10", "surface": "#1a1c21", "surface2": "#23262d", "field": "#0c0d10", "border": "#2e323b",
    "control": "#737a89", "text": "#f4f1ec", "muted": "#aaa59e", "accent": "#a48dff", "fill": "#6a4df0", "fill_hover": "#7355f3",
    "fill_press": "#5639d2", "on_fill": "#ffffff", "amber": "#ffb020", "cyan": "#4cc9f0", "good": "#45d077", "bad": "#ff8066",
    "warn": "#ffb84d", "select": "#2a2647", "focus": "#c9bbff", "danger_fill": "#c2361c",
}
LIGHT = {
    "bg": "#f7f7fa", "rail": "#ececf3", "surface": "#ffffff", "surface2": "#e9e9f1", "field": "#ffffff", "border": "#d6d6e2",
    "control": "#7c7c90", "text": "#1c1a17", "muted": "#5d5850", "accent": "#5638d6", "fill": "#6a4cf0", "fill_hover": "#5b3ee2",
    "fill_press": "#4a2fc4", "on_fill": "#ffffff", "amber": "#c77d00", "cyan": "#1d8fb8", "good": "#14713b", "bad": "#b32d17",
    "warn": "#875000", "select": "#e4deff", "focus": "#3a1fb8", "danger_fill": "#b32d17",
}
# 4.26.0: the same hues, for eyes or screens that need more: every word at 7 to 1 or better, every outline easy to see.
CONTRAST_DARK = {
    "bg": "#000000", "rail": "#000000", "surface": "#000000", "surface2": "#17181c", "field": "#000000", "border": "#a9afbd",
    "control": "#e6e8ee", "text": "#ffffff", "muted": "#dedbd6", "accent": "#c9bbff", "fill": "#d3c8ff", "fill_hover": "#e6dfff",
    "fill_press": "#b9a8ff", "on_fill": "#000000", "amber": "#ffc24d", "cyan": "#7fdcff", "good": "#6bf09b", "bad": "#ffa694",
    "warn": "#ffcb7a", "select": "#33287a", "focus": "#ffe14d", "danger_fill": "#9c1f08",
}
CONTRAST_LIGHT = {
    "bg": "#ffffff", "rail": "#ffffff", "surface": "#ffffff", "surface2": "#f1f1f6", "field": "#ffffff", "border": "#5c5c6e",
    "control": "#2b2b36", "text": "#000000", "muted": "#36332e", "accent": "#3b1fb0", "fill": "#3b1fb0", "fill_hover": "#2c1390",
    "fill_press": "#1f0a70", "on_fill": "#ffffff", "amber": "#7a4a00", "cyan": "#00597a", "good": "#0a4d24", "bad": "#8a1a07",
    "warn": "#633a00", "select": "#dcd4ff", "focus": "#b5006a", "danger_fill": "#8a1a07",
}
THEMES = {"dark": DARK, "light": LIGHT, "contrast_dark": CONTRAST_DARK, "contrast_light": CONTRAST_LIGHT}
NAMES = (("system", "Same as this computer"), ("dark", "Dark"), ("light", "Light"), ("contrast_dark", "Dark, high contrast"), ("contrast_light", "Light, high contrast"))
SIZES = (90, 100, 115, 130, 150, 175)


def luminance(hex_colour: str) -> float:
    parts = [int(hex_colour[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4 for c in parts]
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a: str, b: str) -> float:
    hi, lo = sorted((luminance(a), luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@dataclass
class _Theme:
    name: str = "dark"
    size: int = 100
    motion: bool = True

    @property
    def is_dark(self) -> bool:
        return self.name.endswith("dark")

    @property
    def c(self) -> dict[str, str]:
        return THEMES[self.name]

    def colour(self, key: str) -> QColor:
        return QColor(self.c[key])

    def px(self, n: float) -> int:
        """A length that grows with the text size."""
        return max(1, round(n * self.size / 100))

    def tone(self, tone: str) -> QColor:
        return self.colour({"good": "good", "bad": "bad", "warn": "warn", "accent": "accent", "busy": "cyan"}.get(tone, "muted"))

    def font(self, px: float = 14, weight: int = 400, mono: bool = False) -> QFont:
        f = QFontDatabase.systemFont(QFontDatabase.SystemFont.FixedFont) if mono else QFont(QApplication.font())
        f.setPixelSize(self.px(px))
        f.setWeight(QFont.Weight(weight))
        return f


T = _Theme()


def ui_family() -> str:
    have = set(QFontDatabase.families())
    return next((f for f in ("Segoe UI Variable Text", "Segoe UI", "SF Pro Text", ".AppleSystemUIFont", "Inter", "Noto Sans", "DejaVu Sans")
                 if f in have), QApplication.font().family())


def system_theme(app: QApplication) -> str:
    from PySide6.QtCore import Qt
    look = "light" if app.styleHints().colorScheme() == Qt.ColorScheme.Light else "dark"
    return f"contrast_{look}" if wants_contrast(app) else look


def wants_contrast(app: QApplication) -> bool:
    """High contrast is switched on for the whole computer (Windows: a contrast theme)."""
    from PySide6.QtCore import Qt
    try:
        hints = app.styleHints()
        return hints.accessibility().contrastPreference() == Qt.ContrastPreference.HighContrast
    except (AttributeError, RuntimeError):         # an older Qt does not tell
        return False


def apply(app: QApplication, name: str, size: int, motion: bool = True) -> None:
    T.name = name if name in THEMES else system_theme(app)
    T.size = size if size in SIZES else 100
    T.motion = motion
    app.setStyle("Fusion")
    f = QFont(ui_family())
    f.setPixelSize(T.px(14))
    app.setFont(f)
    c, p = T.c, QPalette()
    for role, key in ((QPalette.ColorRole.Window, "bg"), (QPalette.ColorRole.WindowText, "text"), (QPalette.ColorRole.Base, "field"),
                      (QPalette.ColorRole.AlternateBase, "surface"), (QPalette.ColorRole.Text, "text"), (QPalette.ColorRole.Button, "surface2"),
                      (QPalette.ColorRole.ButtonText, "text"), (QPalette.ColorRole.Highlight, "fill"), (QPalette.ColorRole.HighlightedText, "on_fill"),
                      (QPalette.ColorRole.PlaceholderText, "muted"), (QPalette.ColorRole.ToolTipBase, "surface2"),
                      (QPalette.ColorRole.ToolTipText, "text"), (QPalette.ColorRole.Link, "accent"), (QPalette.ColorRole.Accent, "fill")):
        p.setColor(role, QColor(c[key]))
    for role in (QPalette.ColorRole.Text, QPalette.ColorRole.ButtonText, QPalette.ColorRole.WindowText):
        p.setColor(QPalette.ColorGroup.Disabled, role, QColor(c["muted"]))
    app.setPalette(p)
    app.setStyleSheet(sheet())


def _asset(name: str) -> str:
    return (Path(__file__).parent / "assets" / name).as_posix()


def _more_contrast() -> str:
    """What more contrast needs besides colours: edges round the filled buttons, thicker edges to write in, and an underline
    where a word can be clicked, so it does not only show by its colour."""
    c, x = T.c, T.px
    return f"""
QPushButton[kind="stop"], QPushButton[kind="primary"] {{ border: 1px solid {c['text']}; }}
QPushButton[kind="quiet"] {{ text-decoration: underline; }}
QPushButton:disabled {{ border-color: {c['muted']}; }}
QPushButton[kind="quiet"]:disabled {{ text-decoration: none; }}
QPushButton:focus, QPushButton[kind="stop"]:focus, QPushButton[kind="primary"]:focus, QPushButton[kind="quiet"]:focus {{ border: 3px solid {c['focus']}; }}
QPushButton:focus, QPushButton[kind="stop"]:focus, QPushButton[kind="primary"]:focus {{ padding: {x(7) - 2}px {x(14) - 2}px; }}
QPushButton[kind="quiet"]:focus {{ padding: {x(6) - 2}px {x(8) - 2}px {x(6) - 2}px {x(3) - 2}px; }}
QTabBar::tab:selected {{ font-weight: 600; }}
"""


def sheet() -> str:
    c, x = T.c, T.px
    up, down = (_asset(f"{way}-{'dark' if T.is_dark else 'light'}.svg") for way in ("up", "down"))
    return f"""
QWidget {{ color: {c['text']}; }}
QMainWindow, QDialog, #page {{ background: {c['bg']}; }}
#rail {{ background: {c['rail']}; border-right: 1px solid {c['border']}; }}
QLabel {{ background: transparent; }}
QLabel[role="title"] {{ font-size: {x(24)}px; font-weight: 600; }}
QLabel[role="head"] {{ font-size: {x(16)}px; font-weight: 600; }}
QLabel[role="big"] {{ font-size: {x(20)}px; font-weight: 600; }}
QLabel[role="muted"] {{ color: {c['muted']}; }}
QLabel[role="label"] {{ color: {c['muted']}; font-size: {x(13)}px; }}
QLabel[tone="good"] {{ color: {c['good']}; }} QLabel[tone="bad"] {{ color: {c['bad']}; }}
QLabel[tone="warn"] {{ color: {c['warn']}; }} QLabel[tone="accent"] {{ color: {c['accent']}; }}
#pane {{ background: {c['surface']}; border: 1px solid {c['border']}; border-radius: {x(10)}px; }}
#banner {{ background: {c['surface2']}; border-radius: {x(8)}px; border-left: {x(4)}px solid {c['cyan']}; }}
#banner[tone="bad"] {{ border-left-color: {c['bad']}; }} #banner[tone="warn"] {{ border-left-color: {c['warn']}; }}
#banner[tone="good"] {{ border-left-color: {c['good']}; }}
QPushButton {{ background: {c['surface2']}; border: 1px solid {c['control']}; border-radius: {x(7)}px; padding: {x(7)}px {x(14)}px; }}
QPushButton:hover {{ background: {c['select']}; border-color: {c['accent']}; }}
QPushButton:pressed {{ background: {c['border']}; }}
QPushButton:focus {{ border: 2px solid {c['focus']}; padding: {x(7) - 1}px {x(14) - 1}px; }}
QPushButton:disabled {{ color: {c['muted']}; background: transparent; border: 1px dashed {c['border']}; }}
QPushButton[kind="primary"] {{ background: {c['fill']}; color: {c['on_fill']}; border-color: {c['fill']}; font-weight: 600; }}
QPushButton[kind="primary"]:hover {{ background: {c['fill_hover']}; }} QPushButton[kind="primary"]:pressed {{ background: {c['fill_press']}; }}
QPushButton[kind="primary"]:focus {{ border: 2px solid {c['focus']}; }}
QPushButton[kind="primary"]:disabled {{ background: {c['surface2']}; color: {c['muted']}; border: 1px dashed {c['control']}; }}
QPushButton[kind="danger"] {{ color: {c['bad']}; border-color: {c['bad']}; background: transparent; }}
QPushButton[kind="danger"]:hover {{ background: {c['danger_fill']}; color: #ffffff; }}
QPushButton[kind="danger"]:focus {{ border: 2px solid {c['focus']}; }}
QPushButton[kind="stop"] {{ background: {c['danger_fill']}; color: #ffffff; border-color: {c['danger_fill']}; font-weight: 600; }}
QPushButton[kind="stop"]:hover {{ border-color: {c['text']}; }} QPushButton[kind="stop"]:focus {{ border: 2px solid {c['focus']}; }}
QPushButton[kind="quiet"] {{ background: transparent; border-color: transparent; color: {c['accent']}; padding: {x(6)}px {x(8)}px {x(6)}px {x(3)}px; text-align: left; }}
QPushButton[kind="quiet"]:hover {{ background: {c['surface2']}; }}
QPushButton[kind="quiet"]:focus {{ border: 2px solid {c['focus']}; padding: {x(6) - 1}px {x(8) - 1}px {x(6) - 1}px {x(3) - 1}px; }}
QPushButton[kind="quiet"]:disabled {{ color: {c['muted']}; border-color: transparent; }}
QPushButton[kind="chip"] {{ border-radius: {x(12)}px; padding: {x(4)}px {x(12)}px; background: transparent; }}
QPushButton[kind="chip"]:checked {{ background: {c['select']}; border-color: {c['accent']}; color: {c['text']}; }}
QPushButton[kind="chip"]:focus {{ border: 2px solid {c['focus']}; padding: {x(4) - 1}px {x(12) - 1}px; }}
QLineEdit, QPlainTextEdit, QTextEdit, QSpinBox, QDoubleSpinBox, QComboBox {{ background: {c['field']}; border: 1px solid {c['control']};
  border-radius: {x(7)}px; padding: {x(6)}px {x(9)}px; selection-background-color: {c['fill']}; selection-color: {c['on_fill']}; }}
QLineEdit:focus, QPlainTextEdit:focus, QTextEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus {{ border: 2px solid {c['focus']};
  padding: {x(6) - 1}px {x(9) - 1}px; }}
QLineEdit:disabled, QPlainTextEdit:disabled, QComboBox:disabled, QSpinBox:disabled, QDoubleSpinBox:disabled {{ color: {c['muted']}; border: 1px dashed {c['border']}; }}
QLineEdit[invalid="true"] {{ border: 2px solid {c['bad']}; }}
QComboBox::drop-down {{ border: none; width: {x(26)}px; }}
QComboBox::down-arrow {{ image: url("{down}"); width: {x(12)}px; height: {x(12)}px; }}
QSpinBox, QDoubleSpinBox {{ padding-right: {x(24)}px; }}
QSpinBox::up-button, QDoubleSpinBox::up-button, QSpinBox::down-button, QDoubleSpinBox::down-button {{ border: none; background: transparent; width: {x(22)}px; subcontrol-origin: border; }}
QSpinBox::up-button, QDoubleSpinBox::up-button {{ subcontrol-position: top right; }}
QSpinBox::down-button, QDoubleSpinBox::down-button {{ subcontrol-position: bottom right; }}
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{ image: url("{up}"); width: {x(10)}px; height: {x(10)}px; }}
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{ image: url("{down}"); width: {x(10)}px; height: {x(10)}px; }}
QComboBox QAbstractItemView {{ background: {c['surface2']}; border: 1px solid {c['control']}; selection-background-color: {c['fill']}; selection-color: {c['on_fill']}; outline: none; padding: {x(4)}px; }}
QListView, QTreeView, QTableView {{ background: transparent; border: none; outline: none; }}
QTableView {{ gridline-color: {c['border']}; selection-background-color: {c['select']}; selection-color: {c['text']}; alternate-background-color: {c['surface']}; }}
QTableView:focus {{ border: 2px solid {c['focus']}; border-radius: {x(6)}px; }}
QTableView::item {{ padding: {x(5)}px {x(8)}px; border: none; }}
QHeaderView::section {{ background: {c['surface']}; color: {c['muted']}; border: none; border-bottom: 1px solid {c['border']}; padding: {x(6)}px {x(8)}px; text-align: left; }}
QHeaderView {{ background: transparent; }}
QScrollArea, QScrollArea > QWidget > QWidget {{ background: transparent; border: none; }}
QScrollBar:vertical {{ background: transparent; width: {x(12)}px; margin: 0; }} QScrollBar:horizontal {{ background: transparent; height: {x(12)}px; margin: 0; }}
QScrollBar::handle {{ background: {c['control']}; border-radius: {x(3)}px; margin: {x(3)}px; min-height: {x(30)}px; min-width: {x(30)}px; }}
QScrollBar::handle:hover {{ background: {c['muted']}; }}
QScrollBar::add-line, QScrollBar::sub-line, QScrollBar::add-page, QScrollBar::sub-page {{ background: none; border: none; width: 0; height: 0; }}
QSplitter::handle {{ background: transparent; }} QSplitter::handle:hover {{ background: {c['border']}; }}
QToolTip {{ background: {c['surface2']}; color: {c['text']}; border: 1px solid {c['control']}; padding: {x(6)}px; }}
QMenu {{ background: {c['surface2']}; border: 1px solid {c['control']}; padding: {x(5)}px; }}
QMenu::item {{ padding: {x(7)}px {x(22)}px; border-radius: {x(5)}px; }} QMenu::item:selected {{ background: {c['fill']}; color: {c['on_fill']}; }}
QMenu::item:disabled {{ color: {c['muted']}; }} QMenu::separator {{ height: 1px; background: {c['border']}; margin: {x(5)}px; }}
QTabBar {{ background: transparent; }}
QTabBar::tab {{ background: transparent; color: {c['muted']}; padding: {x(8)}px {x(14)}px; border-bottom: {x(3)}px solid transparent; }}
QTabBar::tab:hover {{ color: {c['text']}; }}
QTabBar::tab:selected {{ color: {c['text']}; border-bottom-color: {c['accent']}; }}
QTabBar:focus {{ border: 2px solid {c['focus']}; border-radius: {x(6)}px; }}
QCheckBox, QRadioButton {{ spacing: {x(8)}px; padding: {x(3)}px; border: 2px solid transparent; border-radius: {x(5)}px; }}
QCheckBox:focus, QRadioButton:focus {{ border-color: {c['focus']}; }}
QCheckBox::indicator, QRadioButton::indicator {{ width: {x(16)}px; height: {x(16)}px; border: 1px solid {c['control']}; background: {c['field']}; }}
QCheckBox::indicator {{ border-radius: {x(4)}px; }} QRadioButton::indicator {{ border-radius: {x(8) + 1}px; }}
QCheckBox::indicator:checked {{ background: {c['fill']}; border-color: {c['control']}; image: url("{_asset('check-ink.svg' if T.name == 'contrast_dark' else 'check.svg')}"); }}
QRadioButton::indicator:checked {{ width: {x(16) + 2 - 2 * x(5)}px; height: {x(16) + 2 - 2 * x(5)}px; border: {x(5)}px solid {c['fill']}; background: {c['on_fill']}; }}
""" + (_more_contrast() if T.name.startswith("contrast") else "")
