"""The help file: read it, leave parts out, then copy or save it. The window sends it nowhere (new in 4.22.0)."""

from __future__ import annotations

import re
from pathlib import Path

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QFont, QSyntaxHighlighter, QTextCharFormat
from PySide6.QtWidgets import QBoxLayout, QCheckBox, QDialog, QFileDialog, QLineEdit, QPlainTextEdit, QWidget

from claudia import __version__, helpfile
from claudia.fleet import utcnow

from .theme import T
from .widgets import Pane, Scroll, button, column, label, row

_OUT = re.compile(r"\[(?:money|address|phone|ip|id|amount|REDACTED[^\]]*)\]")


class _Marks(QSyntaxHighlighter):
    """Headings stand out, and so does every place where something was taken out."""

    def highlightBlock(self, text: str) -> None:  # noqa: N802
        if text.startswith("#"):
            f = QTextCharFormat()
            f.setFontWeight(QFont.Weight.Bold)
            f.setForeground(T.colour("accent"))
            self.setFormat(0, len(text), f)
        for m in _OUT.finditer(text):
            f = QTextCharFormat()
            f.setForeground(T.colour("warn"))
            self.setFormat(m.start(), len(m[0]), f)


class HelpDialog(QDialog):
    def __init__(self, app, name: str, question: str = ""):
        super().__init__(app)
        self.app, self.name, self.parts, self.boxes, self._off = app, name, [], {}, set()
        self.setWindowTitle(f"Help file for {name}")
        self.setModal(True)
        lay = column(self, 12, 18)
        lay.addWidget(label(f"Help file for {name}", "head"))
        lay.addWidget(label(f"Everything known about {'her' if name == 'Claudia' else 'it'} on one page, to paste into a chat with Claude. You read it first and leave out what you like. Nothing is sent from here.", "muted"))
        self.ask = QLineEdit(question)
        self.ask.setPlaceholderText(f"Your question, for example: Why does {name} stop at night?")
        self.ask.setAccessibleName("Your question")
        self.ask.setMaxLength(500)
        self.wait = QTimer(self, singleShot=True, interval=350, timeout=self.read)
        self.ask.textChanged.connect(lambda _: self.wait.start())
        lay.addWidget(self.ask)
        side = QWidget()
        s = column(side, 6, 4)
        s.addWidget(label("In it", "head"))
        self.holder = column(gap=2)
        s.addLayout(self.holder)
        s.addSpacing(T.px(10))
        s.addWidget(label("Always taken out", "head"))
        s.addWidget(label("Keys, addresses, phone and long id numbers, and your Windows name.", "muted"))
        self.money = QCheckBox("Leave amounts of money in")
        self.money.toggled.connect(lambda _: self.read())
        s.addWidget(self.money)
        s.addStretch(1)
        left = Pane(0, 12)
        left.lay.addWidget(Scroll(side))
        self.left = left
        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.text.setAccessibleName("The page")
        self.text.setFont(T.font(13, mono=True))
        self.text.setTabChangesFocus(True)
        self.text.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.marks = _Marks(self.text.document())
        self.pair = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.pair.setSpacing(T.px(12))
        left.setMinimumWidth(T.px(285))
        self.pair.addWidget(left, 0)
        self.pair.addWidget(self.text, 1)
        lay.addLayout(self.pair, 1)
        self.count = label("Reading…", "muted", wrap=False)
        self.save = button("Save as…", self._save)
        self.take = button("Copy", self._copy, "primary")
        lay.addLayout(row(self.count, None, button("Close", self.reject), self.save, self.take))
        for b in (self.save, self.take):
            b.setEnabled(False)
        size = app.size()
        self.resize(min(T.px(1080), int(size.width() * .94)), min(T.px(780), int(size.height() * .92)))
        self.ask.setFocus()
        self.read()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        narrow = event.size().width() < T.px(640)
        self.pair.setDirection(QBoxLayout.Direction.TopToBottom if narrow else QBoxLayout.Direction.LeftToRight)

    # ------------------------------------------------------------------ reading
    def read(self) -> None:
        s = self.app.snap
        card = s.card(self.name)
        if not card and self.name == "Claudia":              # her own page must be there most of all when she is not
            card = {"name": "Claudia", "version": __version__, "home": str(self.app.home), "state": "no sign of life"}
        if not card:
            self.count.setText(f"{self.name} is no longer in the fleet.")
            return
        want = (self.ask.text(), self.money.isChecked())
        got = lambda text: self._show(text, want)  # noqa: E731
        if not self.app.worker.run("helpfile", lambda: helpfile.make(card, s.uptime, s.changes, utcnow(), question=want[0], money=want[1], config_dir=self.app.home / "config",
                                                                               cards=s.cards),
                                   got, lambda e: self.count.setText(f"Could not read it: {e}")):
            self.wait.start()                       # still busy with the letter before this one

    def _show(self, text: str, want: tuple) -> None:
        if want != (self.ask.text(), self.money.isChecked()):
            self.wait.start()
            return
        self.parts = helpfile.sections(text)
        names = [n for n, _ in self.parts if n]
        if names != list(self.boxes):
            for b in self.boxes.values():
                b.deleteLater()
            self.boxes = {}
            for n in names:
                b = QCheckBox(n)
                b.setChecked(n not in self._off)
                b.toggled.connect(lambda on, n=n: ((self._off.discard if on else self._off.add)(n), self._draw()))
                self.holder.addWidget(b)
                self.boxes[n] = b
        self._draw()

    def page(self) -> str:
        return "".join(t for n, t in self.parts if n not in self._off)

    def _draw(self) -> None:
        text, bar = self.page(), self.text.verticalScrollBar()
        at = bar.value()
        if self.text.toPlainText() != text:
            self.text.setPlainText(text)
            bar.setValue(at)
        hid = len(_OUT.findall(text))
        self.count.setText(f"{len(text):,} characters" + (f", {hid} thing{'s' if hid != 1 else ''} taken out" if hid else ""))
        for b in (self.save, self.take):
            b.setEnabled(True)

    # ------------------------------------------------------------------ giving it
    def _copy(self) -> None:
        self.app.copy(self.page(), "Copied. Paste it into a chat with Claude.")
        self.accept()

    def _save(self) -> None:
        name = f"{self.name} help {utcnow().astimezone():%Y-%m-%d %H%M}.md"
        path, _ = QFileDialog.getSaveFileName(self, "Save the help file", str(Path.home() / name), "Text (*.md *.txt)")
        if not path:
            return
        try:
            Path(path).write_text(self.page(), encoding="utf-8")
        except OSError as exc:
            self.count.setText(f"Not saved: {exc.strerror or exc}")
            return
        self.app.toast(f"Saved as {Path(path).name}.", "good")
        self.accept()
