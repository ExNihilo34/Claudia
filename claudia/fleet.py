"""Live view of the fleet, read straight from each agent's own files (new in 3.0.0).

Claudia 2 trusted the version numbers typed into config/agents.toml, which went stale as soon as an agent
was upgraded anywhere else (a Claude chat, Claude Code, a project thread, an installer .bat). This module
never trusts a typed number. For every agent it reads:

* the agent's home folder (from agents.toml, plus any folder in the fleet folder that has a CURRENT file),
* CURRENT -> the code folder that is running (absolute, or relative to the home, home\\releases or the
  fleet folder: the agents do not all use the same layout),
* health.json -> the heartbeat each agent writes every few seconds (version, time, process id).

3.3.1: some agents are MEANT to be off part of the day. C:\\AI Agent\\_schedules\\agent_schedule.toml says when
(claudia/agent_schedule.py reads it; the same file, byte for byte, is in Smith). An agent listed there gets the
states "off" (off by its schedule, nothing wrong), "starting" (its window has just begun) and "missed" (a window
or run went wrong), and words that say so, so no reader needs any schedule logic. An agent that is not listed,
or every agent when the file is missing or broken, gets the states and limits of 3.3.0, with one exception: an
agent whose heartbeat is written once per run (only last_check, as Morpheus writes it every 10 minutes) counts as
running for 30 minutes (PER_RUN_MAX_AGE_S), not 5, so it is not called down between its runs.

Read-only and standard library only, so the desktop app can use it without Discord or any key.
"""

from __future__ import annotations

import json
import logging
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path, PureWindowsPath
from typing import Any

from claudia import agent_schedule as S
from claudia import files
from claudia import moved as M

log = logging.getLogger(__name__)

VERSION_RE = re.compile(r"_v(\d+\.\d+\.\d+)$", re.IGNORECASE)
RUNNING_MAX_AGE_S = 300.0          # same 5 minutes Claudia 2's doctor used
PER_RUN_MAX_AGE_S = 1800.0         # 3.3.1 fix round 1: a heartbeat written once per run (only last_check, as Morpheus
                                   # writes) with no schedule plan: "running" means at most 30 minutes old
SKIP_FOLDERS = {"apps", "backups", "fleet", "triumvirate", "triumvirate_runs", "guides", "tuning_lab",
                "_to_delete", "anomalyflagger"}
TRADERS = ("zapp", "meowth")       # real-money agents: the only ones with an emergency stop
HEARTBEAT_KEYS = ("ts", "timestamp", "last_check")     # 3.3.1: Morpheus writes last_check
ELSEWHERE = "elsewhere"           # 4.23.0: it lives on another computer; see moved.py
GOOD_STATES = ("running", "off", "starting", ELSEWHERE)           # 3.3.1: off/starting = calm, shown grey
BAD_STATES = ("not responding", "no heartbeat", "missed")
CALM_STATES = ("off", "starting", ELSEWHERE)


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def read_json(path: Path, default=None):
    try:
        return json.loads(files.text(path))
    except (OSError, ValueError):
        return default


def read_text(path: Path, limit: int = 4000) -> str:
    try:
        return files.text(path)[:limit]
    except OSError:
        return ""
    except ValueError:                       # not text: show what can be shown, without the parts that no path may hold
        return Path(path).read_text(encoding="utf-8", errors="replace").replace("\0", "")[:limit]


