"""4.63.0: the month in the window."""

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from claudia_desktop.pages.history import CHANGES, MONTH
from claudia_desktop.widgets import Days

from .conftest import settle, until


def opened(window):
    window.resize(1300, 900)
    window.go("history", "month")
    p = window.pages["history"].month
    until(lambda: p.month is not None, 10)
    settle()
    return p


def test_every_agent_day_by_day_and_what_stands_out(window):
    p = opened(window)
    h = window.pages["history"]
    assert h.tabs.currentIndex() == MONTH and h.tabs.tabText(MONTH) == "The month" and h.tabs.tabText(CHANGES) == "All changes"
    assert "Claudia" not in p.rows and {"Zapp", "NineS", "Kelevra"} <= set(p.rows) and "Morpheus" in p.head.text()
    assert {n.agent for n in p.month.notes} == {"NineS", "Morpheus"} and p.rows["Kelevra"][1].text() == "On another computer"
    assert "Down 4 times" in p.rows["NineS"][0].accessibleName()


def test_a_day_is_picked_by_mouse_or_keys_and_read_out(window):
    p = opened(window)
    days = p.rows["NineS"][0]
    assert isinstance(days, Days) and not p.said.isVisible()
    QTest.mouseClick(days, Qt.MouseButton.LeftButton, pos=QPoint(days.width() - 3, 20))
    assert days.at == 29 and p.said.text().endswith(".") and "NineS: down" in p.said.text() and "Down" not in p.said.text()[:5]
    assert p.rows["Zapp"][0].at == 29, "the same day is marked for the others"
    days.setFocus()
    QTest.keyClick(days, Qt.Key.Key_Left)
    assert days.at == 28 and days.accessibleDescription() and p.said.text().startswith(p.month.rows[0].days[28].title())
    p.read()
    settle()
    assert days.at == 28 and p.rows["NineS"][0] is days, "a refresh keeps the place"


def test_the_month_is_copied_as_text(window):
    p = opened(window)
    p.take.click()
    assert "What stands out" in QGuiApplication.clipboard().text() and "**" not in QGuiApplication.clipboard().text()
