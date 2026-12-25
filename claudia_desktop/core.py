"""What the window shows and what it may offer, with no user interface in here (so tests run without a screen).

Snapshot      everything the pages show, read in one go from the agents' and Claudia's files
attention()   what needs the owner, worst first: the list on the Fleet page and the numbers in the side bar
actions()     which buttons a proposal gets, and in plain words what each one does
Desk          sends a request to the running Claudia and follows it until she answers or it is taken back
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from claudia import aftercare, builds, changes, emergency, files, find, fleet, inbox, limits, link, month, one, ownernote, quiet, restarts, telemetry, uptime, vault
from claudia.fleet import parse_ts, read_json

MIN_CLAUDIA = (3, 1, 0)            # the first Claudia that reads the inbox
STALE_S = 180.0                    # her heartbeat is written about once a minute
PICKUP_S = 25.0                    # not picked up after this long: take the request back and say so
REPLY_S = 240.0                    # picked up, still thinking (a question to the model can take a while)
OWN_APP_ONLY = ("zapp", "meowth")

WAITING = ("awaiting_approval", "escalated", "built")                                   # needs the owner
MOVING = ("new", "awaiting_certification", "triaged", "approved", "building", "deploying")
FINISHED = ("shipped", "measured", "rejected", "expired", "refused", "rolled_back")

STATUS_WORDS = {
    "new": "New", "awaiting_certification": "Waiting for the other agents", "triaged": "Scored",
    "awaiting_approval": "Waiting for you", "approved": "Approved, build starts soon", "building": "Building",
    "escalated": "Build stopped, needs you", "built": "Built, not switched on", "deploying": "Switching on",
    "shipped": "Switched on, measuring", "measured": "Measured", "rejected": "Rejected", "expired": "Expired",
    "refused": "Refused", "rolled_back": "Rolled back",
}
STATUS_TONE = {"awaiting_approval": "accent", "escalated": "bad", "built": "accent", "building": "busy", "deploying": "busy",
               "approved": "busy", "shipped": "good", "measured": "good", "rolled_back": "warn", "refused": "warn"}
TIER_WORDS = {0: "Tier 0: cosmetic", 1: "Tier 1: changes behaviour", 2: "Tier 2: money or orders", 3: "Tier 3: locked, never built"}
RUN_WORDS = {"done": "Finished", "escalated": "Stopped, needs you", "interrupted": "Interrupted", "running": "Running", "waiting": "Waiting for you", "error": "Failed",
             "cancelled": "Stopped by you", "starting": "Starting"}
RUN_TONE = {"done": "good", "escalated": "bad", "interrupted": "warn", "running": "busy", "waiting": "accent", "error": "bad", "cancelled": "muted", "starting": "busy"}
MODE_WORDS = {"anthropic_only": "Claude models only", "tri_provider": "Claude, OpenAI and Gemini", None: "Claudia's default"}


def version_tuple(value: Any) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", str(value or ""))[:3])


def home_default() -> Path:
    from claudia.config import base_dir
    return base_dir()


def clock(when: datetime) -> str:
    """7:05 PM, the way the agents' schedules are written."""
    return f"{when.hour % 12 or 12}:{when:%M} {'AM' if when.hour < 12 else 'PM'}"


def local(value: Any, fmt: str = "%b %d, {time}") -> str:
    ts = value if isinstance(value, datetime) else parse_ts(value)
    if not ts:
        return ""
    here = ts.astimezone()
    return here.strftime(fmt).replace("{time}", clock(here))


def when(value: Any) -> str:
    """"today, 4:28 AM", "yesterday, 9:10 PM" or "Dec 21, 9:10 PM"."""
    ts = value if isinstance(value, datetime) else parse_ts(value)
    if not ts:
        return ""
    days = (datetime.now().astimezone().date() - ts.astimezone().date()).days
    return local(ts, {0: "today, {time}", 1: "yesterday, {time}"}.get(days, "%b %d, {time}"))


def cents(value: Any) -> str:
    """The price of one answer: 0.4¢, or $0.12 from ten cents up."""
    try:
        usd = float(value)
    except (TypeError, ValueError):
        return ""
    return "" if usd <= 0 else f"${usd:.2f}" if usd >= .0995 else f"{usd * 100:.1f}¢" if usd >= .0005 else "under 0.1¢"


def money(value: Any) -> str:
    try:
        return f"${float(value):,.2f}"
    except (TypeError, ValueError):
        return ""


# --------------------------------------------------------------------------------------- the running Claudia
@dataclass
class Claudia:
    ready: bool = False
    version: str = ""
    reason: str = "Checking whether Claudia is running."
    frozen: bool = False
    why: str = ""              # why she paused herself, in words
    stopped: bool = False
    rehearsal: bool = False
    age_s: float | None = None
    discord: str = ""          # why Discord is away; everything in the window works without it
    quiet: str = ""            # "Quiet until 7 AM. 3 messages wait."
    linked: bool = False       # she wrote down that the line to Discord is up


