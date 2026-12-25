"""4.53.0: "Check this computer" in Tools: what needs a look comes first, and all of it can be copied."""

from PySide6.QtWidgets import QApplication, QLabel

from claudia import computer
from claudia_desktop.check_view import CheckSheet
from claudia_desktop.window import Palette

from .conftest import until


def test_the_sheet_fills_in_and_can_be_copied(window, answer, monkeypatch):
    monkeypatch.setattr(computer, "look", lambda home: [computer.Finding("Disk", "good", "1 TB free."), computer.Finding("Its parts", "bad", "Missing: openai.")])
    got = {}

    def fill(s):
        assert isinstance(s, CheckSheet)
        until(lambda: s.rows)
        got["names"] = [w.text() for i in range(s.grid.rowCount()) if (it := s.grid.itemAtPosition(i, 1)) and (w := it.widget())]
        got["words"] = s.verdict.text.text()
        s.b_copy.click()
        got["copied"] = QApplication.clipboard().text()
        s.look()
        until(lambda: s.b_again.isEnabled())
        assert s.width() <= s.screen().availableGeometry().width()
        lowest = s.scroll.mapTo(s, s.scroll.rect().bottomLeft()).y()
        assert lowest <= s.ok.mapTo(s, s.ok.rect().topLeft()).y()
        assert all(w.wordWrap() for w in s.grid.parentWidget().findChildren(QLabel) if ": " in w.accessibleName())
    seen = answer(yes=True, fill=fill)
    window.go("tools")
    window.pages["tools"].rows["computer"].click()
    assert len(seen) == 1 and got["words"] == "1 thing must be repaired."
    assert got["names"][0] == "Its parts" and "Drawing" in got["names"] and "BAD   Its parts" in got["copied"]


def test_the_test_message_goes_through_the_tray(window, answer, monkeypatch):
    said = []
    monkeypatch.setattr(window.tray, "say", lambda *a: said.append(a))
    seen = answer(yes=True, fill=lambda s: s._test())
    next(it for it in Palette(window).all if it.title == "Check this computer").data()
    assert seen and said and "needs you" in said[0][1]


def test_plan_a_new_agent_from_anywhere_puts_the_cursor_in_the_question(window):
    next(it for it in Palette(window).all if it.title == "Plan a new agent").data()
    page = window.pages["builder"]
    window.activateWindow()
    assert window.current == "builder" and page.now.currentIndex() == 0
    until(lambda: page.idle.text.hasFocus())
