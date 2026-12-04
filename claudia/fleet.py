"""Live view of the fleet, read straight from each agent's own files (new in 3.0.0).

Claudia 2 trusted the version numbers typed into config/agents.toml, which went stale as soon as an agent
was upgraded anywhere else (a Claude chat, Claude Code, a project thread, an installer .bat). This module
never trusts a typed number. For every agent it reads:

* the agent's home folder (from agents.toml, plus any folder in the fleet folder that has a CURRENT file),
* CURRENT -> the code folder that is running (absolute, or relative to the home, home\\releases or the
  fleet folder: the agents do not all use the same layout),
* health.json -> the heartbeat each agent writes every few seconds (version, time, process id).

Read-only and standard library only, so the desktop app can use it without Discord or any key.
"""

from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath

VERSION_RE = re.compile(r"_v(\d+\.\d+\.\d+)$", re.IGNORECASE)
RUNNING_MAX_AGE_S = 300.0          # same 5 minutes Claudia 2's doctor used
SKIP_FOLDERS = {"apps", "backups", "fleet", "triumvirate", "triumvirate_runs", "guides", "tuning_lab",
                "_to_delete", "anomalyflagger"}
TRADERS = ("zapp", "meowth")       # real-money agents: the only ones with an emergency stop


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def read_json(path: Path, default=None):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return default


def read_text(path: Path, limit: int = 4000) -> str:
    try:
        return Path(path).read_text(encoding="utf-8-sig", errors="replace")[:limit]
    except OSError:
        return ""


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


def resolve_current(home: Path) -> Path:
    """The code folder CURRENT points at. Falls back to the home folder itself."""
    home = Path(home)
    value = read_text(home / "CURRENT", 600).strip().strip('"')
    if not value:
        return home
    windows_abs = bool(re.match(r"^[A-Za-z]:[\\/]", value))
    leaf = PureWindowsPath(value).name
    if windows_abs or Path(value).is_absolute():
        # An absolute path wins; if that folder has moved, look for the same folder name near the home.
        candidates = [Path(value), home / "releases" / leaf, home / leaf, home.parent / leaf]
    else:
        candidates = [home / value, home / "releases" / value, home.parent / value]
    for c in candidates:
        if c.is_dir():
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
    state: str = "unknown"            # running | not responding | no heartbeat
    flags: list[str] = field(default_factory=list)   # plain-language notes, e.g. "HALTED"
    newest_on_disk: str = ""
    registered: bool = False

    @property
    def is_trader(self) -> bool:
        return self.name.lower() in TRADERS

    @property
    def running(self) -> bool:
        return self.state == "running"


def _freshest_health(paths: list[Path]) -> tuple[Path | None, dict]:
    best: tuple[datetime, Path, dict] | None = None
    for p in paths:
        data = read_json(p)
        if not isinstance(data, dict):
            continue
        ts = parse_ts(data.get("ts") or data.get("timestamp"))
        if ts and (best is None or ts > best[0]):
            best = (ts, p, data)
    return (best[1], best[2]) if best else (None, {})


def inspect(home: Path, *, now: datetime | None = None, heartbeat_path: Path | None = None,
            registered: bool = False, name: str | None = None) -> AgentLive:
    now = now or utcnow()
    home = Path(home)
    code = resolve_current(home)
    live = AgentLive(name=name or agent_name(home), home=home, code=code, registered=registered,
                     current_version=version_of(code))
    paths = [code / "health.json", home / "health.json"]
    if heartbeat_path:
        paths.insert(0, Path(heartbeat_path))
    live.health_path, data = _freshest_health(paths)
    if data:
        live.heartbeat = parse_ts(data.get("ts") or data.get("timestamp"))
        live.version = str(data.get("version") or "")
        pid = data.get("pid")
        live.pid = pid if isinstance(pid, int) and not isinstance(pid, bool) else None
    if live.heartbeat:
        live.heartbeat_age_s = max(0.0, (now - live.heartbeat).total_seconds())
        live.state = "running" if live.heartbeat_age_s <= RUNNING_MAX_AGE_S else "not responding"
    else:
        live.state = "no heartbeat"
    if not live.version or live.state != "running":
        live.version = live.version if live.state == "running" else (live.current_version or live.version)
    releases = release_folders(home)
    if releases:
        live.newest_on_disk = version_of(releases[-1])
    if live.state == "running" and live.current_version and live.version and live.version != live.current_version:
        live.flags.append(f"CURRENT names {live.current_version} but {live.version} is running (restart pending)")
    if live.newest_on_disk and version_key(live.newest_on_disk) > version_key(live.current_version or "0"):
        live.flags.append(f"{live.newest_on_disk} is built but not switched on")
    low = live.name.lower()
    if low == "meowth" and (home / "HALT").exists():
        first = read_text(home / "HALT", 300).strip().splitlines()
        live.flags.append("HALTED: " + (first[0] if first else "no reason recorded"))
    if low == "zapp" and (home / "data" / "control" / "stop.request").exists():
        live.flags.append("STOP requested: Zapp is shutting down")
    return live


def registered_homes(agents_toml: Path) -> dict[str, dict]:
    """name -> {home, heartbeat_path} from config/agents.toml (versions in that file are ignored)."""
    try:
        with Path(agents_toml).open("rb") as fh:
            data = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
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


def discover(fleet_root: Path, agents_toml: Path | None = None, *, now: datetime | None = None) -> list[AgentLive]:
    """Every agent: the registered ones, plus any folder in the fleet folder that has a CURRENT file
    (so an agent built elsewhere shows up without anyone telling Claudia)."""
    now = now or utcnow()
    fleet_root = Path(fleet_root)
    reg = registered_homes(agents_toml) if agents_toml else {}
    out: dict[str, AgentLive] = {}
    seen_homes: set[str] = set()
    for name, info in reg.items():
        out[name.lower()] = inspect(info["home"], now=now, heartbeat_path=info["heartbeat_path"],
                                    registered=True, name=name)
        seen_homes.add(os.path.normcase(str(info["home"])))
    try:
        children = sorted(fleet_root.iterdir())
    except OSError:
        children = []
    for child in children:
        if not child.is_dir() or child.name.lower() in SKIP_FOLDERS or child.name.startswith((".", "_")):
            continue
        if os.path.normcase(str(child)) in seen_homes or not (child / "CURRENT").is_file():
            continue
        name = agent_name(child)
        if name.lower() not in out:
            out[name.lower()] = inspect(child, now=now)
    order = {"zapp": 0, "meowth": 1}
    return sorted(out.values(), key=lambda a: (order.get(a.name.lower(), 5), a.name.lower() == "claudia", a.name.lower()))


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
