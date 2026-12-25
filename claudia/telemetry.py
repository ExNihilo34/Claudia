"""Per-agent status cards for the home page and !fleet (new in 3.0.0).

Each agent gets a card built from what THAT agent publishes, so the numbers shown are the ones that matter
for it: money and positions for Zapp and Meowth, reply speed for NineS, error log for Key, pipeline state
for Claudia herself. Everything is read-only; nothing here can change an agent.

A card is a plain dict so both the desktop app and Discord can show it:
    {name, version, state, tone, headline, rows: [(label, value)], alerts: [text], heartbeat, flags, schedule}
tone is "good", "warn", "bad" or (3.3.1) "muted" and only drives the colour of the status light. "muted" is
grey: the agent is off by its schedule or just starting its window, so nothing is wrong (the app shows any
tone it does not know as grey). "schedule" is the agent's schedule in words, or "" for an agent that runs all
the time.
"""

from __future__ import annotations

import math
import statistics
from datetime import datetime, timedelta, timezone
from pathlib import Path

from claudia import files
from claudia.fleet import AgentLive, age_text, parse_ts, read_json, utcnow

DESK_STALE_S = 600.0
MUTED = "muted"


def desk_limit(agent: AgentLive, limit_s: float) -> float | None:
    """3.3.1: how old an agent's desk file may get before its card says so. None = no desk alert at all, because
    the agent is off by its schedule (or just starting). An every-N-minutes plan allows its own heartbeat limit."""
    if agent.calm:
        return None
    if agent.plan is not None and agent.plan.kind == "every":
        return max(limit_s, agent.limit_s)
    return limit_s


def money(value, signed: bool = False) -> str:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return "unknown"
    if not math.isfinite(v):
        return "unknown"
    if signed:
        return f"{'+' if v > 0 else '-' if v < 0 else ''}${abs(v):,.2f}"
    return f"${v:,.2f}"


def pct(value) -> str:
    try:
        return f"{float(value):+.1f}%" if math.isfinite(float(value)) else "unknown"
    except (TypeError, ValueError):
        return "unknown"


def tail_lines(path: Path, n: int = 200, max_bytes: int = 200_000) -> list[str]:
    try:
        with Path(path).open("rb") as fh:
            fh.seek(0, 2)
            size = fh.tell()
            fh.seek(max(0, size - max_bytes))
            data = fh.read().decode("utf-8", errors="replace")
    except OSError:
        return []
    lines = data.splitlines()
    if size > max_bytes and lines:
        lines = lines[1:]
    return lines[-n:]


def tail_jsonl(path: Path, n: int = 2000) -> list[dict]:
    out = []
    for line in tail_lines(path, n, 600_000):
        try:
            row = files.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


def _desk(fleet_root: Path, name: str, now: datetime) -> tuple[dict, float | None]:
    data = read_json(Path(fleet_root) / "fleet" / "partners" / f"desk_{name}.json")
    if not isinstance(data, dict) or not isinstance(data.get("desk"), dict):
        return {}, None
    ts = parse_ts(data.get("time"))
    return data["desk"], (max(0.0, (now - ts).total_seconds()) if ts else None)


def _chat_spend(fleet_root: Path, name: str) -> str:
    data = read_json(Path(fleet_root) / "fleet" / "chat_budget.json")
    try:
        mine = data["by_agent"][name]
        return f"{money(mine.get('usd', 0))} in {int(mine.get('calls', 0))} replies ({data.get('day', 'today')})"
    except (AttributeError, KeyError, OverflowError, TypeError, ValueError):
        return ""


def _base(agent: AgentLive) -> dict:
    tone = "good" if agent.running else MUTED if agent.calm else "bad"
    return {
        "name": agent.name, "version": agent.version or agent.current_version or "?", "state": agent.state,
        "tone": tone, "headline": "", "rows": [], "alerts": [], "flags": list(agent.flags),
        "heartbeat": age_text(agent.heartbeat_age_s), "pid": agent.pid, "home": str(agent.home),
        "code": str(agent.code), "can_estop": agent.is_trader, "schedule": agent.schedule_words,
    }


