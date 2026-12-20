"""R-SAFE-4: per-run and per-day action limits enforced in code (claudia/action_limits.py)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from claudia.action_limits import ActionLimitReached, ActionLimiter

DAY1 = datetime(2026, 12, 1, 9, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _limiter(path: Path, run: int, day: int, clock=None) -> ActionLimiter:
    return ActionLimiter(state_path=path, per_run_limit=run, per_day_limit=day, clock=clock or Clock(DAY1))


def test_limit_reached_is_a_runtime_error():
    assert issubclass(ActionLimitReached, RuntimeError)


def test_per_run_limit_stops_the_next_action(tmp_path):
    lim = _limiter(tmp_path / "limits.json", run=2, day=50)
    assert lim.record("build") == 1
    assert lim.record("build") == 2
    with pytest.raises(ActionLimitReached, match="limit"):
        lim.record("build")
    with pytest.raises(ActionLimitReached):
        lim.check("build")


def test_check_counts_nothing(tmp_path):
    lim = _limiter(tmp_path / "limits.json", run=5, day=5)
    lim.check("build")
    lim.check("build")
    assert lim.record("build") == 1


def test_a_refused_action_is_not_counted(tmp_path):
    clock = Clock(DAY1)
    path = tmp_path / "limits.json"
    lim = _limiter(path, run=1, day=5, clock=clock)
    lim.record("build")
    with pytest.raises(ActionLimitReached):
        lim.record("build")
    # a new run sees only the one action that actually happened today
    assert _limiter(path, run=5, day=5, clock=clock).record("build") == 2


@pytest.mark.parametrize("run, day", [(0, 10), (10, 0), (0, 0)])
def test_a_zero_limit_blocks_every_action(tmp_path, run, day):
    lim = _limiter(tmp_path / "limits.json", run=run, day=day)
    with pytest.raises(ActionLimitReached):
        lim.check("build")
    with pytest.raises(ActionLimitReached):
        lim.record("build")


def test_per_day_limit_persists_across_instances(tmp_path):
    clock = Clock(DAY1)
    path = tmp_path / "limits.json"
    first = _limiter(path, run=10, day=3, clock=clock)
    first.record("build")
    first.record("build")
    second = _limiter(path, run=10, day=3, clock=clock)
    assert second.record("build") == 3
    with pytest.raises(ActionLimitReached, match="limit"):
        second.record("build")
    assert path.is_file()


def test_per_run_count_starts_fresh_for_a_new_run(tmp_path):
    clock = Clock(DAY1)
    path = tmp_path / "limits.json"
    first = _limiter(path, run=1, day=10, clock=clock)
    first.record("build")
    with pytest.raises(ActionLimitReached):
        first.record("build")
    second = _limiter(path, run=1, day=10, clock=clock)
    assert second.record("build") == 2


def test_day_rollover_resets_the_daily_count(tmp_path):
    clock = Clock(DAY1)
    path = tmp_path / "limits.json"
    lim = _limiter(path, run=100, day=2, clock=clock)
    lim.record("build")
    lim.record("build")
    with pytest.raises(ActionLimitReached):
        lim.record("build")
    clock.now = DAY1 + timedelta(days=1)
    assert lim.record("build") == 1
    assert _limiter(path, run=100, day=2, clock=clock).record("build") == 2


def test_counts_are_a_plain_dict(tmp_path):
    lim = _limiter(tmp_path / "limits.json", run=3, day=3)
    lim.record("build")
    figures = lim.counts()
    assert isinstance(figures, dict) and figures
