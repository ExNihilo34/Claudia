"""4.69.0: an unexpected error in the window is written down and said, with the way to help."""

import logging
import sys

import pytest
from PySide6.QtCore import QTimer

from claudia_desktop import __main__ as start
from claudia_desktop.help_view import HelpDialog

from .conftest import settle, until


@pytest.fixture
def hooked(window, tmp_path, monkeypatch):
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(sys, "__stderr__", None)
    root, before = logging.getLogger(), list(logging.getLogger().handlers)
    level = root.level
    start._log(tmp_path, [window])
    yield window, tmp_path / "logs" / "claudia_app.log"
    for h in [h for h in root.handlers if h not in before]:
        root.removeHandler(h)
        h.close()
    root.setLevel(level)


def _break():
    raise ValueError("a fault made for this test")


def test_said_once_and_written_every_time(hooked, monkeypatch):
    window, log = hooked
    asked = []
    monkeypatch.setattr(window, "help_file", lambda name, q="": asked.append(name))
    for _ in range(3):
        try:
            _break()
        except ValueError:
            sys.excepthook(*sys.exc_info())
    settle()
    box = window.toast_box
    assert box.isVisible() and "went wrong" in box.text.text() and box.act.isVisible() and not box.undo.isVisible()
    assert log.read_text(encoding="utf-8").count("a fault made for this test") == 6          # the line that raised it, and what it said
    assert box.text.height() >= box.text.heightForWidth(box.text.width()), "both lines whole"
    box.act.click()
    assert asked == ["Claudia"] and not box.isVisible()
    QTimer.singleShot(0, window, window.went_wrong)
    settle()
    assert not box.isVisible(), "not again within ten minutes"
    window.toast("Saved.")
    assert not box.act.isVisible()


def test_her_own_page_opens_from_tools_also_when_she_is_not_in_the_list(window, monkeypatch):
    window.go("tools")
    seen = []
    monkeypatch.setattr(HelpDialog, "exec", lambda self: seen.append(self))
    window.pages["tools"].rows["help"].click()
    until(lambda: seen[0].boxes, 20)
    assert {"This computer", "How she is set up", "The agents she looks after"} <= set(seen[0].boxes)
    monkeypatch.setattr(type(window.snap), "card", lambda self, name: None)
    d = HelpDialog(window, "Claudia")
    until(lambda: d.boxes, 20)
    assert "no sign of life" in d.page()
