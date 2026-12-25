"""7-day measurement of a shipped proposal's metric (no model).

3.2.0-public.2: a verdict has to be earned. "better" or "worse" is only said when
* the proposal's metric really has a data source of its own (no silent fall-back to another metric),
* there are enough readings on both sides (MIN_SAMPLES, or `min_samples` on the source),
* the typical value (the median, which a few freak readings cannot drag) moved by more than chance
  would explain (a rank test, no extra packages), and
* the result does not hang on one single day (drop any one day and it must still point the same way).
Anything less is reported as "not measurable", "insufficient data" or "no clear change", and none of
those ever triggers a rollback or a heads-up."""

from __future__ import annotations

import csv
import json
import logging
import math
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from claudia import deployer, outside
from claudia.proposals import parse_ts

log = logging.getLogger(__name__)

WINDOW = timedelta(days=7)


def window(settings: Any = None, home: Path | None = None) -> timedelta:
    """The days before and after a change that are compared: [schedule] measure_days (4.20.0: until then it had no effect)."""
    days = getattr(settings, "measure_days", None)
    if days is None and home is not None:
        from .config import load_toml
        try:
            days = (load_toml(Path(home) / "config" / "claudia.toml").get("schedule") or {}).get("measure_days")
        except Exception:  # noqa: BLE001 - a damaged settings file: the usual week
            days = None
    try:
        return timedelta(days=min(90, max(1, int(days))))
    except (TypeError, ValueError, OverflowError):
        return WINDOW


MIN_SAMPLES = 5          # readings needed before AND after; a source may set its own `min_samples`
# 4.4.0: from the second full day on, a look a day. Looking often finds more by luck, so an early word needs twice the
# readings and ten times the certainty. It only informs: the 7-day result still comes, and only that may revert anything.
EARLY_AFTER = timedelta(days=2)
EARLY_ALPHA = 0.005
EARLY_SAMPLES = 2        # times the source's own `min_samples`
ALPHA = 0.05             # how sure the rank test must be before "better"/"worse" is said
NOT_MEASURABLE = "not measurable"
INSUFFICIENT = "insufficient data"
NO_CLEAR_CHANGE = "no clear change"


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


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", (text or "").lower()))


def pick_source(entry: Any, metric: str) -> dict | None:
    """The data source for this metric, or None. Never another metric's source: measuring the wrong
    number under the right label is worse than not measuring (it once blamed a change for slow
    outside servers). A proposal with no metric text uses the agent's only source, if it has just one."""
    sources = _sources(entry)
    m = " ".join((metric or "").lower().split())
    if not m:
        return sources[0] if len(sources) == 1 else None
    m_flat, m_words = re.sub(r"[^a-z0-9]+", "", m), _words(m)
    for s in sources:
        name = str(s.get("metric", "")).lower()
        flat = re.sub(r"[^a-z0-9]+", "", name)
        if flat and (flat in m_flat or m_flat in flat or (_words(name) and _words(name) <= m_words)):
            return s
    return None


def source_names(entry: Any) -> list[str]:
    return [str(s.get("metric", "")) for s in _sources(entry) if s.get("metric")]


