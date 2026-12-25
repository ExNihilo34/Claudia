"""Logs: the end of any agent's log, with the lines that matter easy to find. Keys are hidden before anything is shown."""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QCheckBox, QComboBox, QLineEdit, QPlainTextEdit, QStackedWidget, QTabBar, QTextEdit, QWidget

from claudia import followup, problems
from claudia.fleet import utcnow
from claudia.outside import when_of

from ..core import MOVING, STATUS_WORDS, WAITING, Snapshot, local, log_lines, log_troubles, when
from ..theme import T
from ..widgets import Bars, Empty, Facts, Item, MasterDetail, Pane, RowList, Scroll, Troubles, button, column, label, restyle, row, stacked
from . import Page

NAMES = ("*.log", "logs/*.log", "data/*.log", "logs/*.txt", "data/logs/*.log")
LEVELS = [("all", "All lines"), ("warn", "Warnings and errors"), ("error", "Errors only")]


def find_logs(card: dict) -> list[Path]:
    """The agent's log files, newest first."""
    out: dict[str, Path] = {}
    for base in {str(card.get("home") or ""), str(card.get("code") or "")}:
        if base:
            for pattern in NAMES:
                for f in Path(base).glob(pattern):
                    if f.is_file():
                        out[str(f)] = f

    def age(f: Path) -> float:
        try:
            return f.stat().st_mtime
        except OSError:
            return 0.0
    return sorted(out.values(), key=age, reverse=True)[:30]


