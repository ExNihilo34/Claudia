"""Fleet registry parsed from config/agents.toml.

Example entry::

    [agents.Key]
    folder = 'C:\\AI Agent\\Key'
    start_command = ['C:\\AI Agent\\Key\\start_key.bat']   # or a single string
    channel_id = 123
    bot_user_id = 456
    tier_floor = 1
    side_effect_tier = 2
    version = "1.0.0"
    [agents.Key.editable.max_items]
    file = "settings.json"
    min = 1
    max = 50
    type = "int"
    [agents.Key.metric_sources.orders_per_week]
    path = "logs/metrics.jsonl"
    direction = "higher"
"""

from __future__ import annotations

import math
import re
import shlex
from dataclasses import dataclass, field
from pathlib import Path

from claudia import files
from claudia.config import ConfigError, load_toml

_VERSION_RE = re.compile(r"_v(\d+\.\d+\.\d+)$", re.IGNORECASE)
_PLACEHOLDER_RE = re.compile(r"placeholder|<[^>]*>|changeme|todo", re.IGNORECASE)
_EXEC_SUFFIXES = {".bat", ".cmd", ".exe", ".py", ".ps1"}
_TYPES = {"int", "float", "bool", "str"}


def _is_placeholder(value: object) -> bool:
    return isinstance(value, str) and bool(_PLACEHOLDER_RE.search(value))


def _parse_id(value: object) -> int:
    if isinstance(value, bool):
        return 0
    if isinstance(value, int):
        return value if value > 0 else 0
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return 0


def _parse_command(value: object) -> list[str]:
    if isinstance(value, list):
        return [str(v) for v in value if str(v).strip()]
    if not isinstance(value, str) or not value.strip():
        return []
    text = value.strip()
    unquoted = text.strip('"')
    if Path(unquoted).suffix.lower() in _EXEC_SUFFIXES and '"' not in unquoted:
        return [unquoted]
    parts = shlex.split(text, posix=False)
    return [p[1:-1] if len(p) >= 2 and p[0] == p[-1] == '"' else p for p in parts]


def _bounded_int(raw: dict, key: str, default: int, name: str) -> int:
    value = raw.get(key, default)
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 3:
        raise ConfigError(f"agents.toml: {name}.{key} must be a whole number 0-3, got {value!r}.")
    return value


def _resolve(folder: Path | None, value: object) -> Path | None:
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    p = Path(str(value))
    if not p.is_absolute() and folder is not None:
        p = folder / p
    return p


def _finite_bound(name: str, key: str, value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"agents.toml: editable {name}.{key} must be a number.")
    value = float(value)
    if not math.isfinite(value):
        raise ConfigError(f"agents.toml: editable {name}.{key} must be finite.")
    return value


@dataclass
class AgentEntry:
    """One registered agent. current_folder(), current_version(), health_file() and
    missing_fields() are methods; everything else is a plain field."""

    name: str
    folder: Path | None
    start_command: list[str] = field(default_factory=list)
    channel_id: int = 0
    bot_user_id: int = 0
    heartbeat_path: Path | None = None
    log_path: Path | None = None   # the agent's own log, read (never written) for health answers
    editable: dict[str, dict] = field(default_factory=dict)
    metric_sources: dict[str, dict] = field(default_factory=dict)
    tier_floor: int = 0
    side_effect_tier: int = 1
    version: str = "1.0.0"
    package: str = ""
    summary: str = ""
    current_file: Path | None = None
    changelog: Path | None = None
    is_self: bool = False
    raw: dict = field(default_factory=dict)

    def current_folder(self) -> Path:
        """Folder of the running version: CURRENT's value, else the registered folder."""
        if self.folder is None:
            raise ConfigError(f"Agent {self.name} has no folder in config/agents.toml.")
        if self.current_file is not None and self.current_file.is_file():
            try:
                value = files.text(self.current_file).strip()
            except (OSError, ValueError) as exc:
                raise ConfigError(f"{self.name}'s CURRENT file cannot be read ({exc.__class__.__name__}).") from exc
            if len(value) > 300 or not value.isprintable():
                raise ConfigError(f"{self.name}'s CURRENT file is damaged: it holds no folder name.")
            if value:
                p = Path(value)
                if p.is_absolute() or re.match(r"^[A-Za-z]:[\\/]", value):
                    return p
                # 3.0.0: agents built elsewhere keep versions inside the home (Meowth) or home\releases (Zapp).
                for candidate in (self.folder.parent / value, self.folder / value, self.folder / "releases" / value):
                    if candidate.is_dir():
                        return candidate
                return self.folder.parent / value
        return self.folder

    def current_version(self) -> str:
        try:
            name = self.current_folder().name
        except ConfigError:
            return self.version
        m = _VERSION_RE.search(name)
        return m.group(1) if m else self.version

    def health_file(self) -> Path:
        """health.json path: explicit heartbeat_path, else <current folder>/health.json."""
        if self.heartbeat_path is not None:
            return self.heartbeat_path
        in_code = self.current_folder() / "health.json"
        # 3.0.0: Claudia herself (and agents like Meowth) write the heartbeat in the home folder, not the code folder.
        if self.folder is not None and (self.is_self or not in_code.exists()) and (self.folder / "health.json").exists():
            return self.folder / "health.json"
        return in_code

    def missing_fields(self) -> list[str]:
        missing: list[str] = []
        if self.folder is None or _is_placeholder(str(self.folder)):
            missing.append("folder")
        if not self.start_command or any(_is_placeholder(c) for c in self.start_command):
            missing.append("start_command")
        if not self.channel_id:
            missing.append("channel_id")
        if not self.is_self and not self.bot_user_id:
            missing.append("bot_user_id")
        return missing


