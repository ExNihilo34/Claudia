from datetime import date, datetime

import pytest

from triumvirate.pricing import PriceBook, usd
from triumvirate.providers.base import Usage
from triumvirate.usage import Budget, BudgetExceeded, UsageRecord, UsageTracker, WeeklyLimitExceeded, week_start

TABLE = {
    "m1": {"input": 4.0, "output": 20.0, "cached_input": 0.2, "cache_write": 5.0,
           "schedule": [{"until": "2026-11-30", "input": 2.0, "output": 10.0, "cached_input": 0.1}]},
}


def test_price_schedule_and_cost():
    before = PriceBook(TABLE, today=date(2026, 11, 30))
    after = PriceBook(TABLE, today=date(2026, 12, 1))
    assert before.price("m1").input == 2.0 and after.price("m1").input == 4.0
    u = Usage(input_tokens=1_000_000, output_tokens=500_000, cached_input_tokens=1_000_000, cache_write_tokens=0)
    assert after.cost("m1", u) == pytest.approx(4.0 + 10.0 + 0.2)
    with pytest.raises(KeyError):
        after.price("unknown")


def test_usd_formatting():
    assert usd(12.345) == "$12.35"
    assert usd(0.0042) == "$0.0042"
    assert usd(0.00001) == "<$0.0001"
    assert usd(0) == "$0.00"


def test_week_start():
    wed = datetime(2026, 10, 21, 15, 30)
    assert week_start(wed, "monday") == datetime(2026, 10, 19)
    assert week_start(wed, "sunday") == datetime(2026, 10, 18)


def _rec(ts: str, model: str, cost: float) -> UsageRecord:
    return UsageRecord(ts=ts, run_id="r", stage="s", role="x", provider="p", model=model, usage=Usage(1, 1),
                       cost_usd=cost)


def test_weekly_tracker_window_and_limits(tmp_path):
    clock = lambda: datetime(2026, 10, 25, 12, 0)  # noqa: E731 - Sunday
    t = UsageTracker(tmp_path / "u.jsonl", {"m1": 5.0}, clock=clock)
    t.record(_rec("2026-10-18T10:00:00", "m1", 100.0))  # previous week
    t.record(_rec("2026-10-20T10:00:00", "m1", 3.0))
    t.record(_rec("2026-10-24T10:00:00", "m2", 1.0))
    assert t.week_spend() == {"m1": 3.0, "m2": 1.0}
    assert t.remaining("m1") == 2.0 and t.remaining("m2") is None
    t.check("m1", 1.9)
    with pytest.raises(WeeklyLimitExceeded):
        t.check("m1", 2.5)
    t.enforce = False
    t.check("m1", 50)


def test_budget():
    b = Budget(1.0)
    b.add(0.6)
    b.check(0.3)
    with pytest.raises(BudgetExceeded):
        b.check(0.5)
    assert b.remaining == pytest.approx(0.4)
