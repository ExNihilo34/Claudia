"""Today on one page: what matters, each agent's day from midnight to midnight, and what comes next."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QWidget

from claudia import today
from claudia.fleet import utcnow

from ..theme import T
from ..widgets import Lane, Pane, Scroll, Status, button, clear, column, label, row


class TodayPanel(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app, self.today, self._drawn, self.lanes = app, None, None, {}
        lay = column(self, 12)
        self.when = label("", "head", wrap=False)
        self.take = button("Copy as text", self._copy, tip="The same as !today says in Discord")
        lay.addLayout(row(self.when, None, self.take))
        inner = QWidget()
        body = column(inner, 12)
        top = Pane(6, 18)
        self.shape, self.head = Status("muted", 16), label("Reading the day…", "big", select=True)
        line = row(self.shape, self.head, gap=12)
        line.setStretch(1, 1)
        top.lay.addLayout(line)
        body.addWidget(top)
        who = Pane(12, 18)
        who.lay.addWidget(label("Hour by hour", "head"))
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(T.px(16))
        self.grid.setVerticalSpacing(T.px(4))
        self.grid.setColumnStretch(1, 1)
        who.lay.addLayout(self.grid)
        who.lay.addWidget(label("Frame: should run. Green: did run. Red: down. Thin line: resting. Dots: nobody looked. Diamond: a new version.", "muted"))
        body.addWidget(who)
        after = Pane(10, 18)
        after.lay.addWidget(label("What comes next", "head"))
        self.next = QGridLayout()
        self.next.setHorizontalSpacing(T.px(18))
        self.next.setVerticalSpacing(T.px(8))
        self.next.setColumnStretch(1, 1)
        after.lay.addLayout(self.next)
        body.addWidget(after)
        body.addStretch(1)
        lay.addWidget(Scroll(inner), 1)

    def read(self) -> None:
        s = self.app.snap
        if s.cards:
            who = [today.Lane(c["name"], c["state"], stopped=any(str(f).startswith("STOPPED") for f in c["flags"])) for c in s.cards if c["name"] != "Claudia"]
            self.app.worker.run("today", lambda: today.of_home(self.app.home, utcnow(), who), self.show_day, self._failed)

    def _failed(self, exc) -> None:
        self.head.setText("The day could not be read")
        self.shape.set("warn")
        self.head.setToolTip(str(exc))

    def show_day(self, t: today.Today) -> None:
        self.today = t
        self.when.setText(f"{t.now.astimezone():%A, %B} {t.now.astimezone().day}, {today.clock(t.now)}")
        self.shape.set(t.tone())
        self.head.setText(t.headline())
        names = [x.name for x in t.lanes]
        if names != list(self.lanes):                  # rows are only rebuilt when the agents change, so the focus stays
            clear(self.grid)
            self.lanes = {}
            for i, x in enumerate(t.lanes):
                name = button(x.name, lambda n=x.name: self.app.go("fleet", n), "quiet", tip=f"Open {x.name}")
                lane, words = Lane(hours=i == len(t.lanes) - 1), label("", "muted", wrap=False)
                top = Qt.AlignmentFlag.AlignTop
                for w in (name, words):
                    w.setMinimumHeight(T.px(34))
                self.grid.addWidget(name, i, 0, top | Qt.AlignmentFlag.AlignLeft)
                self.grid.addWidget(lane, i, 1, top)
                self.grid.addWidget(words, i, 2, top)
                self.lanes[x.name] = (lane, words)
        for x in t.lanes:
            lane, words = self.lanes[x.name]
            lane.set(x, t)
            words.setText(x.words(t.now))
            words.setToolTip(x.plan_words[:1].upper() + x.plan_words[1:])
        coming = [(today.day_clock(n.when, t.now), f"{n.who} {n.text}" if n.who else n.text[:1].upper() + n.text[1:]) for n in t.next[:8]]
        if coming != self._drawn:
            self._drawn = coming
            clear(self.next)
            for i, (when, what) in enumerate(coming):
                at = label(when[:1].upper() + when[1:], "label", wrap=False)
                self.next.addWidget(at, i, 0)
                self.next.addWidget(label(what), i, 1)
            if not coming:
                self.next.addWidget(label("Nothing is planned: every agent runs all the time.", "muted"), 0, 0, 1, 2)

    def _copy(self) -> None:
        if self.today:
            self.app.copy(self.today.text().replace("**", ""), "The day is copied.")