def _parse_entry(name: str, raw: dict) -> AgentEntry:
    if not isinstance(raw, dict):
        raise ConfigError(f"agents.toml: [agents.{name}] must be a table.")
    folder_raw = str(raw.get("folder", "") or "").strip()
    folder = Path(folder_raw) if folder_raw else None
    is_self = bool(raw.get("self", False)) or name.lower() == "claudia"

    tier_floor = _bounded_int(raw, "tier_floor", 0, name)
    if is_self:
        tier_floor = max(tier_floor, 2)
    side_effect_tier = _bounded_int(raw, "side_effect_tier", 1, name)

    editable: dict[str, dict] = {}
    for key, spec in (raw.get("editable", {}) or {}).items():
        if not isinstance(spec, dict) or not spec.get("file"):
            raise ConfigError(f"agents.toml: editable {name}.{key} needs a 'file'.")
        lo = _finite_bound(name, f"{key}.min", spec.get("min"))
        hi = _finite_bound(name, f"{key}.max", spec.get("max"))
        if lo is not None and hi is not None and lo > hi:
            raise ConfigError(f"agents.toml: editable {name}.{key} has min above max.")
        typ = str(spec.get("type", "float")).lower()
        if typ not in _TYPES:
            raise ConfigError(f"agents.toml: editable {name}.{key} type must be one of {sorted(_TYPES)}.")
        entry = dict(spec)
        entry.update({"file": _resolve(folder, spec["file"]), "min": lo, "max": hi, "type": typ})
        entry.setdefault("key", key)
        editable[str(key)] = entry

    metrics: dict[str, dict] = {}
    raw_metrics = raw.get("metric_sources", {}) or {}
    if isinstance(raw_metrics, list):
        converted: dict[str, object] = {}
        for i, item in enumerate(raw_metrics):
            if isinstance(item, dict):
                mname = str(item.get("metric", "") or f"source{i}")
            elif isinstance(item, str):
                mname = f"source{i}"
            else:
                raise ConfigError(f"agents.toml: metric source {name}[{i}] must be a table or a path.")
            converted[mname] = item
        raw_metrics = converted
    if not isinstance(raw_metrics, dict):
        raise ConfigError(f"agents.toml: {name}.metric_sources must be a table or a list of tables.")
    for metric, spec in raw_metrics.items():
        if isinstance(spec, str):
            spec = {"path": spec}
        if not isinstance(spec, dict) or not spec.get("path"):
            raise ConfigError(f"agents.toml: metric source {name}.{metric} needs a 'path'.")
        direction = str(spec.get("direction", "higher")).lower()
        if direction not in {"higher", "lower"}:
            raise ConfigError(f"agents.toml: metric {name}.{metric} direction must be 'higher' or 'lower'.")
        entry = dict(spec)
        entry.update({"path": _resolve(folder, spec["path"]), "direction": direction})
        metrics[str(metric)] = entry

    current_file = _resolve(folder, raw.get("current_file")) or (folder / "CURRENT" if folder else None)
    changelog = _resolve(folder, raw.get("changelog")) or (folder / "CHANGELOG.md" if folder else None)

    return AgentEntry(
        name=name,
        folder=folder,
        start_command=_parse_command(raw.get("start_command")),
        channel_id=_parse_id(raw.get("channel_id")),
        bot_user_id=_parse_id(raw.get("bot_user_id")),
        heartbeat_path=_resolve(folder, raw.get("heartbeat_path")),
        log_path=_resolve(folder, raw.get("log_path")),
        editable=editable,
        metric_sources=metrics,
        tier_floor=tier_floor,
        side_effect_tier=side_effect_tier,
        version=str(raw.get("version", "1.0.0") or "1.0.0"),
        package=str(raw.get("package", "") or name.lower()),
        summary=str(raw.get("summary", "") or f"{name} agent"),
        current_file=current_file,
        changelog=changelog,
        is_self=is_self,
        raw=dict(raw),
    )


class Registry:
    """All registered agents keyed by name (lookups are case-insensitive)."""

    def __init__(self, agents: dict[str, AgentEntry] | None = None) -> None:
        self.agents: dict[str, AgentEntry] = dict(agents or {})

    @classmethod
    def from_dict(cls, data: dict) -> "Registry":
        section = data.get("agents", {}) or {}
        return cls({str(name): _parse_entry(str(name), raw) for name, raw in section.items()})

    @classmethod
    def load(cls, path: Path) -> "Registry":
        return cls.from_dict(load_toml(Path(path)))

    def get(self, name: str) -> AgentEntry:
        key = (name or "").strip().lower()
        for agent_name, entry in self.agents.items():
            if agent_name.lower() == key:
                return entry
        known = ", ".join(self.agents) or "none"
        raise KeyError(f"No agent named '{name}' in config/agents.toml (known: {known}).")

    def has(self, name: str) -> bool:
        try:
            self.get(name)
            return True
        except KeyError:
            return False

    def fleet(self) -> list[str]:
        """All registered agent names, Claudia included."""
        return list(self.agents)

    def self_entry(self) -> AgentEntry | None:
        for entry in self.agents.values():
            if entry.is_self:
                return entry
        return None

    def by_bot_id(self, user_id: int | str) -> str | None:
        uid = _parse_id(user_id)
        if not uid:
            return None
        for name, entry in self.agents.items():
            if entry.bot_user_id == uid:
                return name
        return None

    def by_channel(self, channel_id: int | str) -> str | None:
        cid = _parse_id(channel_id)
        if not cid:
            return None
        for name, entry in self.agents.items():
            if entry.channel_id == cid:
                return name
        return None
