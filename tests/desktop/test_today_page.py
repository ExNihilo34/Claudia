"""4.25.0: History opens on today."""
from __future__ import annotations

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QGuiApplication, QMouseEvent
from PySide6.QtCore import QEvent

from claudia_desktop.widgets import Lane

from .conftest import settle, until


def test_today_is_the_first_thing_in_history(window):
    window.go("history")
    h = window.pages["history"]
    p = h.today
    until(lambda: p.today)
    assert h.tabs.currentIndex() == 0 and "NineS" in p.head.text() and list(p.lanes)[-1] == "Kelevra" and "Claudia" not in p.lanes
    lane, words = p.lanes["NineS"]
    assert words.text().startswith("Down for") and "NineS today. Down for" in lane.accessibleName()
    assert "Key starts" in [p.next.itemAt(i).widget().text() for i in range(p.next.count())]
    p.read()
    settle()
    assert p.lanes["NineS"][0] is lane                                 # nothing is rebuilt while the agents stay the same
    p._copy()
    assert "Next" in QGuiApplication.clipboard().text() and "**" not in QGuiApplication.clipboard().text()


def test_pointing_at_a_lane_says_what_it_is(window):
    window.go("history", "today")
    p = window.pages["history"].today
    until(lambda: p.today)
    lane: Lane = p.lanes["NineS"][0]

    def point(x):
        lane.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, QPointF(x, 10), QPointF(x, 10), Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
        return lane.toolTip()
    down = next(s for s in lane.lane.spans if s.kind == "down")
    assert point(lane._x(down.start + down.length / 2)).startswith("Down, ")
    key = p.lanes["Key"][0]
    lane = key
    start = next((a for a, _ in key.lane.plan if a > p.today.now), None)
    if start is not None:                                              # late in the evening its window is tomorrow
        assert point(key._x(start) + 1).startswith("Should run from")
