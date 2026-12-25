"""Usage ledger: the only path from Claudia's code to a model.

Every call is checked against the monthly cap before it is made (worst-case cost estimate) and
recorded afterwards in logs/usage.jsonl.
"""

from __future__ import annotations

import json
import logging
import math
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from claudia import files
from claudia.config import DEFAULT_MODEL
from claudia.logjson import log_model_call

log = logging.getLogger(__name__)

DEFAULT_MONTHLY_CAP = 10.0
# Claude Haiku list prices in USD per million tokens (input, output); overridable from config.
DEFAULT_INPUT_PRICE = 1.0
DEFAULT_OUTPUT_PRICE = 5.0
MAX_TOKENS_LIMIT = 4000
SELF_BUILD_ID = "claudia"
STAGES = ("chat", "scribe", "triage")
_STAGE_BY_MODULE = {"claudia.scribe": "scribe", "claudia.triage": "triage"}


def _caller_stage(max_depth: int = 8) -> str:
    """Which of Claudia's own jobs made the call: scribe, triage, else chat."""
    try:
        frame = sys._getframe(2)
    except (ValueError, AttributeError):  # pragma: no cover - interpreter without frames
        return "chat"
    depth = 0
    while frame is not None and depth < max_depth:
        module = str(frame.f_globals.get("__name__", ""))
        stage = _STAGE_BY_MODULE.get(module)
        if stage:
            return stage
        frame = frame.f_back
        depth += 1
    return "chat"


class CapReached(Exception):
    """The monthly model cap is reached (or this call would cross it)."""


def _finite_nonneg(name: str, value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name} must be a number")
    number = float(value)
    if not math.isfinite(number) or number < 0:
        raise ValueError(f"{name} must be a finite number >= 0, got {value!r}")
    return number


