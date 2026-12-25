"""4.23.0: an agent that lives on another computer is not dead, and is never started here."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from claudia import commands, deployer, emergency, fleet, moved, telemetry, uptime, watch
from claudia.process import ProcessControl

NOW = datetime.now(timezone.utc)
NOTE = "Kelevra moved to the Mac mini on 2026-12-21 12:32 (KelevraMac 1.0.1).\nDo not start it on this PC: it would run twice.\n"


def agent(root: Path, name: str, note: str | None = "MOVED_TO_MAC_MINI.txt", beat_min: float | None = 600) -> Path:
    home = root / name
    code = home / f"{name}_v1.2.0"
    code.mkdir(parents=True)
    (home / "CURRENT").write_text(code.name)
    if beat_min is not None:
        (home / "health.json").write_text(json.dumps({"ts": (NOW - timedelta(minutes=beat_min)).isoformat(), "version": "1.2.0"}))
    if note:
        (home / note).write_text(NOTE)
        old = time.time() - 3600
        os.utime(home / note, (old, old))
    return home


@pytest.mark.parametrize("name, place", [("MOVED_TO_MAC_MINI.txt", "the Mac mini"), ("moved_to_macbook_air.TXT", "the MacBook Air"), ("Moved_To_windows_pc.txt", "the Windows PC")])
def test_the_note(tmp_path, name, place):
    (tmp_path / name).write_text(NOTE)
    got = moved.look(tmp_path)
    assert got.place == place and got.words() == f"Lives on {place} since Dec 21"


def test_no_note(tmp_path):
    (tmp_path / "MOVED_TO_MAC_MINI.txt").mkdir()
    (tmp_path / "MOVED_TO_.txt").write_text("")
    (tmp_path / "REMOVED_TO_X.txt").write_text("")
    assert moved.look(tmp_path) is None and moved.look(tmp_path / "gone") is None
    (tmp_path / "MOVED_TO_X.txt").write_bytes(b"\xff\xfe2026-99-99")
    assert moved.look(tmp_path).since is not None


def test_it_is_calm_and_last_and_found_without_current(tmp_path):
    agent(tmp_path, "Atlas")
    agent(tmp_path, "Key", note=None, beat_min=0)
    lone = tmp_path / "Kelevra"
    lone.mkdir()
    (lone / "MOVED_TO_MAC_MINI.txt").write_text(NOTE)
    (lone / "kelevra_v0.5.py").write_text("")
    (lone / "kelevra_v0.10.py").write_text("")
    got = fleet.discover(tmp_path, now=NOW)
    assert [(a.name, a.state) for a in got] == [("Key", "running"), ("Atlas", "elsewhere"), ("Kelevra", "elsewhere")]
    assert got[2].version == "0.10" and got[1].calm and not got[1].bad and uptime.kind_of(got[1], got[1].state) == uptime.REST
    c = telemetry.card(got[1], tmp_path, now=NOW)
    assert c["tone"] == "muted" and not c["alerts"] and c["headline"] == "Lives on the Mac mini since Dec 21" and c["place"] == "the Mac mini"


def test_running_here_all_the_same_is_an_alarm(tmp_path):
    agent(tmp_path, "Atlas", beat_min=0)
    a = fleet.discover(tmp_path, now=NOW)[0]
    c = telemetry.card(a, tmp_path, now=NOW)
    assert a.state == "running" and c["tone"] == "bad" and c["alerts"][0].startswith("Runs here too: its note says that it lives on the Mac mini")


def test_the_last_beat_before_the_move_is_no_alarm(tmp_path):
    home = agent(tmp_path, "Atlas", beat_min=1)
    os.utime(home / "MOVED_TO_MAC_MINI.txt")
    assert fleet.discover(tmp_path, now=NOW)[0].state == "elsewhere"


def test_the_watch_says_it_once_and_never_calls_it_dead(tmp_path):
    base = tmp_path / "Claudia"
    base.mkdir()
    home = agent(tmp_path, "Atlas", note=None, beat_min=0)
    said: list[str] = []
    ctx = SimpleNamespace(settings=SimpleNamespace(base_dir=base, agents_toml=None, backups_dir=None), say=lambda t, key=None: said.append(t), guard=None)
    w = watch.FleetWatch()
    w.tick(ctx, NOW)
    (home / "MOVED_TO_MAC_MINI.txt").write_text(NOTE)
    for i in range(1, 30):
        w.tick(ctx, NOW + timedelta(minutes=i))
    assert [t for t in said if "Atlas" in t and "change" not in t] == ["📦 Atlas lives on the Mac mini now. I no longer watch it from here and will not start it here."]
    said.clear()
    late = NOW + timedelta(minutes=40)
    (home / "health.json").write_text(json.dumps({"ts": late.isoformat(), "version": "1.2.0"}))
    w.tick(ctx, late)
    w.tick(ctx, late + timedelta(minutes=1))
    assert len([t for t in said if t.startswith("🔴 Atlas runs here, but its note says that it lives on the Mac mini")]) == 1


def test_nothing_starts_switches_or_builds_it_here(tmp_path, monkeypatch):
    home = agent(tmp_path, "Atlas")
    entry = SimpleNamespace(name="Atlas", folder=home, start_command=["x"], missing_fields=lambda: [], current_folder=lambda: home)
    run: list = []
    proc = ProcessControl(dry_run=False, popen=lambda *a, **k: run.append(a))
    monkeypatch.setattr(proc, "stop", lambda _e: run.append("stop"))
    for do in (proc.start, proc.restart):
        with pytest.raises(moved.MovedError, match="lives on the Mac mini"):
            do(entry)
    registry = SimpleNamespace(get=lambda _n: entry, fleet=lambda: ["Atlas"])
    guard = SimpleNamespace(dry_run=False, base=tmp_path, backups_dir=tmp_path / "backups")
    for do in (lambda: deployer.deploy("Atlas", home / "Atlas_v1.2.0", registry, guard=guard, proc=proc), lambda: deployer.rollback("Atlas", registry, guard=guard, proc=proc)):
        with pytest.raises(moved.MovedError):
            do()
    from claudia.evolve import evolve_job
    with pytest.raises(moved.MovedError, match="do not build"):
        evolve_job(SimpleNamespace(target_agent="Atlas"), SimpleNamespace(registry=registry))
    ctx = SimpleNamespace(registry=registry)
    with pytest.raises(moved.MovedError):
        commands._cmd_evolve(ctx, "Atlas: be nicer")
    assert run == []


def test_an_emergency_stop_says_that_it_does_not_reach_there(tmp_path):
    home = agent(tmp_path, "Zapp")
    with pytest.raises(emergency.EstopError, match="does NOT stop it there"):
        emergency.estop("zapp", home)
    assert emergency.is_stopped("zapp", home)                       # and still set here, in case it also runs here


def test_a_note_that_cannot_be_read_still_counts(tmp_path, monkeypatch):
    """4.43.0: Windows locks files. The name alone says where the agent lives, so it stays refused."""
    from claudia import files, moved
    (tmp_path / "MOVED_TO_MAC_MINI.txt").write_text("Moved 2026-12-21", encoding="utf-8")
    monkeypatch.setattr(files, "text", lambda p: (_ for _ in ()).throw(PermissionError("locked")))
    got = moved.look(tmp_path)
    assert got is not None and got.place == "the Mac mini"
    with pytest.raises(moved.MovedError):
        moved.refuse("Kelevra", tmp_path, "start it")
