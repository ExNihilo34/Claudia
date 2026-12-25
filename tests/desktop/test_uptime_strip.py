"""4.11.0: the week of each agent on the Fleet page."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QEvent, QPointF, Qt
from PySide6.QtGui import QMouseEvent

from claudia.uptime import Span
from claudia_desktop.widgets import Strip


def test_the_fleet_page_shows_the_week_of_the_chosen_agent(window):
    page = window.pages["fleet"]
    page.open_item("NineS")
    assert page.week.isVisibleTo(page) and "Down 3 times" in page.week_words.text() and "Down since" in page.week_words.text()
    assert "Down 3 times" in page.week.accessibleName()
    page.open_item("Zapp")
    assert page.week_words.text().startswith("On all the time it should be")
    page.open_item("Claudia")
    assert not page.week.isVisibleTo(page) and not page.week_head.isVisibleTo(page)


def test_a_one_minute_outage_can_still_be_seen_and_pointed_at(window):
    now = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
    cut = now - timedelta(days=3)
    s = Strip()
    s.resize(500, s.height())
    s.set([Span(now - timedelta(days=7), cut, "up"), Span(cut, cut + timedelta(minutes=1), "down"), Span(cut + timedelta(minutes=1), now, "up")])
    x = s._x(cut) + 3
    at = QPointF(x, 5)
    s.mouseMoveEvent(QMouseEvent(QEvent.Type.MouseMove, at, at, Qt.MouseButton.NoButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier))
    assert s.toolTip().startswith("Down:")
    from claudia_desktop.theme import T
    img = s.grab().toImage()
    reds = [i for i in range(img.width()) if img.pixelColor(i, 2) == T.colour("bad")]
    assert len(reds) >= 2
