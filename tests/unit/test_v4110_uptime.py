"""4.11.0: the record of who ran when, and what it says."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from claudia import uptime
from claudia.uptime import DOWN, REST, UNKNOWN, UP, Recorder, spans, words

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)


def _play(logs, plan, start, minutes):
    """plan(minute) -> states, or None when Claudia is off."""
    rec, was = Recorder(logs), True
    for m in range(minutes + 1):
        states = plan(m)
        if states is None:
            was = False
            continue
        if not was:
            rec, was = Recorder(logs), True      # she was started again
        rec.note(states, start + timedelta(minutes=m))


def test_only_changes_are_written_and_the_spans_have_no_holes(tmp_path):
    start = NOW - timedelta(minutes=600)
    _play(tmp_path, lambda m: {"Key": DOWN if 200 <= m < 260 else UP, "Zapp": UP}, start, 600)
    assert len((tmp_path / uptime.FILE).read_text().splitlines()) == 1 + 2 + 2
    got = spans(tmp_path, NOW)
    assert [(s.kind, s.length) for s in got["Key"]] == [
        (UNKNOWN, timedelta(days=7, minutes=-600)), (UP, timedelta(minutes=200)), (DOWN, timedelta(minutes=60)), (UP, timedelta(minutes=340))]
    assert all(a.end == b.start for a, b in zip(got["Key"], got["Key"][1:]))
    assert words(got["Key"]).startswith("On 90.0% of the time it should be. Down once, for 1 h.")
    assert words(got["Zapp"]).startswith("On all the time it should be")


def test_time_nobody_looked_is_unknown_even_after_a_restart(tmp_path):
    start = NOW - timedelta(minutes=600)
    _play(tmp_path, lambda m: None if 100 <= m < 400 else {"Key": UP}, start, 600)
    kinds = [(s.kind, round(s.length.total_seconds() / 60)) for s in spans(tmp_path, NOW)["Key"]][1:]
    assert kinds == [(UP, 99), (UNKNOWN, 301), (UP, 200)]


def test_a_down_agent_is_not_blamed_for_the_hours_claudia_was_off(tmp_path):
    start = NOW - timedelta(minutes=600)
    _play(tmp_path, lambda m: None if 10 <= m < 590 else {"Key": DOWN if m < 595 else UP}, start, 600)
    down = sum((s.length for s in spans(tmp_path, NOW)["Key"] if s.kind == DOWN), timedelta())
    assert down < timedelta(minutes=20)


def test_a_record_that_stopped_does_not_go_on(tmp_path):
    Recorder(tmp_path).note({"Key": UP}, NOW - timedelta(hours=5))
    last = spans(tmp_path, NOW)["Key"][-1]
    assert last.kind == UNKNOWN and last.length > timedelta(hours=4)


def test_rest_never_counts_against_an_agent(tmp_path):
    start = NOW - timedelta(minutes=600)
    _play(tmp_path, lambda m: {"Key": UP if m < 90 else REST}, start, 600)
    assert words(spans(tmp_path, NOW)["Key"]).startswith("On all the time it should be")


def test_nothing_is_claimed_from_less_than_an_hour(tmp_path):
    _play(tmp_path, lambda m: {"Key": DOWN}, NOW - timedelta(minutes=30), 30)
    assert words(spans(tmp_path, NOW)["Key"]) == ""


def test_damaged_lines_and_a_clock_set_back_are_survived(tmp_path):
    (tmp_path / uptime.FILE).write_text("not json\n[1]\n{\"ts\": 5}\n" + json.dumps(
        {"ts": (NOW - timedelta(hours=3)).isoformat(), "agent": "Key", "is": "up"}) + "\n" + json.dumps(
        {"ts": (NOW + timedelta(hours=3)).isoformat(), "agent": "Key", "is": "down"}) + "\n" + json.dumps(
        {"ts": NOW.isoformat(), "agent": ["x"], "is": "up"}) + "\n{\"ts\"")
    (tmp_path / uptime.ALIVE).write_text("[]")
    assert [s.kind for s in spans(tmp_path, NOW)["Key"]] == [UNKNOWN, UP]
    rec = Recorder(tmp_path)
    rec.note({"Key": UP}, NOW)
    rec.note({"Key": UP}, NOW - timedelta(hours=1))
    assert spans(tmp_path, NOW)["Key"]


def test_a_full_disk_does_not_stop_the_watch(tmp_path):
    def full(*_a):
        raise OSError("disk full")
    Recorder(tmp_path, SimpleNamespace(append=full, write_text=full)).note({"Key": UP}, NOW)


def test_the_file_is_kept_small(tmp_path, monkeypatch):
    monkeypatch.setattr(uptime, "MAX_BYTES", 500)
    old = json.dumps({"ts": (NOW - timedelta(days=60)).isoformat(), "agent": "Key", "is": "up"}) + "\n"
    (tmp_path / uptime.FILE).write_text(old * 50 + json.dumps({"ts": (NOW - timedelta(days=2)).isoformat(), "agent": "Key", "is": "down"}) + "\n")
    Recorder(tmp_path).note({"Key": UP}, NOW)
    text = (tmp_path / uptime.FILE).read_text()
    assert text.count("\n") == 3 and "2026-10" not in text


def test_an_agent_stopped_on_purpose_rests():
    assert uptime.kind_of(SimpleNamespace(flags=("HALTED: by the owner",)), "not responding") == REST
    assert uptime.kind_of(SimpleNamespace(flags=()), "not responding") == DOWN
    assert uptime.kind_of(SimpleNamespace(flags=()), "missed") == DOWN


def test_the_watch_writes_it_and_every_place_says_it(tmp_path):
    from claudia import commands, watch
    from claudia_desktop import demo
    home = demo.build(tmp_path / "fleet")
    now = datetime.now(timezone.utc)
    ctx = demo.Engine(home).ctx
    ctx.say = lambda *_a, **_k: None
    before = (home / "logs" / uptime.FILE).read_text()
    watch.FleetWatch().tick(ctx, now)
    new = (home / "logs" / uptime.FILE).read_text()[len(before):]
    assert '"agent": "Zapp", "is": "up"' in new and '"Claudia"' not in new
    assert "NineS" not in new, "the quiet time after a start does not judge an agent that is not responding"
    said = commands.handle_command("!fleet nines", "1", ctx)
    assert "Last 7 days: On 9" in said and "Down 3 times" in said
    from claudia.answers import _cards
    assert dict(_cards(ctx)["nines"]["rows"])["Last 7 days"].startswith("On 9")
