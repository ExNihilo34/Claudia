"""The workshop: agents that are still being made (4.5.0; before that the Shell page of the separate desktop apps).

An agent without an app of its own lives here until it has one. Found by itself: every folder in the fleet folder that
looks like an agent and is not one of the agents with their own app; more can be added by hand, any can be taken out.
Each one is read for what it has and what is missing, as eight steps from "just a folder" to "a finished agent".

An agent may describe itself in an optional `shell.json` in its home folder. Every key is optional, and the paths must
stay inside the agent's own folders:

    {"name": "Scout", "role": "Finds weekend deals", "health": "data/health.json", "log": "logs/scout.log",
     "status": "data/status.json", "show": [{"label": "Deals today", "file": "data/status.json", "key": "deals.today"}],
     "start": "start_scout.bat", "stop_file": "STOP", "own_app": false}

Reading only, except `request_stop`, which writes the stop file the agent named. Standard library only."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import fleet
from .safety import redact

OWN_APP = {"zapp", "meowth", "nines", "key", "claudia"}
NOT_AGENTS = {"apps", "backups", "fleet", "guides", "triumvirate", "triumvirate_runs", "tuning_lab", "strategy tracker", "node_modules"}
PRIVATE = re.compile(r"key|token|secret|passw|webhook|credential|cookie", re.IGNORECASE)
MAX_FIGURES = 16


@dataclass
class Guest:
    name: str
    home: Path
    code: Path
    version: str = ""
    role: str = ""
    state: str = "no heartbeat"
    heartbeat: str = "never"
    running: bool = False
    added: bool = False
    start: Path | None = None
    stop_file: Path | None = None
    log: Path | None = None
    figures: list[tuple[str, str]] = field(default_factory=list)
    steps: list[tuple[str, bool, str]] = field(default_factory=list)     # name, done, what to ask the builder for

    @property
    def done(self) -> int:
        return sum(1 for _, ok, _ in self.steps if ok)

    @property
    def missing(self) -> list[tuple[str, str]]:
        return [(name, ask) for name, ok, ask in self.steps if not ok]


def why_agent(folder: Path) -> str:
    """Why a folder counts as an agent; empty when it does not."""
    for name, why in (("shell.json", "describes itself"), ("CURRENT", "names its version"), ("health.json", "writes a heartbeat")):
        if (folder / name).is_file():
            return why
    try:
        names = {e.name.lower() for e in os.scandir(folder)}
    except OSError:
        return ""
    code = any(n.endswith(".py") for n in names) or any((folder / n / "__init__.py").is_file() for n in names if "." not in n)
    if code and names & {"readme.md", "readme.txt", "pyproject.toml", "requirements.txt"}:
        return "has Python code"
    return "is a version of something" if "readme.md" in names and fleet.version_of(folder) else ""


def _manifest(home: Path) -> dict:
    data = fleet.read_json(home / "shell.json", {})
    return data if isinstance(data, dict) else {}


def find(root: Path, added: list[str] = (), hidden: list[str] = ()) -> list[tuple[str, Path, bool]]:
    """(name, home, added by hand) for every agent in the workshop, by name. Several version folders are one agent."""
    out_of_it = {os.path.normcase(os.path.abspath(h)) for h in hidden}
    found: dict[str, tuple[str, Path, bool]] = {}

    def consider(folder: Path, by_hand: bool) -> None:
        about = _manifest(folder)
        name = str(about.get("name") or fleet.agent_name(folder))[:60]
        key = name.lower()
        if about.get("own_app") is True or os.path.normcase(os.path.abspath(folder)) in out_of_it:
            return
        if not by_hand and (key in OWN_APP or fleet.agent_name(folder).lower() in OWN_APP):
            return
        old = found.get(key)
        if old and not by_hand:
            mine, theirs = [((f / "CURRENT").is_file(), fleet.version_key(fleet.version_of(f) or "0")) for f in (folder, old[1])]
            if old[2] or mine <= theirs:
                return
        found[key] = (name, folder, by_hand)

    try:
        children = sorted(Path(root).iterdir())
    except OSError:
        children = []
    for child in children:
        if child.is_dir() and not child.name.startswith((".", "_")) and fleet.agent_name(child).lower() not in NOT_AGENTS and why_agent(child):
            consider(child, False)
    for text in added:
        if Path(text).is_dir():
            consider(Path(text), True)
    return sorted(found.values(), key=lambda g: g[0].lower())


def inside(home: Path, code: Path, rel: Any) -> Path | None:
    """A path a shell.json names, or None when it would lead out of the agent's own folders."""
    rel = str(rel or "").strip()
    if not rel or len(rel) > 200 or "\0" in rel or rel[0] in "/\\" or re.match(r"^[A-Za-z]:", rel) or ".." in re.split(r"[\\/]", rel):
        return None
    fits = []
    for base in (home, code):
        p = base / rel.replace("\\", "/")
        try:
            if p.resolve().is_relative_to(base.resolve()):          # a link inside the folder may still point outside
                fits.append((not p.exists(), p))
        except (OSError, ValueError):                               # no file can have such a name
            continue
    return min(fits, key=lambda f: f[0])[1] if fits else None       # the one that exists, else the first


