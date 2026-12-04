"""7-day measurement of a shipped proposal's metric (no model)."""

from __future__ import annotations

import csv
import json
import logging
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from claudia import deployer
from claudia.proposals import parse_ts

log = logging.getLogger(__name__)

WINDOW = timedelta(days=7)


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _sources(entry: Any) -> list[dict]:
    raw = getattr(entry, "metric_sources", None) or {}
    out: list[dict] = []
    if isinstance(raw, dict):
        for name, val in raw.items():
            if isinstance(val, dict):
                out.append({"metric": val.get("metric", name), **val})
            else:
                out.append({"metric": name, "path": str(val)})
    elif isinstance(raw, list):
        for val in raw:
            if isinstance(val, dict):
                out.append(dict(val))
            elif isinstance(val, str):
                out.append({"metric": "", "path": val})
    return [s for s in out if s.get("path")]


def pick_source(entry: Any, metric: str) -> dict | None:
    sources = _sources(entry)
    m = (metric or "").lower()
    for s in sources:
        name = str(s.get("metric", "")).lower()
        if name and (name in m or (m and m in name)):
            return s
    return sources[0] if sources else None


def _resolve(entry: Any, path: str) -> Path:
    p = Path(path)
    if p.is_absolute():
        return p
    try:
        cur = entry.current_folder() / p
        if cur.exists():
            return cur
    except Exception:
        pass
    return Path(entry.folder) / p


