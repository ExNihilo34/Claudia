"""History: every change to every agent, wherever it was made, and every version Claudia switched on."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtWidgets import QComboBox, QLineEdit, QStackedWidget, QTabBar, QWidget

from ..core import Snapshot, local
from ..widgets import Empty, Facts, Item, MasterDetail, Pane, RowList, Scroll, button, column, confirm, label, row, stacked
from . import Page
from .backups import BackupsPanel
from .disk import DiskPanel
from .month import MonthPanel
from .today import TodayPanel
from .week import WeekPanel

KINDS = {"release": "New version", "settings": "Setting changed", "own-tweak": "Changed by the agent itself", "app-edit": "Setting changed in its app",
         "undocumented": "Folder with no note", "note": "Note", "deploy": "Switched on", "measurement": "Measurement"}
SHOW = [("changes", "Changes"), ("deploys", "Switched on by Claudia"), ("all", "Everything, folders without notes too")]

TODAY, WEEK, MONTH, CHANGES, KEPT, DISK = range(6)          # the tabs, in this order
TABS = {"today": TODAY, "week": WEEK, "month": MONTH, "backups": KEPT, "disk": DISK}


class HistoryPage(Page):
    key, title, icon = "history", "History", "changes"

    def build(self) -> None:
        self.item = ""
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search history")
        self.search.setAccessibleName("Search history")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _: self._list())
        self.agent = QComboBox()
        self.agent.setAccessibleName("Agent")
        self.agent.addItem("All agents", "")
        self.agent.currentIndexChanged.connect(lambda _: self._list())
        self.kind = QComboBox()
        self.kind.setAccessibleName("What to show")
        for value, words in SHOW:
            self.kind.addItem(words, value)
        self.kind.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.kind.setMinimumContentsLength(16)
        self.kind.currentIndexChanged.connect(lambda _: self._list())
        self.list = RowList("History")
        self.list.chosen.connect(lambda it: self._show(it))
        self.list.opened.connect(lambda it: (self._show(it), self.md.show_detail()))
        self.none = Empty("Nothing here", "No change matches.", icon="changes")
        self.left = stacked(self.list, self.none)
        left = Pane(10, 12)
        left.lay.addWidget(self.search)
        line = row(self.agent, self.kind)
        line.setStretch(0, 2)
        line.setStretch(1, 3)
        left.lay.addLayout(line)
        left.lay.addWidget(self.left, 1)

        body = QWidget()
        lay = column(body, 12, 4)
        self.over = label("", "label")
        self.what = label("", "big", select=True)
        self.facts = Facts()
        self.back = button("Go back to this version…", self._rollback)
        self.prop = button("Open the proposal", lambda: self.app.go("proposals", self._ref), "quiet")
        lay.addWidget(self.over)
        lay.addWidget(self.what)
        lay.addWidget(self.facts)
        self.look = button("What it changed…", self._look, tip="Every file and setting that differs from the version before it")
        lay.addLayout(row(self.look, self.back, self.prop, None))
        lay.addStretch(1)
        self._ref, self._deploy, self._pair = "", None, None
        right = Pane(0, 18)
        self.stack = stacked(Empty("Choose a change", "Where it was made and what it says is shown here.", icon="changes"), Scroll(body))
        right.lay.addWidget(self.stack)
        self.md = MasterDetail(left, right, "All changes", (3, 4))
        self.tabs = QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setAccessibleName("Parts of the history")
        self.tabs.addTab("Today")
        self.tabs.addTab("The week")
        self.tabs.addTab("The month")
        self.tabs.addTab("All changes")
        self.tabs.addTab("Backups")
        self.tabs.addTab("Disk")
        self.lay.addWidget(self.tabs)
        self.week = WeekPanel(self.app)
        self.parts = QStackedWidget()
        self.today = TodayPanel(self.app)
        self.parts.addWidget(self.today)
        self.parts.addWidget(self.week)
        self.month = MonthPanel(self.app)
        self.parts.addWidget(self.month)
        self.parts.addWidget(self.md)
        self.kept = BackupsPanel(self.app)
        self.parts.addWidget(self.kept)
        self.disk = DiskPanel(self.app)
        self.parts.addWidget(self.disk)
        self.lay.addWidget(self.parts, 1)
        self.tabs.currentChanged.connect(self._tab)

    def _tab(self, i: int) -> None:
        self.parts.setCurrentIndex(i)
        self._read()

    def _read(self) -> None:
        part = {TODAY: self.today, WEEK: self.week, MONTH: self.month, KEPT: self.kept, DISK: self.disk}.get(self.tabs.currentIndex())
        if part is not None:
            part.read()

    def show_snapshot(self, s: Snapshot) -> None:
        names = sorted({c.agent for c in s.changes} | {d["agent"] for d in s.deploys}, key=str.lower)
        have = [self.agent.itemData(i) for i in range(1, self.agent.count())]
        if names != have:
            now = self.agent.currentData()
            self.agent.blockSignals(True)
            self.agent.clear()
            self.agent.addItem("All agents", "")
            for n in names:
                self.agent.addItem(n, n)
            self.agent.setCurrentIndex(max(0, self.agent.findData(now)))
            self.agent.blockSignals(False)
        m = s.summary or {}
        self.sub.setText(f"{m.get('total', 0)} changes in the last {m.get('days', 30)} days, {m.get('releases', 0)} of them new versions")
        self._list()
        if self.isVisible():
            self._read()

    def _rows(self) -> list[Item]:
        s, kind = self.app.snap, self.kind.currentData()
        rows = []
        if kind != "deploys":
            for c in s.changes:
                if c.kind in ("deploy", "measurement") or (kind == "changes" and c.kind == "undocumented"):
                    continue
                rows.append((c.when, Item("c:" + c.key, f"{c.agent} {c.version}".strip(), c.title, local(c.when, "%b %d"),
                                          "accent" if "running" in c.status else "", KINDS.get(c.kind, ""), c)))
        if kind != "changes":
            from claudia.fleet import parse_ts
            for d in s.deploys:
                ok = d.get("ok", True)
                when = parse_ts(d["ts"])
                if when is None:
                    continue
                rows.append((when, Item(f"d:{d['agent']}:{d['ts']}", f"{d['agent']} {d.get('new_version') or ''}".strip(),
                                        f"Switched on, was {d.get('old_version') or 'new'}" if ok else f"Did not start: {d.get('reason') or 'no reason recorded'}. Went back to {d.get('old_version') or 'the old version'}",
                                        local(when, "%b %d"), "good" if ok else "warn", "", d)))
        rows.sort(key=lambda r: r[0], reverse=True)
        return [r[1] for r in rows]

    def _list(self) -> None:
        who, q = self.agent.currentData(), self.search.text().strip().lower()
        rows = [it for it in self._rows()
                if (not who or it.title.split(" ")[0] == who)
                and (not q or q in f"{it.title} {it.detail} {getattr(it.data, 'where', '')} {getattr(it.data, 'ref', '')}".lower())]
        self.list.show_items(rows, select_first=True)
        self.left.setCurrentIndex(0 if rows else 1)
        self.none.say("No match" if q or who else "Nothing yet", "Try a shorter word, or another agent." if q or who else
                      "Changes appear once an agent has a CHANGELOG.md, or once Claudia switches something on.")
        cur = self.list.current()
        if cur:
            self._show(cur)
        elif not rows:
            self.stack.setCurrentIndex(0)

    def _show(self, it: Item) -> None:
        self.stack.setCurrentIndex(1)
        c = it.data
        self._ref, self._deploy, self._pair = "", None, None
        if isinstance(c, dict):
            self._pair = (c["agent"], str(c.get("old_version") or ""), str(c.get("new_version") or ""))
            self._deploy = c
            self.over.setText(f"{c['agent']}, switched on by Claudia")
            self.what.setText(it.detail)
            self.facts.show_pairs([("When", local(c["ts"], "%A, %B %d, {time}")), ("From", c.get("old_version") or c.get("from") or ""),
                                   ("To", c.get("new_version") or c.get("to") or ""), ("Backup", c.get("backup") or "none recorded"),
                                   ("Proposal", c.get("proposal_id") or "")])
            self._ref = str(c.get("proposal_id") or "")
            self.back.setText(f"Go back to {c.get('old_version') or 'this version'}…")
            self.back.setEnabled(self.app.snap.claudia.ready and bool(c.get("old_version")))
        else:
            self.over.setText(f"{c.agent}, {KINDS.get(c.kind, c.kind).lower()}")
            self.what.setText(c.title)
            self.facts.show_pairs([("When", local(c.when, "%A, %B %d")), ("Version", c.version), ("Now", c.status), ("Made in", c.where),
                                   ("More", c.detail), ("Reference", c.ref)])
            if c.version and c.kind in ("release", "undocumented"):
                self._pair = (c.agent, "", c.version)
            self._ref = c.ref if self.app.snap.proposal(c.ref) else ""
        self.look.setVisible(self._pair is not None)
        self.back.setVisible(self._deploy is not None)
        self.prop.setVisible(bool(self._ref) and self.app.snap.proposal(self._ref) is not None)

    def _look(self) -> None:
        agent, before, after = self._pair
        card = self.app.snap.card(agent)
        if not card:
            self.app.toast(f"{agent} is no longer in the fleet.", "warn")
            return
        from claudia.compare import compare, folders_of

        def make():
            old, new = folders_of(Path(card["home"]), before, after)
            return compare(old, new, agent=agent, config_dir=self.app.home / "config")
        self.app.show_changes(f"What changed in {agent}", make)

    def _rollback(self) -> None:
        d = self._deploy
        if d and confirm(self, f"Go back to {d['agent']} {d['old_version']}?", f"{d['agent']} restarts on {d['old_version']}. The newer version stays on disk, so you can switch it on again.",
                         "Go back"):
            self.app.send(f"!rollback {d['agent']} {d['old_version']}", f"{d['agent']} back to {d['old_version']}")

    def open_item(self, key: str) -> None:
        if key in TABS:
            self.tabs.setCurrentIndex(TABS[key])
            return
        self.tabs.setCurrentIndex(CHANGES)
        if key[:2] in ("c:", "d:"):                         # one single change
            for box in (self.agent, self.kind):
                box.setCurrentIndex(0)
            self.search.clear()
            if self.list.pick(key):
                self.list.scrollTo(self.list.currentIndex(), self.list.ScrollHint.PositionAtCenter)
                self.md.show_detail()
            self.list.setFocus()
            return
        i = self.agent.findData(key)
        if i >= 0:
            self.search.clear()
            self.agent.setCurrentIndex(i)
        self.list.setFocus()

    def find(self) -> None:
        self.tabs.setCurrentIndex(CHANGES)
        self.md.show_list()
        self.search.setFocus()
        self.search.selectAll()


