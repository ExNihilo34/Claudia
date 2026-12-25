"""4.60.0: one damaged line or plan hides nothing else, and a cost that is no number never reaches a limit."""

import json
from datetime import datetime

import pytest

from triumvirate.ledger import Ledger
from triumvirate.usage import UsageRecord, UsageTracker, WeeklyLimitExceeded

NOW = datetime(2026, 12, 24, 12, 0)
GOOD = {"ts": "2026-12-23T10:00:00", "model": "m", "cost_usd": 0.4, "input_tokens": 10, "output_tokens": 5}
BAD = ["5", "null", "[1]", '"x"', "{", "\ufffd\ufffd", *(json.dumps({**GOOD, **d}) for d in (
    {"cost_usd": float("nan")}, {"cost_usd": float("inf")}, {"cost_usd": -50}, {"cost_usd": [1]}, {"cost_usd": None}, {"model": {"a": 1}}, {"model": ""}, {"ts": None},
    {"ts": "yesterday"}, {"input_tokens": None}, {"input_tokens": -1}, {"output_tokens": "x"}, {"output_tokens": float("inf")}, {"input_tokens": 10 ** 400}))]


@pytest.mark.parametrize("line", BAD)
def test_no_line_of_the_record(line):
    with pytest.raises(ValueError):
        UsageRecord.from_json(line)


def tracker(tmp_path, lines, limit=1.0):
    (tmp_path / "u.jsonl").write_text("\n".join(lines), encoding="utf-8")
    return UsageTracker(tmp_path / "u.jsonl", {"m": limit}, clock=lambda: NOW)


def test_the_limit_still_holds_beside_a_damaged_line(tmp_path):
    t = tracker(tmp_path, [json.dumps(GOOD), json.dumps({**GOOD, "cost_usd": float("nan")}), json.dumps({**GOOD, "ts": "2026-12-23T10:00:00+00:00"})])
    assert t.week_spend() == {"m": 0.8} and (t.read, t.lost) == (2, 1)
    t.check("m", 0.1)
    with pytest.raises(WeeklyLimitExceeded, match=r"\$0.90 spent"):
        t.check("m", 0.2)


def test_a_record_that_is_mostly_gone_stops_instead_of_counting_from_nothing(tmp_path):
    with pytest.raises(WeeklyLimitExceeded, match="cannot be read"):
        tracker(tmp_path, [json.dumps(GOOD), "x", "y", "z"]).check("m", 0.01)
    tracker(tmp_path, ["{\"ts\": \"2026-12-2"]).check("m", 0.01)                        # one line cut off by a crash is normal


def test_a_builds_record_and_the_list_of_plans_show_what_can_be_read(tmp_path):
    run = tmp_path / "run"
    run.mkdir()
    (run / "ledger.jsonl").write_text("\n".join([*BAD, json.dumps(GOOD)]), encoding="utf-8")
    (run / "events.jsonl").write_bytes(b'5\n{"event": "x"}\n\xff\xfe\nnull\n')
    assert Ledger(run).total_cost() == 0.4 and Ledger(run).events() == [{"event": "x"}]


def test_damaged_plans_do_not_hide_the_good_one(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from triumvirate.service import BuilderService
    d = tmp_path / "runs" / "specs"
    d.mkdir(parents=True)
    for i, text in enumerate(("5", "null", '{"spec": true}', '{"spec": {"name": 5, "requirements": 3, "side_effect_tier": "x"}, "attachments": [1]}', "\udcff")):
        (d / f"{i}.json").write_bytes(text.encode("utf-8", "surrogateescape"))
    (d / "9.json").write_text(json.dumps({"spec": {"name": "Rain", "version": "0.1.0", "requirements": [1, 2]}, "attachments": {"paths": ["a.txt"]}}), encoding="utf-8")
    svc = BuilderService.__new__(BuilderService)
    monkeypatch.setattr(svc, "_cfg", lambda: SimpleNamespace(runs_dir=tmp_path / "runs", app_root=tmp_path), raising=False)
    got = svc.specs()["specs"]
    assert [(s["name"], s["requirements"], s["attachments"]) for s in got] == [("Rain", 2, ["a.txt"]), ("5", 0, [])]
