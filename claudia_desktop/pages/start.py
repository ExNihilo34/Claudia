"""What the Builder shows while nothing is being built: say what you want, or take up what is lying there."""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QComboBox, QFileDialog, QPlainTextEdit, QWidget

from claudia import builds

from ..core import RUN_TONE, RUN_WORDS, Snapshot, local, money
from ..theme import T
from ..widgets import Columns, Pane, Scroll, Status, button, clear, column, label, row

EACH = 4                       # rows per box; the Plans and Builds tabs have the rest
BUSY = ("running", "starting", "waiting")
SILENT_H = 2                   # hours without a word after which a "running" build is not running any more


def alive(r: dict, now: float | None = None) -> bool:
    return r.get("status") in BUSY and (now or time.time()) - float(r.get("touched") or 0) < SILENT_H * 3600


def sort_out(runs: list[dict], specs: list[dict], practice: bool = False) -> dict[str, list[dict]]:
    """{running, stopped, planned, finished}, newest first. A stopped build is settled once the same version was finished by a
    later one, and a plan once anything was built from it. Practice counts only while practising."""
    runs = [r for r in runs if practice or not r.get("mock")]
    what = lambda x: (str(x.get("name") or "").lower(), str(x.get("version") or ""))                # noqa: E731
    out: dict[str, list[dict]] = {"running": [], "stopped": [], "planned": [], "finished": []}
    done: set = set()
    for r in sorted(runs, key=lambda r: str(r.get("run_id")), reverse=True):
        if r.get("status") == "done":
            out["finished"].append(r)
        elif what(r) not in done:
            out["running" if alive(r) else "stopped"].append(r)
        done.add(what(r))                                   # also after a stopped one: only the latest try of a version counts
    out["planned"] = [s for s in specs if what(s) not in done]
    return out


class Line(QWidget):
    """One thing with its state, a sentence about it, and what can be done with it."""

    def __init__(self, tone: str, title: str, text: str, *buttons: QWidget):
        super().__init__()
        words = QWidget()
        lay = column(words, 2)
        lay.addWidget(label(title))
        if text:
            lay.addWidget(label(text, "muted"))
        r = row(Status(tone, 14), words, *buttons, gap=10)
        r.setStretch(1, 1)
        r.setAlignment(r.itemAt(0).widget(), Qt.AlignmentFlag.AlignTop)
        for b in buttons:
            r.setAlignment(b, Qt.AlignmentFlag.AlignVCenter)
        self.setLayout(r)


class Box(Pane):
    """A heading with its lines, and a word when there are more than fit. Hidden while it has none."""

    def __init__(self, title: str, more: Any = None):
        super().__init__(10, 16)
        self.name, self.more = title, more
        self.head = label(title, "head")
        self.lay.addWidget(self.head)
        self.rows = QWidget()
        self.rows_lay = column(self.rows, 12)
        self.lay.addWidget(self.rows)
        self.foot = label("", "muted")
        self.lay.addWidget(self.foot)
        self.b_more = button("", more, "quiet")
        self.lay.addWidget(self.b_more, 0, Qt.AlignmentFlag.AlignLeft)
        self.hide()

    def show_lines(self, lines: list[Line], total: int, foot: str = "") -> None:
        clear(self.rows_lay)
        for x in lines:
            self.rows_lay.addWidget(x)
        self.say(foot)
        self.b_more.setText(f"All {total}")
        self.b_more.setAccessibleName(f"{self.name}, all {total}")
        self.b_more.setVisible(total > len(lines))
        self.setVisible(bool(lines))

    def say(self, foot: str) -> None:
        self.foot.setText(foot)
        self.foot.setVisible(bool(foot))


