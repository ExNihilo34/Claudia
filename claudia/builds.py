"""The builder's own records, read for the Builder page and !builds (new in 3.0.0).

The builder is the former Triumvirate program: three models (Claude, Gemini, ChatGPT) plan an agent together
and a seven-stage pipeline builds, reviews and tests it. Since 3.0.0 it lives inside Claudia's code folder
and keeps its settings, weekly spend ledger and lessons in Claudia's home folder. This module only reads.
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta
from pathlib import Path
from statistics import median
from typing import Iterable

from claudia import files
from claudia.fleet import parse_ts, read_json

DAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]


def builder_settings(home: Path) -> dict:
    try:
        return files.toml((Path(home) / "config" / "triumvirate.toml"))
    except (OSError, ValueError):
        return {}


def _week_start(now: datetime, reset_day: str) -> datetime:
    idx = DAYS.index(reset_day.lower()) if reset_day.lower() in DAYS else 0
    start = now - timedelta(days=(now.weekday() - idx) % 7)
    return start.replace(hour=0, minute=0, second=0, microsecond=0)


_rows_cache: dict[str, tuple[tuple, list[dict]]] = {}


def _usage_rows(home: Path) -> list[dict]:
    """Every paid call of the builder. Parsed again only when the file changed. Treat the rows as read-only."""
    cfg = builder_settings(home)
    mem = str((cfg.get("paths") or {}).get("memory_dir") or "memory")
    path = (Path(mem) if Path(mem).is_absolute() else Path(home) / mem) / "usage.jsonl"
    rows = []
    try:
        st = path.stat()
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        return rows
    if _rows_cache.get(str(path), (None,))[0] == stamp:
        return _rows_cache[str(path)][1]
    try:
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                row = files.loads(line)
            except ValueError:
                continue
            if isinstance(row, dict) and not row.get("mock"):
                rows.append(row)
    except OSError:
        return rows
    _rows_cache[str(path)] = (stamp, rows)
    return rows


STEPS = {"conversation": "Talking it through", "contract": "Writing the plan and its tests", "build": "Writing the code", "review": "Looking for mistakes",
         "remediate": "Fixing what was found", "verify": "Testing", "oracle": "Testing", "final_review": "The last look", "release": "Packing it up"}
WORTH_DAYS = 90
ENOUGH = 6                       # builds without a serious find before a cheaper model is mentioned


def worth(home: Path, recent: list[dict], *, now: datetime | None = None, days: int = WORTH_DAYS) -> dict:
    """What the builder's money bought. recent: the rows of runs().

    {total, finished, finished_usd, unfinished, unfinished_usd, steps: [(words, usd)], cut_usd, saved_usd, days}
    cut_usd: answers that ran into the length limit and had to be asked for again. saved_usd: what text the models had
    already read would have cost at the full price."""
    from triumvirate.pricing import PriceBook
    now = (now or datetime.now()).replace(tzinfo=None)
    table = builder_settings(home).get("pricing") or {}
    status = {r["run_id"]: r["status"] for r in recent}
    steps: dict[str, float] = {}
    by_run: dict[str, float] = {}
    books: dict[date, PriceBook] = {}
    total = cut = saved = 0.0
    for row in _usage_rows(home):
        try:
            ts = datetime.fromisoformat(str(row.get("ts"))).replace(tzinfo=None)
            cost = float(row.get("cost_usd") or 0.0)
            cached = float(row.get("cached_input_tokens") or 0)
        except (TypeError, ValueError):
            continue
        if not now - timedelta(days=days) <= ts <= now + timedelta(days=1):
            continue
        total += cost
        rid, step = str(row.get("run_id")), STEPS.get(str(row.get("stage")), "Other")
        by_run[rid] = by_run.get(rid, 0.0) + cost
        steps[step] = steps.get(step, 0.0) + cost
        if row.get("truncated"):
            cut += cost
        if cached and cost:                                       # calls on the owner's own plan cost nothing, so save nothing
            try:
                price = books.setdefault(ts.date(), PriceBook(table, ts.date())).price(str(row.get("model")))
                saved += cached * max(0.0, price.input - price.cached_input) / 1_000_000
            except (KeyError, TypeError, ValueError, AttributeError):
                pass
    good = {r: v for r, v in by_run.items() if status.get(r) in ("done", "released")}
    bad = {r: v for r, v in by_run.items() if status.get(r) in ("escalated", "interrupted", "error", "cancelled")}
    return {"days": days, "total": total, "finished": len(good), "finished_usd": sum(good.values()), "unfinished": len(bad), "unfinished_usd": sum(bad.values()),
            "steps": sorted(((k, v) for k, v in steps.items() if v > 0), key=lambda x: -x[1]), "cut_usd": cut, "saved_usd": saved}


def worth_words(w: dict) -> str:
    """One or two sentences: what a finished version cost, and what went into builds that are not finished."""
    if not w or not w["total"]:
        return ""
    out = []
    if w["finished"]:
        n = w["finished"]
        out.append(f"{n} finished version{'' if n == 1 else 's'} for ${w['finished_usd']:.2f}" + (f", about ${w['finished_usd'] / n:.2f} each." if n > 1 else "."))
    if w["unfinished"]:
        n = w["unfinished"]
        out.append(f"${w['unfinished_usd']:.2f} went into {'a build that is' if n == 1 else f'{n} builds that are'} not finished.")
    rest = w["total"] - w["finished_usd"] - w["unfinished_usd"]
    if rest >= 0.01:
        out.append(f"${rest:.2f} went into conversations and builds that are still running or no longer kept.")
    return " ".join(out)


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
                    "cost": cost_by_run.get(rid), "minutes": _minutes(st), "checked": _checked(st), "release_dir": str(st.get("release_dir") or ""),
                    "escalation": str(esc.get("reason") or "") if st.get("status") == "escalated" else ""})
    return out


def _checked(st: dict) -> dict:
    """What the checks of one build found: {serious, small, first (passed its tests at the first try), back (times the last look
    sent it back)}; {} for a practice build, and for one that was not looked at by a second model yet."""
    m = st.get("metrics") if isinstance(st.get("metrics"), dict) else {}
    found = m.get("review_findings")
    if st.get("mock") or not isinstance(found, dict):
        return {}

    def count(x: object) -> int:
        return max(0, min(999, x)) if isinstance(x, int) and not isinstance(x, bool) else 0
    return {"serious": count(found.get("blocker")) + count(found.get("major")), "small": count(found.get("minor")),
            "first": m["first_pass_ok"] if isinstance(m.get("first_pass_ok"), bool) else None, "back": count(m.get("final_review_rounds"))}


def caught(recent: list[dict]) -> list[dict]:
    """The builds a second model has looked at, oldest first. recent: the rows of runs()."""
    return [r for r in reversed(recent) if r.get("checked")]


def caught_words(got: list[dict], steps: Iterable[tuple[str, float]] = ()) -> str:
    """What the second look was worth, and what to do when it finds nothing worth its price any more."""
    n = len(got)
    if not n:
        return ""
    serious, small = sum(r["checked"]["serious"] for r in got), sum(r["checked"]["small"] for r in got)
    where = "In the last build" if n == 1 else f"In the last {n} builds"
    cost = dict(steps).get(STEPS["review"], 0.0)
    price = f" That step cost ${cost:.2f}." if cost >= 0.01 else ""
    if not serious + small:
        out = [f"{where} the model that looks for mistakes found nothing.{price}"]
    else:
        all_ = serious + small
        out = [f"{where} the model that looks for mistakes found {all_} problem{'' if all_ == 1 else 's'} before you could, "
               + ("none of them serious" if not serious else "a serious one" if all_ == 1 else "all of them serious" if serious == all_ else f"{serious} of them serious") + f".{price}"]
    known = [r["checked"]["first"] for r in got if r["checked"]["first"] is not None]
    if len(known) > 1:
        out.append(f"{sum(known)} of {len(known)} passed their tests at the first try.")
    back = sum(bool(r["checked"]["back"]) for r in got)
    if back:
        out.append(f"The last look sent {back} back for repair.")
    if n >= ENOUGH and not serious:
        out.append("A cheaper model for that step may do: it is [roles.reviewer] in config\\triumvirate.toml, and yours to choose.")
    return " ".join(out)


def _minutes(st: dict) -> float | None:
    """How long a build took, from its start to the end of its last step."""
    ends = [parse_ts(h.get("ended")) for h in st.get("history") or [] if isinstance(h, dict)] if isinstance(st.get("history"), list) else []
    start, ends = parse_ts(st.get("created")), [e for e in ends if e]
    took = (max(ends) - start).total_seconds() / 60 if start and ends else 0
    return took if took > 0 else None


ORDER = ("conversation", "contract", "build", "review", "remediate", "verify", "oracle", "final_review", "release")
WAITED = 180.0                   # minutes: a step that "took" longer was a build that stood still and waited for the owner


def _exact(minutes: float | None) -> str:
    if minutes is None or not 0 <= minutes <= WAITED:
        return ""
    m = round(minutes)
    return "under 1 min" if m < 1 else f"{m} min" if m < 60 else " ".join(x for x in (f"{m // 60} h", f"{m % 60} min" if m % 60 else "") if x)


def course(st: dict, by_stage: dict[str, float]) -> list[tuple[str, float, str]]:
    """One build step by step, in the order of the work: (what was done, usd, "$0.80, 6 min, 2 times"). Only steps it got to."""
    took: dict[str, float] = {}
    times: dict[str, int] = {}
    last = parse_ts(st.get("created"))
    history = st.get("history") if isinstance(st.get("history"), list) else []
    for h in history:
        end = parse_ts(h.get("ended")) if isinstance(h, dict) else None
        if end is None:
            continue
        step = str(h.get("stage"))
        times[step] = times.get(step, 0) + 1
        if last is not None:
            took[step] = took.get(step, 0.0) + (end - last).total_seconds() / 60
        last = end
    rows: dict[str, list] = {}
    for step in sorted({*times, *by_stage}, key=lambda s: ORDER.index(s) if s in ORDER else len(ORDER)):
        cost, n = by_stage.get(step, 0.0), times.get(step, 0)
        row = rows.setdefault(STEPS.get(step, "Other"), [0.0, None, 0, False])         # two names of the builder can be one step in words
        row[3] = row[3] or step in by_stage
        row[0] += cost if math.isfinite(cost) else 0.0
        row[1] = (row[1] or 0.0) + took[step] if step in took else row[1]
        row[2] = max(row[2], n)
    return [(name, usd, ", ".join(x for x in (f"${usd:,.2f}" if asked else "no AI", _exact(minutes), f"{n} times" if n > 1 else "") if x))
            for name, (usd, minutes, n, asked) in rows.items()]


def outcome(st: dict) -> str:
    """What came out of the checks of one build, in a sentence or two; "" when they were not run yet."""
    c = _checked(st)
    if not c:
        return ""
    parts = [f"{c[k]} {k}" for k in ("serious", "small") if c[k]]
    out = [f"The second model found {' and '.join(parts)} problem{'' if c['serious'] + c['small'] == 1 else 's'}." if parts else "The second model found nothing wrong."]
    if c["first"] is not None:
        out.append("The tests passed at the first try." if c["first"] else "The tests did not pass at the first try.")
    if c["back"]:
        out.append(f"The last look sent it back {'once' if c['back'] == 1 else str(c['back']) + ' times'}.")
    return " ".join(out)


def usual(recent: list[dict], agent: str = "", most: int = 10) -> dict:
    """What a finished build typically takes: {count, whose, usd, dearest, minutes}; {} when none finished for money yet.
    Goes by the agent's own builds when there are at least three of them, else by all. recent: the rows of runs()."""
    done = [r for r in recent if r["status"] in ("done", "released") and isinstance(r.get("cost"), (int, float)) and r["cost"] > 0]
    own = [r for r in done if r["agent"].lower() == agent.lower()]
    rows = (own if len(own) >= 3 else done)[:most]
    if not rows:
        return {}
    took = [r["minutes"] for r in rows if r.get("minutes")]
    return {"count": len(rows), "whose": agent if len(own) >= 3 else "", "usd": median(r["cost"] for r in rows), "dearest": max(r["cost"] for r in rows),
            "minutes": median(took) if took else None}