def claudia_state(home: Path, now: datetime | None = None) -> Claudia:
    """Is Claudia running and new enough to read the inbox? In plain words when not."""
    home = Path(home)
    now = now or datetime.now(timezone.utc)
    state = read_json(home / "state.json", {})
    state = state if isinstance(state, dict) else {}
    out = Claudia(frozen=bool(state.get("frozen")), why=str(state.get("frozen_why") or ""), stopped=(home / "STOP").exists())
    data = read_json(home / "health.json", {})
    data = data if isinstance(data, dict) else {}
    beat = fleet.beat_time(data)
    out.version = str(data.get("version") or "")
    if beat is None:
        out.reason = "Claudia is not running: she has not written a heartbeat yet."
        return out
    out.age_s = max(0.0, (now - beat).total_seconds())
    if one.ended(home, data.get("pid")):              # 4.45.0: known at once, not only when her heartbeat is three minutes old
        again = restarts.read(home).get("Claudia")
        out.reason = ("Claudia is restarting. She is back in a moment." if again and again.state == restarts.WAITING and (now - again.at).total_seconds() < 60 else
                      f"Claudia is not running: she was closed, or she stopped by herself. Her last heartbeat was {fleet.age_text(out.age_s)}.")
    elif out.age_s > STALE_S:
        out.reason = f"Claudia is not running: her last heartbeat was {fleet.age_text(out.age_s)}."
    elif version_tuple(out.version) < MIN_CLAUDIA:
        out.reason = f"The running Claudia is {out.version or 'an older version'}. These buttons need 3.1.0 or newer."
    else:
        out.ready, out.reason = True, "Claudia is running and listening."
        out.discord, out.linked, out.quiet = link.read(home), link.connected(home), quiet.words(home, now)
    return out


def _proposal(path: Path) -> tuple[dict | None, bool]:
    """One proposal file, and whether it is damaged."""
    from claudia.proposals import tidy
    row = read_json(path)
    if not isinstance(row, dict):
        return None, True
    row, hurt = tidy(row)
    return (row, hurt) if row.get("id") else (None, True)


# --------------------------------------------------------------------------------------- the snapshot
@dataclass
class Snapshot:
    at: float = 0.0
    claudia: Claudia = field(default_factory=Claudia)
    cards: list[dict] = field(default_factory=list)
    changes: list[changes.Change] = field(default_factory=list)
    summary: dict = field(default_factory=dict)
    proposals: list[dict] = field(default_factory=list)
    deploys: list[dict] = field(default_factory=list)      # newest first, each with "agent"
    runs: list[dict] = field(default_factory=list)
    week: dict = field(default_factory=dict)
    worth: dict = field(default_factory=dict)               # what the builder's money bought, see builds.worth
    month_usd: float = 0.0
    month_cap: float | None = None
    evolve_week_usd: float = 0.0
    evolve_cap: float | None = None
    evolve_history: list = field(default_factory=list)      # the builds of the last weeks: {ts, agent, cost}
    per_agent: int = 2                                      # builds of one agent in 7 days, as the owner set it
    job_cap: float | None = None
    at_most: float | None = None                            # what all the limits together allow in one month
    days: list[tuple[str, float]] = field(default_factory=list)      # Claudia's own spend per day, oldest first
    purposes: list[tuple[str, float]] = field(default_factory=list)  # this month, largest first
    free_calls: int = 0                                     # this month, written by the owner's own Oracle
    writer: str = "claude"                                  # who writes Claudia's words: "claude" or "oracle"
    habits: dict[str, month.Note] = field(default_factory=dict)         # what only a month shows about an agent
    care: dict[str, aftercare.Care] = field(default_factory=dict)       # agents in the first days of a new version
    restarts: dict[str, restarts.Seen] = field(default_factory=dict)    # agent name -> how its last restart went, while that is news
    uptime: dict[str, list] = field(default_factory=dict)   # agent name -> what it did over the last 7 days
    space: tuple[int, int] | None = None                    # (free, total) bytes on the disk with the backups
    problems: list[str] = field(default_factory=list)       # files that could not be read, in plain words

    def card(self, name: str) -> dict | None:
        return next((c for c in self.cards if c["name"].lower() == str(name).lower()), None)

    def proposal(self, pid: str) -> dict | None:
        return next((p for p in self.proposals if p.get("id") == pid), None)


