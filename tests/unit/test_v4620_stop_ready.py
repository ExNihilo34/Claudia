"""4.62.0: whether an emergency stop would work is known beforehand, from reading only."""

import json
import os
from collections import namedtuple
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from claudia import computer, emergency, telemetry
from claudia.emergency import AWAY, BROKEN, OFF, READY, SET, UNSURE, ready

NOW = datetime(2026, 12, 24, 18, 0, tzinfo=timezone.utc)
FRESH, OLD = NOW - timedelta(seconds=20), NOW - timedelta(hours=2)


@pytest.fixture
def zapp(tmp_path):
    home = tmp_path / "Zapp"
    (home / "data" / "control").mkdir(parents=True)
    watched(home)
    return home


def watched(home, ago=5, state="running", raw=None):
    (home / "data" / "supervisor.json").write_text(raw if raw is not None else json.dumps({"heartbeat": NOW.timestamp() - ago, "state": state, "pid": 5}), encoding="utf-8")


def everything(folder):
    return sorted((str(p), p.stat().st_mtime_ns) for p in folder.rglob("*"))


def test_ready_and_nothing_is_written(zapp):
    before = everything(zapp.parent)
    got = ready("Zapp", zapp, NOW, FRESH)
    assert got.state == READY and got.words.startswith("Ready. Zapp looks at its switch") and everything(zapp.parent) == before


def test_who_watches_over_zapp_decides(zapp):
    watched(zapp, ago=600)
    assert ready("zapp", zapp, NOW, FRESH).state == UNSURE and "nothing watches over it" in ready("zapp", zapp, NOW, FRESH).words
    watched(zapp, raw="{")
    assert "cannot be read" in ready("zapp", zapp, NOW, FRESH).words
    assert ready("zapp", zapp, NOW, OLD).state == OFF == ready("zapp", zapp, NOW, None).state
    watched(zapp, state="stopped")
    assert ready("zapp", zapp, NOW, OLD).state == OFF


def test_a_switch_that_is_set_and_a_folder_that_is_not_made_yet(zapp):
    (zapp / "data" / "control").rmdir()
    assert ready("zapp", zapp, NOW, FRESH).state == READY                                   # the stop makes the folder itself
    emergency.estop("zapp", zapp, now=NOW)
    assert ready("zapp", zapp, NOW, FRESH).state == SET


def test_what_would_be_in_the_way(zapp, monkeypatch, tmp_path):
    assert ready("zapp", tmp_path / "nowhere", NOW, FRESH).state == BROKEN
    (zapp / "data" / "control" / "stop.request").mkdir()
    assert ready("zapp", zapp, NOW, FRESH).state == BROKEN
    (zapp / "data" / "control" / "stop.request").rmdir()
    real = os.access
    monkeypatch.setattr(os, "access", lambda p, mode: False if str(p).endswith("control") else real(p, mode))
    got = ready("zapp", zapp, NOW, FRESH)
    assert got.state == BROKEN and got.words.startswith("I may not write Zapp's stop switch")
    monkeypatch.setattr(os, "access", real)
    monkeypatch.setattr("shutil.disk_usage", lambda p: namedtuple("u", "total used free")(9, 9, 100))
    assert ready("zapp", zapp, NOW, FRESH).state == BROKEN and "disk is full" in ready("zapp", zapp, NOW, FRESH).words
    monkeypatch.setattr("shutil.disk_usage", lambda p: (_ for _ in ()).throw(PermissionError()))
    assert ready("zapp", zapp, NOW, FRESH).state == UNSURE


def test_meowth_looks_before_every_order_and_a_moved_agent_is_out_of_reach(tmp_path):
    home = tmp_path / "Meowth"
    home.mkdir()
    assert ready("Meowth", home, NOW, FRESH).state == READY
    assert ready("Meowth", home, NOW, OLD).state == OFF and "holds when it starts" in ready("Meowth", home, NOW, OLD).words
    (home / "MOVED_TO_MAC_MINI.txt").write_text("", encoding="utf-8")
    got = ready("Meowth", home, NOW, FRESH)
    assert got.state == AWAY and "Mac mini" in got.words
    with pytest.raises(emergency.EstopError):
        ready("Key", home)


def live(home, **kw):
    from claudia import fleet
    return fleet.inspect(home, now=datetime.now(timezone.utc), name="Zapp")


def test_a_stop_that_would_not_work_is_an_alarm_on_its_page_and_on_the_phone(zapp, monkeypatch):
    now = datetime.now(timezone.utc)
    (zapp / "health.json").write_text(json.dumps({"ts": now.isoformat(), "version": "6.2.0", "pid": 1}), encoding="utf-8")
    (zapp / "data" / "supervisor.json").write_text(json.dumps({"heartbeat": now.timestamp(), "state": "running"}), encoding="utf-8")
    card = telemetry.card(live(zapp), zapp.parent)
    assert card["stop"]["state"] == READY and ("Emergency stop", card["stop"]["words"]) in card["rows"] and not any("NOT work" in a for a in card["alerts"])
    monkeypatch.setattr("shutil.disk_usage", lambda p: namedtuple("u", "total used free")(9, 9, 100))
    card = telemetry.card(live(zapp), zapp.parent)
    assert card["alerts"][0].startswith("The emergency stop would NOT work. The disk is full") and card["tone"] == "bad"


def test_the_look_at_this_computer_tells_the_worst(monkeypatch, tmp_path):
    from claudia import fleet
    agents = [SimpleNamespace(name="Zapp", home=tmp_path, heartbeat=None, is_trader=True), SimpleNamespace(name="Key", home=tmp_path, heartbeat=None, is_trader=False),
              SimpleNamespace(name="Meowth", home=tmp_path, heartbeat=None, is_trader=True)]
    monkeypatch.setattr(fleet, "discover", lambda root: agents)
    for states, tone in (((READY, BROKEN), "bad"), ((READY, UNSURE), "warn"), ((OFF, READY), "good"), ((OFF, AWAY), "muted")):
        got = dict(zip(("Zapp", "Meowth"), states))
        monkeypatch.setattr(emergency, "ready", lambda name, home, heartbeat=None, got=got: emergency.Ready(name.lower(), got[name], f"{name} {got[name]}."))
        assert computer.stops(tmp_path / "Claudia") == (tone, f"Zapp {states[0]}. Meowth {states[1]}.")
    monkeypatch.setattr(fleet, "discover", lambda root: agents[1:2])
    assert computer.stops(tmp_path / "Claudia")[0] == "muted"
