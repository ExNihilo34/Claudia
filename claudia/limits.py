"""Hard limits for Claudia's actions, enforced in code before any action path runs.

Limits covers:
- the STOP file kill switch;
- the freeze state;
- 2 Evolve jobs per agent per rolling week;
- 1 Evolve job in flight;
- the per-job cap and the weekly Evolve budget;
- the monthly top-up allowance (3.3.0) and the optional monthly build cap (3.3.0);
- the monthly model cap: chat, Scribe and Triage pause, the owner's controls keep working;
- the rule that Claudia's own deploys never share a window with another agent's.

Every check raises LimitError with a plain-language message. The model has no say in any of it.
A value of zero is a valid cap everywhere: it simply allows nothing.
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
DEFAULT_MONTHLY_TOPUP_ALLOWANCE = 10.0
SELF_NAME = "Claudia"
_EPS = 1e-9

# Actions that only read local files or stop things; they keep working while frozen or STOPped.
# 3.0.0: fleet/changes/builds only read. estop is not read-only, but it can only make a trading agent stop,
# so a freeze or a STOP file (which exist to prevent actions) must never block it.
READ_ONLY_ACTIONS = frozenset({"queue", "status", "why", "usage", "help", "chat", "doctor", "freeze",
                               "fleet", "changes", "problems", "today", "week", "month", "builds", "estop", "meeting", "backups", "find", "whatsnew"})
# Unfreezing must be possible while frozen, but never while a STOP file exists.
FROZEN_ALLOWED = READ_ONLY_ACTIONS | {"unfreeze", "backup", "note"}

# Actions that use Claudia's own model and therefore pause when the monthly model cap is reached.
MODEL_ACTIONS = frozenset({"chat", "scribe", "triage", "ask", "question"})
# The owner's controls that must keep working at the model cap (R16 and the failure handling list).
MODEL_CAP_EXEMPT = frozenset({"status", "freeze", "unfreeze", "rollback", "topup", "package", "approve",
                              "reject", "resume", "usage", "budgets", "spend", "help", "doctor", "fleet",
                              "changes", "problems", "today", "week", "month", "backups", "backup", "note", "find", "whatsnew", "builds", "estop", "queue", "why", "settings", "mode"})


class LimitError(Exception):
    """An action was refused by a hard limit. The message is meant for the owner."""


IN_A_MONTH = 5                    # so often the limit for 7 days can be used up in one month: from the 1st, 8th, 15th, 22nd and 29th on


def month_at_most(job: Any, week: Any, extra: Any, answers: Any, free: bool = False) -> list[tuple[str, float]]:
    """4.72.0: what the owner's limits allow in one calendar month at the very most: [(what, usd)]. free: Oracle writes her answers.
    Nobody spends this much; it is the number to be at ease with."""
    def usd(x: Any) -> float:
        return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) and x > 0 else 0.0
    return [("Builds, five times 7 days", usd(week) * IN_A_MONTH if not never_fits(job, week) else 0.0), ("Extra for builds that stopped", usd(extra)),
            ("Her own answers", 0.0 if free else usd(answers))]


def never_fits(job: Any, week: Any) -> bool:
    """True when no build can ever start, because one may cost more than 7 days allow, or nothing."""
    try:
        return not 0 < float(job) <= float(week) + _EPS
    except (TypeError, ValueError):
        return True


def wait_for_room(history: Any, agent: str, cap: float, budget: float, per_agent: int, now: datetime) -> tuple[datetime, str] | None:
    """4.61.0: (when a build of this agent fits into the last 7 days again, why it does not now); None when it fits, or never will.
    history: the rows of state.json's evolve_history. The limits themselves are kept by check_evolve."""
    from .fleet import parse_ts
    if per_agent <= 0:
        return None
    rows = []
    for e in history if isinstance(history, list) else []:
        ts = parse_ts(e.get("ts")) if isinstance(e, dict) else None
        if ts is None or ts < now - WEEK:
            continue
        cost = e.get("cost")
        cost = float(cost) if isinstance(cost, (int, float)) and math.isfinite(cost) and cost > 0 else 0.0
        rows.append((ts, cost, str(e.get("agent", "")).lower()))
    rows.sort()
    waits = []
    own = [r[0] for r in rows if r[2] == agent.lower()]
    if len(own) >= per_agent:
        waits.append((own[len(own) - per_agent] + WEEK, f"{agent} had {len(own)} build{'' if len(own) == 1 else 's'} in the last 7 days, and {per_agent} is the limit"))
    free = left = budget - sum(r[1] for r in rows)
    if left + _EPS < cap <= budget + _EPS:
        for ts, cost, _agent in rows:
            free += cost
            if cap <= free + _EPS:
                waits.append((ts + WEEK, f"a build may cost up to ${cap:.2f}, and ${max(0.0, left):.2f} of the ${budget:.2f} for 7 days is left"))
                break
    return max(waits) if waits else None


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _read(obj: Any, name: str, default: Any = None) -> Any:
    """Read a State attribute that may be a plain attribute, a property or a method."""
    value = getattr(obj, name, default)
    if callable(value):
        value = value()
    return value


