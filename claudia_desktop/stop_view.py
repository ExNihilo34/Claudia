"""After an emergency stop: one line per agent that says whether it really stopped, looked at again every second."""

from __future__ import annotations

import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from PySide6.QtCore import QTimer
from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent
from PySide6.QtWidgets import QWidget

from claudia import emergency, fleet

from .theme import T
from .widgets import Flow, Pane, Sheet, Status, button, label, row, set_tone

TONE = {emergency.WAITING: "busy", emergency.STOPPED: "good", emergency.IGNORED: "bad", emergency.UNKNOWN: "bad", emergency.AGAIN: "warn"}


class StopSheet(Sheet):
    """results: (name, did the switch go in, what was said) from core.estop. It never sends anything itself."""

    def __init__(self, app, results: list[tuple[str, bool, str]], homes: dict[str, Path], sent: datetime | None = None):
        super().__init__(app, "Emergency stop", ok="Close", cancel="")
        self.app, self.homes, self.sent = app, homes, sent or datetime.now(timezone.utc)
        self.lines: dict[str, tuple[Status, object, object]] = {}
        self.states: dict[str, str] = {}
        self.by_hand: dict[str, QWidget] = {}
        for name, ok, words in results:
            p = Pane(6, 14)
            shape, head, text = Status("busy" if ok else "bad", 18), label(name, "head"), label("Looking…" if ok else words, select=True)
            line = row(shape, head, gap=10)
            line.setStretch(1, 1)
            p.lay.addLayout(line)
            p.lay.addWidget(text)
            by_hand = QWidget()                       # only when the switch was not enough
            go = Flow()
            by_hand.setLayout(go)
            go.addWidget(button(f"Open {name}'s folder", lambda _=False, n=name: self.app.open_path(self.homes.get(n))))
            if sys.platform == "win32":
                go.addWidget(button("Open Task Manager", lambda: os.startfile("taskmgr.exe"), tip="Details, then the numbers named above"))
            by_hand.setVisible(not ok)
            p.lay.addWidget(by_hand)
            self.by_hand[name] = by_hand
            self.body.addWidget(p)
            self.lines[name] = (shape, head, text)
            self.states[name] = emergency.WAITING if ok else "failed"
            if not ok:
                head.setText(f"{name}: the stop was NOT set")
                set_tone(head, "bad")
        self.undo = label("Nothing was sold. You start them again in their own apps; Claudia cannot.", "muted")
        self.body.addWidget(self.undo)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.look)
        self.finished.connect(self.timer.stop)
        self.setMinimumWidth(T.px(420))
        self.look()
        if self._open():
            self.timer.start()

    def _open(self) -> bool:
        """Something may still change: it is stopping, or it refused and may yet be stopped by hand."""
        return bool({emergency.WAITING, emergency.IGNORED, emergency.UNKNOWN} & set(self.states.values()))

    def look(self, now: datetime | None = None) -> None:
        now, changed = now or datetime.now(timezone.utc), []
        for name, state in list(self.states.items()):
            if state in ("failed", emergency.STOPPED, emergency.AGAIN):
                continue
            home = self.homes[name]
            try:
                f = emergency.follow(name, home, self.sent, now, fleet.inspect(home, now=now, name=name).heartbeat)
            except Exception as exc:  # noqa: BLE001 - say that it is not known, never that it worked
                f = emergency.Follow(name.lower(), emergency.WAITING, f"I cannot tell yet ({exc.__class__.__name__}). Look in the {name} app.")
            shape, head, text = self.lines[name]
            shape.set(TONE[f.state])
            title = {emergency.WAITING: f"{name} is stopping", emergency.STOPPED: f"{name} has stopped" if name != "Meowth" else "Meowth is halted",
                     emergency.IGNORED: f"{name} has NOT stopped", emergency.UNKNOWN: f"{name}: look yourself", emergency.AGAIN: f"{name} runs again"}[f.state]
            since = int((now - self.sent).total_seconds())
            text.setText(f.words + (f" {since} s so far." if f.state == emergency.WAITING and since >= 3 else ""))
            if f.state != state or head.text() != title:
                head.setText(title)
                set_tone(head, "bad" if f.state in (emergency.IGNORED, emergency.UNKNOWN) else "")
                changed.append(f"{title}. {f.words}")
            self.by_hand[name].setVisible(f.state in (emergency.IGNORED, emergency.UNKNOWN))
            self.states[name] = f.state
        if changed:
            for shape, _, _ in self.lines.values():          # the new words may need another line: measure again from the inside out
                shape.parentWidget().layout().invalidate()
            QTimer.singleShot(0, self._fit)
            if self.isVisible():
                QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(self, " ".join(changed)))
            self.app.refresh()
        if not self._open():
            self.timer.stop()
