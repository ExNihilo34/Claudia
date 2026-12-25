"""4.27.0: after an emergency stop somebody looks whether the agent really stopped. The files are the ones Zapp's supervisor writes."""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from claudia import emergency as E
from claudia import fleet, telemetry, uptime

T0 = datetime(2026, 12, 24, 20, 0, tzinfo=timezone.utc)


def after(s):
    return T0 + timedelta(seconds=s)


def sup(home, state, beat, since=-9000, **more):
    (home / "data" / "control").mkdir(parents=True, exist_ok=True)
    (home / "data" / "supervisor.json").write_text(json.dumps(
        {"mode": "live", "state": state, "heartbeat": after(beat).timestamp(), "since": after(since).timestamp(), "pid": 2404, "child_pid": 12768, "message": "", **more}))


@pytest.fixture
def zapp(tmp_path):
    home = tmp_path / "Zapp"
    sup(home, "running", 0)
    return home


def switch(home):
    (home / "data" / "control" / "stop.request").write_text("x")


def look(home, now_s, beat_s=None):
    return E.follow("zapp", home, T0, after(now_s), None if beat_s is None else after(beat_s))


def test_the_usual_stop(zapp):
    switch(zapp)
    sup(zapp, "running", 2)
    f = look(zapp, 3, -20)
    assert f.state == E.WAITING and "not noticed" in f.words
    (zapp / "data" / "control" / "stop.request").unlink()
    assert "finishing" in look(zapp, 5, -20).words
    sup(zapp, "stopped", 9)
    f = look(zapp, 10, -20)
    assert f.state == E.STOPPED and f.settled and "saved and shut down" in f.words
    assert look(zapp, 9000, -20).state == E.STOPPED                     # and it stays so
    sup(zapp, "running", 9010, since=8990)
    assert look(zapp, 9011, 9005).state == E.AGAIN


def test_one_that_does_not_stop_is_called_that_and_the_programs_are_named(zapp):
    switch(zapp)
    sup(zapp, "running", 160)
    f = look(zapp, 161, 130)
    assert f.state == E.IGNORED and not f.settled and "NOT stopped" in f.words and "2404, then 12768" in f.words
    (zapp / "data" / "control" / "stop.request").unlink()              # taken, then stuck: nothing else would ever notice
    assert look(zapp, 161, 130).state == E.IGNORED


def test_without_a_supervisor_the_heartbeat_decides(tmp_path):
    home = tmp_path / "Zapp"
    home.mkdir()
    assert look(home, 60, 40).state == E.WAITING and look(home, 200, 190).state == E.IGNORED
    assert look(home, 1, -4000).state == E.STOPPED and "was not running" in look(home, 1, -4000).words
    assert look(home, 200, -10).state == E.STOPPED and "was not running" not in look(home, 200, -10).words
    assert look(home, 5, -10).state == E.WAITING                       # it breathed a moment ago: too early to say


@pytest.mark.parametrize("raw", [b"", b"\0\0\0", b"[1]", b'{"state": 5, "heartbeat": "x", "pid": true}', b'{"heartbeat": 1e300}'])
def test_an_odd_supervisor_file_never_counts_as_stopped(tmp_path, raw):
    home = tmp_path / "Zapp"
    (home / "data").mkdir(parents=True)
    (home / "data" / "supervisor.json").write_bytes(raw)
    assert look(home, 10, 5).state == E.WAITING and look(home, 200, 195).state == E.IGNORED


def test_meowth_is_halted_the_moment_the_file_is_there(tmp_path):
    (tmp_path / "HALT").write_text("x")
    assert E.follow("Meowth", tmp_path, T0, T0).state == E.STOPPED
    (tmp_path / "HALT").unlink()
    assert E.follow("Meowth", tmp_path, T0, T0).state == E.AGAIN
    with pytest.raises(E.EstopError):
        E.follow("Key", tmp_path, T0)


