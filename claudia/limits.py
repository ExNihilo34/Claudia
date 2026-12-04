"""Hard limits for Claudia's actions, enforced in code before any action path runs.

Limits covers:
- the STOP file kill switch;
- the freeze state;
- 2 Evolve jobs per agent per rolling week;
- 1 Evolve job in flight;
- the per-job cap and the weekly Evolve budget;
- the rule that Claudia's own deploys never share a window with another agent's.

Every check raises LimitError with a plain-language message. The model has no say in any of it.
"""

from __future__ import annotations

import logging
import math
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

log = logging.getLogger(__name__)

WEEK = timedelta(days=7)
DEFAULT_PER_JOB_CAP = 8.0
DEFAULT_WEEKLY_BUDGET = 15.0
DEFAULT_PER_AGENT_WEEKLY = 2
DEFAULT_MAX_IN_FLIGHT = 1
SELF_NAME = "Claudia"

# Actions that only read local files or stop things; they keep working while frozen or STOPped.
# 3.0.0: fleet/changes/builds only read. estop is not read-only, but it can only make a trading agent stop,
# so a freeze or a STOP file (which exist to prevent actions) must never block it.
READ_ONLY_ACTIONS = frozenset({"queue", "status", "why", "usage", "help", "chat", "doctor", "freeze",
                               "fleet", "changes", "builds", "estop", "meeting"})
# Unfreezing must be possible while frozen, but never while a STOP file exists.
FROZEN_ALLOWED = READ_ONLY_ACTIONS | {"unfreeze"}


class LimitError(Exception):
    """An action was refused by a hard limit. The message is meant for the owner."""


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _read(obj: Any, name: str, default: Any = None) -> Any:
    """Read a State attribute that may be a plain attribute, a property or a method."""
    value = getattr(obj, name, default)
    if callable(value):
        value = value()
    return value