def _zapp(card: dict, agent: AgentLive, fleet_root: Path, now: datetime) -> None:
    desk, age = _desk(fleet_root, "Zapp", now)
    rows = card["rows"]
    if not desk:
        card["alerts"].append("Zapp's desk file is missing: no trading figures to show.")
        return
    limit = desk_limit(agent, DESK_STALE_S)
    if age is not None and limit is not None and age > limit:
        card["alerts"].append(f"Trading figures were last updated {age_text(age)} (Zapp normally refreshes them every cycle).")
    today = desk.get("today") or {}
    card["headline"] = (f"{str(desk.get('mode', '?')).upper()} | {desk.get('strategy', '?')} | "
                        f"today {money(today.get('realized_usd'), True)} on {today.get('buys', 0)} buys")
    blocked = desk.get("buying_blocked_because")
    rows.append(("Buying", f"BLOCKED: {blocked}" if blocked else "allowed"))
    if blocked:
        card["tone"] = "warn" if card["tone"] == "good" else card["tone"]
    rows.append(("In positions", money(desk.get("in_positions_usd"))))
    rows.append(("Cash to spend", money(desk.get("cash_to_spend_usd"))))
    rows.append(("Last 7 days (closed trades)", money(desk.get("last_7_days_realized_usd"), True)))
    positions = desk.get("positions") or []
    if positions:
        parts = [f"{p.get('coin')} {money(p.get('usd'))} ({pct(p.get('pnl_pct'))})" for p in positions[:6]
                 if isinstance(p, dict)]
        rows.append((f"Open positions ({len(positions)})", "; ".join(parts)))
    else:
        rows.append(("Open positions", "none"))
    closed = desk.get("last_closed_trades") or []
    if closed and isinstance(closed[0], dict):
        c = closed[0]
        rows.append(("Last closed trade", f"{c.get('coin')} {money(c.get('pnl_usd'), True)} ({c.get('why', '')})"[:160]))
    lim = desk.get("owners_limits") or {}
    if lim:
        rows.append(("Your limits", f"budget {money(lim.get('budget_usd'))}, max order {money(lim.get('max_order_usd'))}, "
                                    f"{lim.get('max_buys_per_day', '?')} buys/day, daily loss {lim.get('daily_loss_limit_pct', '?')}%"))
    if desk.get("btc_usd"):
        rows.append(("Bitcoin", f"{money(desk.get('btc_usd'))}; watching {desk.get('coins_watched', '?')} coins"))


def _meowth(card: dict, agent: AgentLive, fleet_root: Path, now: datetime) -> None:
    desk, age = _desk(fleet_root, "Meowth", now)
    rows = card["rows"]
    if not desk:
        card["alerts"].append("Meowth's desk file is missing: no trading figures to show.")
        return
    limit = desk_limit(agent, 2 * 3600.0)
    if age is not None and limit is not None and age > limit:
        card["alerts"].append(f"Trading figures were last updated {age_text(age)}.")
    card["headline"] = (f"{str(desk.get('mode', '?')).upper()} | account {money(desk.get('equity_usd'))} | "
                        f"{len(desk.get('positions') or [])} holdings")
    why = desk.get("not_trading_because")
    rows.append(("Trading", f"NOT trading: {why}" if why else "allowed in its window"))
    if why:
        card["tone"] = "warn" if card["tone"] == "good" else card["tone"]
    rows.append(("Invested", money(desk.get("invested_usd"))))
    rows.append(("Buying power", money(desk.get("buying_power_usd"))))
    rows.append(("Open orders", str(desk.get("open_orders", "?"))))
    waiting = desk.get("waiting_for_owners_approval", 0)
    rows.append(("Waiting for your approval", str(waiting)))
    if waiting:
        card["alerts"].append(f"{waiting} {'order is' if waiting == 1 else 'orders are'} waiting for your approval in the Meowth window.")
    rows.append(("Next trading window", str(desk.get("next_trading_window", "?"))))
    rows.append(("Next monthly rebalance", str(desk.get("next_rebalance", "?"))))
    positions = [p for p in (desk.get("positions") or []) if isinstance(p, dict)]
    if positions:
        top = sorted(positions, key=lambda p: -float(p.get("usd") or 0))[:5]
        rows.append(("Largest holdings", "; ".join(f"{p.get('fund')} {money(p.get('usd'))}" for p in top)))
    lim = desk.get("owners_limits") or {}
    if lim:
        rows.append(("Your limits", f"max order {money(lim.get('max_order_usd'))}, {lim.get('max_orders_per_day', '?')} orders/day"))
    rows.append(("Income so far", money(desk.get("lifetime_income_usd"))))


