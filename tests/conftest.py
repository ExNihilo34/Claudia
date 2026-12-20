"""Shared test setup: keep test runs out of Claudia's real audit log (evolve/log.jsonl).

Any event-log path that would land inside this repository is redirected to a per-test
temporary file. Tests that point the log at their own temporary home are left alone.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from claudia import logjson

REPO_ROOT = Path(__file__).resolve().parents[1]


def _inside_repo(path: Path) -> bool:
    try:
        return Path(path).resolve().is_relative_to(REPO_ROOT)
    except (OSError, ValueError):
        return True  # unsure -> never risk writing into the tracked log


@pytest.fixture(autouse=True)
def _isolated_event_log(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch):
    original = logjson.log_path
    fallback = tmp_path_factory.mktemp("eventlog") / "log.jsonl"

    def guarded() -> Path:
        path = original()
        return fallback if _inside_repo(path) else path

    monkeypatch.setattr(logjson, "log_path", guarded)
    yield
