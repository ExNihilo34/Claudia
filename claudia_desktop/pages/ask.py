"""Ask Claudia: the same conversation as in Discord, without Discord."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QKeyEvent
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLineEdit, QPlainTextEdit, QSizePolicy, QVBoxLayout, QWidget

from claudia import inbox, saying
from claudia.fleet import parse_ts

from ..core import OWN_APP_ONLY, Request, Snapshot, cents, clock, money
from ..theme import T
from ..widgets import Banner, Flow, Pane, Scroll, button, clear, column, label, row
from . import Page

QUICK = [(saying.QUESTIONS[c], f"!{c}") for c in ("fleet", "queue", "usage", "changes", "problems", "today", "week", "month", "backups", "whatsnew", "help")]
SHOWN = 120
WIDEST = 1240


class Bubble(QFrame):
    def __init__(self, who: str, text: str, when: str, tone: str = "", typed: str = ""):
        super().__init__()
        mine = who == "owner"
        self.setObjectName("bubble")
        self.setStyleSheet(f"#bubble {{ background: {T.c['select' if mine else 'surface2']}; border-radius: {T.px(10)}px; }}")
        lay = QVBoxLayout(self)
        lay.setContentsMargins(T.px(13), T.px(9), T.px(13), T.px(10))
        lay.setSpacing(T.px(3))
        self.who = label(("You" if mine else "Claudia") + (f", {when}" if when else ""), "label", tone)
        text, _, source = str(text).partition("\nSource: ")
        self.text = label(_readable(text), select=True)
        self.text.setAccessibleName(f"{'You' if mine else 'Claudia'}: {text}")
        if typed and typed != text:
            self.text.setToolTip(typed)                  # the command behind the words, for who wants to type it
        lay.addWidget(self.who)
        lay.addWidget(self.text)
        if source:                                       # where an answer came from: there to check, quieter than the answer
            lay.addSpacing(T.px(2))
            lay.addWidget(label(f"From {_readable(source)}", "label", select=True))
        # as wide as its longest line, up to a comfortable reading width; longer lines wrap
        fm = self.text.fontMetrics()
        need = max([fm.horizontalAdvance(x) for x in self.text.text().splitlines()] + [self.who.fontMetrics().horizontalAdvance(self.who.text())]) + T.px(30)
        self.setMaximumWidth(min(need, T.px(760)))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)


def _readable(text: str) -> str:
    """Discord's bold and code marks, without the marks."""
    import re
    return re.sub(r"```\w*\n?|\*\*|(?<!\w)`|`(?!\w)", "", str(text)).strip()