class UsageLedger:
    def __init__(
        self,
        path: Path,
        adapter: Any,
        *,
        monthly_cap: float = DEFAULT_MONTHLY_CAP,
        model: str = DEFAULT_MODEL,
        input_price_per_mtok: float = DEFAULT_INPUT_PRICE,
        output_price_per_mtok: float = DEFAULT_OUTPUT_PRICE,
        guard: Any = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.path = Path(path)
        self.adapter = adapter
        cap = _finite_nonneg("monthly model cap", monthly_cap)
        if cap <= 0:
            raise ValueError("monthly model cap must be above zero")
        self.monthly_cap = cap
        self.model = model
        self.input_price = _finite_nonneg("input price", input_price_per_mtok)
        self.output_price = _finite_nonneg("output price", output_price_per_mtok)
        self.guard = guard
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()
        self._last = threading.local()
        self._unreadable = False                  # the last look at the record failed: then nothing paid is asked
        self._owed: list[tuple[str, float]] = []  # calls that could not be written down yet: (line, cost)

    # ------------------------------------------------------------------ reading
    def _now(self) -> datetime:
        now = self._clock()
        return now if now.tzinfo else now.replace(tzinfo=timezone.utc)

    def entries(self) -> list[dict]:
        """All recorded calls. 3.2.0-public.2: re-read only when the file's size or modified time changed."""
        try:
            st = self.path.stat()
        except FileNotFoundError:
            self._unreadable = False
            return []
        except OSError as exc:
            self._unreadable = True
            log.error("Could not look at the usage record %s: %s", self.path, exc)
            return []
        stamp = (st.st_mtime_ns, st.st_size)
        cached = getattr(self, "_entries_cache", None)
        if cached is not None and cached[0] == stamp:
            return list(cached[1])
        out = self._read_entries()
        if not self._unreadable:
            self._entries_cache = (stamp, out)
        return list(out)

    def _read_entries(self) -> list[dict]:
        out: list[dict] = []
        try:
            text = files.read(self.path, errors="replace")          # waits a moment for a locked file
        except OSError as exc:
            self._unreadable = True
            log.error("Could not read usage ledger %s: %s", self.path, exc)
            return out
        self._unreadable = False
        for line in text.splitlines():
            try:
                item = json.loads(line) if line.strip() else None
            except ValueError:
                continue
            if isinstance(item, dict):
                out.append(item)
        return out

    def spent_this_month(self) -> float:
        now = self._now()
        month = f"{now.year:04d}-{now.month:02d}"
        total = 0.0
        for item in self.entries():
            ts = str(item.get("ts", ""))
            if not ts.startswith(month):
                continue
            try:
                cost = float(item.get("cost", 0.0))
            except (TypeError, ValueError):
                continue
            if math.isfinite(cost) and cost > 0:
                total += cost
        return total + sum(cost for _, cost in self._owed)

    def remaining(self) -> float:
        left = max(0.0, self.monthly_cap - self.spent_this_month())
        return 0.0 if self._unreadable else left

    def cap_reached(self) -> bool:
        """Also when the record cannot be read: not knowing what was spent is no reason to spend."""
        return self.spent_this_month() >= self.monthly_cap - 1e-9 or self._unreadable

    @property
    def free(self) -> bool:
        """True when the owner's own server writes: nothing to pay, so nothing for the monthly limit to stop."""
        return getattr(self.adapter, "free", False) is True

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        if self.free:
            return 0.0
        return (max(0, input_tokens) * self.input_price + max(0, output_tokens) * self.output_price) / 1_000_000

    # ------------------------------------------------------------------ calling
    def call(self, prompt: str, system: str, max_tokens: int, *, stage: str | None = None) -> str:
        """Make one model call within the monthly cap and record it. Raises CapReached.

        `stage` (chat, scribe or triage) attributes the call; when omitted it is taken from the caller.
        """
        if isinstance(max_tokens, bool) or not isinstance(max_tokens, int) or not 1 <= max_tokens <= MAX_TOKENS_LIMIT:
            raise ValueError(f"max_tokens must be a whole number between 1 and {MAX_TOKENS_LIMIT}")
        if stage is not None:
            stage_name = str(stage).strip().lower()
            if stage_name not in STAGES:
                raise ValueError(f"stage must be one of {', '.join(STAGES)}")
        else:
            stage_name = _caller_stage()
        with self._lock:
            spent = self.spent_this_month()
            # Worst case: ~3 characters per token for input, the full max_tokens for output.
            estimate = self.cost((len(system) + len(prompt)) // 3 + 1, max_tokens)
            if not self.free and self._unreadable:
                raise CapReached("I cannot read my own record of what was spent this month (logs/usage.jsonl), so I ask no paid model until I can.")
            if not self.free and (spent >= self.monthly_cap - 1e-9 or spent + estimate > self.monthly_cap):
                log.warning("Model cap reached: spent $%.4f of $%.2f", spent, self.monthly_cap)
                raise CapReached(
                    f"cap reached: my model budget for this month is used up (${spent:.2f} of "
                    f"${self.monthly_cap:.2f})."
                )
            text, in_tokens, out_tokens = self.adapter.complete(system, prompt, max_tokens)
            in_tokens = int(in_tokens or 0)
            out_tokens = int(out_tokens or 0)
            cost = self.cost(in_tokens, out_tokens)
            self._last.cost = getattr(self._last, "cost", 0.0) + cost
            self._last.free = self.free
            model = str(getattr(self.adapter, "model", "") or self.model) if self.free else self.model
            self._record(
                {
                    "ts": self._now().isoformat(),
                    "model": model,
                    "stage": stage_name,
                    "input_tokens": in_tokens,
                    "output_tokens": out_tokens,
                    "cost": round(cost, 6),
                }
            )
            try:
                log_model_call(
                    build_id=SELF_BUILD_ID,
                    stage=stage_name,
                    provider=str(getattr(self.adapter, "provider", "") or "anthropic"),
                    model=model,
                    input_tokens=in_tokens,
                    output_tokens=out_tokens,
                    cost_usd=cost,
                )
            except Exception as exc:  # attribution must never lose the answer
                log.error("Could not attribute a model call: %s", exc)
            return text

    def take_cost(self) -> float:
        """What this thread's calls have cost since it last asked."""
        cost, self._last.cost = getattr(self._last, "cost", 0.0), 0.0
        return cost

    def take_free(self) -> bool:
        """Whether this thread's last answer was free (written by the owner's own server) since it last asked."""
        free, self._last.free = getattr(self._last, "free", False), False
        return free

    def _record(self, entry: dict) -> None:
        self._owed.append((json.dumps(entry, ensure_ascii=False) + "\n", float(entry["cost"])))
        line = "".join(x for x, _ in self._owed)
        self._entries_cache = None
        try:
            if self.guard is not None:
                self.guard.append(self.path, line)
            else:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                with self.path.open("a", encoding="utf-8") as fh:
                    fh.write(line)
            self._owed.clear()
        except Exception as exc:  # recording must never lose the answer, but must be visible
            log.error("Could not record model usage in %s: %s", self.path, exc)
