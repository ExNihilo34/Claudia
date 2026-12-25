"""The window's tests: a made-up fleet in a temporary folder, drawn off screen. No network, no real agent, no keys."""

from __future__ import annotations

import os
import sys
import threading
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
if os.name == "nt":                             # without a screen Qt does not look for the fonts of Windows by itself
    os.environ.setdefault("QT_QPA_FONTDIR", os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "Fonts"))
pytest.importorskip("PySide6", reason="the window needs PySide6-Essentials")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog, QMenu, QWidget  # noqa: E402

from claudia_desktop import demo, theme  # noqa: E402
from claudia_desktop.window import Window  # noqa: E402


@pytest.fixture(autouse=True)
def _own_environment():
    """The demo engine sets environment variables for its folder; every test gets the old ones back."""
    before = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(before)


@pytest.fixture(autouse=True)
def _nothing_left_open():
    """Every window a test made is gone after it. A new look is drawn for all of them, so what stayed made each later test slower."""
    yield
    if QApplication.instance():
        for w in QApplication.topLevelWidgets():
            w.deleteLater()
        settle()


@pytest.fixture(autouse=True)
def _no_stray_windows(monkeypatch):
    """A part that is shown before it has its place in a page flashes up on the screen as a window of its own (and costs a second)."""
    seen, real = [], QWidget.setVisible

    def watch(self, on):
        if on and self.parentWidget() is None and not isinstance(self, (QDialog, QMenu)):
            caller = sys._getframe(1)
            if "claudia_desktop" in caller.f_code.co_filename:
                seen.append(f"{type(self).__name__} in {os.path.basename(caller.f_code.co_filename)}:{caller.f_lineno}")
        return real(self, on)

    monkeypatch.setattr(QWidget, "setVisible", watch)
    yield
    assert not seen


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    theme.apply(app, "dark", 100, motion=False)
    return app


@pytest.fixture
def home(tmp_path):
    return demo.build(tmp_path / "Fleet")


class Engine(demo.Engine):
    """Told not to listen any more, it first ends the round it is in. Otherwise a last heartbeat can follow what the test wrote."""

    def __init__(self, *a, **k):
        self.round = threading.RLock()
        super().__init__(*a, **k)

    @property
    def listening(self):
        return self._listening

    @listening.setter
    def listening(self, on):
        with self.round:
            self._listening = on

    def tick(self):
        with self.round:
            super().tick()


@pytest.fixture
def engine(home):
    e = Engine(home, step_s=0.02)
    yield e
    e.stop()


def settle() -> None:
    QApplication.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)      # a test has no event loop to do this for it


def until(test, seconds: float = 30.0):
    """Let the window work until test() is true. The time is only for a computer that is busy: it is never waited out when all is well."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        settle()
        got = test()
        if got:
            return got
        time.sleep(0.01)
    raise AssertionError("the window did not get there in time")


@pytest.fixture
def window(qapp, home, engine):
    engine.start()
    theme.apply(qapp, "dark", 100, motion=False)
    from claudia_desktop import core
    core.save_ui_state(home, {"theme": "dark", "size": 100, "motion": False})
    w = Window(home, demo=True)
    w.resize(1280, 820)
    w.show()
    until(lambda: w.snap.cards)
    yield w
    for p in w.pages.values():
        p.leave_ok = lambda: True
    w.close()
    w.deleteLater()
    settle()


@pytest.fixture
def answer(monkeypatch):
    """Answers dialogs without showing them: answer(yes=True, fill=function that fills the dialog in)."""
    seen = []

    def use(yes: bool = True, fill=None):
        def fake(self):
            seen.append(self)
            if fill:
                fill(self)
            check = getattr(self, "check", None)
            if yes and check and check():
                return QDialog.DialogCode.Rejected
            return QDialog.DialogCode.Accepted if yes else QDialog.DialogCode.Rejected
        monkeypatch.setattr(QDialog, "exec", fake)
        return seen
    return use
