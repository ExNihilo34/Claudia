"""3.4.1: Claudia's desk shows what files on the PC already say, so the meeting
room stops asking the owner for it: since when each agent is on its version, what Tank is and what it installed, and
that a stopped Zapp is waiting for the owner by design. Read-only; nothing here may raise or leak a secret."""

from __future__ import annotations

import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from claudia import fleet_facts, meeting

REPO = Path(__file__).resolve().parents[2]


def _agent(root: Path, name: str, current: str, state: str = "running", heartbeat=None):
    home = root / name
    home.mkdir(parents=True, exist_ok=True)
    (home / "CURRENT").write_text(current, encoding="utf-8")
    return SimpleNamespace(name=name, home=home, state=state, heartbeat=heartbeat)


def _tank_record(root: Path, **extra) -> None:
    data = root / "Tank" / "data"
    data.mkdir(parents=True, exist_ok=True)
    (root / "Tank" / "CURRENT").write_text("Tank_v1.2.1", encoding="utf-8")
    raw = {"cards": {
        "b": {"title": "Meowth 1.10.2", "status": "failed", "when": "2026-12-11 18:27", "ts": 200.0,
              "note": "Install_Meowth_v1.10.2.bat ended with error code 1. Meowth still runs 1.10.0"},
        "a": {"title": "Claudia 3.3.2", "status": "installed", "when": "2026-12-11 18:15", "ts": 100.0,
              "note": "Claudia reported in as 3.3.2"}},
        "halted": "", "mode": "on"}
    raw.update(extra)
    (data / "releases.json").write_text(json.dumps(raw), encoding="utf-8")


# ---------------------------------------------------------------- since when
def test_since_is_the_day_the_current_file_was_written(tmp_path):
    a = _agent(tmp_path, "NineS", "NineS_v1.6.2")
    stamp = datetime(2026, 12, 11, 12, 0).timestamp()
    os.utime(a.home / "CURRENT", (stamp, stamp))
    assert fleet_facts.since(a.home) == "2026-12-11"
    assert fleet_facts.since(tmp_path / "nobody") == ""


# ---------------------------------------------------------------- Tank and its record
def test_tank_is_explained_as_the_owners_installer_not_an_intruder(tmp_path):
    tank = _agent(tmp_path, "Tank", "Tank_v1.2.1")
    note = fleet_facts.notes([tank])["Tank"]["note"]
    assert "the owner" in note and "not an intruder" in note and "not a member of this room" in note


def test_release_records_come_from_tanks_own_file_oldest_first(tmp_path):
    _tank_record(tmp_path)
    rec = fleet_facts.release_records(tmp_path)
    assert rec["kept_by"] == "Tank" and rec["automatic_installs"] == "on"
    assert [r["release"] for r in rec["records"]] == ["Claudia 3.3.2", "Meowth 1.10.2"]
    assert rec["records"][0] == {"release": "Claudia 3.3.2", "result": "installed", "when": "2026-12-11 18:15"}
    assert rec["records"][1]["result"] == "failed" and "error code 1" in rec["records"][1]["note"]


def test_a_halted_tank_says_so_and_who_switches_it_back_on(tmp_path):
    _tank_record(tmp_path, halted="Meowth 1.10.2 went wrong", mode="off")
    words = fleet_facts.release_records(tmp_path)["automatic_installs"]
    assert words.startswith("off") and "Meowth 1.10.2 went wrong" in words and "the owner" in words


def test_only_the_newest_records_are_shown_and_long_notes_are_cut(tmp_path):
    cards = {str(i): {"title": f"Key 2.{i}.0", "status": "failed", "when": "x", "ts": float(i), "note": "n" * 900}
             for i in range(40)}
    _tank_record(tmp_path, cards=cards)
    rec = fleet_facts.release_records(tmp_path)["records"]
    assert len(rec) == fleet_facts.MAX_RECORDS and rec[-1]["release"] == "Key 2.39.0"
    assert len(rec[-1]["note"]) == fleet_facts.NOTE_CHARS


def test_no_tank_or_a_broken_record_gives_nothing_and_never_raises(tmp_path):
    assert fleet_facts.release_records(tmp_path) == {}
    (tmp_path / "Tank" / "data").mkdir(parents=True)
    (tmp_path / "Tank" / "CURRENT").write_text("Tank_v1.2.1", encoding="utf-8")
    assert fleet_facts.release_records(tmp_path) == {}
    (tmp_path / "Tank" / "data" / "releases.json").write_text("{not json", encoding="utf-8")
    assert fleet_facts.release_records(tmp_path) == {}
    (tmp_path / "Tank" / "data" / "releases.json").write_text("[1, 2]", encoding="utf-8")
    assert fleet_facts.release_records(tmp_path) == {}