def parse_ts(value) -> datetime | None:
    """A time from any of the forms the fleet writes: ISO text, or seconds since 1970."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(float(value), timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if not text:
        return None
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        try:
            return datetime.fromtimestamp(float(text), timezone.utc)
        except (ValueError, OverflowError, OSError):
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def beat_time(data: dict) -> datetime | None:
    """The heartbeat time in a health.json: `ts`, `timestamp` or `last_check`, the first one that is set."""
    for key in HEARTBEAT_KEYS:
        value = data.get(key)
        if value not in (None, ""):
            return parse_ts(value)
    return None


def agent_name(home: Path) -> str:
    """Key_v1.0.0 -> Key."""
    return VERSION_RE.sub("", Path(home).name)


def version_of(folder: Path | str) -> str:
    m = VERSION_RE.search(Path(str(folder)).name)
    return m.group(1) if m else ""


def version_key(version: str) -> tuple[int, ...]:
    try:
        return tuple(int(p) for p in str(version).split("."))
    except ValueError:
        return (0,)


def no_name(value: str) -> bool:
    """A damaged CURRENT file: what is in it cannot be the name of a folder."""
    return len(value) > 300 or not value.isprintable() or "\ufffd" in value


def resolve_current(home: Path) -> Path:
    """The code folder CURRENT points at. Falls back to the home folder itself."""
    home = Path(home)
    value = read_text(home / "CURRENT", 600).strip().strip('"')
    if not value or no_name(value):
        return home
    windows_abs = bool(re.match(r"^[A-Za-z]:[\\/]", value))
    leaf = PureWindowsPath(value).name
    if windows_abs or Path(value).is_absolute():
        # An absolute path wins; if that folder has moved, look for the same folder name near the home.
        candidates = [Path(value), home / "releases" / leaf, home / leaf, home.parent / leaf]
    else:
        candidates = [home / value, home / "releases" / value, home.parent / value]
    for c in candidates:
        if files.is_dir(c):
            return c
    return candidates[0]


def release_folders(home: Path) -> list[Path]:
    """Every versioned code folder of this agent that exists on disk, oldest version first."""
    home = Path(home)
    name = agent_name(home).lower()
    found: dict[str, Path] = {}
    for parent in (home / "releases", home, home.parent):
        try:
            children = list(parent.iterdir())
        except OSError:
            continue
        for child in children:
            v = version_of(child)
            if v and child.is_dir() and child != home and VERSION_RE.sub("", child.name).lower() == name:
                found.setdefault(v, child)
    return [found[v] for v in sorted(found, key=version_key)]


@dataclass
class AgentLive:
    name: str
    home: Path
    code: Path
    version: str = ""                 # what is running: heartbeat first, else CURRENT's folder name
    current_version: str = ""         # what CURRENT names
    health_path: Path | None = None
    heartbeat: datetime | None = None
    heartbeat_age_s: float | None = None
    pid: int | None = None
    state: str = "unknown"            # running | not responding | no heartbeat; 3.3.1 also: off | starting | missed
    flags: list[str] = field(default_factory=list)   # plain-language notes, e.g. "HALTED"
    newest_on_disk: str = ""
    registered: bool = False
    # 3.3.1, set only for an agent listed in the schedule file (plan is None = runs all the time, as before):
    plan: Any = None                  # agent_schedule.Plan
    stopped: datetime | None = None   # 4.27.0: when it shut down because somebody asked it to
    plan_words: str = ""              # "runs 9:00 AM to 9:30 AM and 9:00 PM to 9:30 PM"
    schedule_words: str = ""          # its state in words, e.g. "Off by schedule until 9:00 PM (runs ...)"
    next_start: datetime | None = None            # PC-local time without zone, or None
    window: tuple | None = None                   # (start, end) of the window it is in now, local
    missed_window: tuple | None = None            # (start, end) of the window/run that went wrong, local
    missed_window_start: datetime | None = None   # missed_window[0], or None
    missed_reason: str = ""                       # "never_started" or "stopped_early"
    moved: Any = None                             # 4.23.0: moved.Moved when it lives on another computer
    limit_s: float = RUNNING_MAX_AGE_S            # heartbeat age limit used (every 10 min + 20 allowed -> 1800)

    @property
    def is_trader(self) -> bool:
        return self.name.lower() in TRADERS

    @property
    def running(self) -> bool:
        return self.state == "running"

    @property
    def planned(self) -> bool:
        return self.plan is not None

    @property
    def calm(self) -> bool:
        """Off or starting by its schedule: nothing is wrong, show it grey."""
        return self.state in CALM_STATES

    @property
    def bad(self) -> bool:
        return self.state in BAD_STATES


def _freshest_health(paths: list[Path]) -> tuple[Path | None, dict]:
    best: tuple[datetime, Path, dict] | None = None
    for p in paths:
        data = read_json(p)
        if not isinstance(data, dict):
            continue
        ts = beat_time(data)
        if ts and (best is None or ts > best[0]):
            best = (ts, p, data)
    return (best[1], best[2]) if best else (None, {})


def health_paths(home: Path, code: Path, heartbeat_path: Path | None = None) -> list[Path]:
    """Where an agent's heartbeat may be (the freshest wins). 3.3.1: also <home>\\data\\health.json (Morpheus)."""
    paths = [Path(code) / "health.json", Path(home) / "health.json", Path(home) / "data" / "health.json"]
    if heartbeat_path:
        paths.insert(0, Path(heartbeat_path))
    return paths


