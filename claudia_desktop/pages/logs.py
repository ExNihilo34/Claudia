"""Logs: the end of any agent's log, with the lines that matter easy to find. Keys are hidden before anything is shown."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QCheckBox, QComboBox, QLineEdit, QPlainTextEdit, QTextEdit

from ..core import Snapshot, log_lines
from ..theme import T
from ..widgets import Empty, Pane, button, label, row, stacked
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
        self.rows: list[tuple[str, str]] = []
        self._stamp: tuple | None = None
        self._want = "Claudia"
        self.agent = QComboBox()
        self.agent.setAccessibleName("Agent")
        self.agent.currentIndexChanged.connect(lambda _: self._files())
        self.file = QComboBox()
        self.file.setAccessibleName("Log file")
        self.file.setMinimumContentsLength(14)
        self.file.currentIndexChanged.connect(lambda _: self._load(True))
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
        self.lay.addWidget(pane, 1)
        self.sub.setText("Read only. Anything that looks like a key is hidden.")
        self.timer = QTimer(self)
        self.timer.timeout.connect(lambda: self._load(False))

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

    def opened(self) -> None:
        self.timer.start(2000)
        self._load(True)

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
        self._load(True)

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

        def done(rows):
            if self.file.currentData() == path:
                self.rows = rows
                self._draw()
        self.app.worker.run("log:" + path, lambda: log_lines(Path(path)), done, lambda e: self.count.setText(f"Could not read it: {e}"))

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
        self.count.setText(f"{len(rows):,} of the last {n:,} lines" if rows or n else "The log is empty.")
        bar.setValue(bar.maximum() if self.follow.isChecked() else at)

    def _copy(self) -> None:
        self.app.copy("\n".join(line for _, line in self.shown()), "Copied the shown lines.")

    def open_item(self, key: str) -> None:
        self._want = key
        i = self.agent.findText(key)
        if i >= 0:
            if i == self.agent.currentIndex():
                self._files()
            self.agent.setCurrentIndex(i)

    def find(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

