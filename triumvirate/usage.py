"""Spend tracking: per-run budget, per-model weekly caps, and the usage history file."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from triumvirate.providers.base import Usage

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


class BudgetExceeded(Exception):
    """The per-run (or per-conversation) USD budget would be exceeded."""


class WeeklyLimitExceeded(Exception):
    """A model's weekly USD cap would be exceeded."""


def week_start(now: datetime, reset_day: str = "monday") -> datetime:
    idx = DAYS.index(reset_day.lower()) if reset_day.lower() in DAYS else 0
    delta = (now.weekday() - idx) % 7
    start = (now - timedelta(days=delta)).replace(hour=0, minute=0, second=0, microsecond=0)
    return start


@dataclass
class UsageRecord:
    ts: str
    run_id: str
    stage: str
    role: str
    provider: str
    model: str
    usage: Usage
    cost_usd: float
    mock: bool = False
    truncated: bool = False   # the answer was cut off at the output cap (or came back empty)

    def to_json(self) -> str:
        d = {
            "ts": self.ts, "run_id": self.run_id, "stage": self.stage, "role": self.role,
            "provider": self.provider, "model": self.model, "cost_usd": round(self.cost_usd, 6),
            "mock": self.mock, "truncated": self.truncated, **self.usage.to_dict(),
        }
        return json.dumps(d)

    @classmethod
    def from_json(cls, line: str) -> "UsageRecord":
        d = json.loads(line)
        return cls(ts=d["ts"], run_id=d.get("run_id", ""), stage=d.get("stage", ""),
                   role=d.get("role", ""), provider=d.get("provider", ""), model=d["model"],
                   usage=Usage.from_dict(d), cost_usd=float(d.get("cost_usd", 0.0)),
                   mock=bool(d.get("mock", False)), truncated=bool(d.get("truncated", False)))


class UsageTracker:
    """Appends every model call to a JSONL history and enforces weekly caps per model.

    Parallel calls reserve their projected cost in memory until the actual cost is recorded, so
    several calls started together cannot each pass a check that only one of them should."""

    def __init__(self, history_file: Path, limits: dict[str, float], *, reset_day: str = "monday",
                 enforce: bool = True, clock=datetime.now):
        self.file = history_file
        self.limits = limits
        self.reset_day = reset_day
        self.enforce = enforce
        self._clock = clock
        self._lock = threading.Lock()
        self._reserved: dict[str, float] = {}
        self.file.parent.mkdir(parents=True, exist_ok=True)

    def records(self, since: datetime | None = None) -> list[UsageRecord]:
        if not self.file.exists():
            return []
        out = []
        for line in self.file.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rec = UsageRecord.from_json(line)
            except (json.JSONDecodeError, KeyError, ValueError):
                continue
            if since is None or datetime.fromisoformat(rec.ts) >= since:
                out.append(rec)
        return out

    def current_week_start(self) -> datetime:
        return week_start(self._clock(), self.reset_day)

    def week_spend(self) -> dict[str, float]:
        totals: dict[str, float] = {}
        for rec in self.records(self.current_week_start()):
            totals[rec.model] = totals.get(rec.model, 0.0) + rec.cost_usd
        return totals

    def remaining(self, model: str) -> float | None:
        limit = self.limits.get(model)
        if limit is None:
            return None
        return limit - self.week_spend().get(model, 0.0)

    def check(self, model: str, projected_usd: float) -> None:
        """Refuse a call that would take the model over its weekly cap; otherwise reserve the projection
        until `release` is called (the router does this when it records the actual cost)."""
        if not self.enforce:
            return
        limit = self.limits.get(model)
        if limit is None:
            return
        with self._lock:
            spent = self.week_spend().get(model, 0.0) + self._reserved.get(model, 0.0)
            if spent + projected_usd > limit:
                raise WeeklyLimitExceeded(
                    f"{model}: ${spent:.2f} spent (or in flight) this week of ${limit:.2f} weekly limit; "
                    f"this call could cost up to ${projected_usd:.2f}. Raise [weekly_limits_usd] in "
                    f"config/triumvirate.toml or wait until the week resets."
                )
            self._reserved[model] = self._reserved.get(model, 0.0) + projected_usd

    def release(self, model: str, projected_usd: float) -> None:
        with self._lock:
            self._reserved[model] = max(0.0, self._reserved.get(model, 0.0) - projected_usd)

    def record(self, rec: UsageRecord) -> None:
        with self._lock:
            with self.file.open("a", encoding="utf-8") as fh:
                fh.write(rec.to_json() + "\n")


class Budget:
    """Per-run USD guard. Thread-safe: a projected cost is reserved at check time and settled when the
    actual cost is known, so parallel calls cannot all slip under the cap together."""

    def __init__(self, limit_usd: float, label: str = "run"):
        self.limit = float(limit_usd)
        self.label = label
        self.spent = 0.0
        self.reserved = 0.0
        self._lock = threading.Lock()

    def check(self, projected_usd: float) -> None:
        """Raise if the call could exceed the budget; otherwise reserve the projection (see `add`)."""
        with self._lock:
            if self.spent + self.reserved + projected_usd > self.limit:
                raise BudgetExceeded(
                    f"The {self.label} budget is ${self.limit:.2f}; ${self.spent:.2f} is spent"
                    + (f" (plus ${self.reserved:.2f} in flight)" if self.reserved > 0.0005 else "")
                    + f" and the next call could cost up to ${projected_usd:.2f}."
                )
            self.reserved += projected_usd

    def add(self, usd_amount: float, *, reserved_usd: float = 0.0) -> None:
        with self._lock:
            self.spent += usd_amount
            self.reserved = max(0.0, self.reserved - reserved_usd)

    @property
    def remaining(self) -> float:
        return self.limit - self.spent
