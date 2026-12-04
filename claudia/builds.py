"""The builder's own records, read for the Builder page and !builds (new in 3.0.0).

The builder is the former Triumvirate program: three models (Claude, Gemini, ChatGPT) plan an agent together
and a seven-stage pipeline builds, reviews and tests it. Since 3.0.0 it lives inside Claudia's code folder
and keeps its settings, weekly spend ledger and lessons in Claudia's home folder. This module only reads.
"""

from __future__ import annotations

import json
import tomllib
from datetime import datetime, timedelta
from pathlib import Path

from claudia.fleet import read_json

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def builder_settings(home: Path) -> dict:
    try:
        with (Path(home) / "config" / "triumvirate.toml").open("rb") as fh:
            return tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def _week_start(now: datetime, reset_day: str) -> datetime:
    idx = DAYS.index(reset_day.lower()) if reset_day.lower() in DAYS else 0
    start = now - timedelta(days=(now.weekday() - idx) % 7)
    return start.replace(hour=0, minute=0, second=0, microsecond=0)


def _usage_rows(home: Path) -> list[dict]:
    cfg = builder_settings(home)
    mem = str((cfg.get("paths") or {}).get("memory_dir") or "memory")
    path = (Path(mem) if Path(mem).is_absolute() else Path(home) / mem) / "usage.jsonl"
    rows = []
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and not row.get("mock"):
                rows.append(row)
    except OSError:
        pass
    return rows


def weekly_spend(home: Path, *, now: datetime | None = None) -> dict:
    """{models: [(model, spent, cap or None)], total, week_start} for this week (the builder's own calendar)."""
    cfg = builder_settings(home)
    now = now or datetime.now()
    start = _week_start(now.replace(tzinfo=None), str((cfg.get("weekly") or {}).get("reset_day", "monday")))
    spent: dict[str, float] = {}
    for row in _usage_rows(home):
        try:
            ts = datetime.fromisoformat(str(row.get("ts"))).replace(tzinfo=None)
            cost = float(row.get("cost_usd") or 0.0)
        except (TypeError, ValueError):
            continue
        if ts >= start:
            spent[str(row.get("model"))] = spent.get(str(row.get("model")), 0.0) + cost
    caps = {str(k): float(v) for k, v in (cfg.get("weekly_limits_usd") or {}).items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)}
    models = [(m, spent.get(m, 0.0), caps.get(m)) for m in sorted(set(spent) | set(caps))]
    return {"models": models, "total": sum(spent.values()), "week_start": start.date().isoformat()}


def runs(runs_dir: Path, home: Path | None = None, limit: int = 30) -> list[dict]:
    """Recent builds, newest first: {run_id, agent, version, status, stage, cost, release_dir, escalation}."""
    cost_by_run: dict[str, float] = {}
    if home is not None:
        for row in _usage_rows(home):
            try:
                cost_by_run[str(row.get("run_id"))] = cost_by_run.get(str(row.get("run_id")), 0.0) + float(row.get("cost_usd") or 0)
            except (TypeError, ValueError):
                continue
    try:
        files = sorted(Path(runs_dir).glob("*/state.json"), reverse=True)
    except OSError:
        files = []
    out = []
    for f in files[:limit]:
        st = read_json(f)
        if not isinstance(st, dict):
            continue
        spec = st.get("spec") if isinstance(st.get("spec"), dict) else {}
        rid = str(st.get("run_id") or f.parent.name)
        esc = st.get("escalation") if isinstance(st.get("escalation"), dict) else {}
        out.append({"run_id": rid, "agent": str(spec.get("name") or "?"), "version": str(spec.get("version") or ""),
                    "status": str(st.get("status") or "?"), "stage": str(st.get("stage") or ""),
                    "cost": cost_by_run.get(rid), "release_dir": str(st.get("release_dir") or ""),
                    "escalation": str(esc.get("reason") or "") if st.get("status") == "escalated" else ""})
    return out


def lessons(home: Path) -> list[dict]:
    cfg = builder_settings(home)
    mem = str((cfg.get("paths") or {}).get("memory_dir") or "memory")
    data = read_json((Path(mem) if Path(mem).is_absolute() else Path(home) / mem) / "lessons.json", [])
    return [d for d in data if isinstance(d, dict)] if isinstance(data, list) else []


def discord_text(home: Path, runs_dir: Path, *, now: datetime | None = None) -> str:
    week = weekly_spend(home, now=now)
    lines = [f"**Builder** (three-model builds, inside me since 3.0.0) - spent ${week['total']:.2f} since {week['week_start']}"]
    for model, spent, cap in week["models"]:
        if spent or cap:
            lines.append(f"  {model}: ${spent:.2f}" + (f" of ${cap:.2f} weekly cap" if cap is not None else ""))
    recent = runs(runs_dir, home, 8)
    if not recent:
        lines.append("No builds recorded yet.")
    for r in recent:
        cost = f" ${r['cost']:.2f}" if r["cost"] is not None else ""
        lines.append(f"{r['run_id']}: {r['agent']} {r['version']} - {r['status']}" + (f" at {r['stage']}" if r["status"] != "released" and r["stage"] else "") + cost
                     + (f" (needs you: {r['escalation'][:80]})" if r["escalation"] else ""))
    lines.append(f"Lessons learned so far: {len(lessons(home))}. To plan a new agent with the three models, double-click open_builder.bat in my folder.")
    return "\n".join(lines)[:1900]