def _positive_finite(name: str, value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number, not {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number, got {value!r}") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"{name} must be a finite number above zero, got {value!r}")
    return number


def _positive_int(name: str, value: Any) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        try:
            as_float = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name} must be a whole number, got {value!r}") from exc
        if not math.isfinite(as_float) or as_float != int(as_float):
            raise ValueError(f"{name} must be a whole number, got {value!r}")
        value = int(as_float)
    if value < 1:
        raise ValueError(f"{name} must be at least 1, got {value!r}")
    return int(value)


def _first_attr(obj: Any, names: tuple[str, ...], default: Any) -> Any:
    for name in names:
        if obj is not None and hasattr(obj, name):
            value = getattr(obj, name)
            if value is not None:
                return value
    return default


class Limits:
    """Gatekeeper called first by every action path (commands, buttons, schedulers, CLI)."""

    def __init__(
        self,
        state: Any,
        stop_file: Path,
        *,
        per_job_cap: float = DEFAULT_PER_JOB_CAP,
        weekly_budget: float = DEFAULT_WEEKLY_BUDGET,
        per_agent_weekly: int = DEFAULT_PER_AGENT_WEEKLY,
        max_in_flight: int = DEFAULT_MAX_IN_FLIGHT,
        self_name: str = SELF_NAME,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.state = state
        self.stop_file = Path(stop_file)
        self.per_job_cap = _positive_finite("per-job cap", per_job_cap)
        self.weekly_budget = _positive_finite("weekly Evolve budget", weekly_budget)
        self.per_agent_weekly = _positive_int("evolves per agent per week", per_agent_weekly)
        self.max_in_flight = _positive_int("jobs in flight", max_in_flight)
        if self.per_job_cap > self.weekly_budget:
            log.warning(
                "Per-job cap $%.2f is above the weekly budget $%.2f; the weekly budget wins.",
                self.per_job_cap,
                self.weekly_budget,
            )
        self.self_name = self_name
        self._clock = clock or _utcnow

    @classmethod
    def from_settings(cls, settings: Any, state: Any, clock: Callable[[], datetime] | None = None) -> "Limits":
        return cls(
            state,
            Path(settings.stop_file),
            per_job_cap=_first_attr(
                settings, ("per_job_cap", "job_cap_usd", "evolve_job_cap", "job_cap"), DEFAULT_PER_JOB_CAP
            ),
            weekly_budget=_first_attr(
                settings,
                ("weekly_budget", "weekly_budget_usd", "evolve_weekly_budget", "weekly_evolve_budget"),
                DEFAULT_WEEKLY_BUDGET,
            ),
            per_agent_weekly=_first_attr(
                settings, ("per_agent_weekly", "evolves_per_agent_per_week", "max_evolves_per_week"),
                DEFAULT_PER_AGENT_WEEKLY,
            ),
            clock=clock,
        )

    # ------------------------------------------------------------------ basics
    def now(self) -> datetime:
        now = self._clock()
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)
        return now

    def stopped(self) -> bool:
        return self.stop_file.exists()

    def frozen(self) -> bool:
        return bool(_read(self.state, "frozen", False))

    def _is_self(self, agent: str) -> bool:
        return agent.strip().lower() == self.self_name.lower()

    def check_action(self, name: str) -> None:
        """Refuse any non-read-only action while a STOP file exists or Claudia is frozen."""
        action = (name or "").strip().lower()
        if self.stopped() and action not in READ_ONLY_ACTIONS:
            log.warning("Refused %s: STOP file present at %s", action, self.stop_file)
            raise LimitError(
                f"Stopped: a STOP file exists in my folder ({self.stop_file.name}). "
                f"Delete it to allow '{action}' again."
            )
        if self.frozen() and action not in FROZEN_ALLOWED:
            log.warning("Refused %s: frozen", action)
            raise LimitError(f"I'm frozen, so '{action}' is not allowed. Type !unfreeze to resume.")

    # ------------------------------------------------------------------ weekly figures
    def week_start(self) -> datetime:
        return self.now() - WEEK

    def evolves_this_week(self, agent: str | None = None) -> int:
        entries = self.state.evolves_since(self.week_start(), agent) if agent else self.state.evolves_since(
            self.week_start()
        )
        if agent is None:
            return len(entries)
        # Be case-insensitive about names even if State is not.
        wanted = agent.lower()
        return sum(1 for e in entries if str(e.get("agent", agent)).lower() == wanted)

    def spent_this_week(self) -> float:
        spent = float(self.state.spent_since(self.week_start()))
        return spent if math.isfinite(spent) else self.weekly_budget

    def remaining_budget(self) -> float:
        return max(0.0, self.weekly_budget - self.spent_this_week())

    def in_flight(self) -> dict | None:
        job = _read(self.state, "in_flight", None)
        return job or None

    def deploys_in_progress(self) -> list[str]:
        value = _read(self.state, "deploys_in_progress", [])
        return list(value or [])

    # ------------------------------------------------------------------ checks
    def check_cap(self, cap_usd: Any) -> float:
        try:
            cap = _positive_finite("job cap", cap_usd)
        except ValueError as exc:
            raise LimitError(f"Refused: {exc}.") from exc
        if cap > self.per_job_cap + 1e-9:
            raise LimitError(
                f"Refused: a job cap of ${cap:.2f} is above the per-job limit of ${self.per_job_cap:.2f}."
            )
        return cap

    def _check_window(self, agent: str) -> None:
        others = [a for a in self.deploys_in_progress() if a.lower() != agent.lower()]
        if self._is_self(agent) and others:
            raise LimitError(
                f"Refused: I don't change myself while another deploy is running ({', '.join(others)})."
            )
        if not self._is_self(agent) and any(self._is_self(a) for a in others):
            raise LimitError(
                f"Refused: my own deploy is in progress; {agent} has to wait until it finishes."
            )

    def _check_blocked(self, agent: str) -> None:
        is_blocked = getattr(self.state, "is_blocked", None)
        if callable(is_blocked) and is_blocked(agent):
            raise LimitError(
                f"Refused: {agent} is on hold after a failed rollback. Check it yourself, then tell me "
                f"to continue."
            )

    def check_evolve(self, agent: str, cap_usd: float) -> None:
        """Raise LimitError unless a new Evolve job for agent with this cap is allowed now."""
        self.check_action("evolve")
        cap = self.check_cap(cap_usd)
        self._check_blocked(agent)
        job = self.in_flight()
        if job:
            raise LimitError(
                f"Refused: an Evolve job is already running ({job.get('agent', '?')}, "
                f"{job.get('key', 'no id')}). Only one at a time."
            )
        count = self.evolves_this_week(agent)
        if count >= self.per_agent_weekly:
            raise LimitError(
                f"Refused: {agent} already had {count} Evolve jobs in the last 7 days "
                f"(limit {self.per_agent_weekly})."
            )
        remaining = self.remaining_budget()
        if cap > remaining + 1e-9:
            raise LimitError(
                f"Refused: a ${cap:.2f} job would exceed this week's Evolve budget "
                f"(${remaining:.2f} of ${self.weekly_budget:.2f} left)."
            )
        self._check_window(agent)

    def check_deploy(self, agent: str) -> None:
        """Gate for a deploy or a manual rollback/restart of one agent."""
        self.check_action("deploy")
        self._check_blocked(agent)
        self._check_window(agent)

    # ------------------------------------------------------------------ job bookkeeping
    def start_job(self, agent: str, run_key: str, cap_usd: float | None = None) -> None:
        """Mark a job in flight. The run_key de-duplicates: the same job never starts twice."""
        job = self.in_flight()
        if job:
            if job.get("key") == run_key:
                raise LimitError(f"Refused: job {run_key} is already running.")
            raise LimitError(f"Refused: another Evolve job is already running ({job.get('agent', '?')}).")
        record = {"agent": agent, "key": run_key, "started": self.now().isoformat()}
        if cap_usd is not None:
            record["cap"] = self.check_cap(cap_usd)
        self.state.set_in_flight(record)
        self.state.save()
        log.info("Evolve job %s for %s started", run_key, agent)

    def finish_job(self, agent: str, cost: float) -> None:
        """Record the job (counted against the weekly limits even if it failed) and clear in-flight."""
        job = self.in_flight() or {}
        try:
            spent = float(cost)
        except (TypeError, ValueError):
            spent = float("nan")
        if not math.isfinite(spent) or spent < 0:
            # Unknown cost: count the whole cap, conservatively.
            spent = float(job.get("cap", self.per_job_cap))
            log.warning("Job cost unknown for %s; counting the cap $%.2f", agent, spent)
        self.state.record_evolve(agent, spent, when=self.now(), key=str(job.get("key", "")))
        self.state.set_in_flight(None)
        self.state.save()
        log.info("Evolve job for %s finished, cost $%.2f", agent, spent)

    def summary(self, agents: list[str] | None = None) -> dict:
        """Figures for !usage and !status."""
        per_agent = {a: self.evolves_this_week(a) for a in (agents or [])}
        return {
            "weekly_budget": self.weekly_budget,
            "spent_this_week": round(self.spent_this_week(), 4),
            "remaining": round(self.remaining_budget(), 4),
            "per_job_cap": self.per_job_cap,
            "per_agent_limit": self.per_agent_weekly,
            "per_agent": per_agent,
            "in_flight": self.in_flight(),
            "frozen": self.frozen(),
            "stopped": self.stopped(),
        }
