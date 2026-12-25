"""4.61.0: what a yes will probably take, and an approved build that waits for room instead of failing."""

import json
import math
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from claudia import bot, builds, triage
from claudia.limits import Limits, wait_for_room
from claudia.proposals import Proposal

NOW = datetime(2026, 12, 24, 18, 0, tzinfo=timezone.utc)


def row(i, agent="Key", cost=2.0, minutes=40.0, status="done"):
    return {"run_id": f"r{i}", "agent": agent, "status": status, "cost": cost, "minutes": minutes}


def test_the_agents_own_builds_count_once_there_are_three():
    rows = [row(1, "Key", 9.0, 90), row(2, "NineS", 1.0, 30), row(3, "NineS", 2.0, None), row(4, "NineS", 3.0, 50), row(5, "Key", 50.0, status="escalated"), row(6, "Key", None), row(7, "Key", 0)]
    assert builds.usual(rows, "nines") == {"count": 3, "whose": "nines", "usd": 2.0, "dearest": 3.0, "minutes": 40.0}
    everyone = builds.usual(rows, "Key")
    assert (everyone["count"], everyone["whose"], everyone["usd"], everyone["dearest"], everyone["minutes"]) == (4, "", 2.5, 9.0, 50)
    assert builds.usual([row(5, status="escalated")]) == {} and builds.usual_words({}) == ""
    assert builds.usual_words(everyone) == "about 50 min and $2.50, going by the last 4 finished builds; the dearest was $9.00"
    assert builds.usual_words(builds.usual([row(1, minutes=None)])) == "about $2.00, going by the last finished build"


@pytest.mark.parametrize("minutes,words", [(None, ""), (0, ""), (1, "5 min"), (42, "40 min"), (58, "1 h"), (93, "1 h 35 min"), (179, "3 h"), (400, "7 h")])
def test_a_time_is_as_exact_as_a_guess_can_be(minutes, words):
    assert builds.lasting(minutes) == words


def test_how_long_a_build_took_is_read_from_its_own_record(tmp_path):
    def state(name, **kw):
        (tmp_path / name).mkdir()
        (tmp_path / name / "state.json").write_text(json.dumps({"run_id": name, "spec": {"name": "Key"}, "status": "done", **kw}), encoding="utf-8")
    state("a", created="2026-12-24T10:00:00", history=[{"ended": "2026-12-24T10:30:00"}, {"ended": "2026-12-24T10:42:00"}, 5, {"ended": None}])
    state("b", created="2026-12-24T10:00:00", history="x")
    state("c", created="2026-12-24T10:00:00", history=[{"ended": "2026-12-24T09:00:00"}])
    assert {r["run_id"]: r["minutes"] for r in builds.runs(tmp_path)} == {"a": 42.0, "b": None, "c": None}


def ran(hours, agent="Key", cost=8.0):
    return {"ts": (NOW - timedelta(hours=hours)).isoformat(), "agent": agent, "cost": cost}


def test_when_there_is_room_again():
    ask = lambda h, agent="NineS", cap=8.0, budget=15.0, per=2: wait_for_room(h, agent, cap, budget, per, NOW)  # noqa: E731
    assert ask([]) is None and ask([ran(5, cost=7.0)]) is None and ask([ran(24 * 8)] * 3) is None
    until, why = ask([ran(5, cost=5.0), ran(100, cost=6.0)])
    assert until == NOW + timedelta(hours=68) and why == "a build may cost up to $8.00, and $4.00 of the $15.00 for 7 days is left"
    until, why = ask([ran(5, "NineS", 1.0), ran(100, "nines", 1.0), ran(120, "NineS", 1.0)])
    assert until == NOW + timedelta(hours=68) and why == "NineS had 3 builds in the last 7 days, and 2 is the limit"
    assert ask([ran(10, "NineS", 8.0), ran(100, "NineS", 8.0)])[0] == NOW + timedelta(hours=158)          # both limits: the later one
    assert ask([ran(1)], cap=20.0) is None and ask([ran(1, "NineS")], per=0) is None                         # never fits: that is no waiting


