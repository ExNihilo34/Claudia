"""4.18.0: the window says whether the problem a change was made for still comes."""

from __future__ import annotations

from claudia import followup, problems
from claudia.fleet import utcnow

from .conftest import settle, until


def test_a_live_fix_says_whether_the_problem_stopped(window):
    pid = next(p["id"] for p in window.snap.proposals if followup.subject(p["change"]))
    window.go("proposals", pid)
    page = window.pages["proposals"]
    until(lambda: page.fixed.isVisible())
    assert page.fixed.text.text().startswith("This problem came 9 times in the 7 days before the change and not once in the 3 days since.")
    other = next(p["id"] for p in window.snap.proposals if p["status"] == "awaiting_approval")
    window.go("proposals", other)
    settle()
    assert not page.fixed.isVisible()


def test_the_logs_page_knows_that_a_fix_was_asked_for(window):
    window.go("logs")
    page = window.pages["logs"]
    until(lambda: page.found)
    p = page.found[0]
    page._problem(p)
    assert not page.p_ask.isVisible() and page.p_fix.property("kind") == "primary"
    window.snap.proposals.insert(0, {"id": "P1", "created_at": utcnow().isoformat(), "target_agent": p.agent, "status": "building", "change": problems.fix_text(p)})
    page._problem(p)
    assert page.p_ask.isVisible() and page._asked == "P1" and page.p_fix.property("kind") == ""
    assert any("Asked for on" in v.text() for v in page.p_facts.values)
