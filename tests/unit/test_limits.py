"""R9, R-SAFE-4/5/6: hard limits enforced in code."""

from __future__ import annotations

from pathlib import Path

import pytest

from claudia.limits import LimitError, Limits
from claudia.proposals import utcnow
from claudia.state import State


def _limits(tmp_path: Path) -> tuple[Limits, State, Path]:
    state = State(tmp_path / "state.json")
    stop = tmp_path / "STOP"
    return Limits(state, stop, per_job_cap=8.0, weekly_budget=15.0), state, stop


def test_stop_file_halts_actions(tmp_path: Path) -> None:
    limits, _state, stop = _limits(tmp_path)
    limits.check_action("approve")
    stop.write_text("", encoding="utf-8")
    with pytest.raises(LimitError):
        limits.check_action("approve")
    with pytest.raises(LimitError):
        limits.check_evolve("Key", 5.0)


def test_freeze_halts_actions(tmp_path: Path) -> None:
    limits, state, _stop = _limits(tmp_path)
    state.set_frozen(True)
    with pytest.raises(LimitError):
        limits.check_evolve("Key", 5.0)
    state.set_frozen(False)
    limits.check_evolve("Key", 5.0)


def test_third_evolve_per_agent_refused(tmp_path: Path) -> None:
    limits, state, _stop = _limits(tmp_path)
    state.record_evolve("Key", 1.0, when=utcnow(), key="a")
    state.record_evolve("Key", 1.0, when=utcnow(), key="b")
    with pytest.raises(LimitError) as err:
        limits.check_evolve("Key", 2.0)
    assert str(err.value).strip()
    limits.check_evolve("NineS", 2.0)


def test_second_job_in_flight_refused(tmp_path: Path) -> None:
    limits, _state, _stop = _limits(tmp_path)
    limits.start_job("Key", "run-key-1", 5.0)
    with pytest.raises(LimitError):
        limits.check_evolve("NineS", 2.0)
    limits.finish_job("Key", 1.0)
    limits.check_evolve("NineS", 2.0)


def test_cap_over_weekly_budget_refused(tmp_path: Path) -> None:
    limits, state, _stop = _limits(tmp_path)
    state.record_evolve("Key", 10.0, when=utcnow(), key="x")
    with pytest.raises(LimitError):
        limits.check_evolve("NineS", 8.0)
    limits.check_evolve("NineS", 4.0)


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), -1.0, 0.0, 100.0])
def test_bad_caps_rejected(tmp_path: Path, bad: float) -> None:
    limits, _state, _stop = _limits(tmp_path)
    with pytest.raises(LimitError):
        limits.check_evolve("Key", bad)
