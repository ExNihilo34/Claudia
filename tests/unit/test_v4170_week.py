"""4.17.0: the week in one page, counted from what is on the disk."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

from claudia import commands, problems, uptime, week
from claudia.changes import Change

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)


def iso(days: float) -> str:
    return (NOW - timedelta(days=days)).isoformat()


def record(home, rows):
    (home / "logs").mkdir(parents=True, exist_ok=True)
    (home / "logs" / uptime.FILE).write_text("".join(json.dumps(r) + "\n" for r in rows))
    (home / "logs" / uptime.ALIVE).write_text(json.dumps({"ts": NOW.isoformat()}))


def log(folder, rows):
    (folder / "logs").mkdir(parents=True, exist_ok=True)
    (folder / "logs" / "a.log").write_text("".join(f"{NOW - timedelta(days=d):%Y-%m-%d %H:%M:%S},000 {text}\n" for d, text in sorted(rows, reverse=True)))


def test_the_sentence_that_matters_comes_first(tmp_path):
    record(tmp_path, [{"ts": iso(20), "agent": a, "is": "up"} for a in ("Key", "NineS")]
           + [{"ts": iso(3), "agent": "NineS", "is": "down"}, {"ts": iso(2), "agent": "NineS", "is": "up"}])
    w = week.look([("Key", []), ("NineS", []), ("Claudia", [])], tmp_path, [], NOW)
    assert w.headline() == "NineS was down for 24 h; the others ran all the time they should." and w.tone() == "bad"
    assert [r.name for r in w.ran] == ["Key", "NineS"]
    nines = w.ran[1]
    assert round(nines.share, 1) == 85.7 and nines.before == 100 and "down from 100%" in week.share_words(nines)
    old = week.look([("Key", []), ("NineS", [])], tmp_path, [], NOW, back=1)
    assert old.headline() == "Every agent ran all the time it should." and old.dates() == "December 6 to 13"


def test_without_a_record_nothing_is_claimed(tmp_path):
    w = week.look([("Key", [])], tmp_path, [], NOW, back=99)
    assert w.back == week.BACK and w.headline().startswith("Nobody kept a record") and w.share() is None
    assert "On when it should be" not in w.text() and w.rest() == "No new versions."


def test_a_short_record_says_so(tmp_path):
    record(tmp_path, [{"ts": iso(2), "agent": "Key", "is": "up"}])
    assert week.look([("Key", [])], tmp_path, [], NOW).rest().endswith("Claudia was looking for 2 days of the week.")


def test_one_line_a_version_and_a_step_back_is_named(tmp_path):
    record(tmp_path, [{"ts": iso(20), "agent": "Key", "version": "1.0.0"}, {"ts": iso(4), "agent": "Key", "version": "1.1.0"},
                      {"ts": iso(1), "agent": "Key", "version": "1.0.0"}])
    at = lambda d: NOW - timedelta(days=d)  # noqa: E731
    found = [Change(at(4), "Key", "deploy", "switched on by Claudia (1.0.0 -> 1.1.0)", version="1.1.0"), Change(at(4), "Key", "release", "shorter lists", version="1.1.0"),
             Change(at(2), "Zapp", "release", "a try", version="7.0.0", status="built, not switched on"), Change(at(9), "Zapp", "release", "old", version="6.0.0")]
    w = week.look([("Key", []), ("Zapp", [])], tmp_path, found, NOW)
    assert [(x.agent, x.text, x.tone) for x in w.new] == [("Key", "1.0.0, went back from 1.1.0", "warn"), ("Zapp", "7.0.0, a try (built, not switched on)", "muted"),
                                                          ("Key", "1.1.0, shorter lists", "good")]
    assert (w.versions, w.versions_before) == (1, 1)


def test_a_problem_that_stopped_is_good_news_only_while_the_agent_still_writes(tmp_path):
    bad = [(d, "ERROR map: no answer") for d in (8, 9, 10, 11)]
    log(tmp_path / "A", bad + [(d, "INFO all well") for d in range(0, 14)])
    log(tmp_path / "B", bad)
    w = week.look([("A", [tmp_path / "A"]), ("B", [tmp_path / "B"])], tmp_path, [], NOW)
    assert (w.gone, w.keeps) == (1, 0) and w.trouble[0].agent == "A" and w.trouble[0].text.startswith("gone, it came 4 times")
    assert problems.scan([("A", [tmp_path / "A"])], NOW) == []           # the list of what keeps going wrong is as it was
    old = week.look([("A", [tmp_path / "A"])], tmp_path, [], NOW, back=1)
    assert (old.gone, old.keeps) == (0, 1)


def test_results_and_money(tmp_path):
    q = tmp_path / "proposals" / "queue"
    q.mkdir(parents=True)
    (q / "P1.json").write_text(json.dumps({"id": "P1", "target_agent": "Key", "change": "faster lists", "metric": "reply_seconds",
                                           "measurement": {"verdict": "better", "measured_at": iso(1), "before": 7, "after": 5}}))
    (q / "P2.json").write_text(json.dumps({"id": "P2", "measurement": {"verdict": ["x"], "measured_at": iso(1)}}))
    (q / "P3.json").write_text("{broken")
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "usage.jsonl").write_text("\n".join([json.dumps({"ts": iso(1), "cost": .5}), "nonsense", json.dumps([1]), json.dumps({"ts": iso(8), "cost": .25}),
                                                              json.dumps({"ts": iso(1), "cost": "NaN"})]))
    (tmp_path / "memory").mkdir()
    (tmp_path / "memory" / "usage.jsonl").write_text(json.dumps({"ts": iso(2), "cost_usd": 2, "run_id": "r"}) + "\n")
    w = week.look([], tmp_path, [], NOW)
    assert (w.usd, w.usd_before, w.built_usd) == (2.5, .25, 2)
    assert [(x.tone, x.text) for x in w.new] == [("good", "faster lists (better: reply seconds was typically 7, now 5)")]
    assert "Spent: $2.50, $2.00 of it on builds (the week before: $0.25)" in w.text()


def test_the_text_fits_a_discord_message(tmp_path):
    w = week.Week(NOW - week.WEEK, NOW, new=[week.Line("good", "A" * 50, "x" * 400)] * 20, trouble=[week.Line("bad", "B", "y" * 400)] * 20)
    assert len(w.text()) <= 1900


def test_the_command_reads_only_and_explains_itself(tmp_path):
    from types import SimpleNamespace
    from claudia import limits
    assert "week" in limits.READ_ONLY_ACTIONS and "!week" in commands.HELP
    ctx = SimpleNamespace(limits=SimpleNamespace(check_action=lambda name: None))
    assert commands._cmd_week(ctx, "next").startswith("Usage")