def _non_negative_finite(name: str, value: Any) -> float:
    """A finite number of zero or more. Zero is a valid cap: it allows nothing."""
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number, not {value!r}")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a number, got {value!r}") from exc
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{name} must be a finite number of zero or more, got {value!r}")
    return number


def _whole(name: str, value: Any) -> int:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a whole number, got {value!r}")
    if isinstance(value, int):
        return int(value)
    try:
        as_float = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a whole number, got {value!r}") from exc
    if not math.isfinite(as_float) or as_float != int(as_float):
        raise ValueError(f"{name} must be a whole number, got {value!r}")
    return int(as_float)


def _non_negative_int(name: str, value: Any) -> int:
    number = _whole(name, value)
    if number < 0:
        raise ValueError(f"{name} must be zero or more, got {value!r}")
    return number


def _positive_int(name: str, value: Any) -> int:
    number = _whole(name, value)
    if number < 1:
        raise ValueError(f"{name} must be at least 1, got {value!r}")
    return number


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
        monthly_topup_allowance: float = DEFAULT_MONTHLY_TOPUP_ALLOWANCE,
        monthly_model_cap: float | None = None,
        spend: Any = None,
        self_name: str = SELF_NAME,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.state = state
        self.stop_file = Path(stop_file)
        self.per_job_cap = _non_negative_finite("per-job cap", per_job_cap)
        self.weekly_budget = _non_negative_finite("weekly Evolve budget", weekly_budget)
        self.per_agent_weekly = _non_negative_int("evolves per agent per week", per_agent_weekly)
        self.max_in_flight = _positive_int("jobs in flight", max_in_flight)
        self.monthly_topup_allowance = _non_negative_finite("monthly top-up allowance", monthly_topup_allowance)
        self.monthly_model_cap = (
            None if monthly_model_cap is None
            else _non_negative_finite("monthly model cap for builds", monthly_model_cap)
        )
        self.spend = spend
        if self.per_job_cap > self.weekly_budget:
            log.warning(
                "Per-job cap $%.2f is above the weekly budget $%.2f; the weekly budget wins.",
                self.per_job_cap,
                self.weekly_budget,
            )
        self.self_name = self_name
        self._clock = clock or _utcnow

    @classmethod
    def from_settings(
        cls,
        settings: Any,
        state: Any,
        clock: Callable[[], datetime] | None = None,
        spend: Any = None,
    ) -> "Limits":
        return cls(
            state,
            Path(settings.stop_file),
            per_job_cap=_first_attr(
                settings, ("per_job_cap", "job_cap_usd", "evolve_job_cap", "job_cap"), DEFAULT_PER_JOB_CAP
            ),
            weekly_budget=_first_attr(
                settings,
                ("weekly_budget", "weekly_evolve_budget_usd", "weekly_budget_usd", "evolve_weekly_budget",
                 "weekly_evolve_budget"),
                DEFAULT_WEEKLY_BUDGET,
            ),
            per_agent_weekly=_first_attr(
                settings, ("per_agent_weekly", "evolves_per_agent_per_week", "max_evolves_per_week"),
                DEFAULT_PER_AGENT_WEEKLY,
            ),
            monthly_topup_allowance=_first_attr(
                settings, ("monthly_topup_allowance", "monthly_topup_allowance_usd"),
                DEFAULT_MONTHLY_TOPUP_ALLOWANCE,
            ),
            monthly_model_cap=_first_attr(settings, ("monthly_model_cap",), None),
            spend=spend,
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

    def check_model_budget(self, action: str, ledger: Any) -> None:
        """At the monthly model cap, chat, Scribe and Triage pause; the owner's controls keep working."""
        name = (action or "").strip().lower()
        if name in MODEL_CAP_EXEMPT or name not in MODEL_ACTIONS or ledger is None:
            return
        try:
            reached = bool(_read(ledger, "cap_reached", False))
        except Exception as exc:  # an unreadable ledger must not let calls through
            log.warning("Model ledger unreadable (%s); pausing %s", exc.__class__.__name__, name)
            reached = True
        if reached:
            raise LimitError(
                f"The monthly model cap is reached, so {name} is paused. Status, freeze, rollback, "
                f"top-up, package, approve and resume still work."
            )

    # ------------------------------------------------------------------ weekly figures
    def week_start(self) -> datetime:
        return self.now() - WEEK

    def month_start(self) -> datetime:
        return self.now().replace(day=1, hour=0, minute=0, second=0, microsecond=0)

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

    # ------------------------------------------------------------------ monthly figures
    def topups_this_month(self) -> float:
        """Top-ups granted this calendar month (UTC). Raises LimitError when the book is unreadable."""
        if self.spend is None:
            return 0.0
        try:
            value = float(self.spend.topups_this_month())
        except Exception as exc:
            raise LimitError(
                f"Refused: I can't read this month's top-ups ({exc.__class__.__name__}), so I can't "
                f"check the allowance."
            ) from exc
        return value if math.isfinite(value) and value >= 0 else self.monthly_topup_allowance

    def topup_allowance_left(self) -> float:
        return max(0.0, self.monthly_topup_allowance - self.topups_this_month())

    def build_spend_this_month(self) -> float | None:
        """Build spend this month from the spend book, or None when there is no book."""
        if self.spend is None:
            return None
        try:
            totals = self.spend.by_mode(since=self.month_start())
            value = float(sum(float(v) for v in (totals or {}).values()))
        except Exception as exc:
            log.warning("Build spend book unreadable: %s", exc.__class__.__name__)
            return float("nan")
        return value

    def monthly_model_remaining(self) -> float | None:
        if self.monthly_model_cap is None:
            return None
        spent = self.build_spend_this_month()
        if spent is None:
            spent = 0.0
        if not math.isfinite(spent):
            return 0.0
        return max(0.0, self.monthly_model_cap - spent)

    # ------------------------------------------------------------------ checks
    def check_cap(self, cap_usd: Any) -> float:
        try:
            cap = _non_negative_finite("job cap", cap_usd)
        except ValueError as exc:
            raise LimitError(f"Refused: {exc}.") from exc
        if cap > self.per_job_cap + _EPS:
            raise LimitError(
                f"Refused: a job cap of ${cap:.2f} is above the per-job limit of ${self.per_job_cap:.2f}."
            )
        return cap

    def check_topup(self, original_cap: float, already: float, requested: float) -> float:
        """Allow a top-up only up to 2x the original cap and within this month's allowance."""
        from .escalation import EscalationError
        from .escalation import check_topup as _check_topup

        try:
            original = _non_negative_finite("original cap", original_cap)
            given = _non_negative_finite("top-up already granted", already)
            wanted = _non_negative_finite("top-up", requested)
        except ValueError as exc:
            raise LimitError(f"Refused: {exc}.") from exc
        left = self.topup_allowance_left()
        try:
            return float(_check_topup(original, given, wanted, left))
        except EscalationError as exc:
            raise LimitError(str(exc)) from exc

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

    def _check_monthly(self, cap: float) -> None:
        remaining = self.monthly_model_remaining()
        if remaining is None:
            return
        if cap > remaining + _EPS:
            raise LimitError(
                f"Refused: a ${cap:.2f} job would exceed this month's build cap "
                f"(${remaining:.2f} of ${self.monthly_model_cap:.2f} left)."
            )

    def waits(self, agent: str) -> tuple[datetime, str] | None:
        """4.61.0: until when, and why, an approved build of this agent has to wait for room in the last 7 days."""
        return wait_for_room(self.state.evolves_since(self.week_start()), agent, self.per_job_cap, self.weekly_budget, self.per_agent_weekly, self.now())

    def check_evolve(self, agent: str, cap_usd: float) -> None:
        """Raise LimitError unless a new Evolve job for agent with this cap is allowed now."""
        self.check_action("evolve")
        cap = self.check_cap(cap_usd)
        if cap <= 0:
            raise LimitError(
                "Refused: a job cap of $0.00 leaves nothing for the build. Give a cap above zero."
            )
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
        if cap > remaining + _EPS:
            raise LimitError(
                f"Refused: a ${cap:.2f} job would exceed this week's Evolve budget "
                f"(${remaining:.2f} of ${self.weekly_budget:.2f} left)."
            )
        self._check_monthly(cap)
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
            cap = job.get("cap")
            spent = float(cap) if cap is not None else self.per_job_cap
            log.warning("Job cost unknown for %s; counting the cap $%.2f", agent, spent)
        self.state.record_evolve(agent, spent, when=self.now(), key=str(job.get("key", "")))
        self.state.set_in_flight(None)
        self.state.save()
        log.info("Evolve job for %s finished, cost $%.2f", agent, spent)

    # ------------------------------------------------------------------ reporting
    def _spend_breakdown(self) -> tuple[dict | None, dict | None]:
        if self.spend is None:
            return None, None
        since = self.week_start()
        try:
            by_mode = {k: round(float(v), 4) for k, v in (self.spend.by_mode(since=since) or {}).items()}
            by_provider = {
                k: round(float(v), 4) for k, v in (self.spend.by_provider(since=since) or {}).items()
            }
        except Exception as exc:
            log.warning("Build spend book unreadable for the summary: %s", exc.__class__.__name__)
            return None, None
        return by_mode, by_provider

    def summary(self, agents: list[str] | None = None) -> dict:
        """Figures for !usage and !status, including spend per provider mode and per provider."""
        per_agent = {a: self.evolves_this_week(a) for a in (agents or [])}
        by_mode, by_provider = self._spend_breakdown()
        try:
            topups = round(self.topups_this_month(), 4)
        except LimitError:
            topups = None
        month_spend = self.build_spend_this_month()
        return {
            "weekly_budget": self.weekly_budget,
            "spent_this_week": round(self.spent_this_week(), 4),
            "remaining": round(self.remaining_budget(), 4),
            "per_job_cap": self.per_job_cap,
            "per_agent_limit": self.per_agent_weekly,
            "per_agent": per_agent,
            "spend_by_mode": by_mode,
            "spend_by_provider": by_provider,
            "monthly_topup_allowance": self.monthly_topup_allowance,
            "topups_this_month": topups,
            "monthly_model_cap": self.monthly_model_cap,
            "build_spend_this_month": (
                round(month_spend, 4) if month_spend is not None and math.isfinite(month_spend) else None
            ),
            "in_flight": self.in_flight(),
            "frozen": self.frozen(),
            "stopped": self.stopped(),
        }
