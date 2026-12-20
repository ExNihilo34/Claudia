"""Append-only action log (evolve/log.jsonl).

Every Evolve action and every dry-run intent is written here as one JSON line.
Values are redacted before writing so no key or token ever reaches the log.
"""

from __future__ import annotations

import json
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from . import config
from .safety import redact

log = logging.getLogger(__name__)

_LOCK = threading.Lock()
_OVERRIDE_PATH: Path | None = None

_SECRET_FIELD_HINTS = ("token", "secret", "api_key", "apikey", "password")
# Counters that merely contain a hint word (token counts are not secrets).
_COUNT_FIELD_SUFFIXES = ("_tokens",)
_COUNT_FIELD_NAMES = frozenset({"tokens", "max_tokens", "input_tokens", "output_tokens", "cached_input_tokens"})


def _is_secret_field(key: str) -> bool:
    lowered = key.lower()
    if lowered in _COUNT_FIELD_NAMES or lowered.endswith(_COUNT_FIELD_SUFFIXES):
        return False
    return any(h in lowered for h in _SECRET_FIELD_HINTS)


def set_log_path(path: Path | None) -> None:
    """Point the log at an explicit file (None restores the default)."""
    global _OVERRIDE_PATH
    _OVERRIDE_PATH = Path(path) if path is not None else None


def log_path() -> Path:
    """evolve/log.jsonl inside Claudia's own folder (resolved at call time)."""
    if _OVERRIDE_PATH is not None:
        return _OVERRIDE_PATH
    return config.base_dir() / "evolve" / "log.jsonl"


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, Path):
        return redact(str(value))
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            key = str(k)
            if _is_secret_field(key):
                out[key] = "[REDACTED]"
            else:
                out[key] = _clean(v)
        return out
    if isinstance(value, (list, tuple, set)):
        return [_clean(v) for v in value]
    if isinstance(value, float):
        # NaN/inf are not valid JSON; record them as text.
        if value != value or value in (float("inf"), float("-inf")):
            return str(value)
        return value
    if isinstance(value, (int, bool)) or value is None:
        return value
    if isinstance(value, datetime):
        return value.isoformat()
    return redact(str(value))


def log_event(kind: str, **fields: Any) -> None:
    """Append one event line. Never raises: a logging failure must not stop an action path."""
    record: dict[str, Any] = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "kind": redact(str(kind)),
    }
    if "dry_run" not in fields:
        try:
            record["dry_run"] = config.is_dry_run()
        except Exception:  # pragma: no cover - defensive
            record["dry_run"] = False
    cleaned = _clean(fields)
    if isinstance(cleaned, dict):
        for k, v in cleaned.items():
            if k not in ("ts", "kind"):
                record[k] = v
    try:
        line = json.dumps(record, ensure_ascii=False, default=str)
    except (TypeError, ValueError) as exc:  # pragma: no cover - defensive
        line = json.dumps({"ts": record["ts"], "kind": record["kind"], "error": f"unserialisable: {exc}"})
    path = log_path()
    try:
        with _LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8", newline="\n") as fh:
                fh.write(line + "\n")
    except OSError as exc:
        log.error("Could not write to %s: %s", path, exc)


def _count(value: Any) -> int:
    if isinstance(value, bool):
        return int(value)
    try:
        number = int(value)
    except (TypeError, ValueError):
        return 0
    return max(0, number)


def _money(value: Any) -> float:
    if isinstance(value, bool):
        return 0.0
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if number != number or number in (float("inf"), float("-inf")) or number < 0:
        return 0.0
    return round(number, 6)


def log_model_call(
    *,
    build_id: str,
    stage: str,
    provider: str,
    model: str,
    input_tokens: int = 0,
    output_tokens: int = 0,
    cost_usd: float = 0.0,
    provider_mode: str = "",
) -> None:
    """Attribute one model call to its build, stage, provider and model (R18). Never raises."""
    log_event(
        "model_call",
        build_id=str(build_id or ""),
        stage=str(stage or ""),
        provider=str(provider or ""),
        model=str(model or ""),
        input_tokens=_count(input_tokens),
        output_tokens=_count(output_tokens),
        cost_usd=_money(cost_usd),
        provider_mode=str(provider_mode or ""),
    )


def read_events(limit: int | None = None) -> list[dict]:
    """Read back logged events (newest last). Malformed lines are skipped."""
    path = log_path()
    if not path.exists():
        return []
    events: list[dict] = []
    try:
        with path.open("r", encoding="utf-8") as fh:
            for raw in fh:
                raw = raw.strip()
                if not raw:
                    continue
                try:
                    item = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(item, dict):
                    events.append(item)
    except OSError as exc:
        log.error("Could not read %s: %s", path, exc)
        return []
    if limit is not None and limit >= 0:
        return events[-limit:] if limit else []
    return events
