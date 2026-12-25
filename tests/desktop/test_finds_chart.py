"""4.66.0: the chart of what the second model found."""

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from claudia_desktop.widgets import Finds

from .conftest import settle


def test_the_spending_page_shows_what_was_found(window):
    window.resize(1300, 900)
    window.go("spending")
    settle()
    p = window.pages["spending"]
    assert p.found.isVisibleTo(p) and [r["agent"] for r in p.found.rows] == ["NineS", "Key", "Morpheus"]
    assert "found 8 problems before you could, 4 of them serious" in p.found_words.text()
    p.found.setFocus()
    QTest.keyClick(p.found, Qt.Key.Key_Left)
    QTest.keyClick(p.found, Qt.Key.Key_Right)
    assert p.found.accessibleDescription() == "Morpheus 1.3.0: 3 serious, 1 small, tests needed repairs"
    p.found.grab()


def test_the_newest_stay_when_the_room_is_small(qapp):
    w = Finds("Finds")
    w.set([{"agent": f"A{i}", "version": "1", "checked": {"serious": i, "small": 0, "first": None, "back": 0}} for i in range(12)])
    w.resize(300, w.sizeHint().height())
    assert [r["agent"] for r in w._shown()][-1] == "A11" and len(w._shown()) < 12
    w.grab()
    w.set([])
    assert w.focusPolicy() == Qt.FocusPolicy.NoFocus and not w.grab().isNull()