def lasting(minutes: float | None) -> str:
    """"40 min", "1 h 30 min", "3 h": as exact as a guess can be."""
    if not minutes:
        return ""
    m = max(5, 5 * round(minutes / 5)) if minutes < 180 else 60 * round(minutes / 60)
    return " ".join(x for x in (f"{m // 60} h" if m >= 60 else "", f"{m % 60} min" if m % 60 else "") if x)


def usual_words(u: dict) -> str:
    """"about 40 min and $2.10, going by the last 3 finished builds"."""
    if not u:
        return ""
    n, long = u["count"], lasting(u["minutes"])
    of = f" of {u['whose']}" if u["whose"] else ""
    return f"about {f'{long} and ' if long else ''}${u['usd']:.2f}, going by the last {f'{n} finished builds' if n > 1 else 'finished build'}{of}" + (f"; the dearest was ${u['dearest']:.2f}" if n > 1 else "")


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
    every = runs(runs_dir, home, 60)
    recent = every[:8]
    w = worth(home, every, now=now)
    for words in (worth_words(w), caught_words(caught(every), w["steps"])):
        if words:
            lines.append(f"Last {WORTH_DAYS} days: {words}" if words[:2] != "In" else words)
    if not recent:
        lines.append("No builds recorded yet.")
    for r in recent:
        cost = f" ${r['cost']:.2f}" if r["cost"] is not None else ""
        lines.append(f"{r['run_id']}: {r['agent']} {r['version']} - {r['status']}" + (f" at {r['stage']}" if r["status"] not in ("released", "done") and r["stage"] else "") + cost
                     + (f" (needs you: {r['escalation'][:80]})" if r["escalation"] else ""))
    lines.append(f"Lessons learned so far: {len(lessons(home))}. To plan a new agent with the three models, double-click open_builder.bat in my folder.")
    return "\n".join(lines)[:1900]
