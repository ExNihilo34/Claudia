"""Tells the owner when something new needs them, and keeps an eye on the fleet from the tray (new in 4.2.0)."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from .core import Attention, Snapshot, attention, set_apart
from .icons import app_icon

if TYPE_CHECKING:
    from .window import Window

AGAIN_S = 1800.0           # the same thing is not announced twice within half an hour


class Tray(QObject):
    def __init__(self, app: "Window"):
        super().__init__(app)
        self.app = app
        self.known: set[tuple[str, str, str]] | None = None      # None until the first look: old news is not announced
        self.told: dict[tuple[str, str, str], float] = {}
        self.target: Attention | None = None
        self.icon: QSystemTrayIcon | None = None
        if QSystemTrayIcon.isSystemTrayAvailable():
            self.icon = QSystemTrayIcon(app_icon(), self)
            self.menu = QMenu()
            self.menu.addAction("Open Claudia", self.open)
            self.menu.addAction("Small window", self.app.small_window)
            self.menu.addAction("Emergency stop\u2026", lambda: (self.open(), self.app.pages["fleet"].stop_all()))
            self.menu.addSeparator()
            self.menu.addAction("Quit", self.app.quit)
            self.icon.setContextMenu(self.menu)
            self.icon.setToolTip("Claudia")
            self.icon.activated.connect(lambda why: self.open() if why in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick) else None)
            self.icon.messageClicked.connect(self._clicked)
            self.icon.show()

    @staticmethod
    def _key(a: Attention) -> tuple[str, str, str]:
        return a.kind, a.target, a.tone if a.kind == "agent" else a.title

    def look(self, s: Snapshot, now: float | None = None) -> list[Attention]:
        """Compare with the last look. Returns what was announced."""
        now = time.monotonic() if now is None else now
        needs = [a for a in set_apart(attention(s), self.app.ui.get("later"), time.time())[0] if a.kind != "file"]
        keys = {self._key(a) for a in needs}
        first, before, self.known = self.known is None, self.known or set(), keys
        if self.icon:
            self.icon.setToolTip(f"Claudia: {len(needs)} need you" if len(needs) != 1 else "Claudia: 1 needs you")
        if first or not s.at:
            return []
        fresh = [a for a in needs if self._key(a) not in before and now - self.told.get(self._key(a), -AGAIN_S) >= AGAIN_S]
        if not fresh or not self.app.ui.get("notify", True) or (self.app.isActiveWindow() and self.app.isVisible()):
            return []
        for a in fresh:
            self.told[self._key(a)] = now
        self.target = fresh[0]
        title = fresh[0].title if len(fresh) == 1 else f"{len(fresh)} things need you"
        text = fresh[0].detail if len(fresh) == 1 else "\n".join(a.title for a in fresh[:4])
        self.say(title, text[:240])
        return fresh

    def say(self, title: str, text: str) -> None:
        if self.icon:
            self.icon.showMessage(title, text, app_icon(), 10_000)
        QApplication.alert(self.app)

    def _clicked(self) -> None:
        self.open()
        a, self.target = self.target, None
        if a and a.kind == "proposal":
            self.app.go("proposals", a.target)
        elif a and a.kind == "agent":
            self.app.go("fleet", a.target)

    def open(self) -> None:
        self.app.setWindowState(self.app.windowState() & ~self.app.windowState().WindowMinimized)
        self.app.show()
        self.app.raise_()
        self.app.activateWindow()