def test_it_is_said_once_each_way(zapp, tmp_path):
    logs = tmp_path / "logs"
    E.remember(logs, "Zapp", zapp, T0)
    switch(zapp)
    sup(zapp, "running", 5)
    assert E.tick(logs, {"zapp": after(1)}, after(6)) == []
    sup(zapp, "running", 200)
    (key, text), = E.tick(logs, {"zapp": after(190)}, after(201))
    assert text.startswith("URGENT") and "NOT stopped" in text and E.tick(logs, {"zapp": after(190)}, after(202)) == []
    sup(zapp, "stopped", 300)
    assert "saved and shut down" in E.tick(logs, {"zapp": after(190)}, after(301))[0][1]
    assert E.tick(logs, {}, after(400)) == [] and E.recent(logs, after(90000)) == []
    with open(logs / E.RECORD, "a") as fh:
        fh.write('garbage\n{"ts": 5}\n{"agent": "key", "ts": "2026-12-24T20:00:00+00:00", "home": "x"}\n')
    E.remember(logs, "zapp", zapp, after(500))                         # a second stop is a new one
    assert len(E.recent(logs, after(501))) == 1 and E.recent(logs, after(501))[0][3] == set()


def test_a_record_that_cannot_be_written_never_stops_a_stop(tmp_path):
    (tmp_path / "logs").write_text("a file where the folder should be")
    E.remember(tmp_path / "logs", "zapp", tmp_path)


def agent_at(tmp_path, state, message="", beat=-500, supervisor_beat=-480):
    home, code = tmp_path / "Zapp", tmp_path / "Zapp" / "releases" / "Zapp_v6.0.0"
    code.mkdir(parents=True)
    (home / "CURRENT").write_text("releases/Zapp_v6.0.0")
    (code / "health.json").write_text(json.dumps({"ts": after(beat).isoformat(), "version": "6.0.0"}))
    sup(home, state, supervisor_beat, message=message)
    return fleet.inspect(home, now=T0)


def test_stopped_on_request_is_calm_everywhere(tmp_path):
    a = agent_at(tmp_path, "stopped")
    assert a.state == "off" and a.calm and not a.bad and uptime.kind_of(a, a.state) == uptime.REST
    c = telemetry.card(a, tmp_path, now=T0)
    assert c["headline"].startswith("Stopped on request, Dec 24") and c["alerts"] == [] and c["tone"] == "muted"


def test_why_it_is_off_in_its_own_words(tmp_path):
    a = agent_at(tmp_path, "needs_confirmation", "The limits changed since you confirmed LIVE.")
    c = telemetry.card(a, tmp_path, now=T0)
    assert a.bad and c["alerts"][0] == "Zapp says: The limits changed since you confirmed LIVE."


def test_an_old_note_of_the_supervisor_explains_nothing(tmp_path):
    a = agent_at(tmp_path, "stopped", beat=-500, supervisor_beat=-9000)
    assert a.state == "not responding" and a.stopped is None


def test_just_after_the_stop_it_is_not_called_running(tmp_path):
    a = agent_at(tmp_path, "stopped", beat=-20, supervisor_beat=-5)
    assert a.state == "off" and not a.running
    b = agent_at(tmp_path / "b", "stopped", beat=-5, supervisor_beat=-20)        # it breathes after that note: it runs again
    assert b.state == "running"


@pytest.mark.parametrize("raw", [b"", b"[1]", None])
def test_not_being_able_to_look_is_never_called_stopped(tmp_path, raw):
    """4.43.0: Zapp between two heartbeats and a record that cannot be read used to be a final "Zapp is not running"."""
    home = tmp_path / "Zapp"
    (home / "data").mkdir(parents=True)
    record = home / "data" / "supervisor.json"
    record.mkdir() if raw is None else record.write_bytes(raw)
    logs = tmp_path / "logs"
    E.remember(logs, "zapp", home, T0)
    assert look(home, 3, -400).state == E.WAITING and E.tick(logs, {"zapp": after(-400)}, after(3)) == []
    f = look(home, 200, -400)
    assert f.state == E.UNKNOWN and not f.settled and "cannot tell" in f.words
    (_, text), = E.tick(logs, {"zapp": after(-400)}, after(200))
    assert text.startswith("URGENT") and E.tick(logs, {"zapp": after(-400)}, after(201)) == []
    record.rmdir() if raw is None else None
    sup(home, "stopped", 210)                                          # readable again: the good news still comes
    assert E.tick(logs, {"zapp": after(-400)}, after(211))[0][1].startswith("🛑 Zapp saved")


def test_no_sign_of_life_at_all_is_not_proof_either(tmp_path):
    home = tmp_path / "Zapp"
    home.mkdir()
    assert look(home, 1).state == E.WAITING and look(home, 200).state == E.UNKNOWN