@pytest.mark.parametrize("history", [None, 5, "x", [None, 5, {}, {"ts": 5}, {"ts": "x", "cost": "y"}], [{"ts": NOW.isoformat(), "cost": math.nan}, {"ts": NOW.isoformat(), "cost": -900, "agent": None}]])
def test_a_damaged_record_makes_nothing_wait(history):
    assert wait_for_room(history, "Key", 8.0, 15.0, 2, NOW) is None


class Store:
    def __init__(self, *ps):
        self.ps = ps

    def by_status(self, st):
        return [p for p in self.ps if p.status == st]


def approved(pid, agent, at):
    p = Proposal(id=pid, created_at=at.isoformat(), author="owner", target_agent=agent, problem="p", change="c", expected_gain="g", metric="m")
    p.status, p.approval = "approved", {"by": "owner", "at": at.isoformat()}
    return p


def world(history, *ps):
    state = SimpleNamespace(evolves_since=lambda since, agent=None: [e for e in history if agent is None or e["agent"].lower() == agent.lower()], is_blocked=lambda a: False,
                            spent_since=lambda since: sum(e["cost"] for e in history), in_flight=None, deploys_in_progress=[], frozen=False)
    limits = Limits(state, "no-such-file", per_job_cap=8.0, weekly_budget=15.0, per_agent_weekly=2, clock=lambda: NOW)
    said, started = {}, []
    ctx = SimpleNamespace(limits=limits, state=state, store=Store(*ps), say=lambda text, key=None: said.setdefault(key, text), spawn=lambda f, name: started.append(name))
    return ctx, said, started


def start(ctx):
    for p in ctx.store.by_status("approved"):
        if not bot._waits_for_room(p, ctx, NOW):
            ctx.spawn(None, p.id)
            break


def test_an_approved_build_waits_keeps_its_yes_and_lets_others_pass():
    a, b = approved("P1", "Key", NOW - timedelta(hours=1)), approved("P2", "NineS", NOW - timedelta(hours=1))
    ctx, said, started = world([ran(5, "Key", 1.0), ran(30, "Key", 1.0)], a, b)
    start(ctx)
    start(ctx)
    assert started == ["P2", "P2"] and a.status == "approved" and list(said) == ["evolve-waits-P1"]
    assert "P1 (Key) is approved and waits: Key had 2 builds" in said["evolve-waits-P1"] and "!reject P1 takes it back" in said["evolve-waits-P1"]


def test_nobody_waits_for_ever():
    old = approved("P1", "Key", NOW - timedelta(days=15))
    ctx, said, started = world([ran(5, "Key", 8.0), ran(30, "Key", 7.0)], old)
    start(ctx)
    assert started == ["P1"] and not said                          # the start refuses it, in words, as it always did


def test_the_limits_themselves_are_as_strict_as_before():
    from claudia.limits import LimitError
    ctx, *_ = world([ran(5, "Key", 8.0)])
    assert ctx.limits.waits("NineS")[0] == NOW + timedelta(hours=163)
    with pytest.raises(LimitError, match="would exceed this week"):
        ctx.limits.check_evolve("NineS", 8.0)


def test_the_card_says_what_a_build_takes(monkeypatch, tmp_path):
    p = approved("P1", "Key", NOW)
    p.status = "awaiting_approval"
    sent = []
    messenger = SimpleNamespace(post_card=lambda *a, **k: sent.append(a) or "1")
    monkeypatch.setattr(builds, "runs", lambda *a, **k: [row(1)])
    (tmp_path / "config").mkdir()
    triage._post(p, messenger, 1, "", tmp_path / "config")
    assert "a build takes about 40 min and $2.00, going by the last finished build" in str(sent)
    monkeypatch.setattr(builds, "runs", lambda *a, **k: 1 / 0)
    triage._post(p, messenger, 1, "", tmp_path / "config")
    assert "a build takes" not in str(sent[-1])