def load_schedule(fleet_root: Path) -> S.Schedule:
    """The schedule file of this fleet (never raises; a missing file means every agent runs all the time)."""
    return S.load(S.default_path(fleet_root))


def schedule_problem_lines(schedule: S.Schedule | None) -> list[str]:
    """Problems in the schedule file, each with the file's path (for doctor and the app)."""
    if schedule is None:
        return []
    return [f"Schedule file {schedule.path}: {p}" for p in schedule.problems]


last_schedule: S.Schedule | None = None     # the schedule read by the latest discover() (for the app)


def _day_word(when: datetime, now: datetime) -> str:
    if when.date() == now.date():
        return ""
    if when.date() == now.date() + timedelta(days=1):
        return " tomorrow"
    if when.date() == now.date() - timedelta(days=1):
        return " yesterday"
    return " on " + when.strftime("%A")


def _at(when: datetime | None, now_local: datetime) -> str:
    """'9:00 PM', '9:29 PM yesterday', '9:00 AM tomorrow' (both naive local)."""
    return S.clock(when) + _day_word(when, now_local) if when is not None else "an unknown time"


def _span(start: datetime, end: datetime) -> str:
    """'9:00 to 9:30 AM', or '11:30 AM to 12:30 PM' across noon."""
    a, b = S.clock(start), S.clock(end)
    return f"{a[:-3]} to {b}" if a[-2:] == b[-2:] else f"{a} to {b}"


def _start_times(plan) -> str:
    """'9:00 AM and 9:00 PM': when Windows starts the agent (with its days, if the plan has any)."""
    minutes = sorted([s for s, _ in plan.windows] + list(plan.runs_at))
    text = " and ".join(S.clock(datetime(2000, 1, 1) + timedelta(minutes=m)) for m in minutes)
    if plan.days is not None and len(plan.days) < 7:
        text += " on " + ", ".join(S.DAY_NAMES[d].capitalize() for d in plan.days)
    return text


def _cap(text: str) -> str:
    return text[:1].upper() + text[1:]


def missed_text(agent: AgentLive, now: datetime | None = None) -> str:
    """For a "missed" agent: "missed its 9:00 AM to 9:30 AM window: no heartbeat since 9:29 PM yesterday. Windows
    starts it at 9:00 AM and 9:00 PM (task 'Key'). If the PC was off then, nothing is wrong." """
    plan = agent.plan
    if plan is None or not agent.missed_window:
        return "missed a scheduled run"
    now_l = S.to_local_naive(now or utcnow())
    start, end = agent.missed_window
    day = _day_word(start, now_l)
    if plan.kind == "runs_at":
        what = f"missed its {S.clock(start)}{day} run"
    elif agent.missed_reason == "stopped_early":
        what = f"stopped early in its {S.clock(start)} to {S.clock(end)} window{day}"
    else:
        what = f"missed its {S.clock(start)} to {S.clock(end)} window{day}"
    beat = S.to_local_naive(agent.heartbeat) if agent.heartbeat else None
    since = f"no heartbeat since {_at(beat, now_l)}" if beat else "no heartbeat at all"
    return (f"{what}: {since}. Windows starts it at {_start_times(plan)} (task '{agent.name}'). "
            "If the PC was off then, nothing is wrong.")


def _schedule_words(live: AgentLive, exp: S.Expect, now: datetime) -> str:
    plan, now_l = live.plan, S.to_local_naive(now)
    if plan.kind == "every":
        limit = f"may be quiet for up to {int(live.limit_s // 60)} minutes"
        return _cap(f"{live.plan_words} ({limit})")
    if live.state == "running":
        if exp.state in ("off", "missed"):
            return f"Running outside its usual hours ({live.plan_words})"
        return _cap(live.plan_words)
    if live.state == "not responding":
        end = exp.window[1] if exp.window else None
        return f"Should be on until {_at(end, now_l)} ({live.plan_words})" if end else _cap(live.plan_words)
    if live.state == "missed":
        return _cap(missed_text(live, now))
    if live.state == "starting":
        if exp.window and plan.kind == "window":
            return f"Starting (window {_span(*exp.window)})"
        if exp.window:
            return f"Starting (its {S.clock(exp.window[0])} run)"
        return "Starting"
    until = f" until {_at(exp.next_start, now_l)}" if exp.next_start else ""
    return f"Off by schedule{until} ({live.plan_words})"


