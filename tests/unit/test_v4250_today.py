"""4.25.0: the day in one picture. What should run comes from the schedule file, what did run from the record."""
from __future__ import annotations

import json
import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from claudia import agent_schedule as S
from claudia import commands, limits, today, uptime

PLAN = S.parse_text('version = 1\n[Key]\non = ["09:00-09:30", "21:00-21:30"]\n[Night]\non = ["22:00-02:00"]\n[Morpheus]\nevery_minutes = 10\n')


def at(h, m=0, day=16):
    return datetime(2026, 12, day, h, m).astimezone()


def record(logs, rows, looked):
    logs.mkdir(parents=True, exist_ok=True)
    (logs / uptime.FILE).write_text("".join(json.dumps({"ts": when.isoformat(), **r}) + "\n" for when, r in rows))
    (logs / uptime.ALIVE).write_text(json.dumps({"ts": looked.isoformat()}))


def agents(*names, state="running"):
    return [SimpleNamespace(name=n, state=state) for n in names]


def test_windows_what_ran_and_what_comes(tmp_path):
    now = at(10)
    record(tmp_path, [(at(1, day=15), {"agent": "Key", "is": "rest"}), (at(1, day=15), {"agent": "Zapp", "is": "up", "version": "1.0.0"}),
                      (at(9, 1), {"agent": "Key", "is": "up"}), (at(9, 30), {"agent": "Key", "is": "rest"}),
                      (at(7), {"agent": "Zapp", "is": "down"}), (at(7, 20), {"agent": "Zapp", "is": "up", "version": "1.1.0"})], now)
    t = today.look(agents("Key", "Zapp"), PLAN, tmp_path, now, read_hour=6)
    key, zapp = t.lanes
    assert not key.always and [(a.hour, b.minute) for a, b in key.plan] == [(9, 30), (21, 30)]
    assert key.words(now) == "Next at 9:00 PM" and key.tone() == "good"
    assert zapp.always and zapp.words(now) == "Down for 20 min" and zapp.tone() == "warn" and zapp.marks == [(at(7, 20), "1.0.0 to 1.1.0")]
    assert t.headline() == "Zapp was down for a while today" and t.tone() == "warn"
    assert all(t.start <= s.start < s.end <= now for x in t.lanes for s in x.spans)
    assert [(today.day_clock(n.when, now), n.who) for n in t.next] == [("9:00 PM", "Key"), ("tomorrow 6:00 AM", "Claudia"), ("tomorrow 9:00 AM", "Key")]


@pytest.mark.parametrize("hour,words", [(1, "Working until 2:00 AM"), (12, "Next at 10:00 PM"), (23, "Working until 12:00 AM")])
def test_a_window_over_midnight(tmp_path, hour, words):
    lane = today.look(agents("Night"), PLAN, tmp_path, at(hour)).lanes[0]
    assert [(a, b) for a, b in lane.plan] == [(at(0), at(2)), (at(22), at(0, day=17))] and lane.words(at(hour)) == words


def test_down_now_none_known_and_elsewhere(tmp_path):
    now = at(5)
    record(tmp_path, [(at(4), {"agent": "Zapp", "is": "down"}), (at(1), {"agent": "Meowth", "is": "down"}), (at(2), {"agent": "Meowth", "is": "up"}),
                      (at(3), {"agent": "Meowth", "is": "down"}), (at(3, 30), {"agent": "Meowth", "is": "up"})], now)
    t = today.look([*agents("Zapp", "Meowth", "New"), *agents("Kelevra", state="elsewhere")], None, tmp_path, now)
    assert [x.words(now) for x in t.lanes] == ["Down for 1 h", "Down twice, 1 h 30 min in all", "No record of today", "On another computer"]
    assert t.headline() == "Zapp is down now" and t.tone() == "bad" and t.lanes[3].tone() == "muted" and not t.lanes[3].plan
    empty = today.look(agents("New"), None, tmp_path / "none", now)
    assert empty.headline() == "There is no record of today yet" and empty.tone() == "muted" and empty.next == []


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="only where the time zone can be changed")
def test_the_day_the_clock_changes_is_not_24_hours_long(tmp_path, monkeypatch):
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    time.tzset()
    try:
        t = today.look(agents("Key"), PLAN, tmp_path, datetime(2026, 11, 1, 12).astimezone())
        assert t.end - t.start == timedelta(hours=25) and [(a.hour) for a, _ in t.lanes[0].plan] == [9, 21]
    finally:
        monkeypatch.undo()
        time.tzset()


def test_quiet_hours_and_her_reading_hour_come_from_the_settings(tmp_path):
    home = tmp_path / "Claudia"
    (home / "config").mkdir(parents=True)
    (home / "config" / "claudia.toml").write_text('[schedule]\nscribe_hour = 8\nquiet_from = "23"\nquiet_to = "7"\n')
    got = today.of_home(home, at(12), agents("Zapp"))
    assert [(today.day_clock(n.when, at(12)), n.text[:15]) for n in got.next] == [("11:00 PM", "quiet hours beg"), ("tomorrow 7:00 AM", "quiet hours end"), ("tomorrow 8:00 AM", "reads the break")]
    (home / "config" / "claudia.toml").write_bytes(b"\0\0")
    assert [n.who for n in today.of_home(home, at(12), agents("Zapp")).next] == ["Claudia"]


def test_the_command_reads_only():
    assert "today" in commands._COMMANDS if hasattr(commands, "_COMMANDS") else "!today" in commands.HELP
    assert "today" in limits.READ_ONLY_ACTIONS and "today" in limits.MODEL_CAP_EXEMPT