def median(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2.0


def rank_test_p(before: list[float], after: list[float]) -> float:
    """Two-sided Mann-Whitney rank test (normal approximation, corrected for ties and continuity).
    Returns the chance of a gap this large if the change had done nothing. 1.0 when undecidable."""
    n1, n2 = len(before), len(after)
    if not n1 or not n2:
        return 1.0
    pooled = sorted([(v, 0) for v in before] + [(v, 1) for v in after])
    total = n1 + n2
    rank_sum_before, tie_term, i = 0.0, 0.0, 0
    while i < total:
        j = i
        while j + 1 < total and pooled[j + 1][0] == pooled[i][0]:
            j += 1
        rank = (i + j) / 2.0 + 1.0
        count = j - i + 1
        tie_term += count ** 3 - count
        rank_sum_before += rank * sum(1 for k in range(i, j + 1) if pooled[k][1] == 0)
        i = j + 1
    u = rank_sum_before - n1 * (n1 + 1) / 2.0
    mean = n1 * n2 / 2.0
    var = n1 * n2 / 12.0 * ((total + 1) - tie_term / (total * (total - 1)))
    if var <= 0:
        return 1.0
    z = max(0.0, abs(u - mean) - 0.5) / math.sqrt(var)
    return math.erfc(z / math.sqrt(2.0))


def _direction(before: list[float], after: list[float]) -> int:
    """+1 when the typical value went up, -1 when it went down, 0 when it did not move."""
    b, a = median(before), median(after)
    return (a > b) - (a < b)


def compare(before: list[tuple[datetime, float]], after: list[tuple[datetime, float]], *,
            lower_better: bool = False, min_samples: int = MIN_SAMPLES, alpha: float = ALPHA) -> dict:
    """Judge (time, value) readings from before and after a change. Pure: no files, no side effects."""
    bv, av = [v for _, v in before], [v for _, v in after]
    out: dict = {"n_before": len(bv), "n_after": len(av), "before": None, "after": None,
                 "p_value": None, "worse": False, "verdict": INSUFFICIENT, "reason": ""}
    if bv:
        out["before"] = round(median(bv), 6)
    if av:
        out["after"] = round(median(av), 6)
    need = max(2, int(min_samples))
    if len(bv) < need or len(av) < need:
        out["reason"] = (f"{len(bv)} reading(s) before and {len(av)} after; "
                         f"I need at least {need} on each side to say anything.")
        return out
    p = rank_test_p(bv, av)
    out["p_value"] = round(p, 6)
    way = _direction(bv, av)
    if p >= alpha or way == 0:
        out.update(verdict=NO_CLEAR_CHANGE,
                   reason="the difference is within what day-to-day chance would produce.")
        return out
    for side, rows in (("before", before), ("after", after)):
        days = sorted({t.date() for t, _ in rows})
        if len(days) < 2:
            continue
        for day in days:
            rest = [v for t, v in rows if t.date() != day]
            other = av if side == "before" else bv
            pair = (rest, other) if side == "before" else (other, rest)
            if not rest or _direction(*pair) != way:
                out.update(verdict=NO_CLEAR_CHANGE,
                           reason=f"the difference depends on one day ({day:%Y-%m-%d}); "
                                  "without that day it disappears.")
                return out
    worse = (way > 0) if lower_better else (way < 0)
    out.update(worse=worse, verdict="worse" if worse else "better",
               reason=f"typical value moved from {out['before']} to {out['after']} "
                      f"(chance of that by luck: {p:.1%}).")
    return out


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


def _readings(rows: list[dict], metric: str, start: datetime, end: datetime) -> list[tuple[datetime, float]]:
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
            out.append((ts, v))
    return out


def _values(rows: list[dict], metric: str, start: datetime, end: datetime) -> list[float]:
    return [v for _, v in _readings(rows, metric, start, end)]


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


def gather(p: Any, entry: Any, deployed: datetime, now: datetime, span: timedelta = WINDOW) -> dict | None:
    """The readings around one deploy, or None when the agent has no source for this metric. Read only."""
    source = pick_source(entry, p.metric)
    if source is None:
        return None
    path = _resolve(entry, str(source["path"]))
    direction = str(source.get("direction", "higher")).lower()
    rows = read_rows(path)
    name = str(source.get("metric", "") or "")
    try:
        need = int(source.get("min_samples", MIN_SAMPLES))
    except (TypeError, ValueError):
        need = MIN_SAMPLES
    end = min(now, deployed + span) + timedelta(seconds=1)
    got = outside.for_source(entry, source, _readings(rows, name, deployed - span, deployed), _readings(rows, name, deployed, end), deployed - span, end)
    return {"path": str(path), "lower_better": direction.startswith("low") or direction in ("down", "min", "decrease"),
            "min_samples": need, "deployed": deployed, "days": span.days, **got}


def judge(got: dict, **kw: Any) -> dict:
    """`compare` on what gather() found, with a word about readings that an outside failure explains."""
    out = compare(got["before"], got["after"], lower_better=got["lower_better"], **{"min_samples": got["min_samples"], **kw})
    out["left_out"] = len(got.get("left_before") or []) + len(got.get("left_after") or [])
    if got.get("note"):
        out["reason"] = f"{out['reason'].rstrip('.')}. {got['note']}" if out["reason"] else got["note"]
    return out


def series(proposal: dict, home: Path, now: datetime) -> dict | None:
    """The same readings for a chart, from the files alone (no running Claudia). None when there is nothing to show."""
    from claudia.proposals import Proposal
    from claudia.registry import Registry
    p = Proposal.from_dict(proposal)
    row = deployer.find_deploy(Path(home) / "evolve" / "deploys.json", p.id) or {}
    since = parse_ts(row.get("deployed_at") or row.get("ts") or p.deployed_at)
    agents = Registry.load(Path(home) / "config" / "agents.toml")
    if since is None or not agents.has(p.target_agent):              # an agent that was taken out of the fleet has no readings
        return None
    got = gather(p, agents.get(p.target_agent), _utc(since), _utc(now), window(home=home))
    return got if got and (got["before"] or got["after"]) else None


def early_look(p: Any, ctx: Any, now: datetime) -> dict | None:
    """A daily look before the 7 days are over. Remembers what it saw on the proposal and says it once when a change is
    clearly making things worse. Never changes the proposal's status and never reverts anything."""
    now = _utc(now)
    deployed = _deployed_at(p, ctx)
    span = window(getattr(ctx, "settings", None))
    if deployed is None or not deployed + EARLY_AFTER <= now < deployed + span:
        return None
    try:
        entry = ctx.registry.get(p.target_agent)
    except KeyError:                      # it left the list of agents since: nothing to look at, and no reason to say so every minute
        return None
    got = gather(p, entry, deployed, now, span)
    if got is None:
        return None
    seen = judge(got, min_samples=got["min_samples"] * EARLY_SAMPLES, alpha=EARLY_ALPHA)
    told = bool((p.early or {}).get("told"))
    p.early = {"at": now.isoformat(), "day": (now - deployed).days, "of": span.days, "told": told or seen["worse"],
               **{k: seen[k] for k in ("verdict", "worse", "before", "after", "n_before", "n_after", "p_value", "reason", "left_out")}}
    ctx.store.save(p)
    if seen["worse"] and not told:
        log.info("early look: %s is clearly worse after %d days", p.id, p.early["day"])
        if getattr(ctx, "messenger", None) is not None:
            ctx.messenger.send(None, f"Early sign, day {p.early['day']} of {span.days}: {p.id} ({entry.name}) makes '{p.metric}' worse "
                               f"({seen['before']} -> {seen['after']}; {seen['n_before']} readings before, {seen['n_after']} after). "
                               f"I changed nothing. Use !rollback {entry.name} if you do not want to wait for the full week.",
                               key=f"early:{p.id}")
    return p.early


def early_due(p: Any, now: datetime) -> bool:
    last = parse_ts((getattr(p, "early", None) or {}).get("at"))
    return last is None or _utc(now) - _utc(last) >= timedelta(hours=24)


def _counted(p: Any, entry: Any, ctx: Any, deployed: datetime, now: datetime) -> dict | None:
    """For a change that was asked for because of a problem in the log: that problem, counted again (4.18.0)."""
    from . import aftercare, followup
    try:
        logs = Path(ctx.settings.base_dir) / "logs"
        old = str((deployer.find_deploy(deployer._history_path(getattr(ctx, "guard", None), ctx.settings), p.id) or {}).get("old_version") or "")
        o = followup.look(p.change, entry.name, aftercare.folders_for(Path(entry.folder), Path(entry.current_folder()), old), logs, deployed, now, window(ctx.settings))
    except (AttributeError, OSError, TypeError, ValueError):
        log.debug("could not count the problem again for %s", p.id, exc_info=True)
        return None
    return followup.result(o) if o else None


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

    span = window(getattr(ctx, "settings", None))
    got = gather(p, entry, deployed, now, span)
    result: dict = {"measured_at": now.isoformat(), "deployed_at": deployed.isoformat(),
                    "metric": p.metric, "source": None, "before": None, "after": None,
                    "n_before": 0, "n_after": 0, "p_value": None, "method": "median + rank test",
                    "worse": False, "verdict": NOT_MEASURABLE, "reason": "",
                    "complete_window": now >= deployed + span}
    counted = _counted(p, entry, ctx, deployed, now)
    if counted is not None:
        result.update(counted)
        got = None
    elif got is None:
        names = source_names(entry)
        result["reason"] = (f"{entry.name} has no data source for '{p.metric}'"
                            + (f" (it has: {', '.join(names)})." if names else " (it has none at all)."))
    else:
        result["source"] = got["path"]
        result.update(judge(got))

    p.measurement = result
    tier = int(p.tier or 0)
    if result["worse"] and state is not None:
        state.record_graduation_event(entry.name, clean=False)
    elif tier == 1 and result["verdict"] in ("better", NO_CLEAR_CHANGE) and state is not None:
        state.record_graduation_event(entry.name, clean=True)
    if state is not None and hasattr(state, "save"):
        state.save()

    p.set_status("measured", f"{span.days}-day result: {result['verdict']}")
    if store is not None:
        store.save(p)
    counts = f"{result['n_before']} readings before, {result['n_after']} after"
    line = (f"- measurement | {now:%Y-%m-%d} | {p.id} | {p.metric}: typical value before {result['before']}, "
            f"after {result['after']} ({result['verdict']}; {counts})\n")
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
                f"({result['before']} -> {result['after']}; {counts}; it holds on every single day). "
                f"Use !rollback {entry.name} if you want it undone.")
        if store is not None:
            store.save(p)
    else:
        if result.get("method") == "count, exact test":
            say(f"Measured {p.id} ({entry.name}): {result['reason']} Nothing was changed.")
        elif result["verdict"] == "better":
            say(f"Measured {p.id} ({entry.name}): '{p.metric}' got better "
                f"({result['before']} -> {result['after']}; {counts}).")
        else:
            say(f"Measured {p.id} ({entry.name}): {result['verdict']} for '{p.metric}': {result['reason']} "
                "Nothing was changed.")
    return result
