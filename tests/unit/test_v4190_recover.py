"""4.19.0: a restart in the middle of a build or of a switch leaves nothing hanging."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from claudia import evolve, recover
from claudia_desktop import demo
from triumvirate.pipeline import RunLock

H = timedelta(hours=1)


@pytest.fixture
def world(tmp_path, monkeypatch):
    for key in ("CLAUDIA_HOME", "OWNER_DISCORD_ID", "FLEET_BUDGET_DIR", "CLAUDIA_MEETING_ROOM", "DRY_RUN"):
        monkeypatch.setenv(key, "x")                     # so that what the demo sets is taken back
    home = demo.build(tmp_path / "fleet")
    ctx = demo.Engine(home).ctx
    said = []
    ctx.messenger = SimpleNamespace(send=lambda _c, text, key=None, **_k: said.append(text) or True)
    monkeypatch.setattr(evolve, "_runs_dir", lambda: tmp_path / "runs")
    (tmp_path / "runs").mkdir()
    now = datetime.now(timezone.utc)
    p = next(p for p in ctx.store.all() if p.target_agent == "NineS" and p.status == "awaiting_approval")
    p.approval = {"by": "owner"}
    p.provider_mode, p.original_cap = "anthropic_only", 8.0
    p.set_status("building", "x", now=now - 2 * H)
    ctx.store.save(p)
    return SimpleNamespace(ctx=ctx, home=home, runs=tmp_path / "runs", said=said, now=now, pid=p.id, load=lambda: ctx.store.load(p.id))


def run(w, status="running", cost=2.5, **more):
    d = w.runs / "20261224-1-nines"
    d.mkdir(exist_ok=True)
    (d / "state.json").write_text(json.dumps({"run_id": d.name, "status": status, "stage": "review", "attachments": {"spec": f"{w.pid}_NineS.json"},
                                              "created": (w.now - 2 * H).replace(tzinfo=None).isoformat(), "spec": {"name": "NineS", "version": "2.11.0"},
                                              "history": [{"cost_so_far": cost}], **more}))
    return d


def spent(w):
    return [e["cost"] for e in w.ctx.state.data["evolve_history"] if w.pid in str(e.get("key"))]


def test_a_build_that_was_cut_off_can_be_resumed_and_its_money_counts(world):
    d = run(world)
    r = recover.Recovery(world.now)
    r.tick(world.ctx, world.now)
    p = world.load()
    assert (p.status, p.run_id) == ("escalated", d.name) and spent(world) == [2.5] and not world.ctx.limits.in_flight()
    assert any("cut off when Claudia or the computer stopped, at the step \"review\"" in t for t in world.said)
    n = len(world.said)
    r.tick(world.ctx, world.now)
    assert len(world.said) == n and spent(world) == [2.5]


def test_only_what_is_new_is_booked_after_a_resume(world):
    world.ctx.state.record_evolve("NineS", 2.0, key=f"evolve:{world.pid}")
    run(world, cost=3.0)
    recover.Recovery(world.now).tick(world.ctx, world.now)
    assert spent(world) == [2.0, 1.0]


def test_a_build_that_ended_by_itself_is_built_but_not_switched_on(world):
    new = world.home.parent / "NineS_v2.11.0"
    new.mkdir()
    run(world, "done", release_dir=str(new))
    before = (world.home.parent / "NineS" / "CURRENT").read_text()
    recover.Recovery(world.now).tick(world.ctx, world.now)
    p = world.load()
    assert p.status == "built" and p.version_folder == str(new) and any(f"!deploy {world.pid}" in t for t in world.said)
    assert (world.home.parent / "NineS" / "CURRENT").read_text() == before


def test_a_build_that_still_runs_is_left_alone_and_nothing_runs_beside_it(world):
    d = run(world)
    lock = RunLock(d)
    assert lock.acquire()
    r = recover.Recovery(world.now)
    r.tick(world.ctx, world.now)
    r.tick(world.ctx, world.now)
    assert world.load().status == "building" and world.ctx.limits.in_flight()["agent"] == "NineS" and spent(world) == [] and not r.done
    assert sum("still being built" in t for t in world.said) == 1
    lock.release()
    r.tick(world.ctx, world.now)
    assert world.load().status == "escalated" and spent(world) == [2.5] and not world.ctx.limits.in_flight()


def test_a_build_that_never_began_asks_again(world):
    recover.Recovery(world.now).tick(world.ctx, world.now)
    p = world.load()
    assert p.status == "awaiting_approval" and p.approval is None and spent(world) == [0.0]


def test_a_build_of_this_claudia_is_not_touched(world):
    run(world)
    recover.Recovery(world.now - 3 * H).tick(world.ctx, world.now)
    assert world.load().status == "building" and not world.said


def cut(w, agent="Key", new="2.3.0", ago=1.0, **more):
    from claudia import deployer
    path = deployer._history_path(w.ctx.guard, w.ctx.settings)
    data = json.loads(Path(path).read_text())
    current = deployer._read_current(w.ctx.registry.get(agent))
    data[agent] = [{"from": "Old_v1", "to": current, "old_version": "2.2.0", "new_version": new, "ts": (w.now - ago * H).isoformat(), "ok": False, **more}]
    Path(path).write_text(json.dumps(data))
    return lambda: json.loads(Path(path).read_text())[agent][-1]


def test_a_switch_that_was_cut_off_is_written_down_when_it_runs(world):
    version = next(c.version for c in recover.fleet.discover(world.home.parent, world.home / "config" / "agents.toml") if c.name == "Zapp")
    p = next(p for p in world.ctx.store.all() if p.status == "built")
    last = cut(world, "Zapp", version, proposal_id=p.id)
    recover.Recovery(world.now).tick(world.ctx, world.now)
    assert last()["ok"] is True and world.ctx.store.load(p.id).status == "shipped" and world.ctx.store.load(p.id).deployed_at
    assert any("I was stopped while switching Zapp" in t for t in world.said)


def test_a_switch_that_does_not_run_is_said_after_a_wait_and_changes_nothing(world):
    last = cut(world, "NineS", "9.9.9")
    r = recover.Recovery(world.now)
    r.tick(world.ctx, world.now)
    assert "cut_off" not in last()
    r.tick(world.ctx, world.now + timedelta(minutes=16))
    assert last()["ok"] is False and any("!rollback NineS 2.2.0" in t for t in world.said)


def test_a_switch_that_may_still_be_going_on_is_left_alone(world):
    last = cut(world, "Zapp", ago=0.1)
    recover.Recovery(world.now).tick(world.ctx, world.now)
    assert "cut_off" not in last() and last()["ok"] is False


def test_it_stops_looking_when_there_is_nothing_left(world):
    r = recover.Recovery(world.now)
    r.tick(world.ctx, world.now + H)
    assert r.done