def _planned_state(live: AgentLive, plan, now: datetime) -> S.Expect:
    """States for an agent with a plan, in exactly this order: running, not responding, missed, starting, off."""
    exp = S.expect(plan, now, live.heartbeat, watcher_limit_s=RUNNING_MAX_AGE_S)
    live.plan = plan
    live.plan_words = S.describe(plan)
    live.limit_s = float(exp.limit_s) if exp.limit_s else RUNNING_MAX_AGE_S
    live.next_start = exp.next_start
    live.window = exp.window
    live.missed_window = exp.missed
    live.missed_window_start = exp.missed[0] if exp.missed else None
    live.missed_reason = exp.missed_reason
    if live.heartbeat_age_s is not None and live.heartbeat_age_s <= live.limit_s:
        live.state = "running"                  # fresh, in its window or not
    elif exp.expected_now:
        live.state = "not responding"
    elif exp.missed is not None:
        live.state = "missed"                   # also while the next window is starting
    elif exp.starting:
        live.state = "starting"
    else:
        live.state = "off"
    live.schedule_words = _schedule_words(live, exp, now)
    return exp


def inspect(home: Path, *, now: datetime | None = None, heartbeat_path: Path | None = None,
            registered: bool = False, name: str | None = None, schedule: S.Schedule | None = None) -> AgentLive:
    now = now or utcnow()
    home = Path(home)
    code = resolve_current(home)
    live = AgentLive(name=name or agent_name(home), home=home, code=code, registered=registered,
                     current_version=version_of(code))
    live.health_path, data = _freshest_health(health_paths(home, code, heartbeat_path))
    per_run = False
    if data:
        per_run = not data.get("ts") and not data.get("timestamp") and bool(data.get("last_check"))
        live.heartbeat = beat_time(data)
        live.version = str(data.get("version") or "")
        pid = data.get("pid")
        live.pid = pid if isinstance(pid, int) and not isinstance(pid, bool) else None
    if live.heartbeat:
        live.heartbeat_age_s = max(0.0, (now - live.heartbeat).total_seconds())
    plan = schedule.plan_for(live.name) if schedule is not None else None
    if plan is not None:
        _planned_state(live, plan, now)
    elif live.heartbeat:
        live.limit_s = PER_RUN_MAX_AGE_S if per_run else RUNNING_MAX_AGE_S
        live.state = "running" if live.heartbeat_age_s <= live.limit_s else "not responding"
    else:
        live.state = "no heartbeat"
    if no_name(read_text(home / "CURRENT", 600).strip().strip('"')):
        live.flags.append("Its CURRENT file is damaged, so which version it should run is not known. Write the folder's name into it again")
    live.moved = M.look(home)
    if live.moved is not None:
        if live.state == "running" and live.moved.written and live.heartbeat > live.moved.written + timedelta(minutes=10):
            live.flags.append(f"RUNS HERE TOO: its note says that it lives on {live.moved.place}. It may be running twice; stop it on one of them")
        else:
            live.state, live.schedule_words = ELSEWHERE, live.moved.words() + ". Not started, changed or watched from here"
            live.plan = None
            if not live.current_version:        # an agent kept as single files: kelevra_v0.6.py
                found = [m[1] for p in home.glob("*_v*.py") if (m := re.search(r"_v(\d+(?:\.\d+)+)\.py$", p.name))]
                live.version = live.current_version = max(found, key=version_key, default="")
    if not live.version or live.state != "running":
        live.version = live.version if live.state == "running" else (live.current_version or live.version)
    releases = release_folders(home)
    if releases:
        live.newest_on_disk = version_of(releases[-1])
    if live.state == "running" and live.current_version and live.version and live.version != live.current_version:
        live.flags.append(f"CURRENT names {live.current_version} but {live.version} is running (restart pending)")
    if live.moved is None and live.newest_on_disk and version_key(live.newest_on_disk) > version_key(live.current_version or "0"):
        live.flags.append(f"{live.newest_on_disk} is built but not switched on")
    if live.state == ELSEWHERE:                 # a stop file here says nothing about how it is there
        return live
    low = live.name.lower()
    if low == "meowth" and (home / "HALT").exists():
        first = read_text(home / "HALT", 300).strip().splitlines()
        live.flags.append("HALTED: " + (first[0] if first else "no reason recorded"))
    if low == "zapp" and (home / "data" / "control" / "stop.request").exists():
        live.flags.append("STOP requested: Zapp is shutting down")
    elif low == "zapp":
        _why_off(live, home)
    return live


