"""4.15.0: the same problem, counted."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone

from claudia import problems

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
H = timedelta(hours=1)


def _log(folder, rows):
    (folder / "logs").mkdir(parents=True, exist_ok=True)
    f = folder / "logs" / "key.log"
    f.write_text("".join(line + "\n" if t is None else f"{t.astimezone():%Y-%m-%d %H:%M:%S},000 {line}\n" for t, line in rows))
    os.utime(f, (NOW.timestamp(),) * 2)
    return [folder]


FULL = [(NOW - 320 * H, "INFO key: hello")]


def _scan(folder, rows):
    return problems.scan([("Key", _log(folder, rows))], NOW)


def test_the_same_problem_with_other_numbers_is_counted_once_per_time(tmp_path):
    rows = FULL + [(NOW - 200 * H, "ERROR key.shop: store 1 did not answer in 9 s")] + [(NOW - h * H, f"ERROR key.shop: store {h} did not answer in 10 s") for h in (75, 50, 49, 2)]
    got = _scan(tmp_path, rows)
    assert len(got) == 1
    p = got[0]
    assert (p.times, p.before, p.days, p.text) == (4, 1, 3, "key.shop: store 2 did not answer in 10 s")
    assert p.words() == "4 times on 3 days, up from 1" and sum(p.per_day) == 5 and len(p.per_day) == 14


def test_a_traceback_and_its_error_line_are_one_problem_named_by_the_end(tmp_path):
    block = lambda h: [(NOW - h * H, "ERROR key.main: planning failed"), (None, "Traceback (most recent call last):"),  # noqa: E731
                       (None, '  File "a.py", line 3'), (None, "KeyError: 'eggs'"), (NOW - h * H, "INFO key: next")]
    got = _scan(tmp_path, FULL + block(60) + block(30) + block(5))
    assert [(p.times, p.text) for p in got] == [(3, "key.main: planning failed: KeyError: 'eggs'")]


def test_rare_ones_and_ordinary_warnings_stay_out(tmp_path):
    rows = FULL + [(NOW - h * H, "ERROR key: twice only") for h in (9, 3)] + [(NOW - h * H, "WARNING key: slow answer") for h in range(9, 0, -1)]
    assert _scan(tmp_path, rows) == []
    more = _scan(tmp_path, FULL + [(NOW - h * H, "WARNING key: slow answer") for h in range(12, 0, -1)])
    assert len(more) == 1 and not more[0].error and "new this week" in more[0].words()


def test_a_short_log_claims_no_trend(tmp_path):
    p = _scan(tmp_path, [(NOW - h * H, "ERROR key: x y z") for h in (9, 6, 3)])[0]
    assert p.trend() == "" and not p.known


def test_keys_are_hidden_and_requests_are_written(tmp_path):
    key = "sk-" + "ant-" + "api03-abcdefghijklmnopqrstuvwxyz0123"
    p = _scan(tmp_path, FULL + [(NOW - h * H, f"ERROR key: login with {key} refused: read timed out") for h in (9, 6, 3)])[0]
    assert key not in p.text and key not in problems.discord_text([p])
    assert p.outside and "carries on well" in problems.fix_text(p)


def test_claudia_answers_with_it(tmp_path):
    from claudia import commands
    from claudia.answers import gather_context
    from claudia_desktop import demo
    home = demo.build(tmp_path / "fleet")
    ctx = demo.Engine(home).ctx
    said = commands.handle_command("!problems", "1", ctx)
    assert said.startswith("**What keeps going wrong, last 7 days**") and "NineS:" in said and "Key:" in said
    assert "Nothing keeps going wrong in Zapp" in commands.handle_command("!problems zapp", "1", ctx)
    assert "No agent named" in commands.handle_command("!problems nobody", "1", ctx)
    text, source = gather_context("What errors does NineS have?", ctx)
    assert "WHAT KEEPS GOING WRONG" in text and "Key: 3 times" not in text and "the agents' logs" in source