class LogsPage(Page):
    key, title, icon = "logs", "Logs", "log"

    def build(self) -> None:
        self.tabs = QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setAccessibleName("Parts of the logs")
        for t in ("What keeps going wrong", "Read a log"):
            self.tabs.addTab(t)
        self.lay.addWidget(self.tabs)
        self.parts = QStackedWidget()
        self.lay.addWidget(self.parts, 1)
        self.parts.addWidget(self._problems())
        self.rows: list[tuple[str, str]] = []
        self._stamp: tuple | None = None
        self._want, self._fresh = "Claudia", False
        self.agent = QComboBox()
        self.agent.setAccessibleName("Agent")
        self.agent.currentIndexChanged.connect(lambda _: self._files())
        self.file = QComboBox()
        self.file.setAccessibleName("Log file")
        self.file.setMinimumContentsLength(14)
        self.file.currentIndexChanged.connect(lambda _: self._go(None))
        self.level = QComboBox()
        self.level.setAccessibleName("Which lines")
        for v, w in LEVELS:
            self.level.addItem(w, v)
        self.level.currentIndexChanged.connect(lambda _: self._draw())
        self.search = QLineEdit()
        self.search.setPlaceholderText("Find in this log")
        self.search.setAccessibleName("Find in this log")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(lambda _: self._draw())
        self.follow = QCheckBox("Follow")
        self.follow.setChecked(True)
        self.follow.setToolTip("Stay at the newest line")
        self.follow.toggled.connect(lambda _: self._draw())
        pane = Pane(10, 12)
        line = row(self.agent, self.file, self.level, None, self.follow)
        line.setStretch(1, 2)
        pane.lay.addLayout(line)
        pane.lay.addWidget(self.search)
        self.since = None                                 # reading from this moment on; None is the end of the log
        self.day_words = label("", "muted", wrap=False)
        self.prev = button("Earlier trouble", lambda: self._step(-1), "quiet", "Shift+F3")
        self.next = button("Later trouble", lambda: self._step(1), "quiet", "F3")
        self.end = button("Back to the newest line", lambda: self._go(None), "quiet")
        self.end.hide()
        self.day = Troubles()
        self.day.chosen.connect(self._go)
        self.day_box = QWidget()
        lay = column(self.day_box, 2)
        lay.addLayout(row(self.day_words, None, self.end, self.prev, self.next))
        lay.addWidget(self.day)
        pane.lay.addWidget(self.day_box)
        for keys, by in (("F3", 1), ("Shift+F3", -1)):
            QShortcut(QKeySequence(keys), self, lambda by=by: self._step(by) if self.tabs.currentIndex() == 1 else None)
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setAccessibleName("Log text")
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setFont(T.font(13, mono=True))
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.none = Empty("No log here", "This agent has not written a log file Claudia can find.", icon="log")
        self.stack = stacked(self.text, self.none)
        pane.lay.addWidget(self.stack, 1)
        self.count = label("", "muted", wrap=False)
        pane.lay.addLayout(row(self.count, None, button("Copy shown lines", self._copy, "quiet"), button("Open file", lambda: self.app.open_path(self.file.currentData()), "quiet")))
        self.parts.addWidget(pane)
        self.tabs.currentChanged.connect(self._tab)
        self.sub.setText("Read only. Anything that looks like a key is hidden.")
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self._load(False))

    # ------------------------------------------------------------------ what keeps going wrong
    def _problems(self) -> QWidget:
        self.found: list[problems.Problem] = []
        self.plist = RowList("Problems")
        self.plist.chosen.connect(lambda it: self._problem(it.data))
        self.plist.opened.connect(lambda it: (self._problem(it.data), self.md.show_detail()))
        self.pnone = Empty("Reading the logs…", "The last two weeks of every agent.", icon="log")
        self.hidden = QCheckBox("Show the ones I set aside")
        self.hidden.toggled.connect(lambda _: self._list())
        left = Pane(8, 12)
        self.pleft = stacked(self.plist, self.pnone)
        left.lay.addWidget(self.pleft, 1)
        left.lay.addWidget(self.hidden)
        body = QWidget()
        lay = column(body, 12, 4)
        self.p_who = label("", "label")
        self.p_text = label("", "head", select=True)
        self.p_bars = Bars("Times a day, last two weeks")
        self.p_bars.words = lambda v: f"{v:.0f}"
        self.p_bars.setMinimumHeight(T.px(130))
        self.p_facts = Facts()
        self.p_fix = button("Request a fix…", self._fix, "primary")
        self.p_log = button("Find it in the log", self._find_line)
        self.p_ask = button("Open the request", lambda: self.app.go("proposals", self._asked), "quiet")
        self._asked = ""
        self.p_hide = button("Set aside", self._aside, tip="Leaves the list. You can bring it back at any time.")
        for w in (self.p_who, self.p_text):
            lay.addWidget(w)
        lay.addWidget(label("Times a day, last two weeks", "label"))
        lay.addWidget(self.p_bars)
        lay.addWidget(self.p_facts)
        self.p_help = button("Help file…", lambda: self.now and self.app.help_file(self.now.agent, f"Why does this keep happening: {self.now.text[:200]}"), "quiet",
                             "Everything known about this agent on one page, without keys, to give to Claude")
        lay.addLayout(row(self.p_fix, self.p_log, self.p_hide, None))
        lay.addLayout(row(self.p_help, self.p_ask, None))
        lay.addStretch(1)
        self.now: problems.Problem | None = None
        right = Pane(0, 18)
        self.pright = stacked(Empty("Choose a problem", "How often it came, and what to do about it.", icon="log"), Scroll(body))
        right.lay.addWidget(self.pright)
        self.md = MasterDetail(left, right, "All problems", (2, 3))
        return self.md

    def _scan(self) -> None:
        who = [(c["name"], {Path(c[k]) for k in ("home", "code") if c.get(k)}) for c in self.app.snap.cards]
        if who:
            self.app.worker.run("problems", lambda: problems.scan(who, utcnow()), self._scanned, lambda e: self.pnone.say("Could not read the logs", str(e)))

    def _scanned(self, found: list) -> None:
        self.found = found
        self._list()

    def _list(self) -> None:
        aside = set(self.app.ui.get("aside") or [])
        n = sum(p.id in aside for p in self.found)
        self.hidden.setText(f"Show the {'one' if n == 1 else n} I set aside")
        self.hidden.setVisible(bool(n))
        rows = [Item(p.id, p.text, f"{p.agent}, {p.words()}", "set aside" if p.id in aside else "", "muted" if p.id in aside else "bad" if p.error else "warn", data=p)
                for p in self.found if p.id not in aside or self.hidden.isChecked()]
        self.plist.show_items(rows, select_first=True)
        self.pleft.setCurrentIndex(0 if rows else 1)
        if not rows:
            self.pnone.say("Nothing keeps going wrong", "No problem came three times or more in the last 7 days." if not n else "What is left, you set aside.")
            self.pright.setCurrentIndex(0)

    def _problem(self, p: problems.Problem) -> None:
        self.now = p
        self.pright.setCurrentIndex(1)
        self.p_who.setText(f"{p.agent}, {'error' if p.error else 'warning'}")
        self.p_text.setText(p.text)
        today = utcnow().astimezone().date()
        self.p_bars.set([(f"{today - timedelta(days=13 - i):%b %d}", float(n)) for i, n in enumerate(p.per_day)])
        trend = p.trend()
        req = followup.asked(self.app.snap.proposals, p.agent, p.text)
        self._asked = req["id"] if req else ""
        self.p_ask.setVisible(bool(req))
        self.p_fix.setProperty("kind", "" if req and req.get("status") in MOVING + WAITING else "primary")
        restyle(self.p_fix)
        live = followup.live_since(req) if req and req.get("status") in ("shipped", "measured") else None
        self.p_facts.show_pairs([("This week", f"{p.times} times{p.spread()}"),
                                 ("The week before", str(p.before) if p.known else "Not known, the log does not go back that far"),
                                 ("Trend", trend[:1].upper() + trend[1:]),
                                 ("A fix", "" if not req else f"Live since {local(live)}, and it still comes" if live and p.last > live else f"Live since {local(live)}" if live else
                                  f"Asked for on {local(req.get('created_at'))}: {STATUS_WORDS.get(req.get('status'), str(req.get('status'))).lower()}"), ("Last seen", when(p.last)),
                                 ("Where it comes from", "Outside the agent: a server or connection that did not answer" if p.outside else "")])
        aside = p.id in (self.app.ui.get("aside") or [])
        self.p_hide.setText("Bring it back" if aside else "Set aside")
        self.p_hide.setAccessibleName(self.p_hide.text())
        self.p_fix.setEnabled(self.app.snap.claudia.ready and p.agent != "Claudia")
        self.p_fix.setToolTip("" if p.agent != "Claudia" else "Changes to Claudia herself are made outside her")

    def _fix(self) -> None:
        if self.now:
            self.app.request_change(self.now.agent, problems.fix_text(self.now))

    def _find_line(self) -> None:
        if self.now:
            p = self.now
            self.open_item(p.agent)
            self.level.setCurrentIndex(0)
            self.search.setText(max(re.split(r"[\d'\"]+|: |\S*[/\\]\S*", p.text), key=len).strip()[:60])

    def _aside(self) -> None:
        if self.now:
            aside = list(self.app.ui.get("aside") or [])
            if self.now.id in aside:
                aside.remove(self.now.id)
            else:
                aside.append(self.now.id)
            self.app.keep(aside=aside[-200:])
            self._list()

    def _tab(self, i: int) -> None:
        self.parts.setCurrentIndex(i)
        if i == 1:
            self.timer.start(2000)
            self._load(True)
        else:
            self.timer.stop()
            self._scan()

    # ------------------------------------------------------------------ reading a log
    def show_snapshot(self, s: Snapshot) -> None:
        names = [c["name"] for c in s.cards]
        if [self.agent.itemText(i) for i in range(self.agent.count())] != names:
            now = self._want or self.agent.currentText()
            self.agent.blockSignals(True)
            self.agent.clear()
            self.agent.addItems(names)
            self.agent.setCurrentIndex(max(0, self.agent.findText(now)))
            self.agent.blockSignals(False)
            self._files()
            if not self.found and self.tabs.currentIndex() == 0 and self.isVisible():
                self._scan()

    def opened(self) -> None:
        self._tab(self.tabs.currentIndex())

    def hideEvent(self, event) -> None:  # noqa: N802
        self.timer.stop()
        super().hideEvent(event)

    def _files(self) -> None:
        c = self.app.snap.card(self.agent.currentText())
        self._want = self.agent.currentText() or self._want
        files = find_logs(c) if c else []
        self.file.blockSignals(True)
        self.file.clear()
        for f in files:
            self.file.addItem(f.name, str(f))
        self.file.blockSignals(False)
        self._go(None)

    def _load(self, force: bool) -> None:
        path = self.file.currentData()
        self.stack.setCurrentIndex(0 if path else 1)
        if not path:
            self.rows = []
            self.count.setText("")
            return
        try:
            st = Path(path).stat()
            stamp = (path, st.st_mtime_ns, st.st_size)
        except OSError:
            stamp = (path, 0, 0)
        if stamp == self._stamp and not force:
            return
        self._stamp = stamp

        since = self.since

        def done(got):
            if self.file.currentData() == path and self.since != since:         # another place was asked for meanwhile
                self._load(True)
            elif self.file.currentData() == path:
                self.rows, parts = got
                self.day.set(parts)
                some = any(a or b for _, a, b in parts)
                self.day_words.setText(self.day.words())
                self.day.setVisible(some)
                self.prev.setVisible(some)
                self.next.setVisible(some)
                self._draw()
        self.app.worker.run("log:" + path, lambda: (log_lines(Path(path), since=since), log_troubles(Path(path), utcnow())), done, lambda e: self.count.setText(f"Could not read it: {e}"))

    def _step(self, by: int) -> None:
        """To the next half hour that has a trouble, from wherever the bar stands."""
        if self.day.step(by):
            self._go(self.day.parts[self.day.now][0])
        else:
            self.app.say("No more in that direction.")

    def _go(self, when) -> None:
        self.since = when
        self.end.setVisible(when is not None)
        self.follow.setVisible(when is None)
        if when is None:
            self.day.now = -1
            self.day.update()
        self._fresh = True
        self._load(True)

    def shown(self) -> list[tuple[str, str]]:
        want, q = self.level.currentData(), self.search.text().strip().lower()
        keep = {"all": None, "warn": ("WARNING", "ERROR", "CRITICAL"), "error": ("ERROR", "CRITICAL")}[want]
        return [r for r in self.rows if (keep is None or r[0] in keep) and (not q or q in r[1].lower())]

    def _draw(self) -> None:
        rows = self.shown()
        bar = self.text.verticalScrollBar()
        at = bar.value()
        self.text.setPlainText("\n".join(line for _, line in rows))
        extra = []
        for level, tone in (("WARNING", "warn"), ("ERROR", "bad"), ("CRITICAL", "bad")):
            fmt = QTextCharFormat()
            fmt.setForeground(T.colour(tone))
            extra += [(i, fmt) for i, r in enumerate(rows) if r[0] == level]
        marks = []
        for i, fmt in extra[-400:]:
            sel = QTextEdit.ExtraSelection()
            cur = QTextCursor(self.text.document().findBlockByNumber(i))
            cur.select(QTextCursor.SelectionType.LineUnderCursor)
            sel.cursor, sel.format = cur, fmt
            marks.append(sel)
        self.text.setExtraSelections(marks)
        n = len(self.rows)
        if self.since is not None:
            self.count.setText(f"{len(rows):,} of {n:,} lines from {local(self.since, '%A, {time}')} on")
            first = next((i for i, r in enumerate(rows) if r[0] != "INFO" and (t := when_of(r[1])) and t >= self.since), 0)
            if self._fresh:                                # put the first trouble a few lines below the top, and the cursor on it
                cur = QTextCursor(self.text.document().findBlockByNumber(first))
                self.text.setTextCursor(cur)
                self.text.verticalScrollBar().setValue(max(0, first - 3))
                self._fresh = False
            else:
                bar.setValue(at)
            return
        self.count.setText(f"{len(rows):,} of the last {n:,} lines" if rows or n else "The log is empty.")
        bar.setValue(bar.maximum() if self.follow.isChecked() else at)

    def _copy(self) -> None:
        self.app.copy("\n".join(line for _, line in self.shown()), "Copied the shown lines.")

    def open_item(self, key: str) -> None:
        self.tabs.setCurrentIndex(1)
        self._want = key
        i = self.agent.findText(key)
        if i >= 0:
            if i == self.agent.currentIndex():
                self._files()
            self.agent.setCurrentIndex(i)

    def find(self) -> None:
        self.tabs.setCurrentIndex(1)
        self.search.setFocus()
        self.search.selectAll()