def _words(value: Any) -> str:
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, (int, float)):
        return f"{value:,.4g}" if isinstance(value, float) and abs(value) < 1000 else f"{value:,.2f}" if isinstance(value, float) else f"{value:,}"
    if isinstance(value, list):
        return (", ".join(map(str, value)) or "none") if len(value) <= 6 and all(isinstance(x, (str, int, float)) for x in value) else f"{len(value)} items"
    return "none" if value is None else redact(str(value))[:140]


def _figures(data: Any, skip: set[str] = frozenset(), prefix: str = "", depth: int = 0, path: str = "") -> list[tuple[str, str]]:
    """What an agent writes about itself, as readable lines. A name that sounds like a key is never shown."""
    out: list[tuple[str, str]] = []
    for k, v in data.items() if isinstance(data, dict) else []:
        at = f"{path}.{k}" if path else str(k)
        if PRIVATE.search(str(k)) or at in skip or (depth == 0 and str(k) in ("ts", "timestamp", "pid", "version")):
            continue
        name = re.sub(r"[_\-.]+", " ", str(k)).strip()
        name = f"{prefix}, {name}" if prefix else name[:1].upper() + name[1:]
        out += _figures(v, skip, name, depth + 1, at) if isinstance(v, dict) and depth < 2 else [(name, _words(v))]
    return out[:MAX_FIGURES]


def _dig(data: Any, dotted: str) -> Any:
    for part in dotted.split("."):
        data = data.get(part) if isinstance(data, dict) else None
    return data


def _newest_log(home: Path, code: Path) -> Path | None:
    best: tuple[float, Path] | None = None
    for d in {code, home, code / "logs", home / "logs", code / "data", home / "data"}:
        try:
            for e in os.scandir(d):
                if e.name.lower().endswith(".log") and e.is_file() and (best is None or e.stat().st_mtime > best[0]):
                    best = (e.stat().st_mtime, Path(e.path))
        except OSError:
            continue
    return best[1] if best else None


def _start_script(home: Path, code: Path, about: dict) -> Path | None:
    if about.get("start"):
        p = inside(home, code, about["start"])
        return p if p and p.is_file() and p.suffix.lower() in (".bat", ".cmd") else None
    for base in (code, home):
        try:
            names = sorted(e.name for e in os.scandir(base) if re.match(r"(?i)^(start|run).*\.(bat|cmd)$", e.name))
        except OSError:
            continue
        if names:
            return base / names[0]
    return None


