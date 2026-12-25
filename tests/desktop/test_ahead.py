"""4.61.0: a proposal says what comes after a yes: how long, for how much, and what may be in the way."""

import json
from datetime import datetime, timedelta, timezone

from claudia_desktop import core

from .conftest import settle


def show(window, agent, words):
    window.go("proposals", next(p["id"] for p in window.snap.proposals if p["target_agent"] == agent and words in p["change"]))
    settle()
    return window.pages["proposals"]


def test_each_step_still_to_come_has_its_small_print(window):
    page = show(window, "NineS", "to five lines")
    assert page.steps.notes == ("", "", "you decide", "40 min", "by herself", "a week later")
    assert page.ahead.isVisible() and page.ahead.text().startswith("A build takes about 40 min and $") and "of this week's $15.00 is left" in page.ahead.text()
    tall = page.steps.sizeHint().height()
    assert page.steps._words_of(3).startswith("Built: still to come, 40 min. A new version beside the old one")
    page = show(window, "Zapp", "watch list")
    assert page.steps.notes[4] == "you decide"                                     # money: a second yes before it runs
    page = show(window, "NineS", "eight lines")                                        # measured: nothing is ahead of it
    assert not any(page.steps.notes) and not page.ahead.isVisible() and page.steps.sizeHint().height() < tall
    page = show(window, "Key", "same snack")
    assert page.steps.notes[5].split()[0] in ("Dec", "Jan") or page.steps.notes[5][:3].isalpha()      # the day it is measured


def fill(window, **row):
    path = window.home / "state.json"
    state = json.loads(path.read_text(encoding="utf-8"))
    state["evolve_history"] = [{"ts": (datetime.now(timezone.utc) - timedelta(days=5)).isoformat(), **row}]
    path.write_text(json.dumps(state), encoding="utf-8")
    window.show_snapshot(window.reader.read())
    settle()


def test_no_room_this_week_is_said_before_the_yes(window):
    page = show(window, "NineS", "to five lines")
    fill(window, agent="Key", cost=12.0)
    p = window.snap.proposal(page.pid)
    warn = core.ahead(p, window.snap).warn
    assert warn.startswith("After your yes it waits for room: a build may cost up to $8.00, and $3.00 of the $15.00 for 7 days is left. It starts by itself about")
    assert page.steps.notes[3].startswith("from ")
    assert core.status_words({**p, "status": "approved"}, window.snap) == "Approved, waits for room"
    assert core.ahead({**p, "status": "approved"}, window.snap).warn.startswith("It is approved and waits for room")
    fill(window, agent="Key", cost=2.0)
    assert not core.ahead(p, window.snap).warn and core.status_words({**p, "status": "approved"}, window.snap) == "Approved, build starts soon"


def test_nothing_finished_yet_and_odd_records(window):
    s = window.snap
    p = {"id": "P", "status": "awaiting_approval", "tier": 1, "target_agent": "Key"}
    s.runs = []
    assert core.ahead(p, s).words.startswith("No build has finished yet")
    for bad in ({**p, "tier": 3}, {**p, "status": "rejected"}, {**p, "status": None}, {}):
        assert core.ahead(bad, s) == core.Ahead()
    s.job_cap, s.evolve_cap, s.per_agent = "x", "y", None
    assert core.waits(p, s) is None
