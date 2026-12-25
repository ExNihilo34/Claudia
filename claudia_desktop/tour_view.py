"""After a big step up: what is worth seeing, each with a button that goes there. 4.50.0."""

from __future__ import annotations

from PySide6.QtCore import QRectF, QSize, Qt
from PySide6.QtGui import QPainter
from PySide6.QtWidgets import QSizePolicy, QWidget

from claudia import __version__, highlights

from . import icons
from .theme import T
from .widgets import Columns, Pane, Scroll, Sheet, button, column, label, row


class _Icon(QWidget):
    def __init__(self, name: str):
        super().__init__()
        self.name = name
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(26), T.px(26))

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        icons.paint(p, self.name, QRectF(self.rect()), T.colour("accent"), 1.6)
        p.end()


class TourSheet(Sheet):
    """`gone_to` is what "Show me" chose; `wants_all` is true when the owner asked for the list of every version."""

    def __init__(self, parent: QWidget, seen: list[highlights.Highlight], versions: int = 0):
        super().__init__(parent, f"Welcome to Claudia {__version__}" if versions else "What Claudia can do",
                         f"{versions} versions came since you last looked. This is what is worth seeing first." if versions else "The things most worth knowing. Each button goes there.",
                         "Got it", cancel="")
        self.comfort = 860
        self.gone_to: highlights.Highlight | None = None
        self.wants_all = False
        body = QWidget()
        lay = Columns(10, 330, 2)
        body.setLayout(lay)
        for h in seen:
            lay.addWidget(self._card(h))
        scroll = Scroll(body)
        scroll.setMinimumHeight(T.px(480))
        self.body.addWidget(scroll)
        every = button("Every version…", self._all, "quiet")
        self.lay.itemAt(self.lay.count() - 1).layout().insertWidget(0, every)

    def _card(self, h: highlights.Highlight) -> QWidget:
        p = Pane(4, 14)
        words = column(None, 4)
        words.addWidget(label(h.title, "head"))
        words.addWidget(label(h.text))
        go = button("Show me", lambda _=False, x=h: self._go(x), "quiet")
        go.setAccessibleName(f"Show me: {h.title}")
        words.addWidget(go, 0, Qt.AlignmentFlag.AlignLeft)
        line = row(_Icon(h.icon), gap=12)
        line.itemAt(0).setAlignment(Qt.AlignmentFlag.AlignTop)
        line.addLayout(words, 1)
        p.lay.addLayout(line)
        return p

    def _go(self, h: highlights.Highlight) -> None:
        self.gone_to = h
        self.accept()

    def _all(self) -> None:
        self.wants_all = True
        self.accept()