def _reply_stats(rows: list[dict], now: datetime, metric: str, value_key: str) -> tuple[int, int, float | None, datetime | None]:
    day, week, vals, last = 0, 0, [], None
    for r in rows:
        if r.get("metric") != metric:
            continue
        ts = parse_ts(r.get("ts"))
        try:
            v = float(r.get(value_key))
        except (TypeError, ValueError):
            continue
        if not ts:
            continue
        if now - ts <= timedelta(days=7):
            week += 1
            vals.append(v)
        if now - ts <= timedelta(days=1):
            day += 1
        if last is None or ts > last:
            last = ts
    return day, week, (statistics.median(vals) if vals else None), last


def _last_log(path: Path, bad_words=("ERROR", "CRITICAL")) -> tuple[str, str]:
    """(last line, last error line) of a log, trimmed."""
    lines = [ln for ln in tail_lines(path, 300) if ln.strip()]
    last = lines[-1][:160] if lines else ""
    err = next((ln[:160] for ln in reversed(lines) if any(w in ln for w in bad_words)), "")
    return last, err


def _nines(card: dict, agent: AgentLive, fleet_root: Path, now: datetime) -> None:
    rows = card["rows"]
    day, week, med, last = _reply_stats(tail_jsonl(agent.home / "logs" / "metrics.jsonl"), now, "reply_seconds", "seconds")
    card["headline"] = f"{day} replies in the last 24 h" + (f" | typical reply {med:.1f} s" if med is not None else "")
    rows.append(("Replies, last 7 days", str(week)))
    rows.append(("Typical reply time (7 days)", f"{med:.1f} s" if med is not None else "no data"))
    rows.append(("Last reply", age_text((now - last).total_seconds()) if last else "none recorded"))
    _, err = _last_log(agent.home / "logs" / "nines.log")
    rows.append(("Last error in its log", err or "none in the recent log"))


def _key(card: dict, agent: AgentLive, fleet_root: Path, now: datetime) -> None:
    rows = card["rows"]
    db = agent.home / "data" / "agent.db"
    try:
        mtime = datetime.fromtimestamp(db.stat().st_mtime, timezone.utc)
        rows.append(("Last saved activity", age_text((now - mtime).total_seconds())))
        card["headline"] = f"last activity {age_text((now - mtime).total_seconds())}"
    except OSError:
        rows.append(("Last saved activity", "unknown"))
    last, err = _last_log(agent.home / "data" / "bot.err.log")
    rows.append(("Last error in its log", err or "none in the recent log"))


def _claudia(card: dict, agent: AgentLive, fleet_root: Path, now: datetime) -> None:
    rows = card["rows"]
    state = read_json(agent.home / "state.json", {}) or {}
    frozen = bool(state.get("frozen")) or (agent.home / "STOP").exists()
    job = state.get("in_flight")
    week = [e for e in (state.get("evolve_history") or []) if isinstance(e, dict)
            and (parse_ts(e.get("ts")) or now - timedelta(days=99)) >= now - timedelta(days=7)]
    spent = sum(float(e.get("cost") or 0) for e in week)
    card["headline"] = ("FROZEN: no new actions" if frozen else "ready") + (f" | building for {job.get('agent', '?')}" if isinstance(job, dict) else "")
    if frozen:
        card["tone"] = "warn" if card["tone"] == "good" else card["tone"]
    rows.append(("Build in progress", f"{job.get('agent', '?')} ({job.get('proposal_id', job.get('key', ''))})" if isinstance(job, dict) else "none"))
    rows.append(("Builds through me, last 7 days", f"{len(week)} for {money(spent)}"))
    try:
        queue = len(list((agent.home / "proposals" / "queue").glob("*.json")))
    except OSError:
        queue = 0
    rows.append(("Proposals waiting", str(queue)))
    _, err = _last_log(agent.home / "logs" / "claudia.log", bad_words=("ERROR", "CRITICAL"))
    rows.append(("Last error in my log", err or "none in the recent log"))


_TAILORED = {"zapp": _zapp, "meowth": _meowth, "nines": _nines, "key": _key, "claudia": _claudia}


