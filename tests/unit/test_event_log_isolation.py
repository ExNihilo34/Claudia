"""Regression for N1: test runs must never append to the tracked evolve/log.jsonl."""
from __future__ import annotations

from pathlib import Path

from claudia import logjson

REPO_ROOT = Path(__file__).resolve().parents[2]


def test_default_event_log_is_outside_the_repository() -> None:
    path = Path(logjson.log_path()).resolve()
    assert not path.is_relative_to(REPO_ROOT)


def test_log_event_does_not_touch_the_tracked_log() -> None:
    tracked = REPO_ROOT / "evolve" / "log.jsonl"
    before = tracked.read_bytes() if tracked.exists() else None
    logjson.log_event("isolation_probe", note="test")
    after = tracked.read_bytes() if tracked.exists() else None
    assert before == after
    written = Path(logjson.log_path())
    assert written.exists()
    assert "isolation_probe" in written.read_text(encoding="utf-8")
