"""4.13.0: from "it went down" to a request, without retyping anything."""

from __future__ import annotations

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication, QLabel, QPlainTextEdit, QPushButton

from claudia_desktop.widgets import Sheet

from .conftest import until


def test_what_happened_leads_to_a_draft_request(window, monkeypatch):
    page = window.pages["fleet"]
    page.open_item("Zapp")
    assert not page.why.isVisibleTo(page)
    page.open_item("NineS")
    assert page.why.isVisibleTo(page)
    seen, asked = {}, []
    monkeypatch.setattr(window, "request_change", lambda agent, text="": asked.append((agent, text)))

    def act():
        s = QApplication.activeModalWidget()
        if not isinstance(s, Sheet):
            QTimer.singleShot(50, act)
            return
        seen["title"] = s.windowTitle()
        seen["words"] = " ".join(x.text() for x in s.findChildren(QLabel))
        show = next(b for b in s.findChildren(QPushButton) if b.text() == "Show the log just before")
        text = s.findChildren(QPlainTextEdit)[0]
        hidden = text.isHidden()
        show.click()
        seen["toggle"] = (hidden, text.isHidden(), show.text(), "map server" in text.toPlainText())
        s.accept()
    QTimer.singleShot(50, act)
    page.why.click()
    until(lambda: asked)
    assert seen["title"] == "NineS: 3 outages in 7 days" and "came before all 3 outages" in seen["words"] and "still down" in seen["words"]
    assert seen["toggle"] == (True, False, "Hide the log", True)
    assert asked[0][0] == "NineS" and asked[0][1].startswith("It went down 3 times")


def test_an_agent_that_keeps_falling_over_needs_a_look_even_when_it_runs():
    from datetime import datetime, timedelta, timezone

    from claudia.uptime import Span
    from claudia_desktop.core import Snapshot, attention
    now = datetime(2026, 12, 20, tzinfo=timezone.utc)

    def snap(n, alerts=()):
        falls = [Span(now - timedelta(hours=9 * i), now - timedelta(hours=9 * i - 1), "down") for i in range(n)]
        return Snapshot(cards=[{"name": "Key", "alerts": list(alerts), "tone": "good"}], uptime={"Key": falls})
    assert [a.detail for a in attention(snap(3))] == ["Runs now, but went down 3 times in 7 days. Its page says what came before."]
    assert attention(snap(2)) == [] and len(attention(snap(5, ["No heartbeat"]))) == 1
