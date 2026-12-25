"""4.17.0: History opens on the week."""

from __future__ import annotations

from PySide6.QtGui import QGuiApplication

from claudia_desktop.pages.history import CHANGES
from claudia_desktop.widgets import Tiles

from .conftest import settle, until


def test_the_week_and_the_weeks_before(window):
    window.go("history", "week")
    p = window.pages["history"].week
    until(lambda: p.week)
    assert "NineS was down" in p.head.text() and p.ran.count() == 15 and not p.newer.isVisible()
    first = p.when.text()
    head = p.head
    p.read()
    settle()
    p.older.click()
    until(lambda: p.week.back == 1)
    assert p.when.text() != first and p.newer.isVisible() and p.head is head
    for _ in range(5):
        p.go(1)
    until(lambda: p.week.back == 4)
    assert not p.older.isEnabled() and "No record" in p.tiles.parts[0][2].text()
    p._copy()
    assert "The week," in QGuiApplication.clipboard().text() and "**" not in QGuiApplication.clipboard().text()


def test_a_link_to_an_agent_opens_the_list_of_changes(window):
    window.go("history", "Key")
    h = window.pages["history"]
    assert h.tabs.currentIndex() == CHANGES and h.agent.currentData() == "Key"
    h.tabs.setCurrentIndex(0)
    h.find()
    assert h.tabs.currentIndex() == CHANGES


def test_tiles_take_as_many_lines_as_they_need(qapp):
    t = Tiles()
    t.set([(f"n{i}", "1", "words", "") for i in range(4)])
    for width, across in ((1200, 4), (600, 2), (250, 1)):
        t.resize(width, 300)
        t._place()
        assert t.across == across