def card(agent: AgentLive, fleet_root: Path, *, now: datetime | None = None) -> dict:
    now = now or utcnow()
    c = _base(agent)
    builder = _TAILORED.get(agent.name.lower())
    try:
        if builder:
            builder(c, agent, Path(fleet_root), now)
    except Exception as exc:  # noqa: BLE001 - one odd file must never blank the whole home page
        c["alerts"].append(f"Could not read part of {agent.name}'s status ({exc.__class__.__name__}).")
    chat = _chat_spend(Path(fleet_root), agent.name)
    if chat:
        c["rows"].append(("Chat spend", chat))
    if agent.state == "not responding" and agent.heartbeat_age_s is not None:
        c["alerts"].insert(0, f"No heartbeat for {age_text(agent.heartbeat_age_s).replace(' ago', '')}: "
                              f"{agent.name} looks stopped or stuck.")
    elif agent.state in ("no heartbeat", "not responding"):
        c["alerts"].insert(0, f"{agent.name} has never written a heartbeat file that I can find.")
    elif agent.state == "missed":
        c["alerts"].insert(0, agent.schedule_words)
    if agent.moved is not None:
        c["place"] = agent.moved.place
        if agent.calm:                      # what its old files here say is history, not how it is
            c["rows"], c["alerts"], c["headline"] = [("What this means", "It is not started, changed or watched from this computer, so that it never runs twice.")], [], agent.moved.words()
        c["rows"].append(("The note", str(agent.moved.note)))
    if agent.planned and agent.schedule_words:
        c["rows"].insert(0, ("Schedule", agent.schedule_words))
        if agent.calm:                      # "Off by schedule until 9:00 PM (runs ...)" / "Starting (window ...)"
            c["headline"] = agent.schedule_words + (f" | {c['headline']}" if c["headline"] else "")
    if agent.stopped is not None:
        c["headline"] = agent.schedule_words
        c["alerts"], c["tone"] = [], MUTED
        c["rows"] = [(label, "stopped" if label in ("Trading", "Buying") else value) for label, value in c["rows"]]     # its desk was written before
    for flag in agent.flags:
        if flag.startswith("SAYS: "):           # why it is off, in its own words: worth more than "no heartbeat"
            c["alerts"].insert(0, f"{agent.name} says: {flag[6:]}")
        if flag.startswith("RUNS HERE TOO"):
            c["tone"] = "bad"
            c["alerts"].insert(0, "Runs here too" + flag[len("RUNS HERE TOO"):] + ".")
        if flag.startswith(("HALTED", "STOP requested")):
            c["tone"] = "bad"
            c["alerts"].insert(0, flag)
            # the desk file was written before the stop: do not let it say "allowed"
            c["rows"] = [(label, "STOPPED: " + flag.split(":", 1)[0].lower() if label in ("Trading", "Buying") else value)
                         for label, value in c["rows"]]
    if agent.is_trader:
        from . import emergency
        stop = emergency.ready(agent.name, agent.home, now, agent.heartbeat)
        c["stop"] = {"state": stop.state, "words": stop.words}
        if stop.state not in (emergency.AWAY, emergency.SET, emergency.BROKEN):
            c["rows"].append(("Emergency stop", stop.words))
        if stop.state == emergency.BROKEN:
            c["tone"] = "bad" if agent.running else c["tone"]
            c["alerts"].insert(0, f"The emergency stop would NOT work. {stop.words}")
    if not c["headline"]:
        c["headline"] = agent.state
    if c["alerts"] and c["tone"] in ("good", MUTED):
        c["tone"] = "warn"
    return c


def cards(agents: list[AgentLive], fleet_root: Path, *, now: datetime | None = None) -> list[dict]:
    now = now or utcnow()
    return [card(a, fleet_root, now=now) for a in agents]


def discord_summary(all_cards: list[dict]) -> str:
    """One compact message for !fleet."""
    light = {"good": "🟢", "warn": "🟡", "bad": "🔴", MUTED: "⚪"}
    lines = ["**Fleet right now**"]
    for c in all_cards:
        lines.append(f"{light.get(c['tone'], '⚪')} **{c['name']} {c['version']}** - {c['state']} "
                     f"(heartbeat {c['heartbeat']}) - {c['headline']}")
        for alert in c["alerts"][:2]:
            lines.append(f"   ! {alert}")
        for flag in c["flags"]:
            if not flag.startswith(("HALTED", "STOP", "SAYS")):
                lines.append(f"   note: {flag}")
    return "\n".join(lines)[:1900]


def discord_detail(c: dict) -> str:
    lines = [f"**{c['name']} {c['version']}** - {c['state']} (heartbeat {c['heartbeat']})", c["headline"]]
    lines += [f"! {a}" for a in c["alerts"]]
    lines += [f"{label}: {value}" for label, value in c["rows"]]
    lines += [f"note: {f}" for f in c["flags"]]
    return "\n".join(lines)[:1900]
