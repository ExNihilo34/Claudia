"""4.63.0: the last 30 days, day by day, and the habits only a month shows."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from claudia import commands, inbox, limits, measure, month, uptime

NOW = datetime(2026, 12, 25, 20, 0, tzinfo=timezone.utc)


def record(logs, downs, since=29, agent="NineS", versions=(), extra=()):
    """`downs` as (days ago, minutes)."""
    logs.mkdir(parents=True, exist_ok=True)
    say = lambda when, **k: {"ts": when.isoformat(), **k}  # noqa: E731
    rows = [say(NOW - timedelta(days=since), watch="on", last=None), say(NOW - timedelta(days=since), agent=agent, **{"is": "up"})]
    for back, long in downs:
        at = NOW - timedelta(days=back)
        rows += [say(at, agent=agent, **{"is": "down"}), say(at + timedelta(minutes=long), agent=agent, **{"is": "up"})]
    rows += [say(NOW - timedelta(days=back), agent=agent, version=v) for back, v in versions] + list(extra)
    rows.sort(key=lambda r: r["ts"])
    (logs / uptime.FILE).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    (logs / uptime.ALIVE).write_text(json.dumps({"ts": NOW.isoformat()}), encoding="utf-8")


def look(tmp_path, *a, **k):
    record(tmp_path / "logs", *a, **k)
    return month.look([SimpleNamespace(name="NineS", state="running"), SimpleNamespace(name="Kelevra", state="elsewhere"), SimpleNamespace(name="Claudia", state="running")], tmp_path / "logs", NOW)


def test_a_month_without_trouble(tmp_path):
    m = look(tmp_path, [])
    assert [r.name for r in m.rows] == ["NineS", "Kelevra"] and len(m.rows[0].days) == month.DAYS
    assert m.headline() == "No agent was down in the last 30 days" and m.tone() == "good" and not m.notes
    assert m.rows[0].words() == "No trouble" and m.rows[1].words() == "On another computer"
    assert m.rows[0].days[-1].kind() == "up" and m.rows[1].days[3].kind() == "unknown"


def test_a_time_down_over_midnight_is_one_time_down_on_two_days(tmp_path):
    local = NOW.astimezone().replace(hour=23, minute=0)
    back = (NOW - (local - timedelta(days=6))) / timedelta(days=1)
    r = look(tmp_path, [(back, 180)]).rows[0]
    bad = [d for d in r.days if d.downs]
    assert len(r.downs) == 1 and [d.down for d in bad] == [timedelta(hours=1), timedelta(hours=2)]
    assert r.words() == "Down once, 3 h" and bad[1].words() == "down once, from 12:00 AM for 2 h" and 0.04 < bad[0].bad() < 0.05


def test_down_at_the_same_hour_is_a_habit(tmp_path):
    m = look(tmp_path, [(3.01, 20), (9.0, 15), (12.02, 30), (18.0, 20), (6.4, 10)])
    (note,) = [n for n in m.notes if "same time of day" in n.text]
    assert note.agent == "NineS" and note.tone == "warn" and "4 of its 5 times" in note.text and m.tone() == "warn"
    assert not [n for n in look(tmp_path, [(3.0, 20), (9.3, 15), (12.6, 30), (18.8, 20)]).notes if "same time" in n.text]
    assert not look(tmp_path, [(3.0, 5), (3.01, 5), (3.02, 5)], since=29).notes[1:], "three times in one night is one bad night"


def test_down_ever_since_one_version(tmp_path):
    m = look(tmp_path, [(1.1, 20), (4.4, 20), (6.8, 20)], versions=((29, "2.9.0"), (8, "2.10.0")))
    assert [n.text for n in m.notes] == ["was never down before 2.10.0, and 3 times since it was switched on"]
    assert "switched from 2.9.0 to 2.10.0 at " in " ".join(d.words() for d in m.rows[0].days)


@pytest.mark.parametrize("downs, words", [
    ([(1.1, 20), (4.4, 20), (6.8, 20), (17.2, 5)], "is down more often than it was: 3 times in the last 10 days, once in the 20 before"),
    ([(12.1, 20), (17.5, 20), (21.9, 20)], "has not been down in the last 10 days, after 3 times in the 20 before"),
    ([(1.1, 20), (4.4, 20)], None),
    ([(1.1, 20), (4.4, 20), (6.8, 20), (12.3, 20), (14.6, 20), (17.9, 20), (22.1, 20)], None),
])
def test_more_often_or_not_any_more(tmp_path, downs, words):
    assert [n.text for n in look(tmp_path, downs).notes] == ([words] if words else [])


def test_nothing_is_said_about_before_when_nobody_looked_before(tmp_path):
    assert look(tmp_path, [(1.1, 20), (4.4, 20), (6.8, 20)], since=12).notes == []


def test_no_record_at_all(tmp_path):
    (tmp_path / "logs").mkdir()
    m = month.look([SimpleNamespace(name="NineS", state="running")], tmp_path / "logs", NOW)
    assert "No record yet" in m.headline() and m.tone() == "muted" and m.rows[0].words() == "No record yet" and "no record yet" in m.text()


def test_the_text_fits_one_message_and_is_a_command(tmp_path):
    m = look(tmp_path, [(1.1, 20), (4.4, 20), (6.8, 20), (17.2, 5)])
    text = m.text()
    assert "**NineS**: down 4 times, 1 h 5 min (on 99.8% of the time it should be; worst day " in text and "**What stands out**" in text
    m.rows *= 60
    assert len(m.text()) <= 1900 and m.text().endswith("…")
    assert "month" in commands.HANDLERS and "month" in limits.READ_ONLY_ACTIONS and "!month" in commands.HELP


def test_the_clock_change_keeps_every_day_whole(tmp_path):
    days = month._days(datetime(2026, 11, 20, 12, tzinfo=timezone.utc))
    assert all(a.end == b.start for a, b in zip(days, days[1:])) and days[-1].end == datetime(2026, 11, 20, 12, tzinfo=timezone.utc)


def test_a_record_of_what_was_said_with_no_text_in_it_is_left_out(tmp_path):
    path = inbox.said_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps({"ts": NOW.isoformat(), "who": "owner", "text": t}) + "\n" for t in ("hello", 5, None, ["x"], {"a": 1})), encoding="utf-8")
    assert [r["text"] for r in inbox.said(tmp_path)] == ["hello"] == [r["text"] for r in inbox.everything(tmp_path)]


def test_the_readings_of_an_agent_that_is_gone_are_none_and_no_error(tmp_path):
    (tmp_path / "config").mkdir()
    (tmp_path / "evolve").mkdir()
    (tmp_path / "config" / "agents.toml").write_text("[agents]\n", encoding="utf-8")
    p = {"id": "P20261219-19aa03", "target_agent": "", "status": "shipped", "deployed_at": NOW.isoformat(), "title": "x", "metric": "latency"}
    assert measure.series(p, tmp_path, NOW) is None