class AskPage(Page):
    key, title, icon = "ask", "Ask Claudia", "ask"

    def build(self) -> None:
        self._seen: tuple = ()
        self.found: tuple[str, list[dict], int] | None = None            # what was looked for, the messages, how many there are in all
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search the conversation")
        self.search.setAccessibleName("Search the conversation")
        self.search.setClearButtonEnabled(True)
        self.search.setFixedWidth(T.px(230))
        self.search.textChanged.connect(lambda _: self.timer.start(180))
        self.head.addWidget(self.search, 0, Qt.AlignmentFlag.AlignTop)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self._look)
        self.state = Banner("", "warn", "Start Claudia", lambda: self.app.go("tools"))
        self.lay.addWidget(self.state)
        pane = Pane(10, 14)
        holder = QWidget()
        self.talk = column(holder, 10, 4)
        self.talk.addStretch(1)
        self.scroll = Scroll(holder)
        self.scroll.setAccessibleName("Conversation")
        self.scroll.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        pane.lay.addWidget(self.scroll, 1)
        self.wait = label("", "muted")
        self.wait.hide()
        pane.lay.addWidget(self.wait)
        quick = QWidget()
        flow = Flow(gap=6)
        quick.setLayout(flow)
        self.quick = []
        for words, command in QUICK:
            b = button(words, lambda c=command, w=words: self.send(c, w), "chip")
            flow.addWidget(b)
            self.quick.append(b)
        pane.lay.addWidget(quick)
        self.box = QPlainTextEdit()
        self.box.setPlaceholderText("Ask in plain words, or type a command such as !queue")
        self.box.setAccessibleName("Your message to Claudia")
        self.box.setTabChangesFocus(True)
        self.box.setFixedHeight(T.px(74))
        self.box.installEventFilter(self)
        self.search.installEventFilter(self)
        self.go_button = button("Send", lambda: self.send(), "primary", "Enter sends, Shift+Enter starts a new line")
        pane.lay.addLayout(row(self.box, self.go_button))
        self.lay.addWidget(pane, 1)
        self.sub.setText("Questions use Claudia's monthly allowance. Commands starting with ! are free.")

    def resizeEvent(self, event) -> None:  # noqa: N802
        """A conversation is read in a column. On a very wide window it stands in the middle, not from edge to edge."""
        super().resizeEvent(event)
        side = max(T.px(22), (event.size().width() - T.px(WIDEST)) // 2)
        if self.lay.contentsMargins().left() != side:
            self.lay.setContentsMargins(side, T.px(18), side, T.px(18))

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.search and event.type() == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape and self.search.text():
            self._stop_looking()
            self.box.setFocus()
            return True
        if obj is self.box and event.type() == QEvent.Type.KeyPress:
            e: QKeyEvent = event
            if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not e.modifiers() & Qt.KeyboardModifier.ShiftModifier:
                self.send()
                return True
            if e.key() == Qt.Key.Key_Up and not self.box.toPlainText() and self._mine():
                self.box.setPlainText(self._mine())
                self.box.selectAll()
                return True
        return super().eventFilter(obj, event)

    def _mine(self) -> str:
        """The owner's last message, to edit and send again. Empty when there is none yet."""
        rows = [r for r in inbox.said(self.app.home, 40) if r.get("who") == "owner"]
        return str(rows[-1]["text"]) if rows else ""

    def show_snapshot(self, s: Snapshot) -> None:
        self.state.setVisible(not s.claudia.ready)
        if not s.claudia.ready:
            self.state.text.setText(s.claudia.reason)
        if s.at:
            cap = f" of {money(s.month_cap)}" if s.month_cap else ""
            self.sub.setText("Questions are answered from your agents' files by Oracle, your own AI server. Everything on this page is free." if s.writer == "oracle" else
                             f"Questions have an AI model answer from your agents' files. Used this month: {money(s.month_usd)}{cap}. The buttons and commands are free.")
        for b in [*self.quick, self.go_button]:
            b.setEnabled(s.claudia.ready)
        self.refresh()

    # ------------------------------------------------------------------ looking for something said earlier
    def _look(self) -> None:
        words = self.search.text().strip()
        if not words:
            self.found = None
            return self.refresh()
        known = self.app.snap.proposals

        def shown(r: dict) -> str:
            return saying.in_words(r["text"], known) if r["who"] == "owner" else saying.with_names(r["text"], known)

        def done(got) -> None:
            if self.search.text().strip() == words:
                self.found = (words, *got)
                self.refresh()
            else:
                self._look()                         # typed on while it was looking
        self.app.worker.run("said", lambda: inbox.search(self.app.home, words, shown=shown), done, lambda e: self.app.toast(f"Could not search: {e}", "bad"))

    def _stop_looking(self) -> None:
        self.timer.stop()
        self.search.blockSignals(True)
        self.search.clear()
        self.search.blockSignals(False)
        self.found = None
        self.refresh()

    def _show_found(self) -> None:
        words, rows, total = self.found
        known = self.app.snap.proposals
        sig = ("found", words, total, len(rows))
        self.wait.setText("Nothing here holds these words." if not total else f"{total} message{'' if total == 1 else 's'} with these words"
                          + (f", the newest {len(rows)} shown" if total > len(rows) else "") + ". Esc goes back to the conversation.")
        self.wait.show()
        if sig == self._seen:
            return
        self._seen = sig
        clear(self.talk)
        self.talk.addStretch(1)
        self._rows(rows, [saying.in_words(r["text"], known) if r["who"] == "owner" else saying.with_names(r["text"], known) for r in rows])
        QTimer.singleShot(0, self._to_end)
        QTimer.singleShot(60, self._to_end)

    # ------------------------------------------------------------------ where an answer leads
    def _leads(self, rows: list[dict]) -> None:
        """Under the newest answer: the page it is about, or the agents and proposals that it names."""
        at = next((i for i in range(len(rows) - 1, -1, -1) if rows[i]["who"] == "claudia"), None)
        if at is None or at != len(rows) - 1:
            return
        s = self.app.snap
        asked = next((r["text"] for r in reversed(rows[:at]) if r["who"] == "owner"), "") if at and rows[at].get("req") == rows[at - 1].get("req") else ""
        got = saying.leads(asked, rows[at]["text"], s.cards, s.proposals, own_app=OWN_APP_ONLY)
        if not got:
            return
        box = QWidget()
        flow = Flow(gap=6)
        box.setLayout(flow)
        for what, key, words in got:
            b = button(words, lambda w=what, k=key: self._follow(w, k))
            if what == "restart":
                b.setEnabled(s.claudia.ready)
            flow.addWidget(b)
        self.talk.addWidget(box)

    def _follow(self, what: str, key: str) -> None:
        if what == "restart":
            self.app.pages["fleet"].restart(key)
        else:
            self.app.go(what.partition(":")[2], key)

    def refresh(self) -> None:
        if self.found:
            return self._show_found()
        rows = [r for r in inbox.said(self.app.home, SHOWN) if r.get("who") in ("owner", "claudia")]
        shown = {r.get("req") for r in rows}
        extra = [r for r in self.app.desk.requests if r.open and r.rid not in shown]
        failed = [r for r in self.app.desk.requests if r.state == "taken_back"]
        known = self.app.snap.proposals
        said = [saying.in_words(r["text"], known) if r["who"] == "owner" else saying.with_names(r["text"], known) for r in rows]
        last_tone = tuple((c["name"], c.get("tone")) for c in self.app.snap.cards)
        sig = tuple((r.get("ts"), words) for r, words in zip(rows, said)) + tuple((r.rid, r.state) for r in extra + failed) + last_tone
        going = [r for r in self.app.desk.requests if r.open]
        self.wait.setVisible(bool(going))
        if going:
            self.wait.setText(("This takes longer than usual. The answer appears here when it comes. " if going[0].state == "late" else "") + f"{self.app.desk.doing()[1]}…")
        if sig == self._seen:
            return
        self._seen = sig
        bar = self.scroll.verticalScrollBar()
        at_end = bar.value() >= bar.maximum() - T.px(40)
        clear(self.talk)
        self.talk.addStretch(1)
        self._rows(rows, said)
        for r in failed:
            self._add("owner", saying.in_words(r.text, known), clock(datetime.fromtimestamp(r.sent)))
            self._add("claudia", r.reply, "not delivered", "warn")
        for r in extra:
            self._add("owner", saying.in_words(r.text, known), clock(datetime.fromtimestamp(r.sent)))
        if rows and not extra and not failed:
            self._leads(rows)
        if not rows and not extra and not failed:
            e = label("Say hello, or press one of the buttons below. Everything you say here is also kept in Claudia's record.", "muted")
            e.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.talk.addWidget(e)
            self.talk.addStretch(1)
        if at_end:
            QTimer.singleShot(0, self._to_end)
            QTimer.singleShot(60, self._to_end)

    def _rows(self, rows: list[dict], said: list[str]) -> None:
        last = ""
        for r, words in zip(rows, said):
            ts = parse_ts(r.get("ts"))
            when = ts.astimezone() if ts else None
            day = f"{when:%A, %B %d}" if when else ""
            if day and day != last:
                last = day
                d = label(day, "label")
                d.setAlignment(Qt.AlignmentFlag.AlignHCenter)
                self.talk.addWidget(d)
            self._add(r["who"], words, ", ".join(x for x in (f"from your {r['device']}" if r.get("device") else "", clock(when) if when else "", "free, by Oracle" if r.get("by") == "oracle" else cents(r.get("usd"))) if x), typed=r["text"])

    def _to_end(self) -> None:
        try:
            bar = self.scroll.verticalScrollBar()
            bar.setValue(bar.maximum())
        except RuntimeError:
            pass

    def _add(self, who: str, text: str, when: str, tone: str = "", typed: str = "") -> None:
        b = Bubble(who, text, when, tone, typed)
        line = QHBoxLayout()
        line.setContentsMargins(0, 0, 0, 0)
        if who == "owner":
            line.addStretch(1)
            line.addWidget(b, 100)
        else:
            line.addWidget(b, 100)
            line.addStretch(1)
        self.talk.addLayout(line)

    def opened(self) -> None:
        self.box.setFocus()
        QTimer.singleShot(0, self._to_end)
        QTimer.singleShot(120, self._to_end)

    def open_item(self, key: str) -> None:
        self.box.setPlainText(key)
        self.box.selectAll()
        self.box.setFocus()

    def look_for(self, words: str) -> None:
        """What was said with these words."""
        self.search.setText(words)
        self.search.setFocus()

    def find(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def send(self, text: str = "", title: str = "") -> None:
        mine = not text
        text = text or self.box.toPlainText().strip()
        if not text:
            self.box.setFocus()
            return
        if self.app.send(text, title or text, quiet=True) is not None and mine:       # the words stay in the box when nothing was sent
            self.box.clear()
        if self.found:
            self._stop_looking()                      # the answer comes in the conversation, not among what was found
        self.refresh()

    def answered(self, _r: Request) -> None:
        self.refresh()


