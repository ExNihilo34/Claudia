"""Spending: what the AI models cost, against the limits the owner set."""

from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QBoxLayout, QVBoxLayout, QWidget

from ..core import Snapshot, money
from ..theme import T
from ..widgets import Banner, Bars, Facts, Meter, Pane, Scroll, button, clear, label
from . import Page

PURPOSE = {"answer": "Answering you", "chat": "Answering you", "ask": "Answering you", "scribe": "Reading the break room", "triage": "Scoring ideas",
           "meeting": "The agents' meeting room", "other": "Other"}


class SpendingPage(Page):
    key, title, icon = "spending", "Spending", "spending"

    def build(self) -> None:
        self.sub.setText("What the AI models cost. Every limit is yours to change, and Claudia stops when one is reached.")
        self.head.addWidget(button("Change limits…", lambda: self.app.go("settings", "Money limits")), 0, Qt.AlignmentFlag.AlignTop)
        inner = QWidget()
        self.flow = QBoxLayout(QBoxLayout.Direction.TopToBottom, inner)
        self.flow.setContentsMargins(0, 0, 0, 0)
        self.flow.setSpacing(T.px(14))
        self._sig: tuple | None = None

        a = Pane(12, 18)
        a.lay.addWidget(label("Claudia's own answers", "head"))
        self.month = Meter("This month")
        a.lay.addWidget(self.month)
        self.month_note = Banner("", "warn")
        a.lay.addWidget(self.month_note)
        a.lay.addWidget(label("Per day, last two weeks", "label"))
        self.bars = Bars("Spent per day")
        self.bars.setMinimumHeight(T.px(150))
        a.lay.addWidget(self.bars)
        self.why = Facts()
        a.lay.addWidget(self.why)
        a.lay.addStretch(1)

        b = Pane(12, 18)
        b.lay.addWidget(label("Builds", "head"))
        self.week = Meter("Started through Claudia, last 7 days")
        b.lay.addWidget(self.week)
        self.week_note = Banner("", "warn")
        b.lay.addWidget(self.week_note)
        self.per = label("", "label")
        b.lay.addWidget(self.per)
        self.models = QVBoxLayout()
        self.models.setSpacing(T.px(8))
        b.lay.addLayout(self.models)
        self.plan = label("Models that run on your Claude plan cost nothing extra and may show as $0.00.", "muted")
        b.lay.addWidget(self.plan)
        b.lay.addStretch(1)
        self.flow.addWidget(a, 1)
        self.flow.addWidget(b, 1)
        self.lay.addWidget(Scroll(inner), 1)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        wide = event.size().width() >= T.px(900)
        self.flow.setDirection(QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom)

    def show_snapshot(self, s: Snapshot) -> None:
        sig = (s.month_usd, s.month_cap, s.evolve_week_usd, s.evolve_cap, tuple(s.days), tuple(s.purposes), repr(s.week), s.free_calls, s.writer)
        if sig == self._sig:
            return
        self._sig = sig
        self.month.set("This month", s.month_usd, s.month_cap)
        self._note(self.month_note, s.month_usd, None if s.writer == "oracle" else s.month_cap, "Claudia answers no more questions this month. Commands starting with ! still work.", "monthly")
        self.bars.set(s.days)
        merged: dict[str, float] = {}
        for k, v in s.purposes:
            merged[PURPOSE.get(k, k.replace("_", " ").capitalize())] = merged.get(PURPOSE.get(k, k.replace("_", " ").capitalize()), 0) + v
        pairs = [(k, money(v)) for k, v in sorted(merged.items(), key=lambda x: -x[1])] or [("This month", "Nothing spent yet")]
        if s.free_calls or s.writer == "oracle":
            pairs.append(("Written by Oracle", f"{s.free_calls} time{'' if s.free_calls == 1 else 's'} this month, free"))
        self.why.show_pairs(pairs)
        self.week.set("Started through Claudia, last 7 days", s.evolve_week_usd, s.evolve_cap)
        self._note(self.week_note, s.evolve_week_usd, s.evolve_cap, "Claudia starts no more builds until older ones are 7 days ago.", "weekly")
        rows = sorted(s.week.get("models") or [], key=lambda m: (-m[1], m[0]))
        self.per.setText(f"Per model since {s.week.get('week_start') or 'Monday'}, all builds: {money(s.week.get('total', 0))}")
        clear(self.models)
        for model, spent, cap in rows:
            self.models.addWidget(Meter(model, spent, cap))
        if not rows:
            self.models.addWidget(label("No limits per model are set in triumvirate.toml.", "muted"))

    @staticmethod
    def _note(b: Banner, spent: float, cap: float | None, at_cap: str, which: str) -> None:
        if cap is not None and spent >= cap:
            b.show_text(f"The {which} limit is reached. {at_cap}", "bad")
        elif cap and spent >= .8 * cap:
            b.show_text(f"{money(cap - spent)} left before the {which} limit.", "warn")
        else:
            b.show_text("")