class StartView(QWidget):
    def __init__(self, page):
        super().__init__()
        self.page, self.app = page, page.app
        inner = QWidget()
        lay = column(inner, 14)
        ask = Pane(10, 16)
        ask.lay.addWidget(label("What should it do?", "big"))
        self.text = QPlainTextEdit()
        self.text.setPlaceholderText("Say it in a sentence or two. For example: tell me an hour before it rains when I am away from home.")
        self.text.setAccessibleName("What should it do?")
        self.text.setTabChangesFocus(True)
        self.text.setFixedHeight(T.px(84))
        self.text.installEventFilter(self)
        self.text.textChanged.connect(self._ready)
        ask.lay.addWidget(self.text)
        self.who = QComboBox()
        self.who.setAccessibleName("A new agent, or a better version of one you have")
        self.who.addItem("A new agent", "")
        self.folders: list[str] = []
        self.who.currentIndexChanged.connect(lambda _: self._ready())
        self.b_go = button("Start talking", self.start, "primary", "Ctrl+Enter")
        line = row(self.who, button("Another folder…", self._folder, "quiet", "Improve something that is not in the list"), self.b_go, None, gap=10)
        ask.lay.addLayout(line)
        self.hint = label("", "muted")
        ask.lay.addWidget(self.hint)
        lay.addWidget(ask)
        cards = QWidget()
        self.columns = Columns(14, 430, 2)
        cards.setLayout(self.columns)
        self.running = Box("Being built now")
        self.stopped = Box("Stopped, waiting for you", lambda: page.tabs.setCurrentIndex(2))
        self.planned = Box("Planned, not built yet", lambda: page.tabs.setCurrentIndex(1))
        self.finished = Box("Finished lately", lambda: page.tabs.setCurrentIndex(2))
        for b in (self.running, self.stopped, self.planned, self.finished):
            self.columns.addWidget(b)
        lay.addWidget(cards)
        lay.addStretch(1)
        out = column(self)
        out.addWidget(Scroll(inner))
        self.worth = ""
        self._last: tuple = ()
        self._ready()

    # ---------------------------------------------------------------- the one question
    def _ready(self) -> None:
        self.b_go.setEnabled(bool(self.text.toPlainText().strip()) and not self.page.trouble)
        practice = self.page.practice.isChecked()
        self.hint.setText(("Practice: no AI model is called and nothing is charged. It always plans the same small example." if practice else
                           "Talking costs a few cents. You see what the build costs, and say yes, before anything is built.")
                          + (" The result is a new version beside the old one; nothing that runs is changed." if self.who.currentData() else ""))

    def start(self) -> None:
        text = self.text.toPlainText().strip()
        if not text or self.page.trouble:
            return
        folder = self.who.currentData()
        self.page.talk([folder] if folder else [], text)
        self.text.clear()
        self.who.setCurrentIndex(0)

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            self.start()
            return True
        return super().eventFilter(obj, event)

    def show_snapshot(self, s: Snapshot) -> None:
        want = [("A new agent", "")] + [(f"A better {c['name']}, from {c['version']}", str(c["code"])) for c in s.cards if c.get("code") and c.get("version")]
        self._offer(want + [(Path(f).name, f) for f in self.folders if f not in [d for _w, d in want]])
        self._worth(s)

    def _offer(self, want: list[tuple[str, str]]) -> None:
        if want != [(self.who.itemText(i), self.who.itemData(i)) for i in range(self.who.count())]:
            now = self.who.currentData()
            self.who.blockSignals(True)
            self.who.clear()
            for words, data in want:
                self.who.addItem(words, data)
            self.who.setCurrentIndex(max(0, self.who.findData(now)))
            self.who.blockSignals(False)

    def _folder(self) -> None:
        """A folder she does not know as an agent; from then on it stands in the list like the others."""
        f = QFileDialog.getExistingDirectory(self, "Choose the agent's folder", str(self.app.root))
        if f:
            if self.who.findData(f) < 0:
                self.folders.append(f)
                self.who.addItem(Path(f).name, f)
            self.who.setCurrentIndex(self.who.findData(f))

    def _worth(self, s: Snapshot) -> None:
        self.worth = builds.worth_words(s.worth)
        self.finished.say(self.worth)

    # ---------------------------------------------------------------- what is lying there
    def show_work(self, runs: list[dict], specs: list[dict]) -> None:
        mine = self.page.busy()
        now = (runs, specs, self.page.practice.isChecked(), [alive(r) for r in runs], [(s.id, s.status) for s in mine])
        if now == self._last:
            return                                          # drawing it again would take the keyboard's place away
        self._last = now
        self._ready()
        w = sort_out(runs, specs, self.page.practice.isChecked())
        look = lambda r: button("Look", lambda: self.page.open_item(r["run_id"]), "chip", name=f"Look at {self._name(r)}")      # noqa: E731
        others = [r for r in w["running"] if r["run_id"] not in {s.run_id for s in mine}]
        self.running.show_lines([Line(RUN_TONE.get(s.status, "busy"), s.label, RUN_WORDS.get(s.status, s.status), button("Back to it", lambda s=s: self.page.follow(s), name=f"Back to {s.label}")) for s in mine]
                                + [Line("busy", self._name(r), f"{RUN_WORDS.get(r['status'], r['status'])}, {money(r['cost'])} so far", look(r)) for r in others[:EACH]], len(mine) + len(others))
        self.stopped.show_lines([Line("warn" if r["status"] in BUSY else RUN_TONE.get(r["status"], "warn"), self._name(r), f"{self._why(r)} {money(r['cost'])} so far.", look(r),
                                      button("Continue…", lambda r=r: self.page.resume(r["run_id"], r["mock"]), name=f"Continue {self._name(r)}"))
                                 for r in w["stopped"][:EACH]], len(w["stopped"]))
        self.planned.show_lines([Line("accent", self._name(s), str(s["summary"]),
                                      button("Look", lambda s=s: self.page.open_plan(s["path"]), "chip", "What it must do and what it should cost", f"Look at the plan for {self._name(s)}"))
                                 for s in w["planned"][:EACH]], len(w["planned"]))
        self.finished.show_lines([Line("good", self._name(r), f"{local(r['created'], '%b %d')}, {money(r['cost'])}" + (", practice" if r["mock"] else ""), look(r))
                                  for r in w["finished"][:EACH]], len(w["finished"]), self.worth)

    @staticmethod
    def _name(r: dict) -> str:
        return f"{r.get('name') or r.get('run_id') or 'Without a name'} {r.get('version') or ''}".strip()

    @staticmethod
    def _why(r: dict) -> str:
        if r["status"] in BUSY:
            return "It stopped without a word, perhaps when the computer was switched off."
        why = str((r.get("escalation") or {}).get("reason") or RUN_WORDS.get(r["status"], r["status"])).strip()
        return why if why.endswith((".", "!", "?")) else why + "."
