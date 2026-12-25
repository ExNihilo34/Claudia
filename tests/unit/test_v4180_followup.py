"""4.18.0: a change that was asked for because of a problem is followed up by counting that problem again."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from claudia import followup, measure, outages, problems, uptime

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
D = timedelta(days=1)


def write(folder, days, text="ERROR map: server 7 did not answer"):
    (folder / "logs").mkdir(parents=True, exist_ok=True)
    rows = [(d, text) for d in days] + [(d, "INFO all well") for d in range(0, 15)]
    (folder / "logs" / "a.log").write_text("".join(f"{(NOW - d * D).astimezone():%Y-%m-%d %H:%M:%S},000 {t}\n" for d, t in sorted(rows, reverse=True)))


def request(folder, now=NOW):
    return "Please: " + problems.fix_text(problems.scan([("Key", [folder])], now)[0])


def look(text, folder, deployed, now=NOW):
    return followup.look(text, "Key", [folder], folder / "logs", deployed, now)


def test_the_request_the_window_writes_is_understood(tmp_path):
    write(tmp_path, [1.1, 2.1, 3.1, 4.1])
    assert followup.subject(request(tmp_path)) == ("problem", outages.alike("map: server 7 did not answer"))
    fall = outages.Outage("Key", NOW - 2 * D, NOW - D, False)
    assert followup.subject(outages.fix_text([fall, fall])) == ("outage", "")
    assert followup.subject("Send shorter lists") is None and followup.subject(None) is None


def test_a_problem_that_stopped(tmp_path):
    days = [8.1, 8.3, 9.1, 9.3, 10.1, 11.1, 12.1, 13.1]
    write(tmp_path, days)
    o = look('Its log shows this problem 8 times: "map: server 3 did not answer". Find the cause and fix it.', tmp_path, NOW - 7 * D)
    assert (o.before, o.after, o.verdict) == (8, 0, "better")
    assert o.words() == "This problem came 8 times in the 7 days before the change and not once in the 7 days since. That is hardly chance: it stopped."


def test_a_day_later_nothing_is_claimed(tmp_path):
    write(tmp_path, [1.5, 2.5, 3.5, 4.5, 5.5])
    o = look(request(tmp_path), tmp_path, NOW - 1 * D)
    assert (o.after, o.verdict) == (0, "too early to say")


def test_worse_and_unclear(tmp_path):
    text = 'Its log shows this problem 3 times: "map: server 3 did not answer".'
    write(tmp_path, [8.1, 0.1, .5, 1.1, 1.5, 2.1, 2.5, 3.1, 4.1])
    o = look(text, tmp_path, NOW - 7 * D)
    assert o.verdict == "worse" and followup.result(o)["worse"] is False
    write(tmp_path, [8.1, 9.1, 10.1, 1.1])
    assert look(text, tmp_path, NOW - 7 * D).verdict == "no clear change"


def test_an_agent_that_was_off_has_not_been_cured(tmp_path):
    """Eight times before and never since, but it ran for only an hour since."""
    write(tmp_path, [7.1, 7.3, 8.1, 9.1, 10.1, 11.1, 12.1, 13.1])
    rows = [{"ts": (NOW - 20 * D).isoformat(), "agent": "Key", "is": "up"}, {"ts": (NOW - 7 * D + D / 24).isoformat(), "agent": "Key", "is": "rest"}]
    (tmp_path / "logs" / uptime.FILE).write_text("".join(json.dumps(r) + "\n" for r in rows))
    (tmp_path / "logs" / uptime.ALIVE).write_text(json.dumps({"ts": NOW.isoformat()}))
    assert look('Its log shows this problem: "map: server 3 did not answer".'.replace("problem:", "problem 8 times:"), tmp_path, NOW - 7 * D).verdict == "no clear change"


def test_a_log_that_does_not_reach_back_says_nothing(tmp_path):
    write(tmp_path, [1.1])
    assert look('shows this problem 3 times: "map: server 3 did not answer"', tmp_path, NOW - 30 * D, NOW - 29.5 * D) is None


def test_outages_are_counted_from_the_record(tmp_path):
    (tmp_path / "logs").mkdir()
    rows = [{"ts": (NOW - 20 * D).isoformat(), "agent": "Key", "is": "up"}]
    for d in (8, 9, 10, 11, 12, 13):
        rows += [{"ts": (NOW - d * D).isoformat(), "agent": "Key", "is": "down"}, {"ts": (NOW - d * D + D / 24).isoformat(), "agent": "Key", "is": "up"}]
    (tmp_path / "logs" / uptime.FILE).write_text("".join(json.dumps(r) + "\n" for r in sorted(rows, key=lambda r: r["ts"])))
    (tmp_path / "logs" / uptime.ALIVE).write_text(json.dumps({"ts": NOW.isoformat()}))
    o = look("It went down 6 times in the last 7 days. Find the cause", tmp_path, NOW - 7 * D)
    assert (o.before, o.after, o.verdict) == (6, 0, "better") and o.words().startswith("It went down 6 times")


@pytest.mark.parametrize("before, after, share", [(5, 0, .5), (0, 0, .5), (3, 3, .5), (400, 350, .5)])
def test_the_chance_is_exact(before, after, share):
    got = followup.chance(before, after, share)
    assert 0 <= got <= 1 and (before, after) != (5, 0) or got == 1 / 32


def test_the_newest_request_about_a_problem_is_found():
    ask = lambda i, at, agent="Key": {"id": i, "created_at": at, "target_agent": agent, "change": 'shows this problem 3 times: "map: 7 failed".'}  # noqa: E731
    got = followup.asked([ask("a", "2026-12-01"), ask("b", "2026-12-09"), ask("c", "2026-12-10", "Zapp"), {"id": "d"}], "Key", "map: 12 failed")
    assert got["id"] == "b" and followup.asked([], "Key", "x") is None


def test_the_seven_day_result_uses_the_count(tmp_path, monkeypatch):
    write(tmp_path, [8.1, 8.3, 9.1, 9.3, 10.1, 11.1, 12.1, 13.1])
    said, state = [], SimpleNamespace(record_graduation_event=lambda *a, **k: None)
    p = SimpleNamespace(id="P1", status="shipped", target_agent="Key", tier=1, metric="times this problem comes", history=[], early=None,
                        change='Its log shows this problem 8 times: "map: server 3 did not answer". Fix it.', set_status=lambda *a: None)
    entry = SimpleNamespace(name="Key", folder=tmp_path, current_folder=lambda: tmp_path, metric_sources={})
    ctx = SimpleNamespace(registry=SimpleNamespace(get=lambda _n: entry), state=state, settings=SimpleNamespace(base_dir=tmp_path),
                          messenger=SimpleNamespace(send=lambda _c, text, key=None: said.append(text)))
    monkeypatch.setattr(measure, "_deployed_at", lambda *_a: NOW - 7 * D)
    monkeypatch.setattr(measure.deployer, "find_deploy", lambda *_a: None)
    monkeypatch.setattr(measure.deployer, "_history_path", lambda *_a: tmp_path / "none.json")
    got = measure.measure(p, ctx, NOW)
    assert got["verdict"] == "better" and (got["before"], got["after"]) == (8, 0) and "not once in the 7 days since" in said[0]