def read_rows(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    text = path.read_text(encoding="utf-8", errors="replace")
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return list(csv.DictReader(text.splitlines()))
    if suffix == ".json":
        try:
            data = json.loads(text)
        except ValueError:
            return []
        return [r for r in data if isinstance(r, dict)] if isinstance(data, list) else []
    rows = []
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            item = json.loads(line)
        except ValueError:
            continue
        if isinstance(item, dict):
            rows.append(item)
    return rows


_TS_KEYS = ("ts", "timestamp", "time")
_VALUE_KEYS = ("value", "val", "seconds", "secs", "duration", "amount", "usd")


def _row_ts(r: dict) -> datetime | None:
    """A row's time: ISO text, or an epoch number in seconds (or milliseconds, as agents often log)."""
    raw = None
    for key in _TS_KEYS:
        if r.get(key) not in (None, ""):
            raw = r.get(key)
            break
    if raw is None:
        return None
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)) or (isinstance(raw, str) and re.fullmatch(r"\s*\d+(\.\d+)?\s*", raw)):
        try:
            number = float(raw)
        except (TypeError, ValueError):
            return None
        if not math.isfinite(number) or number <= 0:
            return None
        if number > 1e11:  # milliseconds
            number /= 1000.0
        try:
            return datetime.fromtimestamp(number, timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    return parse_ts(raw)


def _row_value(r: dict, metric: str) -> float | None:
    """The row's number: 'value' by convention, else a common synonym ('seconds', ...), else a field
    named after the metric, else the only other number in the row."""
    candidates = list(_VALUE_KEYS)
    if metric:
        candidates.append(metric)
    for key in candidates:
        if key in r and not isinstance(r[key], bool):
            try:
                v = float(r[key])
            except (TypeError, ValueError):
                continue
            return v if math.isfinite(v) else None
    others = [v for k, v in r.items()
              if k not in _TS_KEYS and k != "metric" and isinstance(v, (int, float)) and not isinstance(v, bool)]
    if len(others) == 1 and math.isfinite(float(others[0])):
        return float(others[0])
    return None


def _values(rows: list[dict], metric: str, start: datetime, end: datetime) -> list[float]:
    out = []
    for r in rows:
        name = str(r.get("metric", "") or "")
        if metric and name and name.lower() != metric.lower():
            continue
        ts = _row_ts(r)
        if ts is None:
            continue
        ts = _utc(ts)
        if not (start <= ts < end):
            continue
        v = _row_value(r, metric)
        if v is not None:
            out.append(v)
    return out


def _deployed_at(p: Any, ctx: Any) -> datetime | None:
    guard = getattr(ctx, "guard", None)
    settings = getattr(ctx, "settings", None)
    item = deployer.find_deploy(deployer._history_path(guard, settings), p.id)
    if item and (item.get("deployed_at") or item.get("ts")):
        ts = parse_ts(item.get("deployed_at") or item.get("ts"))
        if ts is not None:
            return _utc(ts)
    for h in reversed(getattr(p, "history", None) or []):
        if isinstance(h, dict) and (h.get("to") == "shipped" or h.get("status") == "shipped"):
            ts = parse_ts(h.get("ts") or h.get("at"))
            if ts is not None:
                return _utc(ts)
    return None


def measure(p: Any, ctx: Any, now: datetime) -> dict:
    """Compare the metric 7 days before vs after the deploy and act on a worse result."""
    registry = getattr(ctx, "registry")
    store = getattr(ctx, "store", None)
    state = getattr(ctx, "state", None)
    messenger = getattr(ctx, "messenger", None)
    guard = getattr(ctx, "guard", None)
    entry = registry.get(p.target_agent)
    now = _utc(now)
    if p.status not in ("shipped", "measured"):
        raise ValueError(f"Proposal {p.id} is '{p.status}'; only shipped proposals can be measured.")
    deployed = _deployed_at(p, ctx)
    if deployed is None:
        raise ValueError(f"No deploy time recorded for {p.id}.")

    source = pick_source(entry, p.metric)
    result: dict = {"measured_at": now.isoformat(), "deployed_at": deployed.isoformat(),
                    "metric": p.metric, "source": None, "before": None, "after": None,
                    "worse": False, "verdict": "insufficient data", "complete_window": now >= deployed + WINDOW}
    if source is not None:
        path = _resolve(entry, str(source["path"]))
        result["source"] = str(path)
        direction = str(source.get("direction", "higher")).lower()
        rows = read_rows(path)
        name = str(source.get("metric", "") or "")
        before = _values(rows, name, deployed - WINDOW, deployed)
        after = _values(rows, name, deployed, min(now, deployed + WINDOW) + timedelta(seconds=1))
        if before and after:
            b, a = sum(before) / len(before), sum(after) / len(after)
            lower_better = direction.startswith("low") or direction in ("down", "min", "decrease")
            worse = a > b if lower_better else a < b
            result.update(before=round(b, 6), after=round(a, 6), worse=worse,
                          verdict="worse" if worse else ("better" if a != b else "same"))

    p.measurement = result
    tier = int(p.tier or 0)
    if result["worse"] and state is not None:
        state.record_graduation_event(entry.name, clean=False)
    elif tier == 1 and result["verdict"] != "insufficient data" and state is not None:
        state.record_graduation_event(entry.name, clean=True)
    if state is not None and hasattr(state, "save"):
        state.save()

    p.set_status("measured", f"7-day result: {result['verdict']}")
    if store is not None:
        store.save(p)
    line = (f"- measurement | {now:%Y-%m-%d} | {p.id} | {p.metric}: before {result['before']}, "
            f"after {result['after']} ({result['verdict']})\n")
    if guard is not None:
        guard.append(Path(entry.folder) / "CHANGELOG.md", line)

    def say(text: str) -> None:
        if messenger is not None:
            try:
                messenger.send(None, text, key=f"measure:{p.id}:{result['verdict']}")
            except Exception:
                log.exception("could not post measurement")

    if result["worse"]:
        if tier == 0:
            res = deployer.rollback(entry.name, registry, guard=guard, proc=getattr(ctx, "proc", None),
                                    messenger=messenger, store=store, state=state,
                                    settings=getattr(ctx, "settings", None), proposal=p,
                                    reason="Tier 0 change made the metric worse")
            result["reverted"] = bool(getattr(res, "ok", False))
            say(f"{p.id} ({entry.name}) made '{p.metric}' worse; Tier 0, so I reverted it.")
        else:
            result["flagged"] = True
            say(f"Heads up: {p.id} ({entry.name}, Tier {tier}) made '{p.metric}' worse "
                f"({result['before']} -> {result['after']}). Use !rollback {entry.name} if you want it undone.")
        if store is not None:
            store.save(p)
    else:
        say(f"Measured {p.id} ({entry.name}): {result['verdict']} "
            f"({result['before']} -> {result['after']}). Source: {result['source']}")
    return result
