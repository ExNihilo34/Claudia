"""Proposals: ideas for the agents, from first note to measured result. The owner decides here."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QBoxLayout, QButtonGroup, QLineEdit, QVBoxLayout, QWidget

from claudia import experience

from .. import core
from ..core import (FINISHED, MODE_WORDS, MOVING, STATUS_TONE, STATUS_WORDS, TIER_WORDS, WAITING, Action, Snapshot, actions, local, money)
from ..theme import T
from ..widgets import (Banner, BeforeAfter, Empty, Facts, Flow, Item, MasterDetail, Pane, RowList, Scroll, Status, Steps, ask_choice, ask_money, ask_text, button,
                       clear, column, confirm, label, row, stacked)
from . import Page
from .builder import STAGE_KEYS, STAGE_WORDS, STAGES

STEPS = ["Idea", "Scored", "Approved", "Built", "Switched on", "Measured"]
STEP_WORDS = ["Written down by an agent, by Claudia or by you.", "Claudia weighs the gain, the work and the risk.", "Nothing is built before you say yes.",
              "A new version beside the old one, with its tests. The agent goes on running.", "The agent restarts on the new version. A backup is made first, and the old version is one click away.",
              "The agent's own numbers, a week before against a week after."]
AT = {"new": 0, "awaiting_certification": 0, "triaged": 1, "awaiting_approval": 2, "approved": 3, "building": 3, "escalated": 3, "built": 4,
      "deploying": 4, "shipped": 5, "measured": 6, "rolled_back": 5, "rejected": 2, "refused": 2, "expired": 1}
FILTERS = [("waiting", "Waiting for you", WAITING), ("moving", "On their way", MOVING), ("done", "Finished", FINISHED), ("all", "All", ())]


def _metric(p: dict) -> str:
    return str(p.get("metric") or "").replace("_", " ")


def _result(m) -> str:
    if not isinstance(m, dict):
        return ""
    out = str(m.get("verdict") or "")
    out = out[:1].upper() + out[1:]
    if m.get("before") is not None and m.get("after") is not None:
        out += f": typically {m['before']} before, {m['after']} after"
    if m.get("reason"):
        out += f". {str(m['reason'])[:1].upper()}{str(m['reason'])[1:]}"
    return out


class ProposalsPage(Page):
    key, title, icon = "proposals", "Proposals", "proposals"

    def build(self) -> None:
        self.pid = ""
        self.which = "waiting"
        self._drawn: tuple | None = None
        self._known: tuple | None = None
        self.ask = button("Request a change…", lambda: self.app.request_change(), "primary", "Describe a change and Claudia builds it  Ctrl+N")
        self.head.addWidget(self.ask, 0, Qt.AlignmentFlag.AlignTop)

        self.search = QLineEdit()
        self.search.setPlaceholderText("Search proposals")
        self.search.setAccessibleName("Search proposals")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _: self._list())
        self.chips = QButtonGroup(self)
        chips = QWidget()
        flow = Flow(gap=6)
        chips.setLayout(flow)
        self.chip: dict[str, object] = {}
        for key, words, _ in FILTERS:
            b = button(words, kind="chip")
            b.setCheckable(True)
            b.setChecked(key == self.which)
            b.clicked.connect(lambda _=False, k=key: self._filter(k))
            self.chips.addButton(b)
            flow.addWidget(b)
            self.chip[key] = b
        self.list = RowList("Proposals")
        self.list.chosen.connect(lambda it: self._choose(it.key))
        self.list.opened.connect(lambda it: (self._choose(it.key), self.md.show_detail()))
        self.none = Empty("Nothing is waiting for you", "Ideas from the agents and your own requests show up here when they need a decision.", icon="proposals")
        self.left = stacked(self.list, self.none)
        left = Pane(10, 12)
        self.best = button("", self._order, "quiet")
        line = row(self.search, self.best)
        line.setStretch(0, 1)
        left.lay.addLayout(line)
        left.lay.addWidget(chips)
        left.lay.addWidget(self.left, 1)

        body = QWidget()
        lay = column(body, 14, 4)
        self.shape = Status("muted", 14)
        self.name = label("", "label")
        self.change = label("", "big", select=True)
        lay.addLayout(row(self.shape, self.name, gap=8))
        lay.itemAt(0).layout().setStretch(1, 1)
        lay.addWidget(self.change)
        self.steps = Steps(STEPS, STEP_WORDS)
        lay.addWidget(self.steps)
        self.ahead = label("", "muted")
        lay.addWidget(self.ahead)
        self.notes = QVBoxLayout()
        self.fixed, self._fixed_of = Banner("", "info"), ""
        self.notes.setSpacing(T.px(6))
        lay.addLayout(self.notes)
        lay.addWidget(self.fixed)
        self.work_head, self.work = label("", "muted"), Steps(STAGES, STAGE_WORDS)
        lay.addWidget(self.work_head)
        lay.addWidget(self.work)
        self.buttons = QWidget()
        self.flow = Flow()
        self.buttons.setLayout(self.flow)
        lay.addWidget(self.buttons)
        self.chart_head = label("Before and after", "head")
        self.chart = BeforeAfter()
        self.chart_note = label("", "muted")
        for w in (self.chart_head, self.chart, self.chart_note):
            w.hide()
            lay.addWidget(w)
        self.facts = Facts()
        lay.addWidget(self.facts)
        lay.addStretch(1)
        side = QWidget()
        lay = column(side, 14, 4)
        self.past_head = label("Ideas like this one, before", "head")
        lay.addWidget(self.past_head)
        self.past = QVBoxLayout()
        self.past.setSpacing(T.px(8))
        lay.addLayout(self.past)
        lay.addWidget(label("What happened so far", "head"))
        self.history = Facts()
        lay.addWidget(self.history)
        lay.addStretch(1)
        right = Pane(0, 18)
        both = QWidget()
        self.sides = QBoxLayout(QBoxLayout.Direction.TopToBottom, both)
        self.sides.setContentsMargins(0, 0, 0, 0)
        self.sides.setSpacing(T.px(14))
        self.sides.addWidget(body, 3)
        self.sides.addWidget(side, 2)
        self.stack = stacked(Empty("Choose a proposal", "Its reasons, its risk and what you can do with it are shown here.", icon="proposals"), Scroll(both))
        right.lay.addWidget(self.stack)
        self.md = MasterDetail(left, right, "All proposals", (2, 3))
        self.lay.addWidget(self.md, 1)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        wide = event.size().width() >= T.px(1700)                 # on a wide screen what came before stands beside it
        self.sides.setDirection(QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom)
        self.sides.setSpacing(T.px(40 if wide else 14))
        self.sides.setStretch(0, 3 if wide else 0)              # below each other the room that is left goes to the end, not between them

    # ------------------------------------------------------------------ drawing
    def show_snapshot(self, s: Snapshot) -> None:
        waiting = [p for p in s.proposals if p.get("status") in WAITING]
        self.sub.setText(f"{len(waiting)} waiting for you. Builds this week: {money(s.evolve_week_usd)}"
                         + (f" of {money(s.evolve_cap)}" if s.evolve_cap is not None else ""))
        for key, words, states in FILTERS:
            n = sum(1 for p in s.proposals if not states or p.get("status") in states)
            self.chip[key].setText(f"{words} {n}")
        self.ask.setEnabled(s.claudia.ready)
        self.ask.setToolTip("Describe a change and Claudia builds it  Ctrl+N" if s.claudia.ready else s.claudia.reason)
        self._list()
        self._show()

    def _list(self) -> None:
        states = next(x[2] for x in FILTERS if x[0] == self.which)
        q = self.search.text().strip().lower()
        rows = []
        best = self.app.ui.get("proposals") == "best"
        self.best.setText("Best first" if best else "Newest first")
        self.best.setToolTip("Sorted by what each may bring for the work it takes, and how such ideas went before. Click for newest first." if best else
                             "Sorted by date. Click for the most worthwhile first.")
        everything = self.app.snap.proposals
        for p in sorted(everything, key=self._book().worth, reverse=True) if best else everything:
            if states and p.get("status") not in states:
                continue
            if q and q not in " ".join(str(p.get(k, "")) for k in ("id", "target_agent", "change", "problem", "author", "status")).lower():
                continue
            st = str(p.get("status"))
            rows.append(Item(p["id"], f"{p.get('target_agent', '?')}: {core.status_words(p, self.app.snap)}", str(p.get("change") or ""), local(p.get("created_at"), "%b %d"),
                             STATUS_TONE.get(st, "muted")))
        self.list.show_items(rows)
        if q:
            self.none.say("No match", f"No proposal here contains “{self.search.text().strip()}”. Try All, or a shorter word.")
        elif self.which == "waiting":
            self.none.say("Nothing is waiting for you", "Ideas from the agents and your own requests show up here when they need a decision.")
        else:
            self.none.say("Nothing here", "No proposal is in this state.")
        self.left.setCurrentIndex(0 if rows else 1)
        if rows and not self.app.snap.proposal(self.pid):
            self.pid = rows[0].key
        if self.pid:
            self.list.pick(self.pid, quiet=True)

    def _order(self) -> None:
        self.app.keep(proposals="new" if self.app.ui.get("proposals") == "best" else "best")
        self._list()
        self.app.say(f"Sorted: {self.best.text().lower()}")

    def _past(self, found: list) -> None:
        """How ideas like this one ended, each one click away."""
        clear(self.past)
        self.past_head.setVisible(bool(found))
        for x in found:
            tone = experience.TONE[x.outcome]
            words = label(f"{experience.WORDS[x.outcome]}{', ' + x.detail if x.detail else ''}", "", "" if tone == "muted" else tone)
            look = button("Open", lambda pid=x.pid: self.open_item(pid), "quiet", "Open that proposal", f"Open the earlier proposal: {x.change[:80]}")
            head = row(Status(tone, 12), words, label(local(x.when, "%b %d"), "muted", wrap=False), look, gap=7)
            head.setStretch(1, 1)
            box = QWidget()
            col = column(box, 0)
            col.addLayout(head)
            col.addWidget(label(f"{x.agent}: {x.change}", "muted", select=True))
            self.past.addWidget(box)

    def _book(self) -> experience.Experience:
        """The ideas that ended, kept until the proposals change."""
        now = self.app.snap.proposals
        if self._known is None or self._known[0] is not now:
            self._known = (now, experience.Experience(now))
        return self._known[1]

    def _filter(self, key: str) -> None:
        self.which = key
        self.chip[key].setChecked(True)
        self._list()

    def _show(self) -> None:
        s = self.app.snap
        p = s.proposal(self.pid)
        self.stack.setCurrentIndex(1 if p else 0)
        if not p:
            return
        going = [r for r in self.app.desk.requests if r.open and self.pid in r.text]
        held = bool(self.app.held and self.pid in self.app.held[0])
        past = self._book().alike(p)
        ahead = core.ahead(p, s)
        sig = (held, repr(p), repr(past), ahead, s.claudia.ready, s.claudia.reason if not s.claudia.ready else "", len(going))
        if sig == self._drawn:
            return
        focused = self.focusWidget().accessibleName() if self.focusWidget() and self.buttons.isAncestorOf(self.focusWidget()) else ""
        self._drawn = sig
        st, tier, agent = str(p.get("status")), p.get("tier"), p.get("target_agent", "?")
        tone = STATUS_TONE.get(st, "muted")
        self.shape.set(tone)
        self.name.setText(f"{agent}, {core.status_words(p, s).lower()}, asked for by {p.get('author') or 'unknown'}")
        self.change.setText(str(p.get("change") or "(no description)"))
        self.steps.set(AT.get(st, 0), {"escalated": "bad", "rejected": "muted", "refused": "warn", "expired": "muted", "rolled_back": "warn"}.get(st, "accent"), ahead.notes)
        self.ahead.setText(ahead.words)
        self.ahead.setVisible(bool(ahead.words))
        clear(self.notes)
        if ahead.warn:
            self.notes.addWidget(Banner(ahead.warn, "warn"))
        run = next((r for r in s.runs if p.get("run_id") and r["run_id"] == p["run_id"]), None)
        if st == "escalated":
            why = (run or {}).get("escalation") or next((h.get("note") for h in reversed(p.get("history") or []) if h.get("to") == "escalated"), "")
            self.notes.addWidget(Banner(str(why or "The build stopped before it finished."), "bad",
                                        "Open the build" if run else "", (lambda r=run: self.app.go("builder", r["run_id"])) if run else None))
        self._work(p, st, run)
        early = p.get("early") if st == "shipped" and isinstance(p.get("early"), dict) else None
        if early and early.get("worse"):
            self.notes.addWidget(Banner(f"Early sign, day {early.get('day')} of {early.get('of') or 7}: this makes {_metric(p)} worse, typically {early.get('before')} before and "
                                        f"{early.get('after')} after. Nothing was undone. You can go back now or wait for the full week.", "bad"))
        self._chart(p, st)
        if p.get("measure_note"):
            self.notes.addWidget(Banner(str(p["measure_note"]), "warn"))
        if st == "awaiting_approval" and tier == 2:
            self.notes.addWidget(Banner(f"This touches money or orders. After the build you decide once more before {agent} runs it.", "warn"))
        if going:
            self.notes.addWidget(Banner(f"{going[0].title}: Claudia is working on it.", "info"))
        self._followup(p, st)
        clear(self.flow)
        for a in actions(p, s.job_cap):
            b = button(a.label, lambda a=a: self.act(a), "primary" if a.primary else "danger" if a.danger else "")
            b.setEnabled(s.claudia.ready and not going and not held)
            if not s.claudia.ready:
                b.setToolTip(s.claudia.reason)
            elif a.says:
                b.setToolTip(a.says)
            self.flow.addWidget(b)
            if focused and b.accessibleName() == focused:
                b.setFocus()
            if a.primary and st in ("built", "escalated"):
                self._look_button(p, focused)
        if st in ("shipped", "measured", "deploying"):
            self._look_button(p, focused)
        self.facts.show_pairs([
            ("Why", p.get("problem") or ""), ("What it should bring", p.get("expected_gain") or ""),
            ("Risk", TIER_WORDS.get(tier, "Not scored yet") + (f". {str(p.get('tier_reason'))[:1].upper()}{str(p.get('tier_reason'))[1:]}." if p.get("tier_reason") else "")),
            ("Worth it?", f"Gain {p['impact']} of 5, work {p['effort']} of 5" if tier is not None and p.get("impact") and p.get("effort") else ""),
            (f"Your note about {p.get('target_agent')}", (self.app.snap.card(str(p.get("target_agent"))) or {}).get("note", "")),
            ("Models", MODE_WORDS.get(p.get("provider_mode"), str(p.get("provider_mode") or ""))),
            ("Measured by", _metric(p)), ("Result", _result(p.get("measurement"))),
            ("Spent on the build", (money(run["cost"]) if run and run.get("cost") is not None else "") + (f" of {money(float(p['original_cap']) + float(p.get('topped_up') or 0))}" if run and p.get("original_cap") else "")),
            ("Files it touches", ", ".join(map(str, p.get("touched_paths") or []))), ("Number", p["id"])])
        self._past(past)
        self.history.show_pairs([(local(h.get("ts")), STATUS_WORDS.get(h.get("to"), str(h.get("to") or "")) + (f": {h['note']}" if h.get("note") else ""))
                                 for h in reversed(p.get("history") or []) if isinstance(h, dict)] or [(local(p.get("created_at")), "Written down")])

    def _work(self, p: dict, st: str, run: dict | None) -> None:
        """How far the build is, or how far it got: what is done stays done when it is resumed."""
        if run is None and st == "building":          # its number is written down when it ends; until then it is the newest one that runs
            run = next((r for r in self.app.snap.runs if r.get("agent") == p.get("target_agent") and r.get("status") == "running"), None)
        at = STAGE_KEYS.index(run["stage"]) if run and str(run.get("stage")) in STAGE_KEYS else -1
        shown = st in ("building", "escalated") and 0 <= at < len(STAGES)
        self.work.setVisible(shown)
        self.work_head.setVisible(shown)
        if shown:
            cap = f" of {money(float(p['original_cap']) + float(p.get('topped_up') or 0))}" if p.get("original_cap") else ""
            self.work.set(at, "bad" if st == "escalated" else "accent")
            self.work_head.setText(f"The build{' stopped' if st == 'escalated' else ' is'} at step {at + 1} of {len(STAGES)}, {money(run.get('cost') or 0)}{cap} used."
                                   + (" What is done stays done when you resume it." if st == "escalated" and at else ""))

    def _followup(self, p: dict, st: str) -> None:
        """For a change that was asked for because of a problem: whether that problem still comes. Counted off the window's thread."""
        from claudia import aftercare, followup
        from claudia.fleet import utcnow
        from claudia.measure import window
        pid, since = p["id"], followup.live_since(p) if st in ("shipped", "measured") else None
        card = self.app.snap.card(str(p.get("target_agent")))
        if since is None or card is None or not followup.subject(p.get("change")):
            self.fixed.hide()
            return
        if self._fixed_of != pid:
            self.fixed.hide()

        def make():
            home = Path(card["home"])
            old = next((str(d.get("old_version") or "") for d in self.app.snap.deploys if d.get("proposal_id") == pid), "")
            return followup.look(p["change"], card["name"], aftercare.folders_for(home, Path(card.get("code") or home), old), self.app.home / "logs", since, utcnow(), window(home=self.app.home))

        def show(o) -> None:
            if self.pid == pid:
                self._fixed_of = pid
                self.fixed.setVisible(o is not None)
                if o:
                    self.fixed.show_text(o.words(), {"better": "good", "worse": "bad"}.get(o.verdict, "info"))
        self.app.worker.run(f"fixed:{pid}", make, show, lambda _e: None)

    def _chart(self, p: dict, st: str) -> None:
        """The readings behind a result, or behind the result to come. Read off the window's thread."""
        parts = (self.chart_head, self.chart, self.chart_note)
        if st not in ("shipped", "measured"):
            for w in parts:
                w.hide()
            return
        pid = p["id"]
        if self.chart.property("pid") != pid:
            for w in parts:
                w.hide()

        def make():
            from datetime import datetime, timezone

            from claudia.measure import series
            return series(p, self.app.home, datetime.now(timezone.utc))

        def show(got) -> None:
            if self.pid != pid:
                return
            for w in parts:
                w.setVisible(bool(got))
            if got:
                self.chart.setProperty("pid", pid)
                self.chart.set(got["before"], got["after"], got["deployed"], " s" if "second" in str(p.get("metric")) else "", got["left_before"] + got["left_after"])
                early = p.get("early") if isinstance(p.get("early"), dict) else {}
                end = local(got["deployed"] + timedelta(days=got["days"]), "%B %d")
                self.chart_note.setText(f"{_metric(p).capitalize()}: {'lower' if got['lower_better'] else 'higher'} is better. "
                                        + ("Open circles do not count: the log shows an outside failure in those minutes. " if got["left_before"] or got["left_after"] else "")
                                        + ("" if st == "measured" else f"The result comes on {end}." + (f" So far: {early['verdict']}." if early.get("verdict") else "")))
        self.app.worker.run(f"chart:{pid}", make, show, lambda _e: None)

    def _look_button(self, p: dict, focused: str) -> None:
        if p.get("status") == "escalated" and not p.get("version_folder"):
            return
        b = button("What it changes…", lambda: self.look(p), tip="Every file and setting that differs from the version that runs now")
        self.flow.addWidget(b)                      # works while Claudia is off: it only reads
        if focused == b.accessibleName():
            b.setFocus()

    # ------------------------------------------------------------------ doing
    def look(self, p: dict) -> None:
        from claudia.compare import for_proposal
        self.app.show_changes(f"What {p.get('target_agent')} would change" if p.get("status") in ("built", "escalated") else f"What changed in {p.get('target_agent')}",
                              lambda: for_proposal(p, self.app.home))

    def _choose(self, pid: str) -> None:
        self.pid = pid
        self._show()

    def open_item(self, key: str) -> None:
        p = self.app.snap.proposal(key)
        if not p:
            return
        self.pid = key
        self.search.clear()
        want = next((k for k, _, states in FILTERS if p.get("status") in states), "all")
        if self.which not in (want, "all"):
            self._filter(want)
        self._list()
        self._show()
        self.md.show_detail()

    def find(self) -> None:
        self.md.show_list()
        self.search.setFocus()
        self.search.selectAll()

    def act(self, a: Action) -> None:
        p = self.app.snap.proposal(self.pid)
        if not p:
            return
        agent, text = p.get("target_agent", "?"), a.command
        if a.needs == "text":
            got = ask_text(self, "Edit the description", a.says, str(p.get("change") or ""), "Save", 2000)
        elif a.needs == "usd":
            left = float(p.get("original_cap") or self.app.snap.job_cap or 8.0) - float(p.get("topped_up") or 0)
            if left < 0.01:
                self.app.toast("This build already has twice its first budget, which is the most Claudia allows.", "warn")
                return
            got = ask_money(self, "Add budget to this build", a.says + f" You can add up to {money(left)}, within your monthly allowance.", min(4.0, left), left)
            got = f"{got:.2f}" if got else None
        elif a.needs == "mode":
            got = ask_choice(self, "Which models build this?", a.says, [(k, v) for k, v in MODE_WORDS.items() if k], str(p.get("provider_mode") or ""))
        elif a.key == "reject":
            self.app.send_soon(text, f"Reject ({agent})", f"{agent}'s proposal is rejected in a few seconds")
            return
        else:
            got = ""
            if a.says and (a.primary or a.danger) and not confirm(self, f"{a.label}: {agent}", a.says, a.label.rstrip("…"), danger=a.danger):
                return
        if got is None:
            return
        self.app.send(text.replace("{text}", " ".join(str(got).split())) if a.needs else text, f"{a.label.rstrip('…')} ({agent})")
        self._drawn = None
        self._show()
