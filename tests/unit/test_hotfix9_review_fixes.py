"""Hotfix 9 (2026-11-08): fixes from the code review - measurement trigger, certifiers, prices, cap,
unknown cost, stale state, rollback records, scheduler not blocked by a build, logon task settings."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

import claudia.bot as bot
import claudia.evolve as evolve
from claudia import certification, process
from claudia.deployer import rollback
from claudia.proposals import Proposal
from claudia.registry import Registry
from claudia.state import State


def _proposal(**kw) -> Proposal:
    base = dict(id="P1", created_at="2026-11-01T00:00:00+00:00", author="owner", target_agent="NineS",
                problem="p", change="c", expected_gain="g", metric="reply_seconds", status="shipped")
    base.update(kw)
    return Proposal(**base)


def _registry() -> Registry:
    agents = {}
    for name in ("Zapp", "Key", "NineS", "Claudia"):
        agents[name] = {"folder": f"C:\\AI Agent\\{name}", "start_command": "x.bat", "channel_id": 1,
                        "bot_user_id": 1, "version": "1.0.0"}
    return Registry.from_dict({"agents": agents})


def test_shipped_time_comes_from_the_history_row(tmp_path: Path) -> None:
    p = _proposal()
    p.set_status("shipped", "v1.1.0 deployed", now=datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc))
    assert bot._shipped_at(p) == datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)
    p2 = _proposal(deployed_at="2026-11-08T13:00:00+00:00")
    assert bot._shipped_at(p2) == datetime(2026, 11, 8, 13, 0, tzinfo=timezone.utc)


def test_claudia_is_never_a_certifier_and_one_uninvolved_agent_is_enough(tmp_path: Path) -> None:
    reg = _registry()
    for name in ("Zapp", "Key", "NineS"):
        pass
    me = reg.get("Claudia")
    me.is_self = True
    p = _proposal(author="Zapp", target_agent="NineS", status="awaiting_certification", certifications={})
    who = certification.certifiers(p, reg)
    assert who == ["Key"]

    class Store:
        saved = []

        def save(self, prop):
            self.saved.append(prop.status)

    store = Store()
    p.certifications = {"Key": None}
    certification.record_answer(p, "Key", True, store)
    assert p.status == "triaged" and store.saved == ["triaged"]


def test_unknown_build_cost_counts_the_whole_cap(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from claudia.limits import Limits

    state = State(tmp_path / "state.json")
    limits = Limits(state, tmp_path / "STOP", per_job_cap=6.0, weekly_budget=15.0, per_agent_weekly=2)
    limits.start_job("NineS", "evolve:P1", 6.0)
    limits.finish_job("NineS", None)
    assert state.data["evolve_history"][-1]["cost"] == pytest.approx(6.0)
    # a known cost is booked as is
    limits.start_job("NineS", "evolve:P2", 6.0)
    limits.finish_job("NineS", 2.9077)
    assert state.data["evolve_history"][-1]["cost"] == pytest.approx(2.9077)
    assert evolve.RunResult().cost_known is False


def test_stale_in_flight_state_is_cleared_and_reported(tmp_path: Path) -> None:
    path = tmp_path / "state.json"
    path.write_text(json.dumps({"in_flight": {"agent": "NineS", "key": "evolve:P1"},
                                "deploys_in_progress": ["Key"], "graduated_pending": {"P9": "2026-11-01T00:00:00+00:00"}}),
                    encoding="utf-8")
    state = State.load(path)
    assert state.data["graduated_pending"] == {"P9": "2026-11-01T00:00:00+00:00"}  # no longer dropped on restart
    note = state.reset_transient()
    assert "evolve:P1" in note and "Key" in note
    assert state.data["in_flight"] is None and state.data["deploys_in_progress"] == []
    assert State.load(path).data["in_flight"] is None
    assert state.reset_transient() == ""


def test_rollback_skips_failed_and_already_restored_records(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from claudia import deployer

    folder = tmp_path / "NineS"
    folder.mkdir()
    v2 = tmp_path / "NineS_v1.2.0"
    v2.mkdir()
    (folder / "CURRENT").write_text("NineS_v1.2.0\n", encoding="utf-8")
    reg = Registry.from_dict({"agents": {"NineS": {"folder": str(folder), "start_command": "x.bat",
                                                   "channel_id": 1, "bot_user_id": 1, "version": "1.0.0"}}})
    hist = tmp_path / "deploys.json"
    hist.write_text(json.dumps({"NineS": [
        {"from": None, "to": "NineS_v1.1.0", "ok": True, "rolled_back": False},
        {"from": "NineS_v1.1.0", "to": "NineS_v1.2.0", "ok": True},
        {"from": "NineS_v1.2.0", "to": "NineS_v1.3.0", "ok": False, "rolled_back": True},
    ]}), encoding="utf-8")

    class Guard:
        dry_run = False
        backups_dir = tmp_path / "backups"

        def write_text(self, path, text):
            Path(path).parent.mkdir(parents=True, exist_ok=True)
            Path(path).write_text(text, encoding="utf-8")

        def unlink(self, path):
            Path(path).unlink()

    class Proc:
        def restart(self, entry):
            pass

    settings = SimpleNamespace(evolve_dir=tmp_path, backups_dir=tmp_path / "backups")
    monkeypatch.setattr(deployer, "heartbeat_time", lambda path: datetime.now(timezone.utc) + timedelta(seconds=5))
    monkeypatch.setattr(deployer.config, "is_dry_run", lambda: False)
    result = rollback("NineS", reg, guard=Guard(), proc=Proc(), settings=settings)
    assert result.ok
    assert (folder / "CURRENT").read_text(encoding="utf-8").strip() == "NineS_v1.1.0"   # back to the live one before
    data = json.loads(hist.read_text(encoding="utf-8"))["NineS"]
    assert data[1]["rolled_back"] is True and len(data) == 3                         # recorded, not popped


def test_tick_hands_the_evolve_job_to_a_thread(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    p = _proposal(status="approved")
    spawned = []

    class Store:
        def by_status(self, status):
            return [p] if status == "approved" else []

        def all(self):
            return [p]

    ctx = SimpleNamespace(
        limits=SimpleNamespace(stopped=lambda: False, frozen=lambda: False, in_flight=lambda: None,
                               deploys_in_progress=lambda: []),
        store=Store(), state=SimpleNamespace(due=lambda *a: False, is_blocked=lambda a: False, save=lambda: None),
        say=lambda *a, **k: None, spawn=lambda fn, name: spawned.append(name), registry=None, ledger=None,
        messenger=None, claudia_channel_id=1, break_room_channel_id=2, config_dir=None,
    )
    monkeypatch.setattr(certification, "expire_stale", lambda store, now: [])
    monkeypatch.setattr("claudia.triage.triage_pending", lambda *a, **k: [])
    monkeypatch.setattr("claudia.triage.promote_graduated", lambda *a, **k: [])
    bot.scheduler_tick(ctx, None, datetime.now(timezone.utc))
    assert spawned == ["evolve-P1"]


def test_logon_task_has_no_run_time_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DRY_RUN", "0")
    monkeypatch.setenv("TRIUMVIRATE_SANDBOX", "")
    seen = {}

    class CP:
        returncode = 0
        stdout = "ok"
        stderr = ""

    def fake_run(args, **kw):
        seen["args"] = args
        return CP()

    text = process.install_startup(Path("C:/AI Agent/Claudia/start_claudia.bat"), run=fake_run)
    script = seen["args"][-1]
    assert seen["args"][0] == "powershell"
    assert "ExecutionTimeLimit ([TimeSpan]::Zero)" in script and "Register-ScheduledTask" in script
    assert "start_claudia.bat" in script and "no run-time limit" in text
