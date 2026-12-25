"""Ledger of Evolve build spend, per provider and per provider mode (R11).

Each Triumvirate run is recorded under its run_id. Recording the same run again (for example
after a resume, whose ledger is cumulative) only adds the difference, so nothing is counted twice.
Each change is a dated segment, so weekly and monthly figures fall in the right window.
Top-ups are kept here too, so the monthly top-up allowance can be checked in code.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import files

log = logging.getLogger(__name__)

SPEND_FILE = "build_spend.json"
PROVIDERS = ("anthropic", "openai", "gemini", "unknown")
_VENDOR_ALIASES = {
    "anthropic": "anthropic", "claude": "anthropic", "claude_code": "anthropic", "claude-code": "anthropic",
    "openai": "openai", "gemini": "gemini", "google": "gemini",
}
_OPENAI_O_RE = re.compile(r"^o\d")


class SpendLedgerError(RuntimeError):
    """The build spend ledger exists but cannot be read; spend is never silently reset."""


def provider_of(model: str) -> str:
    """claude/opus/sonnet/haiku -> anthropic, gpt/o*/chatgpt -> openai, gemini -> gemini, else unknown."""
    m = str(model or "").strip().lower()
    if "/" in m:
        vendor, _, rest = m.partition("/")
        if vendor in _VENDOR_ALIASES:
            return _VENDOR_ALIASES[vendor]
        m = rest
    if m.startswith(("claude", "anthropic")) or any(w in m for w in ("opus", "sonnet", "haiku")):
        return "anthropic"
    if m.startswith("gemini"):
        return "gemini"
    if m.startswith(("gpt", "chatgpt", "openai", "davinci", "text-embedding")) or _OPENAI_O_RE.match(m):
        return "openai"
    return "unknown"


def _finite(value: Any) -> float:
    if isinstance(value, bool):
        return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    return number if math.isfinite(number) and number >= 0 else 0.0


def _int(value: Any) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, number)


def normalise_call(call: dict) -> dict:
    """One ledger record as {model, provider, stage, role, cost_usd, input_tokens, output_tokens}."""
    model = str(call.get("model") or "")
    explicit = str(call.get("provider") or call.get("vendor") or "").strip().lower()
    provider = _VENDOR_ALIASES.get(explicit) or provider_of(model)
    cost = 0.0
    for key in ("cost_usd", "cost", "usd"):
        if key in call:
            cost = _finite(call.get(key))
            break
    usage = call.get("usage") if isinstance(call.get("usage"), dict) else {}
    return {
        "model": model,
        "provider": provider,
        "stage": str(call.get("stage") or ""),
        "role": str(call.get("role") or ""),
        "cost_usd": cost,
        "input_tokens": _int(call.get("input_tokens", usage.get("input_tokens", 0))),
        "output_tokens": _int(call.get("output_tokens", usage.get("output_tokens", 0))),
    }


def read_run_calls(run_dir: Path) -> list[dict]:
    """Model calls from a run's ledger.jsonl (events and broken lines skipped), normalised."""
    path = Path(run_dir) / "ledger.jsonl"
    if not path.is_file():
        return []
    calls: list[dict] = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        log.warning("could not read %s", path)
        return []
    for raw in text.splitlines():
        raw = raw.strip()
        if not raw:
            continue
        try:
            item = json.loads(raw)
        except ValueError:
            continue
        if isinstance(item, dict) and item.get("model"):
            calls.append(normalise_call(item))
    return calls


def log_calls(build_id: str, provider_mode: str, calls: list[dict], *, proposal_id: str = "") -> None:
    """Attribute each model call to its build, stage, provider and model in the structured log (R18)."""
    try:
        from claudia.logjson import log_model_call
    except ImportError:
        log_model_call = None  # type: ignore[assignment]
    for raw in calls:
        call = normalise_call(raw)
        stage = call["stage"] or call["role"] or "build"
        try:
            if log_model_call is not None:
                log_model_call(build_id=str(build_id), stage=stage, provider=call["provider"],
                               model=call["model"], input_tokens=call["input_tokens"],
                               output_tokens=call["output_tokens"], cost_usd=call["cost_usd"],
                               provider_mode=str(provider_mode or ""))
            else:
                log.info("model call build=%s proposal=%s stage=%s provider=%s model=%s cost=%.6f mode=%s",
                         build_id, proposal_id, stage, call["provider"], call["model"], call["cost_usd"],
                         provider_mode)
        except Exception:
            log.exception("could not log a model call for build %s", build_id)


def _parse_time(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value))
        except (TypeError, ValueError):
            return None
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


