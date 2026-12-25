"""4.19.0: a proposal shows how far its build got."""

from __future__ import annotations


def test_a_stopped_build_shows_its_steps(window):
    pid = next(p["id"] for p in window.snap.proposals if p["status"] == "escalated")
    window.go("proposals", pid)
    page = window.pages["proposals"]
    assert page.work.isVisible() and page.work.tone == "bad"
    assert page.work_head.text().startswith("The build stopped at step") and "of $8.00 used" in page.work_head.text()
    window.go("proposals", next(p["id"] for p in window.snap.proposals if p["status"] == "built"))
    assert not page.work.isVisible()


def test_a_running_build_is_found_by_its_agent(window):
    page = window.pages["proposals"]
    window.snap.runs.insert(0, {"run_id": "r", "agent": "NineS", "status": "running", "stage": "review", "cost": None})
    page._work({"target_agent": "NineS"}, "building", None)
    assert page.work.at == 2 and page.work_head.text() == "The build is at step 3 of 7, $0.00 used."
    page._work({"target_agent": "NineS"}, "building", {"run_id": "x", "stage": ["odd"]})
    assert page.work.isHidden()
