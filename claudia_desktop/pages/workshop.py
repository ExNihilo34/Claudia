"""The workshop: agents that are still being made, and what each one needs to become a finished one (new in 4.5.0)."""

from __future__ import annotations

import subprocess
import sys
from typing import TYPE_CHECKING

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFileDialog, QGridLayout, QVBoxLayout, QWidget

from claudia import workshop
from claudia.safety import redact

from ..theme import T
from ..widgets import (Empty, Facts, Flow, Item, MasterDetail, Pane, RowList, Scroll, Status, button, clear, column, confirm, label, row, set_tone, stacked)

if TYPE_CHECKING:
    from .builder import BuilderPage

LOG_LINES = 12


class Ladder(QWidget):
    """The steps to a finished agent, each done or still to do."""

    def __init__(self):
        super().__init__()
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(T.px(10))
        self.grid.setVerticalSpacing(T.px(8))
        self.grid.setColumnStretch(1, 1)
        self.grid.setColumnStretch(3, 1)
        self._drawn: tuple = ()

    def show_steps(self, steps: list[tuple[str, bool, str]]) -> None:
        sig = tuple((a, b) for a, b, _ in steps)
        if sig == self._drawn:
            return
        self._drawn = sig
        clear(self.grid)
        half = -(-len(steps) // 2)
        for i, (name, ok, ask) in enumerate(steps):
            at, side = i % half, 2 * (i // half)
            mark = Status("good" if ok else "muted", 12)
            words = label(name)
            set_tone(words, "" if ok else "warn")
            words.setAccessibleName(f"{name}: {'done' if ok else 'still to do'}")
            words.setToolTip("Done" if ok else ask)
            self.grid.addWidget(mark, at, side, Qt.AlignmentFlag.AlignVCenter)
            self.grid.addWidget(words, at, side + 1)


class WorkshopView(QWidget):
    def __init__(self, page: "BuilderPage"):
        super().__init__()
        self.page, self.app = page, page.app
        self.guests: list[workshop.Guest] = []
        self.name = ""
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        self.list = RowList("Agents in the workshop")
        self.list.chosen.connect(lambda it: self._choose(it.key))
        self.list.opened.connect(lambda it: (self._choose(it.key), self.md.show_detail()))
        self.none = Empty("The workshop is empty", "Agents without an app of their own appear here by themselves, as soon as they have a folder beside the others.",
                          "Add a folder…", self.add, "builder")
        self.left = stacked(self.list, self.none)
        left = Pane(8, 12)
        left.lay.addWidget(self.left, 1)
        self.b_add = button("Add a folder…", self.add, "quiet")
        self.b_back = button("Bring back…", self.bring_back, "quiet")
        left.lay.addLayout(row(self.b_add, self.b_back, None))
        body = QWidget()
        col = column(body, 12, 4)
        self.shape = Status("muted", 14)
        self.state = label("", "label")
        line = row(self.shape, self.state, gap=8)
        line.setStretch(1, 1)
        col.addLayout(line)
        self.title = label("", "big")
        self.role = label("", "muted", select=True)
        col.addWidget(self.title)
        col.addWidget(self.role)
        buttons = QWidget()
        self.flow = Flow()
        buttons.setLayout(self.flow)
        self.b_finish = button("Let the builder finish it…", self.finish, "primary", "Starts a conversation with what is missing already written down")
        self.b_start = button("Start", self.start)
        self.b_stop = button("Stop", self.stop, "danger")
        self.b_log = button("Open its log", lambda: self.app.open_path(self.guest().log))
        self.b_folder = button("Open folder", lambda: self.app.open_path(self.guest().home))
        self.b_out = button("Take out", self.take_out, tip="Leaves its folder alone; it only stops being listed here")
        for b in (self.b_finish, self.b_start, self.b_stop, self.b_log, self.b_folder, self.b_out):
            self.flow.addWidget(b)
        col.addWidget(buttons)
        self.steps_head = label("", "head")
        self.ladder = Ladder()
        col.addWidget(self.steps_head)
        col.addWidget(self.ladder)
        self.facts_head = label("What it reports", "head")
        self.facts = Facts()
        col.addWidget(self.facts_head)
        col.addWidget(self.facts)
        self.log_head = label("Newest lines of its log", "head")
        self.log = label("", select=True)
        self.log.setFont(T.font(12, mono=True))
        col.addWidget(self.log_head)
        col.addWidget(self.log)
        col.addStretch(1)
        right = Pane(0, 18)
        self.stack = stacked(Empty("Choose an agent", "What it has and what it still needs is shown here.", icon="builder"), Scroll(body))
        right.lay.addWidget(self.stack)
        self.md = MasterDetail(left, right, "All agents in the workshop", (2, 3))
        lay.addWidget(self.md)

    # ------------------------------------------------------------------ data
    def _kept(self) -> dict:
        d = self.app.ui.get("workshop")
        d = d if isinstance(d, dict) else {}
        return {k: [str(x) for x in d.get(k) or []] if isinstance(d.get(k), list) else [] for k in ("added", "hidden")}

    def guest(self) -> workshop.Guest | None:
        return next((g for g in self.guests if g.name == self.name), None)

    def reload(self) -> None:
        kept = self._kept()

        def make():
            guests = workshop.all_guests(self.app.root, kept["added"], kept["hidden"])
            return guests, {g.name: redact("\n".join(_tail(g.log))) for g in guests}
        self.app.worker.run("workshop", make, self._show_all, lambda e: self.app.toast(f"Could not read the workshop: {e}", "bad"))

    def _show_all(self, got) -> None:
        self.guests, self.logs = got
        self.list.show_items([Item(g.name, g.name, g.role or f"{g.done} of {len(g.steps)} steps done", g.version, self._tone(g), data=g) for g in self.guests])
        self.left.setCurrentIndex(0 if self.guests else 1)
        self.b_back.setVisible(bool(self._kept()["hidden"]))
        if self.guests and not self.guest():
            self.name = self.guests[0].name
        if self.guests:
            self.list.pick(self.name, quiet=True)
        self._show()

    @staticmethod
    def _tone(g: workshop.Guest) -> str:
        return "good" if g.running else "muted"

    def _choose(self, name: str) -> None:
        self.name = name
        self._show()

    def _show(self) -> None:
        g = self.guest()
        self.stack.setCurrentIndex(1 if g else 0)
        if not g:
            return
        self.shape.set(self._tone(g))
        stopping = workshop.stop_is_set(g)
        self.state.setText(("Running" if g.running else "Has never run" if g.state == "no heartbeat" else f"Not running, last seen {g.heartbeat}")
                           + (", asked to stop" if stopping else "") + (", added by you" if g.added else ""))
        self.title.setText(f"{g.name} {g.version}".strip())
        self.role.setText(g.role)
        self.role.setVisible(bool(g.role))
        self.b_finish.setVisible(bool(g.missing))
        self.b_finish.setEnabled(bool(self.page.manager) and not self.page.trouble)
        self.b_start.setVisible(g.start is not None)
        self.b_start.setEnabled(not g.running)
        self.b_start.setToolTip("It is already running" if g.running else f"Runs {g.start.name}" if g.start else "")
        self.b_stop.setVisible(g.stop_file is not None)
        self.b_stop.setEnabled(g.running and not stopping)
        self.b_log.setVisible(g.log is not None)
        n = len(g.steps)
        self.steps_head.setText("A finished agent: every step is done" if g.done == n else f"{g.done} of {n} steps to a finished agent")
        self.ladder.show_steps(g.steps)
        self.facts.show_pairs(g.figures)
        for w in (self.facts_head, self.facts):
            w.setVisible(bool(g.figures))
        text = self.logs.get(g.name, "")
        self.log.setText(text)
        for w in (self.log_head, self.log):
            w.setVisible(bool(text))

    # ------------------------------------------------------------------ doing
    def _keep(self, **kw) -> None:
        self.app.keep(workshop={**self._kept(), **kw})
        self.reload()

    def add(self) -> None:
        folder = QFileDialog.getExistingDirectory(self, "Choose the agent's folder", str(self.app.root))
        if folder:
            self.add_folder(folder)

    def add_folder(self, folder: str) -> None:
        k = self._kept()
        self._keep(added=sorted({*k["added"], folder}), hidden=[h for h in k["hidden"] if h != folder])

    def take_out(self) -> None:
        g = self.guest()
        k = self._kept()
        self._keep(added=[a for a in k["added"] if a != str(g.home)], hidden=sorted({*k["hidden"], str(g.home)}))
        self.app.toast(f"{g.name} is out of the workshop. Its folder is untouched.", "good")

    def bring_back(self) -> None:
        from pathlib import Path

        from ..widgets import ask_choice
        k = self._kept()
        back = ask_choice(self, "Bring back an agent", "Which one?", [(h, Path(h).name) for h in k["hidden"]], ok="Bring back")
        if back:
            self._keep(hidden=[h for h in k["hidden"] if h != back])

    def finish(self) -> None:
        g = self.guest()
        self.page.plan([str(g.code)], first=workshop.request_text(g))

    def start(self) -> None:
        g = self.guest()
        if not confirm(self, f"Start {g.name}?", f"This runs {g.start.name} from its folder. If {g.name} is meant for one computer only, make sure it is not running on another one.", "Start"):
            return
        if self.app.demo or sys.platform != "win32":
            self.app.toast("Not in the demo." if self.app.demo else f"Start it with {g.start}", "warn")
            return
        from claudia.config import agent_env
        try:
            subprocess.Popen(["cmd", "/c", "start", g.name, "/D", str(g.start.parent), str(g.start)], env=agent_env(),
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.app.toast(f"Starting {g.name}.", "good")
        except OSError as exc:
            self.app.toast(f"Could not start {g.name}: {exc}", "bad")

    def stop(self) -> None:
        g = self.guest()
        if confirm(self, f"Stop {g.name}?", f"This writes {g.stop_file.name}, the file {g.name} said it watches for. It finishes by itself.", "Stop", danger=True):
            try:
                workshop.request_stop(g)
                self.app.toast(f"Asked {g.name} to stop.", "good")
            except (OSError, ValueError) as exc:
                self.app.toast(f"Could not ask {g.name} to stop: {exc}", "bad")
            self.reload()


def _tail(path, lines: int = LOG_LINES, size: int = 20_000) -> list[str]:
    if path is None:
        return []
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            fh.seek(max(0, fh.tell() - size))
            return [x[:200] for x in fh.read().decode("utf-8", "replace").splitlines()[-lines:]]
    except OSError:
        return []