# ---------------------------------------------------------------- a Zapp that waits for the owner
def _zapp_log(home: Path, last: str) -> Path:
    (home / "data").mkdir(parents=True, exist_ok=True)
    path = home / "data" / "autostart_log.txt"
    path.write_text("2026-12-12T18:05:36 something earlier\n" + last + "\n\n", encoding="utf-8")
    return path


def test_a_stopped_zapp_that_waits_for_the_owner_is_explained(tmp_path):
    beat = datetime.fromtimestamp(time.time() - 3600, tz=timezone.utc)
    zapp = _agent(tmp_path, "Zapp", "Zapp_v6.2.0", state="not responding", heartbeat=beat)
    _zapp_log(zapp.home, "2026-12-19T12:57:06 not started: no standing confirmation (run: python zapp_autostart.py confirm)")
    note = fleet_facts.notes([zapp])["Zapp"]["note"]
    assert "by design" in note and "Only the owner starts it" in note


def test_no_note_when_zapp_runs_or_its_log_says_something_else_or_is_older_than_its_heartbeat(tmp_path):
    running = _agent(tmp_path / "a", "Zapp", "Zapp_v6.2.0", state="running")
    _zapp_log(running.home, "x not started: no standing confirmation")
    assert "note" not in fleet_facts.notes([running])["Zapp"]

    other = _agent(tmp_path / "b", "Zapp", "Zapp_v6.2.0", state="not responding")
    _zapp_log(other.home, "2026-12-19T12:57:06 started live")
    assert "note" not in fleet_facts.notes([other])["Zapp"]

    nolog = _agent(tmp_path / "c", "Zapp", "Zapp_v6.2.0", state="not responding")
    assert "note" not in fleet_facts.notes([nolog])["Zapp"]

    later_beat = datetime.fromtimestamp(time.time() + 3600, tz=timezone.utc)      # it ran after that log line
    stale = _agent(tmp_path / "d", "Zapp", "Zapp_v6.2.0", state="not responding", heartbeat=later_beat)
    _zapp_log(stale.home, "x not started: no standing confirmation")
    assert "note" not in fleet_facts.notes([stale])["Zapp"]


def test_notes_never_raise_on_a_strange_agent():
    assert fleet_facts.notes([object(), SimpleNamespace(name="X", home=None)]) == {}


# ---------------------------------------------------------------- on the desk, and nothing private
def test_the_desk_carries_the_facts_and_no_secret(tmp_path):
    root = tmp_path / "AI Agent"
    home = root / "Claudia"
    for name, cur in (("Claudia", "Claudia_v3.4.1"), ("Zapp", "Zapp_v6.2.0"), ("Meowth", "Meowth_v1.10.0")):
        _agent(root, name, cur)
    _tank_record(root, halted="Meowth 1.10.2 went wrong", mode="off")
    _zapp_log(root / "Zapp", "2026-12-19T12:57:06 not started: no standing confirmation (run: ...)")
    (root / "Zapp" / ".env").write_text("ROBINHOOD_API_KEY=sk-should-never-show", encoding="utf-8")
    ctx = SimpleNamespace(settings=SimpleNamespace(base_dir=str(home), agents_toml=None),
                          now=lambda: datetime.now(timezone.utc))
    budget = SimpleNamespace(snapshot=lambda: None)
    desk = meeting.desk(ctx, budget)
    health = desk["fleet_health"]
    assert "not an intruder" in health["Tank"]["note"]
    assert "by design" in health["Zapp"]["note"]
    assert health["Meowth"]["on_this_version_since"] == datetime.now().strftime("%Y-%m-%d")
    assert desk["release_records"]["records"][-1]["release"] == "Meowth 1.10.2"
    assert desk["release_records"]["automatic_installs"].startswith("off")
    text = json.dumps(desk).lower()
    for private in ("sk-should-never-show", "api_key", "token", "settings.json", ".env\""):
        assert private not in text


def test_the_voice_tells_her_to_use_the_facts():
    assert "release_records" in meeting.VOICE and "do not ask the owner again" in meeting.VOICE


def test_fleet_facts_is_locked_like_the_rest_of_claudia():
    from claudia import tiers

    assert tiers.first_locked_match("claudia/fleet_facts.py", tiers.locked_patterns(REPO / "config")) is not None
