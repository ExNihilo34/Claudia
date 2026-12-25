"""4.24.0: a file that somebody reads at this moment, and records that cannot be read."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from claudia import deployer, files, inbox, safety
from claudia.state import State


@pytest.fixture
def busy(monkeypatch):
    """Windows: the first `n` tries to replace a file are refused because it is open somewhere."""
    real, left = os.replace, {"n": 3, "all": 0}

    def replace(a, b, **kw):
        left["all"] += 1
        if left["n"] > 0:
            left["n"] -= 1
            raise PermissionError(5, "Access is denied", str(b))
        return real(a, b, **kw)
    monkeypatch.setattr(os, "replace", replace)
    monkeypatch.setattr(files.time, "sleep", lambda _s: None)
    return left


def test_every_writer_waits_for_the_reader(tmp_path, busy):
    from claudia.evolve import _atomic_write
    from claudia_desktop import core
    guard = safety.FileGuard(tmp_path, tmp_path / "backups")
    writers = {"guard": lambda: guard.write_text(tmp_path / "state.json", "{}"), "state": lambda: State(tmp_path / "state.json").save(),
               "inbox": lambda: inbox._write_json(tmp_path / "x.json", {}), "evolve": lambda: _atomic_write(tmp_path / "y.json", "{}"),
               "window": lambda: core.save_ui_state(tmp_path, {"size": 100})}
    for name, write in writers.items():
        busy.update(n=3, all=0)
        write()
        assert busy["all"] == 4, name
    assert core.load_ui_state(tmp_path) == {"size": 100} and not list(tmp_path.glob(".tmp_*"))


def test_the_builder_waits_too(tmp_path, monkeypatch):
    from triumvirate import workspace
    real, tries = Path.replace, []

    def replace(self, target):
        tries.append(1)
        if len(tries) < 4:
            raise PermissionError(5, "Access is denied")
        return real(self, target)
    monkeypatch.setattr(Path, "replace", replace)
    monkeypatch.setattr(workspace.time, "sleep", lambda _s: None)
    workspace.atomic_write_text(tmp_path / "a.txt", "whole")
    assert (tmp_path / "a.txt").read_text() == "whole" and len(tries) == 4


def test_a_file_that_stays_taken_is_said(tmp_path, busy):
    busy["n"] = 99
    with pytest.raises(PermissionError):
        safety.FileGuard(tmp_path, tmp_path / "backups").write_text(tmp_path / "state.json", "{}")
    assert not list(tmp_path.glob(".tmp_*"))


def test_reading_waits_as_well(tmp_path, monkeypatch):
    p, real, tries = tmp_path / "a.json", Path.read_text, []
    p.write_text('{"a": 1}')

    def read(self, *a, **k):
        tries.append(1)
        if len(tries) < 3:
            raise PermissionError(13, "sharing violation")
        return real(self, *a, **k)
    monkeypatch.setattr(files.time, "sleep", lambda _s: None)
    monkeypatch.setattr(Path, "read_text", read)
    from claudia.fleet import read_json
    assert read_json(p) == {"a": 1}


# -------------------------------------------------------------------------------- her memory
def test_a_damaged_memory_starts_paused_with_the_last_good_copy(tmp_path):
    p = tmp_path / "state.json"
    s = State.load(p)
    assert not s.frozen and not s.data["frozen_why"]
    s.data["evolve_history"] = [{"agent": "Key", "ts": "2026-12-20T00:00:00+00:00", "cost": 3.0}]
    s.block_agent("Key")
    s.save()
    State.load(p)                                          # a normal start keeps a copy
    p.write_text('{"frozen": false, "evolve_hist')
    s = State.load(p)
    assert s.frozen and "damaged" in s.data["frozen_why"] and "the last good copy, from" in s.data["frozen_why"]
    assert s.is_blocked("Key") and s.data["evolve_history"][0]["cost"] == 3.0
    State.load(p)
    assert len(list(tmp_path.glob("state.json.damaged-*"))) == 1
    s.save()
    assert State.load(p).frozen                            # stays paused until the owner says so
    s.set_frozen(False)
    s.save()
    again = State.load(p)
    assert not again.frozen and not again.data["frozen_why"] and again.is_blocked("Key")


@pytest.mark.parametrize("raw", ["", "[]", "null", "\x00\x00\x00"])
def test_a_damaged_memory_without_a_copy_starts_paused_too(tmp_path, raw):
    (tmp_path / "state.json").write_text(raw)
    s = State.load(tmp_path / "state.json")
    assert s.frozen and "forgotten" in s.data["frozen_why"]


def test_the_window_says_why(tmp_path):
    from claudia_desktop import core
    now = datetime.now(timezone.utc)
    (tmp_path / "state.json").write_text(json.dumps({"frozen": True, "frozen_why": "Her own memory was damaged."}))
    (tmp_path / "health.json").write_text(json.dumps({"ts": now.isoformat(), "version": "4.24.0"}))
    s = core.Snapshot(at=1.0, claudia=core.claudia_state(tmp_path, now))
    assert core.attention(s)[0].detail == "Her own memory was damaged."


# -------------------------------------------------------------------------------- the record of switches
def test_a_damaged_record_of_switches_is_never_written_over(tmp_path):
    home, new = tmp_path / "Key", tmp_path / "Key_v1.1.0"
    home.mkdir()
    new.mkdir()
    (tmp_path / "Claudia" / "evolve").mkdir(parents=True)
    record = tmp_path / "Claudia" / "evolve" / "deploys.json"
    record.write_text('{"Key": [{"from": "Key_v0.9')
    entry = SimpleNamespace(name="Key", folder=home, missing_fields=lambda: [])
    registry = SimpleNamespace(get=lambda _n: entry, fleet=lambda: ["Key"])
    guard = safety.FileGuard(tmp_path / "Claudia", tmp_path / "backups", registry)
    kw = dict(guard=guard, proc=SimpleNamespace(), settings=SimpleNamespace(evolve_dir=record.parent, backups_dir=tmp_path / "backups"))
    for do in (lambda: deployer.deploy("Key", new, registry, **kw), lambda: deployer.rollback("Key", registry, **kw)):
        with pytest.raises(deployer.DeployError, match="cannot be read"):
            do()
    assert record.read_text() == '{"Key": [{"from": "Key_v0.9' and not (home / "CURRENT").exists()


def test_the_good_copy_is_renewed_every_hour(tmp_path):
    p, good = tmp_path / "state.json", tmp_path / "state.json.good"
    s = State.load(p)
    s.save()
    s = State.load(p)
    s.block_agent("Key")
    s.save()
    s.save()
    assert "key" not in good.read_text().lower()
    os.utime(good, (1, 1))
    s.save()
    assert "key" in good.read_text().lower()


# -------------------------------------------------------------------------------- damaged and odd settings files
@pytest.mark.parametrize("how", ["utf-16", "utf-8-sig", "utf-8"])
def test_files_saved_by_any_windows_program(tmp_path, how, monkeypatch):
    from claudia import config, fleet
    (tmp_path / "Key_v1.0.0").mkdir()
    home = tmp_path / "Key"
    home.mkdir()
    (home / "CURRENT").write_bytes("Key_v1.0.0\r\n".encode(how))
    (home / "health.json").write_bytes('{"ts": "2026-12-20T00:00:00+00:00", "version": "1.0.0"}'.encode(how))
    (tmp_path / "a.toml").write_bytes('[limits]\r\nx = 3\r\n'.encode(how))
    assert fleet.resolve_current(home).name == "Key_v1.0.0" and fleet.inspect(home).version == "1.0.0"
    assert config.load_toml(tmp_path / "a.toml") == {"limits": {"x": 3}}
    (tmp_path / ".env").write_bytes("SOME_NAME_4240=yes\r\n".encode(how))
    monkeypatch.setattr(config, "is_sandbox", lambda: False)
    monkeypatch.delenv("SOME_NAME_4240", raising=False)
    config.load_env(tmp_path)
    assert os.environ.pop("SOME_NAME_4240") == "yes"


@pytest.mark.parametrize("raw", [b"\0" * 40, bytes(range(128, 256)) * 3, b"x" * 5000, b"\xff\xfe\x00"])
def test_one_agent_with_a_damaged_file_does_not_hide_the_others(tmp_path, raw):
    from claudia import fleet
    for n in ("Atlas", "Key"):
        (tmp_path / n).mkdir()
        (tmp_path / n / "CURRENT").write_text(f"{n}_v1.0.0")
        (tmp_path / f"{n}_v1.0.0").mkdir()
    (tmp_path / "Atlas" / "CURRENT").write_bytes(raw)
    got = fleet.discover(tmp_path)
    assert [a.name for a in got] == ["Atlas", "Key"] and got[1].version == "1.0.0"
    assert "CURRENT file is damaged" in got[0].flags[0] and got[0].code == tmp_path / "Atlas"
    entry = SimpleNamespace(name="Atlas", folder=tmp_path / "Atlas")
    with pytest.raises(deployer.DeployError, match="Nothing was changed"):
        deployer._read_current(entry)


def test_an_agent_that_cannot_be_looked_at_is_named(tmp_path, monkeypatch):
    from claudia import fleet
    for n in ("Atlas", "Key"):
        (tmp_path / n).mkdir()
        (tmp_path / n / "CURRENT").write_text(f"{n}_v1.0.0")
    real = fleet.inspect
    monkeypatch.setattr(fleet, "inspect", lambda home, **kw: (_ for _ in ()).throw(RuntimeError()) if home.name == "Atlas" else real(home, **kw))
    got = fleet.discover(tmp_path)
    assert [a.name for a in got] == ["Atlas", "Key"] and got[0].bad and "could not be read" in got[0].flags[0]


def test_settings_that_are_not_text_say_so(tmp_path):
    from claudia import config, tiers
    p = tmp_path / "claudia.toml"
    p.write_bytes(bytes(range(128, 256)))
    with pytest.raises(config.ConfigError, match="damaged"):
        config.load_toml(p)
    assert tiers._read_checked(p) is None


def test_a_deploy_history_with_odd_parts_is_still_searched(tmp_path):
    p = tmp_path / "deploys.json"
    p.write_text('{"Key": [5, null, {"proposal_id": "P1", "ok": true}], "Atlas": null, "x": 3}')
    assert deployer.find_deploy(p, "P1") == {"proposal_id": "P1", "ok": True} and deployer.find_deploy(p, "P2") is None
    p.write_text("[1]")
    assert deployer.find_deploy(p, "P1") is None
