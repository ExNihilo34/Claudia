"""What a new version changes: a summary first, then every file, line by line (new in 4.1.0)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QKeySequence, QShortcut, QSyntaxHighlighter, QTextCharFormat, QTextCursor
from PySide6.QtWidgets import QDialog, QPlainTextEdit, QVBoxLayout, QWidget

from .theme import T
from .widgets import Banner, Facts, Item, MasterDetail, Pane, RowList, Scroll, button, column, label, row, stacked

RISK = {2: "On the path to money or orders", 3: "Locked for automated work"}
KIND = {"added": "New file", "removed": "Taken out", "changed": "Changed"}


class _Colours(QSyntaxHighlighter):
    """Colour on top of the + and - that every line keeps, so it also reads without colour."""

    def highlightBlock(self, text: str) -> None:  # noqa: N802
        f = QTextCharFormat()
        if text.startswith("+"):
            f.setForeground(T.colour("good"))
        elif text.startswith("-"):
            f.setForeground(T.colour("bad"))
        elif text.startswith("@@"):
            f.setForeground(T.colour("accent"))
        else:
            f.setForeground(QColor(T.colour("muted")))
        self.setFormat(0, len(text), f)


class ChangesDialog(QDialog):
    def __init__(self, parent: QWidget, title: str, c: Any, note: str = ""):
        super().__init__(parent)
        self.c = c
        self.setWindowTitle(title)
        self.setModal(True)
        lay = column(self, 12, 18)
        lay.addWidget(label(title, "head"))
        lay.addWidget(label(f"{c.old.name} compared with {c.new.name}. {c.headline()}" + (f" {note}" if note else ""), "muted"))
        self.files = RowList("Files that changed", lines=1)
        order = sorted(c.files, key=lambda f: (-f.tier if f.tier > 1 else 0, f.path.startswith("tests/"), f.path))
        self.files.show_items([Item("", "Summary", c.headline(), tone="accent")] + [
            Item(f.path, f.path.rsplit("/", 1)[-1], (f.path.rsplit("/", 1)[0] + "/, " if "/" in f.path else "") + KIND[f.kind].lower(),
                 f"+{f.added} -{f.removed}" if f.lines else "", {2: "warn", 3: "bad"}.get(f.tier, "muted"), RISK.get(f.tier, ""), f) for f in order])
        self.files.chosen.connect(self._show)
        self.files.opened.connect(lambda it: (self._show(it), self.md.show_detail()))
        left = Pane(8, 10)
        left.lay.addWidget(self.files)

        summary = QWidget()
        s = column(summary, 10, 4)
        if c.warnings:
            s.addWidget(label("Look at this first", "head"))
            for w in c.warnings:
                s.addWidget(Banner(w, "warn"))
        for g in c.good:
            s.addWidget(Banner(g, "good"))
        if not c.warnings and c.files:
            s.addWidget(Banner("Nothing here touches money, orders, locked files, new packages or new internet addresses.", "good"))
        if c.settings:
            s.addWidget(label("Settings", "head"))
            s.addWidget(Facts([(name, f"{a or '(not set)'}  →  {b or '(taken out)'}") for _, name, a, b in c.settings[:40]]))
        s.addStretch(1)

        one = QWidget()
        o = QVBoxLayout(one)
        o.setContentsMargins(0, 0, 0, 0)
        o.setSpacing(T.px(8))
        self.path = label("", "big", select=True)
        self.about = label("", "muted")
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setAccessibleName("Changed lines")
        self.text.setFont(T.font(13, mono=True))
        self.text.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.colours = _Colours(self.text.document())
        o.addWidget(self.path)
        o.addWidget(self.about)
        o.addWidget(self.text, 1)
        right = Pane(0, 14)
        self.stack = stacked(Scroll(summary), one)
        right.lay.addWidget(self.stack)
        self.md = MasterDetail(left, right, "All files", (2, 5), narrow=680)
        lay.addWidget(self.md, 1)
        self.count = label("", "muted", wrap=False)
        self.next = button("Next change", self._next, tip="Jump to the next changed lines  F3")
        close = button("Close", self.accept, "primary")
        lay.addLayout(row(self.count, None, self.next, close))
        QShortcut(QKeySequence("F3"), self, self._next)
        self.files.pick("")
        self._show(self.files.current())
        size = parent.window().size()
        self.resize(min(T.px(1180), int(size.width() * .94)), min(T.px(800), int(size.height() * .92)))
        self.files.setFocus()

    def _show(self, it: Item | None) -> None:
        f = it.data if it else None
        self.stack.setCurrentIndex(1 if f else 0)
        self.next.setVisible(bool(f and f.lines))
        if not f:
            self.count.setText("")
            return
        self.path.setText(f.path)
        self.about.setText(". ".join(x for x in (KIND[f.kind], RISK.get(f.tier, ""), f.note.rstrip(".")) if x) + ".")
        self.text.setPlainText("\n".join(f.lines))
        self.text.setVisible(bool(f.lines))
        self.count.setText(f"{f.added} added, {f.removed} taken out")

    def _next(self) -> None:
        """The next block of changed lines, starting over at the end."""
        doc = self.text.document()
        at = self.text.textCursor().blockNumber()
        heads = [i for i in range(doc.blockCount()) if doc.findBlockByNumber(i).text()[:1] in "+-" and doc.findBlockByNumber(i).text()
                 and (i == 0 or doc.findBlockByNumber(i - 1).text()[:1] not in ("+", "-"))]
        if not heads:
            return
        to = next((i for i in heads if i > at), heads[0])
        self.text.setTextCursor(QTextCursor(doc.findBlockByNumber(to)))
        self.text.centerCursor()
