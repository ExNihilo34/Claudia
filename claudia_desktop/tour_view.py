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
                         "Show me one by one", cancel="Not now")
        self.comfort = 860
        self.gone_to: highlights.Highlight | None = None
        self.wants_all = False
        self.seen = list(seen)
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

    def chosen(self, accepted: bool) -> int | None:
        """Which one to begin with: the card whose button was used, else the first; None when the owner wants none of it."""
        if self.wants_all or not accepted:
            return None
        return self.seen.index(self.gone_to) if self.gone_to else 0

    def _go(self, h: highlights.Highlight) -> None:
        self.gone_to = h
        self.accept()

    def _all(self) -> None:
        self.wants_all = True
        self.accept()


class TourBar(QWidget):
    """Under the page it talks about: one thing after the other, each on the page where it lives. 4.73.0."""

    def __init__(self, app):
        super().__init__()
        self.app, self.seen, self.at = app, [], 0
        self.icon = _Icon("fleet")
        self.title = label("", "head")
        self.text = label("")
        self.count = label("", "label", wrap=False)
        self.back = button("Back", lambda: self.show_at(self.at - 1))
        self.next = button("Next", lambda: self.show_at(self.at + 1) if self.at + 1 < len(self.seen) else self.end(), "primary")
        self.over = button("End", self.end, "quiet", "Ends the tour. Ctrl+K, \"tour\" starts it again.")
        lay = column(self)
        lay.setContentsMargins(T.px(22), 0, T.px(18), T.px(14))
        pane = Pane(4, 12)
        line = row(self.icon, self.title, self.count, self.back, self.next, self.over, gap=10)
        line.setStretch(1, 1)
        pane.lay.addLayout(line)
        pane.lay.addWidget(self.text)
        lay.addWidget(pane)
        self.hide()

    def begin(self, seen: list[highlights.Highlight], at: int = 0, go: bool = True) -> None:
        self.seen = list(seen)
        self.show_at(at, go)

    def show_at(self, at: int, go: bool = True) -> None:
        if not self.seen:
            return
        self.at = min(max(0, at), len(self.seen) - 1)
        h, last = self.seen[self.at], self.at + 1 == len(self.seen)
        self.icon.name = h.icon
        self.icon.update()
        self.title.setText(h.title)
        self.text.setText(h.text)
        self.count.setText(f"{self.at + 1} of {len(self.seen)}")
        self.back.setEnabled(self.at > 0)
        self.next.setText("Done" if last else "Next")
        self.setAccessibleName(f"Tour, {self.count.text()}: {h.title}")
        self.show()
        if go and h.page:
            self.app.go(h.page, h.item)
        self.next.setFocus()
        self.app.say(f"{h.title}. {h.text}")

    def end(self) -> None:
        self.seen = []
        self.hide()
        page = self.app.pages.get(self.app.current)
        if page:
            page.setFocus()
