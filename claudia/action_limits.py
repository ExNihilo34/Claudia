"""Per-run and per-day action limits (R-SAFE-4), enforced in code outside the model's control.

Counts are kept per action name: per run in memory, per UTC day in a small JSON state file
written atomically. A limit of 0 is valid and blocks that action entirely.
"""

from __future__ import annotations

import json
import logging
import math
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import files

log = logging.getLogger("claudia.action_limits")


class ActionLimitReached(RuntimeError):
    """An action would exceed its per-run or per-day limit; the agent must stop that action."""


def _validate_limit(name: str, value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a whole number of 0 or more, not {value!r}")
    if isinstance(value, float):
        if not math.isfinite(value) or value != int(value):
            raise ValueError(f"{name} must be a whole number of 0 or more, not {value!r}")
        value = int(value)
    if not isinstance(value, int):
        try:
            value = int(str(value).strip())
        except ValueError as exc:
            raise ValueError(f"{name} must be a whole number of 0 or more, not {value!r}") from exc
    if value < 0:
        raise ValueError(f"{name} must be 0 or more, not {value}")
    return value


class ActionLimiter:
    def __init__(
        self,
        state_path: Path,
        per_run_limit: int,
        per_day_limit: int,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.state_path = Path(state_path)
        self.per_run_limit = _validate_limit("per_run_limit", per_run_limit)
        self.per_day_limit = _validate_limit("per_day_limit", per_day_limit)
        self._clock = clock if clock is not None else (lambda: datetime.now(timezone.utc))
        self._run_counts: dict[str, int] = {}
        self._lock = threading.Lock()

    # ----- persistence -------------------------------------------------------------------------
    def _today(self) -> str:
        now = self._clock()
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        return now.astimezone(timezone.utc).date().isoformat()

    def _load_day(self, today: str) -> dict[str, int]:
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as exc:
            log.warning("Action-limit state %s unreadable (%s); starting today's count at zero.",
                        self.state_path.name, exc.__class__.__name__)
            return {}
        if not isinstance(raw, dict) or raw.get("day") != today:
            return {}
        counts = raw.get("counts")
        if not isinstance(counts, dict):
            return {}
        clean: dict[str, int] = {}
        for key, value in counts.items():
            if isinstance(key, str) and isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                clean[key] = value
        return clean

    def _save_day(self, today: str, counts: dict[str, int]) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_name(self.state_path.name + ".tmp")
        tmp.write_text(json.dumps({"day": today, "counts": counts}, indent=2, sort_keys=True), encoding="utf-8")
        files.swap(tmp, self.state_path)

    # ----- checks ------------------------------------------------------------------------------
    def _refusal(self, action: str, run_count: int, day_count: int) -> str | None:
        if run_count + 1 > self.per_run_limit:
            return (f"per-run limit reached for '{action}': {run_count} of {self.per_run_limit} "
                    "already used in this run; stopping.")
        if day_count + 1 > self.per_day_limit:
            return (f"per-day limit reached for '{action}': {day_count} of {self.per_day_limit} "
                    "already used today (UTC); stopping.")
        return None

    def check(self, action: str) -> None:
        """Raise ActionLimitReached if one more `action` would exceed a limit. Counts nothing."""
        with self._lock:
            today = self._today()
            day = self._load_day(today)
            reason = self._refusal(action, self._run_counts.get(action, 0), day.get(action, 0))
        if reason is not None:
            log.warning("Action refused: %s", reason)
            raise ActionLimitReached(reason)

    def record(self, action: str) -> int:
        """Count one `action` after checking both limits. Returns today's count for it.

        Raises ActionLimitReached (a RuntimeError) and counts nothing when a limit would be exceeded.
        """
        if not isinstance(action, str) or not action.strip():
            raise ValueError("action name must be a non-empty string")
        with self._lock:
            today = self._today()
            day = self._load_day(today)
            run_count = self._run_counts.get(action, 0)
            day_count = day.get(action, 0)
            reason = self._refusal(action, run_count, day_count)
            if reason is not None:
                log.warning("Action refused: %s", reason)
                raise ActionLimitReached(reason)
            day[action] = day_count + 1
            self._save_day(today, day)
            self._run_counts[action] = run_count + 1
            return day[action]

    def counts(self) -> dict:
        """Current figures for status displays."""
        with self._lock:
            today = self._today()
            return {
                "day": today,
                "run": dict(self._run_counts),
                "today": self._load_day(today),
                "per_run_limit": self.per_run_limit,
                "per_day_limit": self.per_day_limit,
            }
