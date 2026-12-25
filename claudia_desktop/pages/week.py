"""The week on one page: the sentence that matters first, then the numbers, then who ran, what is new and what went wrong."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QBoxLayout, QGridLayout, QWidget

from claudia import week
from claudia.fleet import utcnow

from ..core import money
from ..theme import T
from ..widgets import Pane, Scroll, Status, Strip, Tiles, button, clear, column, label, row


class WeekPanel(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app, self.back, self.week, self._drawn = app, 0, None, None
        lay = column(self, 12)
        self.when = label("", "head", wrap=False)
        self.older = button("The week before", lambda: self.go(1), "quiet")
        self.newer = button("The week after", lambda: self.go(-1), "quiet")
        self.by_itself = button("", lambda: app.go("settings", "schedule.week_message"), "quiet", "Choose when she sends this page to #claudia")
        self.take = button("Copy as text", self._copy, tip="The same as !week says in Discord")
        lay.addLayout(row(self.when, None, self.older, self.newer, self.take))
        inner = QWidget()
        body = column(inner, 12)
        top = Pane(6, 18)
        self.shape, self.head = Status("muted", 16), label("Reading the week…", "big", select=True)
        line = row(self.shape, self.head, gap=12)
        line.setStretch(1, 1)
        top.lay.addLayout(line)
        self.rest = label("", "muted")
        line = row(self.rest, self.by_itself, gap=12)
        line.setStretch(0, 1)
        top.lay.addLayout(line)
        body.addWidget(top)
        self.tiles = Tiles()
        body.addWidget(self.tiles)
        ran = Pane(10, 18)
        ran.lay.addWidget(label("Who ran", "head"))
        self.ran = QGridLayout()
        self.ran.setHorizontalSpacing(T.px(16))
        self.ran.setVerticalSpacing(T.px(6))
        self.ran.setColumnStretch(1, 3)
        self.ran.setColumnStretch(2, 2)
        ran.lay.addLayout(self.ran)
        body.addWidget(ran)
        self.pair = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.pair.setSpacing(T.px(12))
        self.boxes = []
        for title in ("What is new", "What keeps going wrong"):
            p = Pane(10, 18)
            p.lay.addWidget(label(title, "head"))
            box = column(gap=10)
            p.lay.addLayout(box)
            p.lay.addStretch(1)
            self.boxes.append(box)
            self.pair.addWidget(p, 1)
        body.addLayout(self.pair)
        body.addStretch(1)
        lay.addWidget(Scroll(inner), 1)
        self._buttons()

    def _buttons(self) -> None:
        self.older.setEnabled(self.back < week.BACK)
        self.newer.setVisible(self.back > 0)
        got = week.weekly(self.app.home)
        self.by_itself.setText(f"Comes every {week.TIMES[got]}" if got else "Get it every week…")
        self.take.setEnabled(self.week is not None)

    def go(self, by: int) -> None:
        self.back = min(max(0, self.back + by), week.BACK)
        self._buttons()
        self.read()

    def read(self) -> None:
        """Counted off the window's thread: it goes through two weeks of every log."""
        s, back = self.app.snap, self.back
        who = [(c["name"], {Path(c[k]) for k in ("home", "code") if c.get(k)}) for c in s.cards if c["state"] != "elsewhere"]
        if who:
            self.app.worker.run(f"week{back}", lambda: week.look(who, self.app.home, s.changes, utcnow(), back), self.show_week, self._failed)

    def _failed(self, exc) -> None:
        self.head.setText("The week could not be read")
        self.rest.setText(str(exc))
        self.shape.set("warn")

    def show_week(self, w: week.Week) -> None:
        if w.back != self.back:
            return
        self.week = w
        self._buttons()
        self.when.setText(("The last 7 days, " if not w.back else "") + w.dates())
        now = (w.headline(), w.rest(), w.new, w.trouble, w.usd, [(r.name, r.share, r.before, r.downs, len(r.spans)) for r in w.ran], w.back)
        if now == self._drawn:                      # nothing moved, so nothing is rebuilt and a selection stays
            return
        self._drawn = now
        self.shape.set(w.tone())
        self.head.setText(w.headline())
        self.rest.setText(w.rest())
        share, old = w.share(), w.share(True)
        moved = "" if share is None or old is None else "the same as the week before" if abs(share - old) < .05 else f"{old:.1f}% the week before".replace("100.0", "100")
        self.tiles.set([
            ("On when they should be", "No record" if share is None else "100%" if share >= 100 else f"{min(99.9, share):.1f}%", moved or ("all agents together" if share is not None else "Claudia was not watching"), ""),
            ("New versions", str(w.versions), f"{w.versions_before} the week before", ""),
            ("Problems that keep coming", str(w.keeps), ", ".join(x for x in (f"{w.keeps_new} new" if w.keeps_new else "", f"{w.gone} gone" if w.gone else "") if x) or ("none new" if w.keeps else "nothing to look at"),
             "warn" if w.keeps_new else ""),
            ("Spent", money(w.usd), f"{money(w.usd_before)} the week before", "")])
        self._rows(w)
        for box, lines, none in zip(self.boxes, (w.new, w.trouble), ("No new version and no result.", "Nothing came three times or more.")):
            clear(box)
            for x in lines[:8]:
                box.addLayout(self._line(x))
            if len(lines) > 8:
                box.addWidget(label(f"and {len(lines) - 8} more", "muted"))
            if not lines:
                box.addWidget(label(none, "muted"))

    def _rows(self, w: week.Week) -> None:
        clear(self.ran)
        for i, r in enumerate(w.ran):
            name = button(r.name, lambda n=r.name: self.app.go("fleet", n), "quiet", tip=f"Open {r.name}")
            strip = Strip(days=i == len(w.ran) - 1)
            strip.set(r.spans, week.share_words(r))
            words = label(week.share_words(r)[:1].upper() + week.share_words(r)[1:], "muted")
            top = Qt.AlignmentFlag.AlignTop
            for x in (name, words):                # level with the bar, also in the last row, which has the days below it
                x.setMinimumHeight(T.px(34))
            words.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            self.ran.addWidget(name, i, 0, top | Qt.AlignmentFlag.AlignLeft)
            self.ran.addWidget(strip, i, 1, top)
            self.ran.addWidget(words, i, 2, top)

    def _line(self, x: week.Line):
        text = label(f"{x.agent}: {x.text}", select=True)
        it = row(Status(x.tone, 12), text, button("Open", lambda: self.app.go(x.page, x.target), "quiet", name=f"Open {x.agent}: {x.text[:60]}"), gap=10)
        it.setStretch(1, 1)
        return it

    def _copy(self) -> None:
        if self.week:
            self.app.copy(self.week.text().replace("**", ""), "The week is copied.")

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        side = event.size().width() >= T.px(820)
        self.pair.setDirection(QBoxLayout.Direction.LeftToRight if side else QBoxLayout.Direction.TopToBottom)