def look(name: str, home: Path, added: bool = False, now: datetime | None = None) -> Guest:
    now = now or fleet.utcnow()
    about = _manifest(home)
    code = fleet.resolve_current(home)
    beat_file = inside(home, code, about.get("health"))
    if beat_file is None and (home / "data" / "health.json").is_file() and not (code / "health.json").is_file():
        beat_file = home / "data" / "health.json"
    live = fleet.inspect(home, now=now, heartbeat_path=beat_file, name=name)
    g = Guest(name, home, code, version=live.version or fleet.version_of(code), role=redact(str(about.get("role") or ""))[:200], added=added,
              state=live.state, running=live.running, heartbeat=fleet.age_text(live.heartbeat_age_s))
    if not g.version:
        m = re.search(r'(?m)^version\s*=\s*"([^"]+)"', fleet.read_text(code / "pyproject.toml"))
        g.version = m.group(1) if m else ""
    g.start = _start_script(home, code, about)
    g.stop_file = inside(home, code, about.get("stop_file"))
    named = inside(home, code, about.get("log"))
    g.log = named if named and named.is_file() else _newest_log(home, code)
    shown: set[str] = set()
    for item in about.get("show") if isinstance(about.get("show"), list) else []:
        p = inside(home, code, item.get("file")) if isinstance(item, dict) else None
        if p and item.get("label") and item.get("key") and not PRIVATE.search(str(item["key"])):
            shown.add(str(item["key"]))
            g.figures.append((str(item["label"])[:60], _words(_dig(fleet.read_json(p, {}), str(item["key"])))))
    status = inside(home, code, about.get("status")) or next((p for p in (code / "status.json", home / "status.json", home / "data" / "status.json") if p.is_file()), None)
    have = {k for k, _ in g.figures}
    for source in (fleet.read_json(status, {}) if status else {}, fleet.read_json(live.health_path, {}) if live.health_path else {}):
        g.figures += [(k, v) for k, v in _figures(source, shown) if k not in have and not have.add(k)]
    g.figures = g.figures[:MAX_FIGURES]

    def has(*names: str) -> bool:
        return any((d / n).is_file() for d in (code, home) for n in names)
    tests = any((d / "tests").is_dir() for d in (code, home))
    g.steps = [
        ("Has a version number", bool(g.version), "Give it a version number, and put that number in the name of its folder."),
        ("Says what it is", bool(g.role) or has("README.md", "README.txt"), "Write a README that says in plain language what it does and how to start it."),
        ("Can be started", g.start is not None, "Add a start script (a .bat file) that starts it with one double-click."),
        ("Shows that it is alive", live.heartbeat is not None, "Write a heartbeat: a health.json with the time, its version and its process number, once a minute."),
        ("Keeps a log", g.log is not None, "Write a log file to a logs folder, without keys or personal data in it."),
        ("Can be stopped safely", g.stop_file is not None, "Watch for a file named STOP in its folder and finish cleanly when it appears; name it as stop_file in shell.json."),
        ("Has tests", tests, "Add tests for its most important behaviour, in a tests folder, that run without keys or network."),
        ("Keeps a list of changes", has("CHANGELOG.md"), "Keep a CHANGELOG.md with one line for every version."),
    ]
    return g


def all_guests(root: Path, added: list[str] = (), hidden: list[str] = (), now: datetime | None = None) -> list[Guest]:
    return [look(name, home, by_hand, now) for name, home, by_hand in find(root, added, hidden)]


def stop_is_set(g: Guest) -> bool:
    return bool(g.stop_file and g.stop_file.exists())


def request_stop(g: Guest) -> Path:
    """Ask an agent to stop, by writing the file it said it watches for."""
    if g.stop_file is None:
        raise ValueError(f"{g.name} has not said how to stop it.")
    if not g.stop_file.exists():
        g.stop_file.parent.mkdir(parents=True, exist_ok=True)
        g.stop_file.write_text(f"{fleet.utcnow():%Y-%m-%dT%H:%M:%S+00:00} stop requested in Claudia's window\n", encoding="utf-8")
    return g.stop_file


def request_text(g: Guest) -> str:
    """The missing steps, written as a request to the builder."""
    if not g.missing:
        return ""
    return f"Make {g.name} a finished agent without changing what it does. It still needs:\n" + "\n".join(f"- {ask}" for _, ask in g.missing)
