"""4.12.0: what the builder's money bought."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta

from claudia import builds
from claudia_desktop.pages.spending import pace

NOW = datetime(2026, 12, 20, 12, 0)
PRICE = '[pricing."m"]\ninput = 4.0\noutput = 20.0\ncached_input = 0.4\ncache_write = 5.0\n'


def _home(tmp_path, rows):
    (tmp_path / "config").mkdir()
    (tmp_path / "memory").mkdir()
    (tmp_path / "config" / "triumvirate.toml").write_text(PRICE)
    (tmp_path / "memory" / "usage.jsonl").write_text("\n".join(x if isinstance(x, str) else json.dumps(x) for x in rows) + "\n")
    return tmp_path


def _row(run, stage, cost, ago=1, **k):
    return {"ts": (NOW - timedelta(days=ago)).isoformat(), "run_id": run, "stage": stage, "model": "m", "cost_usd": cost, **k}


RUNS = [{"run_id": "a", "status": "done"}, {"run_id": "b", "status": "done"}, {"run_id": "c", "status": "escalated"}, {"run_id": "d", "status": "running"}]


def test_finished_unfinished_and_the_rest_add_up(tmp_path):
    home = _home(tmp_path, [_row("a", "build", 2.0), _row("a", "review", 1.0), _row("b", "build", 1.0), _row("c", "verify", 1.5), _row("d", "build", .25),
                            _row("talk", "conversation", .25), _row("a", "build", 99.0, ago=120), "not json", {"ts": "x"}, _row("a", "build", 50.0, mock=True)])
    w = builds.worth(home, RUNS, now=NOW)
    assert (w["finished"], w["finished_usd"], w["unfinished"], w["unfinished_usd"], w["total"]) == (2, 4.0, 1, 1.5, 6.0)
    assert w["steps"][0] == ("Writing the code", 3.25) and abs(sum(v for _, v in w["steps"]) - w["total"]) < 1e-9
    said = builds.worth_words(w)
    assert "2 finished versions for $4.00, about $2.00 each." in said
    assert "$1.50 went into a build that is not finished." in said and "$0.50 went into conversations" in said


def test_savings_and_losses(tmp_path):
    home = _home(tmp_path, [_row("a", "build", 1.0, cached_input_tokens=1_000_000), _row("a", "build", .4, truncated=True),
                            _row("a", "build", 0, cached_input_tokens=1_000_000), _row("a", "build", .1, cached_input_tokens=5, model="unknown")])
    w = builds.worth(home, RUNS, now=NOW)
    assert round(w["saved_usd"], 6) == 3.6, "a call on the owner's own plan costs nothing, so it saves nothing"
    assert w["cut_usd"] == .4


def test_nothing_spent_says_nothing(tmp_path):
    w = builds.worth(_home(tmp_path, []), RUNS, now=NOW)
    assert w["total"] == 0 and builds.worth_words(w) == "" and builds.worth_words({}) == ""


def test_the_record_is_read_again_when_it_changes(tmp_path):
    home = _home(tmp_path, [_row("a", "build", 1.0)])
    assert builds.worth(home, RUNS, now=NOW)["total"] == 1.0
    with (home / "memory" / "usage.jsonl").open("a") as fh:
        fh.write(json.dumps(_row("a", "build", 1.0)) + "\n")
    assert builds.worth(home, RUNS, now=NOW)["total"] == 2.0


def test_the_month_is_not_guessed_too_early():
    assert pace(1.0, 10.0, date(2026, 12, 3)) == "" and pace(1.0, 10.0, date(2026, 12, 31)) == "" and pace(0, 10.0, date(2026, 12, 9)) == ""
    assert pace(1.0, 10.0, date(2026, 12, 10)) == "At this pace about $3.10 by December 31."
    assert pace(9.0, 10.0, date(2028, 2, 10)).endswith("by February 29, more than the limit.")
