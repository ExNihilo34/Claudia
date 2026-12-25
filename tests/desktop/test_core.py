"""What the window knows and may do, without a window."""

import json
from datetime import datetime, timedelta, timezone

import pytest

from claudia_desktop import core, demo


def test_snapshot_reads_the_whole_fleet_and_says_what_needs_the_owner(home, engine):
    engine.tick()
    s = core.Reader(home).read()
    assert [c["name"] for c in s.cards] == ["Zapp", "Meowth", "Key", "Morpheus", "NineS", "Claudia", "Kelevra"] and not s.problems
    kinds = [(a.target, a.tone) for a in core.attention(s)]
    assert kinds[0][1] == "bad" and any(t == "accent" for _, t in kinds)
    assert [t for _, t in kinds] == sorted((t for _, t in kinds), key=["bad", "accent", "warn"].index)
    assert s.month_usd > 0 and len(s.proposals) == 8


def test_one_unreadable_file_does_not_blank_the_window(home):
    (home / "evolve" / "deploys.json").write_text("{not json", encoding="utf-8")
    next((home / "proposals" / "queue").glob("*.json")).write_text("", encoding="utf-8")
    s = core.Reader(home).read()
    assert s.cards and len(s.proposals) == 7


def test_a_quiet_or_old_claudia_gets_nothing_and_says_why(home):
    demo.beat(home / "health.json", "4.0.0", 900)
    assert "not running" in core.claudia_state(home).reason
    with pytest.raises(ValueError, match="Nothing was sent"):
        core.Desk(home).send("!queue")
    demo.beat(home / "health.json", "3.0.1", 2)
    assert "3.1.0" in core.claudia_state(home).reason
    assert not list((home / "inbox").glob("*.json"))


def test_a_click_that_is_never_picked_up_is_taken_back(home):
    demo.beat(home / "health.json", "4.0.0", 2)
    now = [1000.0]
    desk = core.Desk(home, clock=lambda: now[0])
    r = desk.send("!queue", "Queue")
    with pytest.raises(ValueError, match="already on its way"):
        desk.send("!queue")
    now[0] += core.PICKUP_S + 1
    assert desk.poll() == [r] and r.state == "taken_back" and not list((home / "inbox").glob("*.json"))
    desk.send("!queue")                       # and it can be tried again


@pytest.mark.parametrize("text", ["!restart zapp", "!set meowth max 5", "!restart Meowth"])
def test_trading_agents_are_only_restarted_or_set_in_their_own_app(home, text):
    demo.beat(home / "health.json", "4.0.0", 2)
    with pytest.raises(ValueError):
        core.Desk(home).send(text)
    assert not list((home / "inbox").glob("*.json"))


def test_a_refusal_is_not_shown_as_a_success(home, engine):
    engine.tick()
    desk = core.Desk(home)
    r = desk.send("!approve P-does-not-exist")
    engine.tick()
    desk.poll()
    assert r.state == "refused" and r.reply


def test_actions_offered_for_each_state():
    def keys(status, tier=1, **kw):
        return [a.key for a in core.actions({"id": "P1", "target_agent": "Key", "status": status, "tier": tier, **kw})]
    assert keys("awaiting_approval")[0] == "approve" and "reject" in keys("awaiting_approval")
    assert "approve" not in keys("awaiting_approval", tier=3)
    assert keys("built")[0] == "deploy" and keys("escalated")[0] == "resume" and "topup" in keys("escalated")
    assert "reject" not in keys("shipped") and "measure" in keys("shipped")
    a = core.actions({"id": "P1", "target_agent": "Zapp", "status": "built", "tier": 2})[0]
    assert "real money" in a.says and a.command == "!deploy P1"


def test_estop_stops_the_second_agent_even_when_the_first_fails(home, monkeypatch):
    from claudia import emergency
    real = emergency.estop

    def one_fails(name, *a, **kw):
        if name.lower() == "zapp":
            raise OSError("disk")
        return real(name, *a, **kw)
    monkeypatch.setattr(emergency, "estop", one_fails)
    cards = core.Reader(home).read().cards
    out = core.estop(["zapp", "meowth"], cards, home.parent)
    assert [(n, ok) for n, ok, _ in out] == [("Zapp", False), ("Meowth", True)]
    assert (home.parent / "Meowth" / "HALT").exists()


def test_logs_hide_keys(tmp_path):
    f = tmp_path / "a.log"
    f.write_text("2026-12-24 10:00:00 ERROR x: key sk-ant-api03-" + "A" * 40 + "\n  second line\n", encoding="utf-8")
    rows = core.log_lines(f)
    assert "AAAA" not in rows[0][1] and [lv for lv, _ in rows] == ["ERROR", "ERROR"]


def test_monthly_spend_counts_this_month_only(home):
    now = datetime.now(timezone.utc).replace(day=15, hour=12)
    rows = [{"ts": now.isoformat(), "cost": 1.0, "purpose": "chat"}, {"ts": (now - timedelta(days=40)).isoformat(), "cost": 9.0, "purpose": "chat"}, "junk"]
    path = next(p for p in (home / "logs" / "usage.jsonl", home / "usage.jsonl", home / "memory" / "usage.jsonl") if p.exists() and p.stat().st_size)
    path.write_text("\n".join(r if isinstance(r, str) else json.dumps(r) for r in rows), encoding="utf-8")
    assert core.Reader(home).read(now).month_usd == pytest.approx(1.0)


def test_the_demo_engine_refuses_a_real_folder(tmp_path):
    (tmp_path / "Claudia").mkdir()
    with pytest.raises(ValueError):
        demo.Engine(tmp_path / "Claudia")
