"""The month on one page: every agent day by day, and the habits only a month shows."""

from __future__ import annotations

from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QWidget

from claudia import month
from claudia.fleet import utcnow

from ..theme import T
from ..widgets import Days, Pane, Scroll, Status, button, clear, column, label, row


class MonthPanel(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app, self.month, self.rows, self._noted, self.day = app, None, {}, None, None
        lay = column(self, 12)
        self.when = label("", "head", wrap=False)
        self.take = button("Copy as text", self._copy, tip="The same as !month says in Discord")
        lay.addLayout(row(self.when, None, self.take))
        inner = QWidget()
        body = column(inner, 12)
        top = Pane(8, 18)
        self.shape, self.head = Status("muted", 16), label("Reading the month…", "big", select=True)
        line = row(self.shape, self.head, gap=12)
        line.setStretch(1, 1)
        top.lay.addLayout(line)
        self.notes = QGridLayout()
        self.notes.setHorizontalSpacing(T.px(12))
        self.notes.setVerticalSpacing(T.px(6))
        self.notes.setColumnStretch(2, 1)
        top.lay.addLayout(self.notes)
        body.addWidget(top)
        who = Pane(10, 18)
        who.lay.addWidget(label("Day by day", "head"))
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(T.px(16))
        self.grid.setVerticalSpacing(T.px(4))
        self.grid.setColumnStretch(1, 1)
        who.lay.addLayout(self.grid)
        self.said = label("", select=True)
        who.lay.addWidget(self.said)
        who.lay.addWidget(label("Green: ran. Red, below the line: down that day. Thin line: resting. Dots: nobody looked. Diamond: a new version. Pick a day to read about it.", "muted"))
        body.addWidget(who)
        body.addStretch(1)
        lay.addWidget(Scroll(inner), 1)

    def read(self) -> None:
        cards = self.app.snap.cards
        if cards:
            who = [SimpleNamespace(name=c["name"], state=c["state"]) for c in cards]
            self.app.worker.run("month", lambda: month.of_home(self.app.home, utcnow(), who), self.show_month, self._failed)

    def _failed(self, exc) -> None:
        self.head.setText("The month could not be read")
        self.shape.set("warn")
        self.head.setToolTip(str(exc))

    def show_month(self, m: month.Month) -> None:
        self.month = m
        a, b = m.start.astimezone(), m.now.astimezone()
        self.when.setText(f"{a:%B} {a.day} to {b:%B} {b.day}")
        self.shape.set(m.tone())
        self.head.setText(m.headline())
        noted = [(n.agent, n.tone, n.text) for n in m.notes]
        if noted != self._noted:
            self._noted = noted
            clear(self.notes)
            for i, (agent, tone, text) in enumerate(noted):
                mid = Qt.AlignmentFlag.AlignVCenter
                self.notes.addWidget(Status(tone, 12), i, 0, mid | Qt.AlignmentFlag.AlignHCenter)
                self.notes.addWidget(button(agent, lambda n=agent: self.app.go("fleet", n), "quiet", tip=f"Open {agent}"), i, 1, mid | Qt.AlignmentFlag.AlignLeft)
                self.notes.addWidget(label(f"{text[:1].upper()}{text[1:]}.", select=True), i, 2, mid)
        names = [r.name for r in m.rows]
        if names != list(self.rows):                   # rows are only rebuilt when the agents change, so the focus stays
            clear(self.grid)
            self.rows, self.day = {}, None
            for i, r in enumerate(m.rows):
                name = button(r.name, lambda n=r.name: self.app.go("fleet", n), "quiet", tip=f"Open {r.name}")
                days, words = Days(dates=i == len(m.rows) - 1), label("", "muted", wrap=False)
                days.picked.connect(lambda at, n=r.name: self.pick(n, at))
                for w in (name, words):
                    w.setMinimumHeight(T.px(38))
                top = Qt.AlignmentFlag.AlignTop
                self.grid.addWidget(name, i, 0, top | Qt.AlignmentFlag.AlignLeft)
                self.grid.addWidget(days, i, 1, top)
                self.grid.addWidget(words, i, 2, top)
                self.rows[r.name] = (days, words)
            self._room()
        for r in m.rows:
            days, words = self.rows[r.name]
            days.set(r)
            words.setText(r.words())
            share = r.share()
            words.setToolTip("" if share is None else f"On {share:.1f}% of the time it should be" if share < 99.95 or r.downs else "On all the time it should be")
        self._say()

    def pick(self, name: str, at: int) -> None:
        """A day of one agent. The same day is marked for every other agent, to see whether they fell over together."""
        self.day = (name, at)
        for days, _ in self.rows.values():
            days.choose(at)
        self._say()

    def _say(self) -> None:
        self.said.setVisible(bool(self.day))
        if not (self.day and self.month):
            return
        name, at = self.day
        r = next((r for r in self.month.rows if r.name == name), None)
        if r is None or not 0 <= at < len(r.days):
            return
        others = [x.name for x in self.month.rows if x is not r and x.days[at].downs]
        text = f"{r.days[at].title()}. {name}: {r.days[at].words()}."
        if others:
            text += f" Also down that day: {', '.join(others)}."
        self.said.setText(text)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._room()

    def _room(self) -> None:
        """In a narrow window the days get the room; their words are in the tooltip, and in the text a screen reader reads."""
        for _, words in self.rows.values():
            words.setVisible(self.width() >= T.px(620))

    def _copy(self) -> None:
        if self.month:
            self.app.copy(self.month.text().replace("**", ""), "The month is copied.")
