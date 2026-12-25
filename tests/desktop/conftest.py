"""The window's tests: a made-up fleet in a temporary folder, drawn off screen. No network, no real agent, no keys."""

from __future__ import annotations

import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6", reason="the window needs PySide6-Essentials")

from PySide6.QtCore import QCoreApplication, QEvent  # noqa: E402
from PySide6.QtWidgets import QApplication, QDialog  # noqa: E402

from claudia_desktop import demo, theme  # noqa: E402
from claudia_desktop.window import Window  # noqa: E402


@pytest.fixture(autouse=True)
def _own_environment():
    """The demo engine sets environment variables for its folder; every test gets the old ones back."""
    before = dict(os.environ)
    yield
    os.environ.clear()
    os.environ.update(before)


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    theme.apply(app, "dark", 100, motion=False)
    return app


@pytest.fixture
def home(tmp_path):
    return demo.build(tmp_path / "Fleet")


@pytest.fixture
def engine(home):
    e = demo.Engine(home, step_s=0.02)
    yield e
    e.stop()


def settle() -> None:
    QApplication.processEvents()
    QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)      # a test has no event loop to do this for it


def until(test, seconds: float = 8.0):
    """Let the window work until test() is true."""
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
