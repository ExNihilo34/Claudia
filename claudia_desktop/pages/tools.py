"""Tools: start, check and look after Claudia herself. What each button does is written beside it."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QPlainTextEdit, QWidget

from claudia import fleet, restarts

from ..core import Snapshot, money
from ..theme import T
from ..widgets import Banner, Columns, Pane, Scroll, Status, button, confirm, label, row
from . import Page

CODE = Path(__file__).resolve().parents[2]


def _files(s: Snapshot) -> tuple[str, str]:
    if not s.problems:
        return "good", "All of them can be read."
    more = len(s.problems) - 1
    return "warn", s.problems[0] + (f" And {more} more, on the Fleet page." if more else "")


def health(s: Snapshot) -> dict[str, tuple[str, str]]:
    """The things she does and whether each works, as (colour, words)."""
    c = s.claudia
    if not c.ready:
        return {name: ("muted", words) for name, words in (("The agents", "Nobody watches them until she runs."),
                                                           ("Her answers", "None until she runs."), ("Discord", "Not connected."))} | {"Her files": _files(s)}
    n = sum(1 for x in s.cards if x["name"] != "Claudia" and x["state"] != "elsewhere")
    agents = ("good", f"Looks at {n} agent{'s' if n != 1 else ''} every minute. Last sign of life {fleet.age_text(c.age_s)}.") if n else ("muted", "No agents yet.")
    if s.writer == "oracle":
        answers = ("good", "Written by your own Oracle, free.")
    elif not s.month_cap:
        answers = ("good", f"{money(s.month_usd)} used this month.")
    else:
        part = s.month_usd / s.month_cap
        answers = (("bad", f"The {money(s.month_cap)} for this month are used up. Commands starting with ! still work.") if part >= 1 else
                   ("warn" if part >= .8 else "good", f"{money(s.month_usd)} of {money(s.month_cap)} used this month."))
    return {"The agents": agents, "Her answers": answers, "Her files": _files(s), "Discord": ("warn", c.discord) if c.discord else ("good", f"Connected. {c.quiet}".strip()) if c.linked else ("muted", "She has not said yet.")}


class ToolsPage(Page):
    key, title, icon = "tools", "Tools", "tools"

    def build(self) -> None:
        inner = QWidget()
        lay = Columns(14, 700)
        inner.setLayout(lay)
        her = Pane(10, 18)
        self.shape = Status("muted", 14)
        self.state = label("", "head")
        line = row(self.shape, self.state, gap=10)
        line.setStretch(1, 1)
        her.lay.addLayout(line)
        self.why = label("", "muted")
        her.lay.addWidget(self.why)
        self.lines: dict[str, tuple[Status, object]] = {}
        grid = QGridLayout()
        grid.setHorizontalSpacing(T.px(12))
        grid.setVerticalSpacing(T.px(8))
        for i, name in enumerate(("The agents", "Her answers", "Her files", "Discord")):
            shape, words = Status("muted", 11), label("")
            grid.addWidget(shape, i, 0, Qt.AlignmentFlag.AlignVCenter)
            head = label(name, "label")
            head.setWordWrap(False)
            grid.addWidget(head, i, 1)
            grid.addWidget(words, i, 2)
            self.lines[name] = (shape, words)
        grid.setColumnStretch(2, 1)
        her.lay.addLayout(grid)
        self.start = button("Start Claudia", self._start, "primary")
        self.freeze = button("Pause new work", self._freeze)
        self.restart = button("Restart Claudia", self._restart)
        her.lay.addLayout(row(self.start, self.freeze, self.restart, None))
        lay.addWidget(her)
        self.rows: dict[str, object] = {}
        for title, items in (
            ("Checks", [("computer", "Check this computer", "Python, room on the disk, messages beside the clock, start with Windows, the way to your iPhone.", self.check_computer),
                        ("check", "Check Claudia", "Looks for missing keys, wrong ids, agents that do not answer. Changes nothing, costs nothing.", self._check),
                        ("builder", "Check the builder", "Python, folders, keys and models. No AI model is called.", self._check_builder),
                        ("help", "Help file about her…", "Her own trouble, errors, settings and this computer on one page, without keys, to give to Claude.", lambda: self.app.help_file("Claudia"))]),
            ("Work now", [("scribe", "Read the break room now", "Collects ideas from the agents' chat, as she does every morning. Uses her monthly allowance.", lambda: self._cli("scribe", "Read the break room now?")),
                          ("triage", "Score new ideas now", "Gives each new idea its risk level. Uses her monthly allowance.", lambda: self._cli("triage", "Score new ideas now?"))]),
            ("Start with Windows", [("on", "Start Claudia when I log on", "Adds a task to Windows Task Scheduler that starts her out of sight.", lambda: self._cli("install-startup", "Start Claudia whenever you log on?")),
                                    ("off", "Stop starting her by herself", "Removes that task. Claudia keeps running until you close her.", lambda: self._cli("uninstall-startup", "Remove the task?"))]),
            ("Folders", [("home", "Claudia's folder", "Settings, records and logs.", lambda: self.app.open_path(self.app.home)),
                         ("backups", "Backups", "The versions that were kept, and whether each zip opens.", lambda: self.app.go("history", "backups")),
                         ("runs", "Build folders", "Everything each build wrote.", lambda: self.app.open_path(self.app.reader.runs_dir()))])):
            p = Pane(8, 18)
            p.lay.addWidget(label(title, "head"))
            for key, name, words, on in items:
                b = button(name, on)
                b.setMinimumWidth(T.px(230))
                self.rows[key] = b
                r = row(b, label(words, "muted"), gap=14)
                r.setStretch(1, 1)
                p.lay.addLayout(r)
            lay.addWidget(p)
        self.lay.addWidget(Scroll(inner), 3)
        self.out_box = Pane(8, 14)
        self.out_head = label("", "head")
        self.out_note = Banner("", "info")
        self.out = QPlainTextEdit()
        self.out.setReadOnly(True)
        self.out.setAccessibleName("Result")
        self.out.setFont(T.font(13, mono=True))
        head = row(self.out_head, button("Copy", lambda: self.app.copy(self.out.toPlainText(), "Copied."), "quiet"), button("Close", self._close, "quiet"))
        head.setStretch(0, 1)
        self.out_box.lay.addLayout(head)
        self.out_box.lay.addWidget(self.out_note)
        self.out_box.lay.addWidget(self.out, 1)
        self.out_box.hide()
        self.lay.addWidget(self.out_box, 2)

    def show_snapshot(self, s: Snapshot) -> None:
        c = s.claudia
        paused = c.frozen or c.stopped
        back = s.restarts.get("Claudia")
        away = back is not None and back.state == restarts.WAITING
        self.shape.set("bad" if not c.ready else "warn" if paused or c.discord else "good")
        self.state.setText("Claudia is not running" if not c.ready else "Claudia is paused" if paused else f"Claudia {c.version} is running")
        self.why.setText(c.reason if not c.ready else (c.why or "She starts nothing new until you resume her. Emergency stops always work.") if c.frozen else
                         "A file named STOP is in her folder. Remove it to let her work." if c.stopped else "Everything but Discord works." if c.discord else "She looks after the agents and answers you here and in Discord.")
        for name, (tone, words) in health(s).items():
            shape, text = self.lines[name]
            shape.set(tone)
            text.setText(words)
            text.setAccessibleName(f"{name}: {words}")
        if away:
            self.shape.set("busy")
            self.state.setText("Claudia is restarting")
            self.why.setText(f"{back.seconds} s so far. The agents go on without her.")
        self.start.setVisible(not c.ready and not away)
        self.start.setEnabled(not self.app.demo)
        self.start.setToolTip("Not in the demo" if self.app.demo else "Opens Claudia in her own window")
        self.freeze.setVisible(c.ready and not away)
        self.freeze.setText("Resume work" if c.frozen else "Pause new work")
        self.restart.setVisible(c.ready and not away)
        windows = sys.platform == "win32"
        for key in ("on", "off"):
            self.rows[key].setEnabled(windows and not self.app.demo)
            self.rows[key].setToolTip("" if windows and not self.app.demo else "Not in the demo" if self.app.demo else "Only on Windows")
        for key in ("scribe", "triage"):
            self.rows[key].setEnabled(not self.app.demo)
            self.rows[key].setToolTip("Not in the demo" if self.app.demo else "")

    # ------------------------------------------------------------------ doing
    def _start(self) -> None:
        bat = next((p for p in (self.app.home / "start_claudia.bat", CODE / "start_claudia.bat") if p.is_file()), None)
        if sys.platform != "win32" or bat is None:
            self.app.toast("Start her with: python -m claudia bot", "warn")
            return
        if self.app.snap.claudia.ready:
            self.app.toast("Claudia is already running.", "good")
            return
        try:
            subprocess.Popen(["cmd", "/c", "start", "Claudia", "/D", str(bat.parent), str(bat)], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            self.app.toast("Starting Claudia. This page turns green when she answers, usually within a minute.", "good")
        except OSError as exc:
            self.app.toast(f"Could not start her: {exc}", "bad")

    def _freeze(self) -> None:
        if self.app.snap.claudia.frozen:
            self.app.send("!unfreeze", "Resume work")
        elif confirm(self, "Pause new work?", "Claudia starts no builds, restarts or switches until you resume her. She keeps watching and answering.", "Pause"):
            self.app.send("!freeze", "Pause new work")

    def _restart(self) -> None:
        if confirm(self, "Restart Claudia?", "She first tries whether the new start would work, and is away for a few seconds. The agents keep running.", "Restart"):
            self.app.send("!restart Claudia", "Restart Claudia")

    def _close(self) -> None:
        self.out_box.hide()

    def show_output(self, title: str, note: str, text: str, tone: str = "info") -> None:
        self.out_head.setText(title)
        self.out_note.show_text(note, tone)
        self.out.setPlainText(text)
        self.out.setVisible(bool(text))
        self.out_box.show()

    def check_computer(self) -> None:
        from ..check_view import CheckSheet
        CheckSheet(self.app).exec()

    def _check(self) -> None:
        self._run("check", "Check Claudia", [sys.executable, "-m", "claudia", "doctor"])

    def _check_builder(self) -> None:
        self._run("builder", "Check the builder", [sys.executable, "-m", "triumvirate", "doctor"])

    def _cli(self, command: str, question: str) -> None:
        if confirm(self, question, "This runs once, now.", "Do it"):
            self._run(command, question.rstrip("?"), [sys.executable, "-m", "claudia", command])

    def _run(self, key: str, title: str, cmd: list[str]) -> None:
        self.show_output(title, "Running…", "")

        def work():
            env = {**os.environ, "CLAUDIA_HOME": str(self.app.home), "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
            p = subprocess.run(cmd, cwd=str(CODE), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=600,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            from claudia.safety import redact
            return p.returncode, redact((p.stdout + ("\n" + p.stderr if p.stderr.strip() else "")).strip())

        def done(result):
            code, text = result
            self.show_output(title, "Finished." if code == 0 else "Finished with something to look at. The lines below say what.", text or "It wrote nothing.",
                             "good" if code == 0 else "warn")
        if not self.app.worker.run("tool:" + key, work, done, lambda e: self.show_output(title, f"It did not run: {e}", "", "bad")):
            self.app.toast("That is already running.", "warn")