class BuildSpend:
    """Build spend per run, provider and mode, plus top-ups. One JSON file, written atomically."""

    def __init__(self, path: Path, clock: Callable[[], datetime] | None = None) -> None:
        self.path = Path(path)
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._lock = threading.Lock()

    def _now(self) -> datetime:
        return _aware(self._clock())

    def _load(self) -> dict:
        if not self.path.is_file():
            return {"runs": {}, "topups": []}
        try:
            data = json.loads(files.read(self.path))
        except (OSError, ValueError) as exc:
            raise SpendLedgerError(f"The build spend ledger {self.path} cannot be read ({exc}); "
                                   f"fix or remove it before more spend is recorded.") from None
        if not isinstance(data, dict):
            raise SpendLedgerError(f"The build spend ledger {self.path} is not in the expected shape.")
        if not isinstance(data.get("runs"), dict):
            data["runs"] = {}
        if not isinstance(data.get("topups"), list):
            data["topups"] = []
        return data

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        files.swap(tmp, self.path)

    def record_run(self, run_id: str, proposal_id: str, provider_mode: str, calls: list[dict]) -> dict:
        """Record a run's cumulative calls. Only the increase since the last record is counted."""
        rid = str(run_id or "").strip()
        if not rid:
            raise ValueError("A run id is needed to record build spend.")
        totals: dict[str, float] = {}
        for raw in calls or []:
            call = normalise_call(raw)
            totals[call["provider"]] = totals.get(call["provider"], 0.0) + call["cost_usd"]
        with self._lock:
            data = self._load()
            runs = data["runs"]
            now = self._now().isoformat()
            entry = runs.get(rid)
            is_new = not isinstance(entry, dict)
            if is_new:
                entry = {"run_id": rid, "build_id": str(proposal_id), "proposal_id": str(proposal_id),
                         "provider_mode": str(provider_mode or "unknown"), "by_provider": {},
                         "total": 0.0, "calls": 0, "segments": [], "first_recorded": now}
            elif str(entry.get("provider_mode")) != str(provider_mode):
                log.warning("run %s was recorded as %s; keeping it (asked to record as %s)",
                            rid, entry.get("provider_mode"), provider_mode)
            previous_by = {k: _finite(v) for k, v in (entry.get("by_provider") or {}).items()}
            delta: dict[str, float] = {}
            merged: dict[str, float] = dict(previous_by)
            for provider, value in totals.items():
                old = previous_by.get(provider, 0.0)
                if value > old + 1e-12:
                    delta[provider] = round(value - old, 10)
                    merged[provider] = value
            if delta:
                segments = entry.get("segments") if isinstance(entry.get("segments"), list) else []
                segments.append({"at": now, "by_provider": delta})
                entry["segments"] = segments
            previous_calls = _int(entry.get("calls", 0))
            entry["by_provider"] = {k: round(v, 10) for k, v in merged.items()}
            entry["total"] = round(sum(merged.values()), 10)
            entry["calls"] = max(previous_calls, len(calls or []))
            entry["updated"] = now
            runs[rid] = entry
            self._save(data)
        out = json.loads(json.dumps(entry))
        out["previous_calls"] = previous_calls
        out["recorded"] = is_new or bool(delta)
        return out

    def _segments(self, since: datetime | None) -> list[tuple[str, dict[str, float]]]:
        with self._lock:
            data = self._load()
        start = _aware(since) if since is not None else None
        out: list[tuple[str, dict[str, float]]] = []
        for entry in data["runs"].values():
            if not isinstance(entry, dict):
                continue
            mode = str(entry.get("provider_mode") or "unknown")
            for seg in entry.get("segments") or []:
                if not isinstance(seg, dict):
                    continue
                at = _parse_time(seg.get("at"))
                if start is not None and (at is None or at < start):
                    continue
                by = {str(k): _finite(v) for k, v in (seg.get("by_provider") or {}).items()}
                out.append((mode, by))
        return out

    def by_provider(self, since: datetime | None = None) -> dict[str, float]:
        totals: dict[str, float] = {}
        for _mode, by in self._segments(since):
            for provider, value in by.items():
                totals[provider] = totals.get(provider, 0.0) + value
        return {k: round(v, 6) for k, v in sorted(totals.items())}

    def by_mode(self, since: datetime | None = None) -> dict[str, float]:
        totals: dict[str, float] = {}
        for mode, by in self._segments(since):
            totals[mode] = totals.get(mode, 0.0) + sum(by.values())
        return {k: round(v, 6) for k, v in sorted(totals.items())}

    def _month_start(self) -> datetime:
        now = self._now().astimezone(timezone.utc)
        return now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)

    def topups_this_month(self) -> float:
        start = self._month_start()
        with self._lock:
            data = self._load()
        total = 0.0
        for item in data["topups"]:
            if not isinstance(item, dict):
                continue
            at = _parse_time(item.get("at"))
            if at is not None and at >= start:
                total += _finite(item.get("amount"))
        return round(total, 6)

    def record_topup(self, proposal_id: str, amount: float) -> None:
        if isinstance(amount, bool):
            raise ValueError(f"A top-up must be a finite amount of at least 0, not {amount!r}.")
        try:
            raw = float(amount)
        except (TypeError, ValueError):
            raise ValueError(f"A top-up must be a finite amount of at least 0, not {amount!r}.") from None
        if not math.isfinite(raw) or raw < 0:
            raise ValueError(f"A top-up must be a finite amount of at least 0, not {amount!r}.")
        value = raw
        with self._lock:
            data = self._load()
            data["topups"].append({"proposal_id": str(proposal_id), "amount": round(value, 6),
                                   "at": self._now().isoformat()})
            self._save(data)

    def summary(self, since: datetime | None = None) -> dict:
        return {"by_provider": self.by_provider(since), "by_mode": self.by_mode(since),
                "topups_this_month": self.topups_this_month()}


def book_for(ctx: Any) -> BuildSpend | None:
    """ctx.spend when it is a spend book, else <evolve dir>/build_spend.json from the settings."""
    book = getattr(ctx, "spend", None)
    if book is not None and hasattr(book, "record_run") and hasattr(book, "topups_this_month"):
        return book
    settings = getattr(ctx, "settings", None)
    folder = getattr(settings, "evolve_dir", None) if settings is not None else None
    if not isinstance(folder, (str, os.PathLike)):
        return None
    return BuildSpend(Path(folder) / SPEND_FILE)
