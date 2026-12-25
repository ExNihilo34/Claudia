"""4.65.0: a habit stands under "Needs you" and on the agent's page, and leads to the month."""

import json
from datetime import datetime, timedelta, timezone

from claudia import uptime
from claudia_desktop import core

from .conftest import settle, until


def test_a_habit_needs_a_look_and_leads_to_the_month(window, home):
    now = datetime.now(timezone.utc)
    rows = []
    for back in (4.0, 9.0, 13.0, 21.0):
        at = now - timedelta(days=back)
        rows += [{"ts": at.isoformat(), "agent": "Scout", "is": "down"}, {"ts": (at + timedelta(minutes=20)).isoformat(), "agent": "Scout", "is": "up"}]
    with (home / "logs" / uptime.FILE).open("a", encoding="utf-8") as f:
        f.write("".join(json.dumps({**r, "agent": "Zapp"}) + "\n" for r in rows))
    window.refresh()
    until(lambda: "Zapp" in window.snap.habits)
    settle()
    (a,) = [a for a in core.attention(window.snap) if a.title == "Zapp: a habit"]
    assert a.tone == "warn" and a.detail.startswith("Goes down at the same time of day: all of its 4 times began between ") and a.target == "Zapp"
    window.go("fleet", "Zapp")
    settle()
    page = window.pages["fleet"]
    assert page.habit.isVisible() and page.habit.text.text() == a.detail
    page.habit.action.click()
    until(lambda: window.pages["history"].month.month is not None)
    assert window.current == "history" and window.pages["history"].tabs.tabText(window.pages["history"].tabs.currentIndex()) == "The month"
    window.go("fleet", "NineS")
    settle()
    assert not page.habit.isVisible(), "three outages at different hours are no habit"
