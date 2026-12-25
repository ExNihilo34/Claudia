"""4.14.0: the first days of a new version."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from claudia import aftercare, uptime
from claudia.uptime import DOWN, UP, Recorder, Span, switches

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
SINCE = NOW - timedelta(days=2)
SWITCH = (SINCE, "2.2.0", "2.3.0")
H = timedelta(hours=1)


def _log(folder, rows, name="key.log"):
    (folder / "logs").mkdir(parents=True, exist_ok=True)
    f = folder / "logs" / name
    f.write_text("".join(f"{t.astimezone():%Y-%m-%d %H:%M:%S} {line}\n" for t, line in rows))
    os.utime(f, (NOW.timestamp(),) * 2)
    return [folder]


def _check(folders, spans=None):
    return aftercare.check("Key", SWITCH, folders, spans or {"Key": [Span(NOW - timedelta(days=7), NOW, UP)]}, NOW)


OLD = [(SINCE - 100 * H, "INFO key: hello")]


def test_a_new_problem_three_times_is_worth_a_word(tmp_path):
    new = [(SINCE + i * H, f"ERROR key.snacks: list {i} is missing") for i in range(1, 5)]
    c = _check(_log(tmp_path, OLD + new))
    assert c.worry and c.fresh == [("key.snacks: list 4 is missing", 4)]
    assert "2.3.0 has been on for 2 days. Since then its log shows a problem 4 times that the week before did not have" in c.words(NOW) or "48 h" in c.words(NOW)
    assert not _check(_log(tmp_path, OLD + new[:2])).worry, "twice may be chance"


def test_an_old_problem_is_not_blamed_on_the_new_version(tmp_path):
    rows = OLD + [(SINCE - 50 * H, "ERROR key.snacks: list 77 is missing")] + [(SINCE + i * H, f"ERROR key.snacks: list {i} is missing") for i in range(1, 7)]
    assert not _check(_log(tmp_path, rows)).worry


def test_far_more_of_an_old_problem_counts(tmp_path):
    rows = OLD + [(SINCE - i * 40 * H, "ERROR key: slow") for i in (1, 2)] + [(SINCE + i * H, "ERROR key: slow") for i in range(1, 31)]
    c = _check(_log(tmp_path, sorted(rows)))
    assert c.many and "about 15 problems a day" in c.words(NOW)


def test_a_short_log_never_calls_anything_new(tmp_path):
    c = _check(_log(tmp_path, [(SINCE + i * H, "ERROR key: x") for i in range(1, 9)]))
    assert not c.worry and "does not go back far enough" in c.words(NOW)
    assert "It has no log to compare" in _check([tmp_path / "nothing"]).words(NOW)


def test_the_log_of_the_folder_before_is_read_too(tmp_path):
    old, new = tmp_path / "Key_v2.2.0", tmp_path / "Key_v2.3.0"
    _log(old, OLD)
    _log(new, [(SINCE + i * H, "ERROR key: y") for i in range(1, 5)])
    assert _check(aftercare.folders_for(tmp_path / "Key", new, "2.2.0")).fresh


def test_an_outage_counts_but_not_one_of_the_whole_pc(tmp_path):
    def down(at):
        return [Span(NOW - timedelta(days=7), at, UP), Span(at, at + H, DOWN), Span(at + H, NOW, UP)]
    where = _log(tmp_path, OLD)
    assert _check(where, {"Key": down(SINCE + 5 * H)}).falls == 1
    assert _check(where, {"Key": down(SINCE - 5 * H)}).falls == 0
    assert _check(where, {n: down(SINCE + 5 * H) for n in ("Key", "Zapp", "NineS")}).falls == 0


def test_switches_come_from_the_record_and_survive_a_restart(tmp_path):
    rec = Recorder(tmp_path)
    rec.note({"Key": UP}, SINCE - H, {"Key": "2.2.0"})
    rec.note({"Key": UP}, SINCE, {"Key": "2.3.0"})
    again = Recorder(tmp_path)
    again.note({"Key": UP}, SINCE + H, {"Key": "2.3.0"})
    assert switches(tmp_path, NOW) == {"Key": [SWITCH]}
    assert again.tell("Key", "2.3.0", NOW) and not again.tell("Key", "2.3.0", NOW)
    third = Recorder(tmp_path)
    third.note({}, NOW)
    assert not third.tell("Key", "2.3.0", NOW)


def test_going_back_ends_the_watch_and_so_does_time():
    back = {"Key": [SWITCH, (SINCE + H, "2.3.0", "2.2.0")]}
    assert aftercare.due(back, NOW) == {}
    assert aftercare.due({"Key": [SWITCH]}, NOW) and not aftercare.due({"Key": [SWITCH]}, NOW + timedelta(days=3))


def test_claudia_says_it_once_with_the_way_back(tmp_path):
    from claudia import watch
    from claudia_desktop import demo
    home = demo.build(tmp_path / "fleet")
    ctx = demo.Engine(home).ctx
    ctx.say = lambda *_a, **_k: None
    now = datetime.now(timezone.utc)
    said = [x for x in watch.FleetWatch().tick(ctx, now) if x.startswith("🟡")]
    assert len(said) == 1 and "Key 2.3.0 has been on for" in said[0] and "I changed nothing; to go back: !rollback key 2.2.0" in said[0]
    assert not [x for x in watch.FleetWatch().tick(ctx, now + timedelta(minutes=1)) if x.startswith("🟡")]
    assert uptime.spans(home / "logs", now)