def _why_off(live: AgentLive, home: Path) -> None:
    """4.27.0: Zapp's supervisor writes why Zapp is off. Stopped on request is calm; anything else is said in its own words."""
    from .emergency import supervisor
    sup = supervisor(home)
    said, when = str(sup.get("state") or ""), sup.get("heartbeat")
    if when is None or (live.heartbeat and (live.heartbeat - when).total_seconds() > (0 if live.state == "running" else 60)):
        return                                    # older than Zapp's own last sign of life: about an earlier run
    if live.state == "running" and said != "stopped":
        return
    if said == "stopped":
        live.stopped = when
        here = when.astimezone()
        live.state, live.plan = "off", None
        live.schedule_words = f"Stopped on request, {here:%b} {here.day}, {S.clock(here)}. It stays off until you start it"
        live.flags.append(f"STOPPED: {live.schedule_words}")
    elif said in ("failed", "needs_confirmation") and str(sup.get("message") or "").strip():
        live.flags.append("SAYS: " + " ".join(str(sup["message"]).split())[:300])


def _inspect_safely(home: Path, **kw: Any) -> AgentLive:
    """4.24.0: one agent whose files cannot be made sense of must not take the look at all the others with it."""
    try:
        return inspect(home, **kw)
    except Exception as exc:  # noqa: BLE001
        log.exception("could not look at %s", home)
        name = kw.get("name") or agent_name(home)
        return AgentLive(name=name, home=Path(home), code=Path(home), registered=kw.get("registered", False), state="no heartbeat",
                         flags=[f"Its files could not be read ({exc.__class__.__name__})"])


def registered_homes(agents_toml: Path) -> dict[str, dict]:
    """name -> {home, heartbeat_path} from config/agents.toml (versions in that file are ignored)."""
    try:
        data = files.toml(Path(agents_toml))
    except (OSError, ValueError):
        return {}
    out: dict[str, dict] = {}
    for name, raw in (data.get("agents") or {}).items():
        if not isinstance(raw, dict) or not str(raw.get("folder") or "").strip():
            continue
        home = Path(str(raw["folder"]).strip())
        hb = str(raw.get("heartbeat_path") or "").strip()
        hb_path = (Path(hb) if Path(hb).is_absolute() else home / hb) if hb else None
        out[str(name)] = {"home": home, "heartbeat_path": hb_path}
    return out


def discover(fleet_root: Path, agents_toml: Path | None = None, *, now: datetime | None = None,
             schedule: S.Schedule | None = None) -> list[AgentLive]:
    """Every agent: the registered ones, plus any folder in the fleet folder that has a CURRENT file
    (so an agent built elsewhere shows up without anyone telling Claudia).
    3.3.1: the schedule file is read once per call (<fleet root>\\_schedules\\agent_schedule.toml) unless given."""
    global last_schedule
    now = now or utcnow()
    fleet_root = Path(fleet_root)
    if schedule is None:
        schedule = load_schedule(fleet_root)
    last_schedule = schedule
    reg = registered_homes(agents_toml) if agents_toml else {}
    out: dict[str, AgentLive] = {}
    seen_homes: set[str] = set()
    for name, info in reg.items():
        out[name.lower()] = _inspect_safely(info["home"], now=now, heartbeat_path=info["heartbeat_path"],
                                            registered=True, name=name, schedule=schedule)
        seen_homes.add(os.path.normcase(str(info["home"])))
    try:
        children = sorted(fleet_root.iterdir())
    except OSError:
        children = []
    for child in children:
        if not child.is_dir() or child.name.lower() in SKIP_FOLDERS or child.name.startswith((".", "_")):
            continue
        if os.path.normcase(str(child)) in seen_homes or not ((child / "CURRENT").is_file() or M.look(child)):
            continue
        name = agent_name(child)
        if name.lower() not in out:
            out[name.lower()] = _inspect_safely(child, now=now, schedule=schedule)
    order = {"zapp": 0, "meowth": 1}
    return sorted(out.values(), key=lambda a: (order.get(a.name.lower(), 5), a.state == ELSEWHERE, a.name.lower() == "claudia", a.name.lower()))


def find(agents: list[AgentLive], name: str) -> AgentLive | None:
    key = (name or "").strip().lower()
    for a in agents:
        if a.name.lower() == key:
            return a
    return None


def age_text(seconds: float | None) -> str:
    if seconds is None:
        return "never"
    s = int(seconds)
    if s < 90:
        return f"{s} s ago"
    if s < 5400:
        return f"{s // 60} min ago"
    if s < 172800:
        return f"{s // 3600} h ago"
    return f"{s // 86400} days ago"
