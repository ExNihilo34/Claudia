"""Is this computer ready for Claudia and her window? Each line says what is so, and what to do where something is not."""

from __future__ import annotations

import statistics
import time

import PySide6
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QGridLayout, QSystemTrayIcon, QWidget

from claudia import computer
from claudia.computer import GOOD, OFF, WARN, Finding

from .theme import T
from .widgets import Banner, Scroll, Sheet, Status, button, clear, label

SLOW_MS = 120.0


def window(win) -> list[Finding]:
    """What only the window itself can say. Runs on its own thread, so it is quick."""
    app = QApplication.instance()
    out = [Finding("Window", GOOD, f"Drawn by Qt {PySide6.__version__}, on {_place(app.platformName())}.")]
    screens = [f"{round(s.geometry().width() * s.devicePixelRatio())} x {round(s.geometry().height() * s.devicePixelRatio())} at {round(s.devicePixelRatio() * 100)} %" for s in app.screens()]
    out.append(Finding("Screen" if len(screens) == 1 else "Screens", GOOD, "; ".join(screens) + f". Text size {win.ui.get('size', 100)} %."))
    took = []
    for _ in range(3):
        t = time.perf_counter()
        win.grab()
        took.append((time.perf_counter() - t) * 1000)
    ms = statistics.median(took)
    out.append(Finding("Drawing", WARN if ms > SLOW_MS else GOOD, f"{ms:.0f} ms for the whole window" + (". That is slow; close what else is busy." if ms > SLOW_MS else ".")))
    if not win.tray.icon:
        out.append(Finding("Messages", WARN, "This computer has no place beside the clock, so she can only tell you things in the window."))
    elif not QSystemTrayIcon.supportsMessages():
        out.append(Finding("Messages", WARN, "The icon beside the clock is there, but messages are switched off in Windows."))
    elif not win.ui.get("notify", True):
        out.append(Finding("Messages", OFF, "Switched off in Settings."))
    else:
        out.append(Finding("Messages", GOOD, "On. The button below shows one, to be sure that Windows lets it through."))
    return out


def _place(name: str) -> str:
    return {"windows": "Windows", "cocoa": "macOS", "xcb": "Linux", "wayland": "Linux", "offscreen": "no screen"}.get(name, name)


class CheckSheet(Sheet):
    def __init__(self, win):
        super().__init__(win, "This computer", ok="Done", cancel="")
        self.win = win
        self.comfort = 720
        self.rows: list[Finding] = []
        self.verdict = Banner("Looking…", "info")
        self.body.addWidget(self.verdict)
        inner = QWidget()
        self.grid = QGridLayout(inner)
        self.grid.setContentsMargins(0, T.px(4), T.px(8), T.px(4))
        self.grid.setHorizontalSpacing(T.px(12))
        self.grid.setVerticalSpacing(T.px(11))
        self.grid.setColumnStretch(2, 1)
        self.scroll = Scroll(inner)
        self.body.addWidget(self.scroll, 1)
        foot = self.lay.itemAt(self.lay.count() - 1).layout()
        self.b_again = button("Look again", self.look, "quiet")
        self.b_copy = button("Copy", lambda: win.copy(self.text(), "Copied."), "quiet")
        self.b_test = button("Show a test message", self._test, "quiet", "A message beside the clock, as she shows when something needs you")
        for i, b in enumerate((self.b_test, self.b_copy, self.b_again)):
            foot.insertWidget(i, b)
        self.b_test.setVisible(bool(win.tray.icon))
        self.look()

    def look(self) -> None:
        self.b_again.setEnabled(False)
        self.verdict.show_text("Looking…", "info")
        if not self.win.worker.run("computer", lambda: computer.look(self.win.home), self._show, self._failed):
            self.verdict.show_text("It is still looking.", "info")

    def _failed(self, exc: Exception) -> None:
        try:
            self.verdict.show_text(f"It could not look: {exc}", "bad")
            self.b_again.setEnabled(True)
        except RuntimeError:
            pass                                     # closed meanwhile

    def _show(self, rows: list[Finding]) -> None:
        try:
            self.verdict.isVisible()
        except RuntimeError:
            return                                   # closed while it was looking
        self.rows = rows + window(self.win)
        clear(self.grid)
        gap, tall = T.px(11), T.px(8)
        room = T.px(self.comfort - 44 - 190)                   # what is left for the words beside the names
        for i, r in enumerate(sorted(self.rows, key=lambda r: {"bad": 0, "warn": 1}.get(r.tone, 2))):       # what needs a look, first
            name = label(r.name, "label")
            name.setWordWrap(False)
            words = label(r.words, "muted" if r.tone == OFF else "", select=True)
            words.setAccessibleName(f"{r.name}: {r.words}")
            tall += max(words.heightForWidth(room), name.sizeHint().height()) + gap
            for col, w in enumerate((Status(r.tone, 13), name, words)):
                self.grid.addWidget(w, i, col, Qt.AlignmentFlag.AlignTop if col < 2 else Qt.AlignmentFlag(0))
        tone, words = computer.verdict(self.rows)
        self.verdict.show_text(words, tone)
        self.b_again.setEnabled(True)
        self.scroll.setMinimumHeight(min(T.px(460), tall))
        self._fit()

    def text(self) -> str:
        return computer.text(self.rows)

    def _test(self) -> None:
        self.win.tray.say("A test from Claudia", "This is what you see when something needs you.")