class Reader:
    """Reads the snapshot. Keeps what has not changed on disk, so a refresh every few seconds stays light."""

    def __init__(self, home: Path):
        self.home = Path(home)
        self.root = self.home.parent
        self._cache: dict[str, tuple[Any, Any]] = {}

    def _stamp(self, path: Path) -> tuple:
        try:
            st = os.stat(path)
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return (0, -1)

    def cached(self, key: str, paths: list[Path], make: Callable[[], Any]) -> Any:
        stamp = tuple(self._stamp(p) for p in paths)
        hit = self._cache.get(key)
        if hit is None or hit[0] != stamp:
            hit = self._cache[key] = (stamp, make())
        return hit[1]

    hurt: list[str] = []

    def _proposals(self) -> list[dict]:
        folder = self.home / "proposals" / "queue"
        self.hurt: list[str] = []
        out, seen = [], set()
        try:
            entries = [e for e in os.scandir(folder) if e.name.endswith(".json")]
        except OSError:
            return []
        for e in entries:
            seen.add("p:" + e.name)
            row, hurt = self.cached("p:" + e.name, [Path(e.path)], lambda e=e: _proposal(Path(e.path)))
            if row is None:                                  # may only have been busy: look again next time
                self._cache.pop("p:" + e.name, None)
            if hurt:
                self.hurt.append(f"{e.name} in the proposals folder is damaged" + ("; what can be read is shown." if row else " and cannot be shown."))
            if row:
                out.append(row)
        for gone in [k for k in self._cache if k.startswith("p:") and k not in seen]:
            del self._cache[gone]
        out.sort(key=lambda p: str(p.get("created_at") or ""), reverse=True)
        return out

    def _deploys(self) -> list[dict]:
        data = read_json(self.home / "evolve" / "deploys.json", {})
        rows = []
        for agent, rec in (data.items() if isinstance(data, dict) else []):
            for r in (rec if isinstance(rec, list) else [rec]):
                if isinstance(r, dict):
                    rows.append({"agent": str(agent), **r, "ts": r.get("ts") or r.get("deployed_at") or ""})
        rows.sort(key=lambda r: str(r["ts"]), reverse=True)
        return rows

    def _usage(self, now: datetime, days: int = 14) -> tuple[float, list, list]:
        """This month's total (UTC months, as Claudia's own limit counts them), the last days, and what it was for."""
        for k in [k for k in self._cache if k.startswith("usage")]:
            del self._cache[k]
        today = now.astimezone().date()
        by_day = {today - timedelta(days=i): 0.0 for i in range(days - 1, -1, -1)}
        total, why, free = 0.0, {}, 0
        for line in telemetry.tail_lines(self.home / "logs" / "usage.jsonl", 50_000, 12_000_000):
            try:
                r = files.loads(line)
                ts, cost = parse_ts(r.get("ts")), float(r.get("cost") or 0)
            except (AttributeError, TypeError, ValueError):
                continue
            if ts is None:
                continue
            day = ts.astimezone().date()
            if day in by_day:
                by_day[day] += cost
            if (ts.year, ts.month) == (now.year, now.month):
                total += cost
                if str(r.get("model") or "").startswith("oracle/"):
                    free += 1
                    continue
                key = str(r.get("stage") or "other")
                why[key] = why.get(key, 0.0) + cost
        return total, [(f"{d:%b %d}", v) for d, v in by_day.items()], sorted(why.items(), key=lambda x: -x[1]), free

    def read(self, now: datetime | None = None) -> Snapshot:
        now = now or datetime.now(timezone.utc)
        s = Snapshot(at=time.time())

        def part(what: str, make: Callable[[], Any], fallback: Any) -> Any:
            try:
                return make()
            except Exception as exc:  # noqa: BLE001 - one odd file must never blank the window
                s.problems.append(f"Could not read {what} ({exc.__class__.__name__})." + (" The Settings page shows what to do." if what == "claudia.toml" else ""))
                return fallback

        home, root = self.home, self.root
        s.claudia = part("Claudia's own state", lambda: claudia_state(home, now), Claudia(reason="Claudia's state could not be read."))
        agents = part("the fleet", lambda: fleet.discover(root, home / "config" / "agents.toml", now=now), [])
        s.cards = part("the agents' figures", lambda: telemetry.cards(agents, root, now=now), [])
        noted = part("your notes about the agents", lambda: ownernote.everyone(home, [c["name"] for c in s.cards]), {})
        for c in s.cards:
            c["note"] = noted.get(c["name"], "")
        s.uptime = part("the record of who ran when", lambda: uptime.recent(home / "logs", now), {})
        s.care = part("the first days of new versions", lambda: self._care(agents, s, now), {})
        s.habits = part("the last 30 days", lambda: self._habits(agents, now), {})
        s.restarts = part("the record of restarts", lambda: self._restarts(agents, now), {})
        s.problems += part("the schedule", lambda: fleet.schedule_problem_lines(fleet.last_schedule), [])
        s.changes = part("the change history", lambda: self._changes(agents), [])
        shown = [c for c in s.changes if c.kind not in ("deploy", "measurement")]
        s.summary = part("the change history", lambda: changes.summary(shown, now=now), {})
        s.proposals = part("the proposals", self._proposals, [])
        s.problems += self.hurt[:5]
        s.space = part("the room on the disk", lambda: vault.room(self.backups_dir()), None)
        s.deploys = part("the deploy record", lambda: self.cached("deploys", [home / "evolve" / "deploys.json"], self._deploys), [])
        cfg = part("claudia.toml", lambda: self.cached("cfg", [home / "config" / "claudia.toml"], self._limits), {})
        s.month_cap, s.evolve_cap, s.job_cap, s.per_agent = cfg.get("month"), cfg.get("week"), cfg.get("job"), cfg.get("agent", 2)
        s.month_usd, s.days, s.purposes, s.free_calls = part("the spending record", lambda: self.cached(
            f"usage{now:%Y-%m-%d}", [home / "logs" / "usage.jsonl"], lambda: self._usage(now)), (0.0, [], [], 0))
        s.writer = part("the .env file", lambda: self.cached("writer", [home / ".env"], self._writer), "claude")
        s.at_most = None if None in (s.job_cap, s.evolve_cap, s.month_cap) else sum(v for _, v in limits.month_at_most(s.job_cap, s.evolve_cap, cfg.get("extra"), s.month_cap, s.writer == "oracle"))
        s.runs = part("the build records", lambda: builds.runs(self.runs_dir(), home, 60), [])
        s.week = part("the builder's spending", lambda: builds.weekly_spend(home), {"models": [], "total": 0.0, "week_start": ""})
        s.worth = part("what the builds cost", lambda: builds.worth(home, s.runs), {})
        state = read_json(home / "state.json", {})
        history = state.get("evolve_history") if isinstance(state, dict) else None
        s.evolve_history = [e for e in history if isinstance(e, dict)] if isinstance(history, list) else []
        since = now - timedelta(days=7)
        s.evolve_week_usd = part("this week's build spend", lambda: sum(
            float(e.get("cost") or 0) for e in s.evolve_history if (parse_ts(e.get("ts")) or since) > since), 0.0)
        return s

    def _care(self, agents, s: Snapshot, now: datetime) -> dict[str, aftercare.Care]:
        logs, slot = self.home / "logs", int(now.timestamp() // 300)
        young = aftercare.due(self.cached("switches", [logs / uptime.FILE], lambda: uptime.switches(logs, now)), now)
        for k in [k for k in self._cache if k.startswith("care:") and not k.endswith(f":{slot}")]:
            del self._cache[k]
        return {a.name: self.cached(f"care:{a.name}:{young[a.name][2]}:{slot}", [], lambda a=a: aftercare.check(
            a.name, young[a.name], aftercare.folders_for(a.home, a.code, young[a.name][1]), s.uptime, now)) for a in agents if a.name in young}

    def _habits(self, agents, now: datetime) -> dict[str, month.Note]:
        """Looked at again when the record changes, or after an hour."""
        logs, slot = self.home / "logs", f"habits:{int(now.timestamp() // 3600)}"
        for k in [k for k in self._cache if k.startswith("habits:") and k != slot]:
            del self._cache[k]
        here = [a for a in agents if a.moved is None]
        return self.cached(slot, [logs / uptime.FILE], lambda: month.habits(month.look(here, logs, now, fleet.last_schedule)))

    def _restarts(self, agents, now: datetime) -> dict[str, restarts.Seen]:
        rows, by_name = restarts.read(self.home), {a.name.lower(): a for a in agents}
        out = {}
        for name, r in rows.items():
            a = by_name.get(name.lower())
            got = restarts.seen(r, restarts.sign(a.home if a else self.home, a.health_path if a else None), now) if a or name == "Claudia" else None
            if got:
                out[a.name if a else name] = got
        return out

    def _changes(self, agents) -> list[changes.Change]:
        paths = [self.home / "evolve" / "deploys.json", self.root / "fleet" / "partners" / "changes.jsonl", self.root]
        for a in agents:
            paths += [a.home / "CHANGELOG.md", a.home / "CURRENT", a.home, a.home / "releases", self.backups_dir() / a.name / "settings"]
        key = tuple((a.name, a.version, a.state) for a in agents)
        return self.cached("changes" + repr(key), paths, lambda: self._collect(agents))

    def _collect(self, agents) -> list[changes.Change]:
        for k in [k for k in self._cache if k.startswith("changes")]:
            del self._cache[k]
        return changes.collect(agents, self.root, self.home, backups_dir=self.backups_dir())

    def _toml(self) -> dict:
        from claudia.config import load_toml
        return self.cached("toml", [self.home / "config" / "claudia.toml"], lambda: load_toml(self.home / "config" / "claudia.toml"))

    def _writer(self) -> str:
        from .settings_files import _env_values, _read
        return "oracle" if _env_values(_read(self.home / ".env")).get("CLAUDIA_WRITER", "").strip().lower() == "oracle" else "claude"

    def _limits(self) -> dict:
        lim = self._toml().get("limits", {})
        return {"month": lim.get("monthly_model_cap_usd"), "week": lim.get("weekly_evolve_budget_usd"), "job": lim.get("job_cap_usd"), "agent": lim.get("evolves_per_agent_per_week", 2),
                "extra": self._toml().get("evolve", {}).get("monthly_topup_allowance_usd")}

    def _path(self, key: str, default: str) -> Path:
        try:
            raw = str((self._toml().get("paths") or {}).get(key) or "").strip()
        except Exception:  # noqa: BLE001 - a broken settings file is reported by read()
            raw = ""
        return Path(raw) if raw else self.root / default

    def runs_dir(self) -> Path:
        return self._path("triumvirate_runs_dir", "Triumvirate_runs")

    def backups_dir(self) -> Path:
        return self._path("backups_dir", "backups")


# --------------------------------------------------------------------------------------- what needs the owner
OFTEN = 3                  # this many outages in a week need a look, even when the agent runs again


@dataclass(frozen=True)
class Attention:
    kind: str              # agent | proposal | claudia | file
    target: str            # agent name or proposal id
    title: str
    detail: str
    tone: str              # bad | warn | accent


DISK_FULL = "The disk is nearly full"


def her_page(a: Attention) -> tuple[str, str]:
    """Where a word about Claudia herself is dealt with: what fills the disk, or the page that looks after her."""
    return ("history", "disk") if a.title == DISK_FULL else ("tools", "")


_MOVES = re.compile(r"\d[\d.,:]*(?:\s?(?:s|min|h|days?|times|AM|PM)\b)?")


def need_key(a: Attention) -> str:
    """The same trouble, also when only its numbers have moved on: "no heartbeat for 70 min", then "for 2 h"."""
    return "|".join((a.kind, a.target, a.tone, a.title, re.sub(r"(?:#\s?)+", "#", _MOVES.sub("#", a.detail))[:90]))


def set_apart(needs: list[Attention], aside: Any, now: float) -> tuple[list[Attention], list[Attention]]:
    """(what needs the owner now, what the owner has put off). Something put off comes back when its time is up, or at once
    when it becomes something else: another problem, or the same one more urgent."""
    until = {k: float(v) for k, v in aside.items() if isinstance(v, (int, float))} if isinstance(aside, dict) else {}
    shown, off = [], []
    for a in needs:
        (off if until.get(need_key(a), 0.0) > now else shown).append(a)
    return shown, off


def later(now: datetime) -> list[tuple[float, str]]:
    """The times one puts something off to, as (when, words)."""
    out = [(now + timedelta(hours=1), "For an hour")]
    evening, morning = now.replace(hour=18, minute=0, second=0, microsecond=0), now.replace(hour=8, minute=0, second=0, microsecond=0)
    if now < evening - timedelta(hours=1):
        out.append((evening, "Until this evening"))
    if now < morning - timedelta(hours=1):                      # after midnight "tomorrow" is hours away, not a day
        out.append((morning, "Until this morning"))
    out += [(morning + timedelta(days=1), "Until tomorrow morning"), (morning + timedelta(days=7), "For a week")]
    return [(t.timestamp(), f"{words}, until {clock(t)}" if words == "For an hour" else words if words == "For a week" else f"{words}, {clock(t)}") for t, words in sorted(out)]


def attention(s: Snapshot) -> list[Attention]:
    out: list[Attention] = []
    if s.at and not s.claudia.ready:
        out.append(Attention("claudia", "Claudia", "Claudia is not listening", s.claudia.reason, "bad"))
    elif s.claudia.frozen or s.claudia.stopped:
        out.append(Attention("claudia", "Claudia", "Claudia is paused", (s.claudia.why or "She starts nothing new until you resume her.")
                             if s.claudia.frozen else "A STOP file is in her folder. Remove it to let her work again.", "warn"))
    if s.claudia.discord:
        out.append(Attention("claudia", "Claudia", "Claudia has no line to Discord", f"{s.claudia.discord} Everything in this window works.", "warn"))
    if vault.tight(s.space):
        out.append(Attention("claudia", "Claudia", DISK_FULL, f"{vault.size_text(s.space[0])} free where the backups are. A backup, a build or a log may stop fitting.", "warn"))
    for c in s.cards:
        if c["name"] == "Claudia":
            continue
        for alert in c["alerts"]:
            urgent = c["tone"] == "bad"
            out.append(Attention("agent", c["name"], c["name"], alert, "bad" if urgent else "warn"))
        again = s.restarts.get(c["name"])
        if again and again.state in restarts.BAD:
            out.append(Attention("agent", c["name"], f"{c['name']}: did it come back?" if again.state == restarts.UNKNOWN else f"{c['name']}: the restart did not work",
                                 again.words, "warn" if again.state == restarts.UNKNOWN else "bad"))
        care = s.care.get(c["name"])
        if care and care.worry:
            out.append(Attention("agent", c["name"], f"{c['name']}: a look at {care.new}", care.words(datetime.fromtimestamp(s.at, timezone.utc)), "warn"))
            continue
        habit = s.habits.get(c["name"])
        if habit:
            out.append(Attention("agent", c["name"], f"{c['name']}: a habit", habit.words(), "warn"))
            continue
        falls = [x for x in s.uptime.get(c["name"], []) if x.kind == uptime.DOWN]
        if len(falls) >= OFTEN and not c["alerts"]:
            out.append(Attention("agent", c["name"], c["name"], f"Runs now, but went down {len(falls)} times in 7 days. Its page says what came before.", "warn"))
    words = {"awaiting_approval": ("Approve or reject", "accent"), "escalated": ("Build stopped, needs you", "bad"),
             "built": ("Ready to switch on", "accent")}
    for p in s.proposals:
        if p.get("status") in words:
            label, tone = words[p["status"]]
            out.append(Attention("proposal", p["id"], f"{p.get('target_agent', '?')}: {label}", str(p.get("change") or ""), tone))
    out += [Attention("proposal", p["id"], f"{p.get('target_agent', '?')}: Early sign of harm", f"{p.get('change') or ''}", "bad")
            for p in s.proposals if p.get("status") == "shipped" and isinstance(p.get("early"), dict) and p["early"].get("worse")]
    out += [Attention("file", "", "A file could not be read", text, "warn") for text in s.problems]
    order = {"bad": 0, "accent": 1, "warn": 2}
    return sorted(out, key=lambda a: order[a.tone])


# --------------------------------------------------------------------------------------- since you last looked
@dataclass(frozen=True)
class News:
    page: str              # where it opens
    target: str
    title: str
    detail: str
    tone: str


def _mark(change: changes.Change) -> str:
    return hashlib.sha256(change.key.encode("utf-8")).hexdigest()[:12]


def past(s: Snapshot, home: Path) -> list[find.Past]:
    """Everything that happened, to look through; `place` says where the window shows it."""
    keys = {(d["agent"], parse_ts(d.get("ts"))): f"d:{d['agent']}:{d['ts']}" for d in s.deploys if d.get("ts")}
    rows = find.gather([c for c in s.changes if c.kind != "measurement"], s.proposals, inbox.everything(home), ownernote.everyone(home, [c["name"] for c in s.cards]))
    switched = {c.key: keys.get((c.agent, c.when), "") for c in s.changes if c.kind == "deploy"}
    return [replace(x, key=switched.get(x.key) or f"c:{x.key}") if x.kind == "change" else x for x in rows]


def place(x: find.Past) -> tuple[str, str]:
    """(page, item) that shows it. Something said has no item: the conversation is searched for the words."""
    return {"change": "history", "proposal": "proposals", "note": "fleet"}.get(x.kind, "ask"), x.key


def seen_now(s: Snapshot) -> dict:
    """What the owner has seen: compared with a later snapshot, the difference is the news. Holds no texts."""
    return {"at": s.at, "changes": [_mark(c) for c in s.changes[:500]], "proposals": {p["id"]: p.get("status") for p in s.proposals},
            "versions": {c["name"]: c["version"] for c in s.cards}}


def news(seen: Any, s: Snapshot) -> list[News]:
    """Everything that is different since `seen`: versions first, then decisions, then other changes."""
    if not isinstance(seen, dict) or not s.at:
        return []
    out: list[News] = []
    versions = seen.get("versions") if isinstance(seen.get("versions"), dict) else {}
    moved = set()
    for c in s.cards:
        before = versions.get(c["name"])
        if before is None:
            out.append(News("fleet", c["name"], f"{c['name']} joined the fleet", f"Version {c['version'] or 'unknown'}.", "accent"))
        elif c["version"] and before != c["version"]:
            moved.add((c["name"], c["version"]))
            out.append(News("history", c["name"], f"{c['name']} runs {c['version']}", f"It was {before or 'unknown'}.", "good"))
    states = seen.get("proposals") if isinstance(seen.get("proposals"), dict) else {}
    for p in s.proposals:
        st = str(p.get("status"))
        if p["id"] not in states or states[p["id"]] != st:
            what = "New idea" if p["id"] not in states and st in MOVING else STATUS_WORDS.get(st, st)
            out.append(News("proposals", p["id"], f"{p.get('target_agent', '?')}: {what}", str(p.get("change") or ""), STATUS_TONE.get(st, "muted")))
    old = set(seen.get("changes") if isinstance(seen.get("changes"), list) else [])
    for c in s.changes[:500]:
        if c.kind in ("deploy", "undocumented", "measurement") or _mark(c) in old or c.when.timestamp() < float(seen.get("at") or 0) - 14 * 86400:
            continue
        out.append(News("history", c.agent, f"{c.agent}{' ' + c.version if c.version else ''}", c.title, "good" if (c.agent, c.version) in moved else "muted"))
    return out


def news_line(items: list[News]) -> str:
    """'2 agents on a new version, 1 proposal moved, 3 changes'"""
    n = {k: 0 for k in ("runs", "joined", "proposal", "change")}
    for x in items:
        n["runs" if " runs " in x.title and x.page == "history" else "joined" if x.page == "fleet" else "proposal" if x.page == "proposals" else "change"] += 1
    words = {"runs": ("agent on a new version", "agents on a new version"), "joined": ("new agent", "new agents"),
             "proposal": ("proposal moved", "proposals moved"), "change": ("change noted", "changes noted")}
    return ", ".join(f"{v} {words[k][v != 1]}" for k, v in n.items() if v)


# --------------------------------------------------------------------------------------- what a proposal offers
@dataclass(frozen=True)
class Action:
    key: str
    label: str
    command: str           # what is sent to Claudia; {text} is filled in by a dialog
    says: str              # the confirmation, in plain words
    primary: bool = False
    danger: bool = False
    needs: str = ""        # "" | "text" | "usd" | "mode": asked for in a dialog first
    expect: tuple[str, ...] = ()     # statuses that prove it happened


@dataclass(frozen=True)
class Ahead:
    """What comes after a yes: a few words under each step still to come, a sentence, and what may get in the way."""
    notes: tuple[str, ...] = ("",) * 6
    words: str = ""
    warn: str = ""


def waits(p: dict, s: Snapshot) -> tuple[datetime, str] | None:
    """Until when an approved build, or one about to be approved, has to wait for room in the week's limits."""
    if s.job_cap is None or s.evolve_cap is None or p.get("status") not in WAITING[:1] + ("approved",):
        return None
    try:
        return limits.wait_for_room(s.evolve_history, str(p.get("target_agent") or ""), float(s.job_cap), float(s.evolve_cap), int(s.per_agent),
                                    datetime.fromtimestamp(s.at, timezone.utc))
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def status_words(p: dict, s: Snapshot) -> str:
    st = str(p.get("status"))
    return "Approved, waits for room" if st == "approved" and waits(p, s) else STATUS_WORDS.get(st, st)


def ahead(p: dict, s: Snapshot) -> Ahead:
    st, agent = str(p.get("status")), str(p.get("target_agent") or "")
    if p.get("tier") == 3 or st not in ("new", "awaiting_certification", "triaged", "awaiting_approval", "approved", "building", "built", "deploying", "shipped"):
        return Ahead()
    since = parse_ts(p.get("deployed_at")) if st == "shipped" else None
    known = since.astimezone() + timedelta(days=7) if since else None
    last = f"{known:%b} {known.day}" if known else "a week later"
    if st in ("built", "deploying", "shipped"):
        return Ahead(("", "", "", "", "backup first" if st == "built" else "", last))
    usual = builds.usual(s.runs, agent)
    notes = ("", "", "you decide" if st != "building" and st != "approved" else "", builds.lasting(usual.get("minutes")), "by herself" if p.get("tier") in (0, 1) else "you decide", last)
    wait, warn = waits(p, s), ""
    if wait:
        day = wait[0].astimezone()
        warn = f"{'It is approved and waits' if st == 'approved' else 'After your yes it waits'} for room: {wait[1]}. It starts by itself about {day:%A, %B} {day.day}."
        notes = notes[:3] + (f"from {day:%b} {day.day}",) + notes[4:]
    if not usual:
        return Ahead(notes, "No build has finished yet, so there is no telling what one takes." if st == "awaiting_approval" else "", warn)
    left = s.evolve_cap - s.evolve_week_usd if s.evolve_cap is not None else None
    words = f"A build takes {builds.usual_words(usual)}." + (f" {money(max(0.0, left))} of this week's {money(s.evolve_cap)} is left." if left is not None else "")
    return Ahead(notes, words, warn)


def actions(p: dict, job_cap: float | None = None) -> list[Action]:
    """The buttons for a proposal in its present state, most likely first. Claudia checks everything again."""
    pid, agent, st, tier = p.get("id", ""), p.get("target_agent", "?"), p.get("status"), p.get("tier")
    cap = f" It may cost up to {money(job_cap)}." if job_cap is not None else ""
    trades = agent.lower() in OWN_APP_ONLY
    out: list[Action] = []
    if st == "awaiting_approval" and tier != 3:
        after = "If the build passes its tests, she also switches it on." if tier in (0, 1) else "You decide again before it is switched on."
        out.append(Action("approve", "Approve", f"!approve {pid}", f"Claudia builds this as a new version of {agent}.{cap} {after}",
                          primary=True, expect=("approved", "building", "built", "deploying", "shipped")))
    if st == "built" or (st == "escalated" and p.get("version_folder")):
        out.append(Action("deploy", "Switch on", f"!deploy {pid}",
                          f"{agent} restarts on the new version. Claudia zips a backup first and goes back by herself if {agent} does "
                          f"not report in." + (f" {agent} trades real money: turning its trading back on is done in its own app." if trades else ""),
                          primary=True, expect=("deploying", "shipped", "measured", "rolled_back")))
    if st == "escalated":
        out.append(Action("resume", "Resume build", f"!resume {pid}", "The build carries on where it stopped, inside the budget that is left.",
                          primary=not p.get("version_folder"), expect=("building", "built", "escalated")))
        out.append(Action("topup", "Add budget…", f"!topup {pid} {{text}}", "Adds money this build may spend. It does not start the build.", needs="usd"))
        out.append(Action("package", "Package for an assistant", f"!package {pid}",
                          "Puts a cleaned-up bundle of the run in Claudia's escalations folder. She sends it nowhere."))
    if st in ("new", "awaiting_certification", "triaged", "awaiting_approval"):
        out.append(Action("edit", "Edit…", f"!edit {pid} {{text}}", "Replaces the description. Claudia scores it again.", needs="text"))
    if st in ("new", "awaiting_certification", "triaged", "awaiting_approval", "approved"):
        out.append(Action("mode", "Choose models…", f"!mode {pid} {{text}}", "Sets which AI models build it.", needs="mode"))
    if st in ("shipped", "measured"):
        out.append(Action("measure", "How is it going?" if st == "shipped" else "Measure again", f"!measure {pid}", "Compares the agent's own numbers from before and after the change."))
    if tier is not None and st not in ("new",):
        out.append(Action("why", "Why this tier?", f"!why {pid}", ""))
    if st in ("new", "awaiting_certification", "triaged", "awaiting_approval", "approved", "escalated", "built"):
        out.append(Action("reject", "Reject", f"!reject {pid}", "The proposal is closed and nothing is built or switched on.",
                          danger=True, expect=("rejected",)))
    return out


# --------------------------------------------------------------------------------------- talking to Claudia
REFUSED = ("refused", "sorry", "not from here", "unknown", "not run", "usage:", "i could not", "commands start with")


def is_refusal(reply: str, ok: bool = True) -> bool:
    low = (reply or "").strip().lower()
    return (not ok) or low.startswith(REFUSED) or "failed unexpectedly" in low or "can never be built" in low


@dataclass
class Request:
    rid: str
    text: str
    title: str
    sent: float
    state: str = "sent"        # sent | working | answered | refused | taken_back | late
    reply: str = ""
    on_done: Callable[["Request"], None] | None = None

    @property
    def open(self) -> bool:
        return self.state in ("sent", "working", "late")


def readable(text: str) -> str:
    """Discord's bold and code marks, without the marks."""
    return re.sub(r"```\w*\n?|\*\*|(?<!\w)`|`(?!\w)", "", str(text)).strip()


class Desk:
    """Sends one request at a time per wording, so a double click cannot run something twice."""

    def __init__(self, home: Path, clock: Callable[[], float] = time.time):
        self.home, self.clock = Path(home), clock
        self.requests: list[Request] = []

    def duplicate(self, text: str) -> Request | None:
        return next((r for r in self.requests if r.open and r.text == text.strip()), None)

    def send(self, text: str, title: str = "", on_done: Callable[[Request], None] | None = None) -> Request:
        """Raises ValueError with a plain reason when nothing was sent."""
        text = (text or "").strip()
        if self.duplicate(text):
            raise ValueError("That is already on its way to Claudia.")
        st = claudia_state(self.home)
        if not st.ready:
            raise ValueError(st.reason + " Nothing was sent.")
        refusal = inbox.own_app_refusal(text)
        if refusal:
            raise ValueError(refusal)
        try:
            rid = inbox.submit(self.home, text, source="app")
        except OSError as exc:
            raise ValueError(f"Could not write to Claudia's inbox ({exc.__class__.__name__}). Nothing was sent.") from exc
        r = Request(rid, text, title or text, self.clock(), on_done=on_done)
        self.requests = [x for x in self.requests if x.open][-50:] + [r]
        return r

    def poll(self) -> list[Request]:
        """Look for replies. Returns the requests whose state changed."""
        changed = []
        for r in [x for x in self.requests if x.open]:
            before = r.state
            reply = inbox.read_reply(self.home, r.rid)
            age = self.clock() - r.sent
            if reply is not None:
                r.reply = str(reply.get("reply") or "")
                r.state = "refused" if is_refusal(r.reply, bool(reply.get("ok", True))) else "answered"
            elif (inbox.inbox_dir(self.home) / f"{r.rid}.json").exists():
                if age > PICKUP_S and inbox.cancel(self.home, r.rid):
                    r.state, r.reply = "taken_back", "Claudia did not pick this up, so it was taken back. Nothing happened. Check that she is running, then try again."
            else:
                r.state = "late" if age > REPLY_S else "working"
            if r.state != before:
                changed.append(r)
                if not r.open and r.on_done:
                    r.on_done(r)
        return changed

    def busy(self) -> bool:
        return any(r.open for r in self.requests)

    def how(self, r: Request) -> str:
        """How far one open request is."""
        s = int(max(0.0, self.clock() - r.sent))
        return "Sent, not picked up yet" if r.state == "sent" else f"Claudia is on it, {f'{s} s' if s < 90 else f'{s // 60} min'}"

    def doing(self, again: dict[str, restarts.Seen] | None = None) -> tuple[str, str] | None:
        """What Claudia was asked for and has not answered yet: (what, how far it is). The one that waits longest, first.
        Then the restarts that nobody knows the end of yet."""
        going = [r for r in self.requests if r.open]
        if not going:
            coming = [x for x in (again or {}).values() if x.state == restarts.WAITING]
            if not coming:
                return None
            x = coming[0]
            return f"Restart {x.agent}", f"Waiting for its first sign of life, {x.seconds} s" + (f". {len(coming) - 1} more after it" if len(coming) > 1 else "")
        r = going[0]
        return r.title.split("\n")[0], self.how(r) + (f". {len(going) - 1} more after it" if len(going) > 1 else "")


# --------------------------------------------------------------------------------------- emergency stop
def estop(names: list[str], cards: list[dict], root: Path, by: str = "the owner in the Claudia app", logs: Path | None = None) -> list[tuple[str, bool, str]]:
    """Set the stop switch of each named agent. One agent failing never keeps the next from being stopped."""
    out = []
    for name in names:
        home = next((Path(c["home"]) for c in cards if c["name"].lower() == name.lower()), Path(root) / name.capitalize())
        try:
            r = emergency.estop(name, home, by=by, reason="emergency stop button in the Claudia app")
            if r.ok and not r.already and not r.dry_run:
                emergency.remember(logs or Path(root) / "Claudia" / "logs", name, home)
            out.append((name.capitalize(), r.ok, r.message))
        except Exception as exc:  # noqa: BLE001 - always say plainly when a stop did not go through
            out.append((name.capitalize(), False, str(exc)))
    return out


def stop_state(s: Snapshot) -> tuple[str, str, str]:
    """(tone, a word or two, everything) about whether the emergency stop would work now; ("", "", "") when nothing here trades."""
    stops = [c["stop"] for c in s.cards if c.get("stop") and c["stop"]["state"] != emergency.AWAY]
    for state, tone, words in ((emergency.BROKEN, "bad", "Stop would not work"), (emergency.UNSURE, "warn", "Stop in doubt"), (emergency.READY, "good", "Stop is ready"),
                               (emergency.SET, "muted", "Stopped"), (emergency.OFF, "muted", "Nothing to stop")):
        if any(x["state"] == state for x in stops):
            return tone, words, "\n".join(x["words"] for x in stops)
    return "", "", ""


def is_stopped(card: dict) -> bool:
    return any(str(a).startswith(("HALTED", "STOP requested", "STOPPED")) for a in list(card.get("alerts", [])) + list(card.get("flags", [])))


_hidden: dict[str, tuple[list, dict[str, str]]] = {}


def log_lines(path: Path, limit: int = 1500, since: datetime | None = None) -> list[tuple[str, str]]:
    """(level, line) of a log's end, or from a moment on, with anything that looks like a key hidden. A line that was
    looked through a moment ago is not looked through again, unless the keys of this computer have changed."""
    from claudia import logbook, safety
    out, level = [], "INFO"
    keys = list(safety._own_keys())
    was = _hidden.get(str(path))
    done = was[1] if was is not None and was[0] == keys else {}
    now: dict[str, str] = {}
    for line in telemetry.tail_lines(path, limit, 600_000) if since is None else logbook.lines_from(path, since, limit=limit):
        m = re.search(r"\b(DEBUG|INFO|WARNING|ERROR|CRITICAL)\b", line[:60])
        level = m.group(1) if m else level
        now[line] = clean = done.get(line) or now.get(line) or safety.redact(line)
        out.append((level, clean))
    _hidden.clear()                                  # only the log on the screen
    _hidden[str(path)] = (keys, now)
    return out


def log_words(line: str) -> str:
    """A log line without its time and without the part of the program that wrote it."""
    from claudia.outages import _HEAD, plain
    return plain(_HEAD.sub("", line).strip())


def in_words(line: str) -> str:
    """"2026-12-24 21:07:00 ERROR nines.main: could not save" as "could not save (today, 9:07 PM)". Any other line stays as it is."""
    from claudia.outside import when_of
    at = when_of(str(line or ""))
    said = log_words(line) if at else ""
    return f"{said} ({when(at)})" if said else str(line or "")


def log_tail(path: Path, count: int = 10) -> list[tuple[str, str, str]]:
    """The newest lines of a log as (clock time, words, "bad" | "warn" | ""), oldest first, with anything like a key hidden.
    Of what stands under an error (its traceback) only the last line is kept, in brackets behind it."""
    from claudia import logbook, safety
    from claudia.outages import _BAD, _WARN
    from claudia.outside import when_of
    out: list[tuple[str, str, str]] = []
    for line in telemetry.tail_lines(path, count * 12, 60_000):
        at = when_of(line)
        if at:
            words = log_words(line)
            if words:
                out.append((clock(at.astimezone()), words, "bad" if _BAD.search(line) else "warn" if _WARN.search(line) else ""))
        elif out and out[-1][2] == "bad" and logbook.LAST.match(line.strip()):
            out[-1] = (out[-1][0], f"{out[-1][1]} ({line.strip()})", "bad")
    return [(t, safety.redact(words)[:400], tone) for t, words, tone in out[-count:]]


def log_troubles(path: Path, now: datetime, hours: int = 24, parts: int = 48) -> list[tuple[datetime, int, int]]:
    """(from when, errors, warnings) for each half hour of the last day, oldest first."""
    from claudia import logbook
    step = timedelta(hours=hours) / parts
    here = now.astimezone().replace(minute=30 if now.astimezone().minute >= 30 else 0, second=0, microsecond=0).astimezone(timezone.utc)
    start = here - step * (parts - 1)
    got = [[start + step * i, 0, 0] for i in range(parts)]
    for when, bad, _ in logbook.read(path).events:
        i = int((when - start) / step) if when >= start else -1
        if 0 <= i < parts:
            got[i][1 if bad else 2] += 1
    return [tuple(g) for g in got]


def ui_state_path(home: Path) -> Path:
    return Path(home) / "state" / "app_window.json"


def load_ui_state(home: Path) -> dict:
    data = read_json(ui_state_path(home), {})
    if not isinstance(data, dict):
        return {}
    if isinstance(data.get("aside"), dict):            # 4.54.0 to 4.56.0 kept what was put off under the name that the Logs page uses for its problems
        data["later"] = data.pop("aside")
    return data


def save_ui_state(home: Path, data: dict) -> None:
    path = ui_state_path(home)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_name(path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        files.swap(tmp, path)
    except OSError:
        pass
