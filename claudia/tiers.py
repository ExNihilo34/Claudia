"""Evolve risk tiers, decided from paths by config files.

The rules, in order:
1. A touched path that matches config/locked.toml, or one of Claudia's built-in locks, gives
   tier 3. So does a locked *setting* named in the requested change. Such a proposal is rejected
   with the stated reason.
2. Otherwise the tier is the highest one whose rule matches a touched path. config/tiers.toml may
   use either format, or both: ``[tiers] tierN = [globs]`` and
   ``[[rules]] match = "...", tier = N``. A ``[[rules]]`` match is a glob, or a substring of a
   touched path.
3. Otherwise the tier is the model's suggestion, if one was given, else tier 1.
4. A ``[[rules]]`` entry whose text appears in the requested change may RAISE the tier. It never
   lowers it, because the description is free text and is never trusted to lower risk.
5. The result is never below the agent's floor in config/agents.toml (``tier_floor`` or
   ``minimum_tier``). It is also never below the built-in floors (Zapp and Claudia: tier 2), which
   no config file or Discord command can lower.

Pure: these functions only read config files and never write.
"""

from __future__ import annotations

import fnmatch
import math
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

SELF_NAME = "claudia"
SELF_MIN_TIER = 2
DEFAULT_UNMATCHED_TIER = 1

# Floors applied in code after the config is read: config and Discord can raise them, never lower them.
BUILTIN_FLOORS: dict[str, int] = {"Zapp": 2, "Claudia": 2}

# 3.0.0: Claudia's own code (which now includes the builder) and the builder's settings are locked in code,
# on top of whatever the owner lists in config/locked.toml. No Evolve job may automate a change to them.
BUILTIN_LOCKED = ("**/Claudia_v*/**", "**/triumvirate/**", "**/config/triumvirate.toml")
BUILTIN_LOCKED_REASON = "Claudia's own code and the bundled builder are locked in code"
OWNER_LOCKED_REASON = "locked by the owner in config/locked.toml"
# A locked.toml that cannot be read fails closed: every path counts as locked.
UNREADABLE_LOCK_PATTERN = "**"

_GLOB_CHARS = frozenset("*?[")
_ENTRY_KEYS = ("path", "pattern", "glob", "setting", "reason")
_PATH_KEYS = ("path", "paths", "pattern", "patterns", "glob", "globs")
_SETTING_KEYS = ("setting", "settings")
_MATCH_KEYS = ("match", "pattern", "patterns", "path", "paths", "glob")
_FLOOR_KEYS = ("tier_floor", "minimum_tier", "min_tier")


@dataclass(frozen=True)
class TriageDecision:
    """The code's verdict on one proposal. accepted=False means it is never built."""

    accepted: bool
    tier: int
    reason: str
    locked_path: str | None = None


@dataclass(frozen=True)
class _Lock:
    pattern: str
    reason: str
    setting: bool = False


@dataclass(frozen=True)
class _Rule:
    pattern: str
    tier: int
    loose: bool = False  # [[rules]] entries: substring match on paths and on the requested change


def _config_dir(config_dir: Path | None) -> Path:
    return Path(config_dir) if config_dir is not None else Path.cwd() / "config"


def _read_checked(path: Path) -> dict | None:
    """The TOML data; {} for a missing file; None for a file that exists but cannot be read."""
    path = Path(path)
    if not path.is_file():
        return {}
    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return None


def _read(path: Path) -> dict:
    data = _read_checked(path)
    return data if isinstance(data, dict) else {}


def normalise_path(path: str) -> str:
    p = str(path).strip().replace("\\", "/").lower()
    while "//" in p:
        p = p.replace("//", "/")
    while p.startswith("./"):
        p = p[2:]
    return p


def _is_absolute(p: str) -> bool:
    return p.startswith("/") or (len(p) > 1 and p[1] == ":")


def _has_glob(pattern: str) -> bool:
    return any(ch in _GLOB_CHARS for ch in pattern)


def match_pattern(path: str, pattern: str) -> bool:
    """Case-insensitive glob match of a normalised path against one pattern."""
    p = normalise_path(path)
    pat = normalise_path(pattern)
    if not p or not pat:
        return False
    base = p.rsplit("/", 1)[-1]
    if fnmatch.fnmatchcase(p, pat):
        return True
    if pat.endswith("/**"):
        root = pat[:-3]
        if p == root or fnmatch.fnmatchcase(p, root):
            return True
    if pat.startswith("**/"):
        rest = pat[3:]
        if fnmatch.fnmatchcase(base, rest) or fnmatch.fnmatchcase(p, rest):
            return True
    if "/" not in pat:
        if fnmatch.fnmatchcase(base, pat):
            return True
    if not _is_absolute(pat):
        # A relative pattern also matches the same sub-path inside any folder.
        if fnmatch.fnmatchcase(p, "*/" + pat):
            return True
        if pat.endswith("/**") and fnmatch.fnmatchcase(p, "*/" + pat[:-3]):
            return True
    return False


def _patterns(value: object) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, (list, tuple)):
        return [str(v) for v in value if isinstance(v, str)]
    return []


def _valid_tier(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value <= 3 else None
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return _valid_tier(int(value))
    return None


# ----------------------------------------------------------------------------------------------- locks

def _collect_locks(value: object, reason: str, out: list[_Lock], setting: bool = False) -> None:
    """Read both locked.toml formats: ``[locked] patterns = [...]`` (plus any other list keys) and
    ``[[locked]] path = "...", reason = "..."`` (``setting``/``settings`` name locked settings)."""
    if isinstance(value, str):
        if value.strip():
            out.append(_Lock(value.strip(), reason, setting))
        return
    if isinstance(value, (list, tuple)):
        for item in value:
            _collect_locks(item, reason, out, setting)
        return
    if not isinstance(value, dict):
        return
    own = value.get("reason")
    why = own.strip() if isinstance(own, str) and own.strip() else reason
    if any(key in value for key in _ENTRY_KEYS):
        # One entry: only its path and setting keys are patterns (never its reason or notes).
        for key in _PATH_KEYS:
            if key in value:
                _collect_locks(value[key], why, out, setting)
        for key in _SETTING_KEYS:
            if key in value:
                _collect_locks(value[key], why, out, True)
        return
    # A section: every list or string value is a pattern (the 2.x/3.x behaviour).
    for key, val in value.items():
        _collect_locks(val, why, out, setting or str(key).lower() in _SETTING_KEYS)


def _owner_locks(path: Path) -> list[_Lock]:
    data = _read_checked(path)
    if data is None:
        return [_Lock(UNREADABLE_LOCK_PATTERN,
                      f"{Path(path).name} could not be read, so every path is treated as locked")]
    out: list[_Lock] = []
    _collect_locks(data.get("locked", data), OWNER_LOCKED_REASON, out)
    return out


def _all_locks(path: Path) -> list[_Lock]:
    return _owner_locks(path) + [_Lock(p, BUILTIN_LOCKED_REASON) for p in BUILTIN_LOCKED]


def load_locked(path: Path) -> list[tuple[str, str]]:
    """The owner's locks from one locked.toml as (pattern, reason) pairs (built-in locks not included)."""
    return [(lk.pattern, lk.reason) for lk in _owner_locks(Path(path))]


def _owner_locked_patterns(config_dir: Path | None = None) -> list[str]:
    return [lk.pattern for lk in _owner_locks(_config_dir(config_dir) / "locked.toml")]


def locked_patterns(config_dir: Path | None = None) -> list[str]:
    return _owner_locked_patterns(config_dir) + list(BUILTIN_LOCKED)


def first_locked_match(path: str, patterns: Iterable[str]) -> str | None:
    for pat in patterns:
        if match_pattern(path, pat):
            return pat
    return None


def is_locked(path: str, config_dir: Path | None = None) -> bool:
    return first_locked_match(str(path), locked_patterns(config_dir)) is not None


def _word_in(word: str, text_lower: str) -> bool:
    needle = word.strip().lower()
    if not needle:
        return False
    return re.search(r"(?<![a-z0-9_])" + re.escape(needle) + r"(?![a-z0-9_])", text_lower) is not None


def _lock_hit(paths: list[str], change: str, locks: list[_Lock]) -> tuple[str, _Lock] | None:
    for p in paths:
        for lk in locks:
            if match_pattern(p, lk.pattern):
                return p, lk
    text = str(change or "").lower()
    if text:
        for lk in locks:
            if lk.setting and not _has_glob(lk.pattern) and _word_in(lk.pattern, text):
                return lk.pattern, lk
    return None


# ----------------------------------------------------------------------------------------------- rules

def _rules_from(data: dict, target_agent: str | None) -> list[_Rule]:
    out: list[_Rule] = []
    target = (target_agent or "").strip().lower()

    def take(table: object) -> None:
        if not isinstance(table, dict):
            return
        for tier in (0, 1, 2):
            for pat in _patterns(table.get(f"tier{tier}")):
                if pat.strip():
                    out.append(_Rule(pat.strip(), tier))

    section = data.get("tiers", {})
    take(section)
    if target:
        if isinstance(section, dict):
            for key, val in section.items():
                if isinstance(val, dict) and str(key).lower() == target:
                    take(val)
        agents = data.get("agents", {})
        if isinstance(agents, dict):
            for key, val in agents.items():
                if isinstance(val, dict) and str(key).lower() == target:
                    take(val)

    rules = data.get("rules", [])
    if isinstance(rules, dict):
        rules = [rules]
    if isinstance(rules, list):
        for item in rules:
            if not isinstance(item, dict):
                continue
            agent = item.get("agent")
            if isinstance(agent, str) and agent.strip() and agent.strip().lower() != target:
                continue
            tier = _valid_tier(item.get("tier"))
            if tier is None:
                tier = 2  # a malformed tier is read conservatively
            for key in _MATCH_KEYS:
                for pat in _patterns(item.get(key)):
                    if pat.strip():
                        out.append(_Rule(pat.strip(), tier, loose=True))
    return out


def load_tier_rules(path: Path, target_agent: str | None = None) -> list[tuple[str, int]]:
    """(pattern, tier) pairs from one tiers.toml, in either format."""
    return [(r.pattern, r.tier) for r in _rules_from(_read(Path(path)), target_agent)]


def _path_hits(rule: _Rule, path: str) -> bool:
    if match_pattern(path, rule.pattern):
        return True
    if rule.loose and not _has_glob(rule.pattern):
        needle = normalise_path(rule.pattern)
        return bool(needle) and needle in normalise_path(path)
    return False


def _text_hits(rule: _Rule, text_lower: str) -> bool:
    if not rule.loose or _has_glob(rule.pattern):
        return False
    needle = rule.pattern.strip().lower()
    return bool(needle) and needle in text_lower


# ---------------------------------------------------------------------------------------------- floors

def load_floors(path: Path) -> dict[str, int]:
    """Per-agent floors from agents.toml (``tier_floor`` or ``minimum_tier``). Malformed -> 2."""
    data = _read(Path(path))
    agents = data.get("agents", {})
    out: dict[str, int] = {}
    if isinstance(agents, dict):
        for name, val in agents.items():
            if not isinstance(val, dict):
                continue
            found: list[int] = []
            for key in _FLOOR_KEYS:
                if key in val:
                    t = _valid_tier(val[key])
                    found.append(t if t is not None else 2)
            if found:
                out[str(name)] = max(found)
    return out


def _floor_for(target_agent: str, floors: dict[str, int]) -> int:
    name = str(target_agent or "").strip().lower()
    floor = 0
    for key, val in floors.items():
        if key.strip().lower() == name:
            floor = max(floor, int(val))
    for key, val in BUILTIN_FLOORS.items():
        if key.lower() == name:
            floor = max(floor, int(val))
    if name == SELF_NAME:
        floor = max(floor, SELF_MIN_TIER)
    return floor


def tier_floor(target_agent: str, config_dir: Path | None = None) -> int:
    return _floor_for(target_agent, load_floors(_config_dir(config_dir) / "agents.toml"))


# ---------------------------------------------------------------------------------------------- decide

def _decide(target_agent: str, change: str, paths: list[str], locks: list[_Lock], rules: list[_Rule],
            floors: dict[str, int], suggested: int | None) -> TriageDecision:
    hit = _lock_hit(paths, change, locks)
    if hit is not None:
        where, lk = hit
        kind = "setting" if lk.setting else "pattern"
        return TriageDecision(
            accepted=False, tier=3,
            reason=(f"Tier 3 (locked): '{where}' matches locked {kind} '{lk.pattern}' ({lk.reason}); "
                    f"this is never automated."),
            locked_path=where,
        )

    path_best: int | None = None
    path_why = ""
    for rule in rules:
        for p in paths:
            if _path_hits(rule, p) and (path_best is None or rule.tier > path_best):
                path_best, path_why = rule.tier, f"'{p}' matches tier {rule.tier} rule '{rule.pattern}'"

    if path_best is not None:
        best, why = path_best, path_why
    else:
        s = _valid_tier(suggested)
        if s is not None:
            best, why = s, f"no path rule matched; using the suggested tier {s}"
        else:
            best, why = DEFAULT_UNMATCHED_TIER, (
                f"no path rule matched; defaulting to tier {DEFAULT_UNMATCHED_TIER}")

    text = str(change or "").lower()
    if text:
        for rule in rules:
            if rule.tier > best and _text_hits(rule, text):
                best, why = rule.tier, (f"the requested change mentions '{rule.pattern}' "
                                        f"(tier {rule.tier} rule)")

    floor = _floor_for(target_agent, floors)
    if best < floor:
        why += f"; raised to {target_agent}'s tier floor {floor}"
        best = floor
    if best >= 3:
        return TriageDecision(False, 3, f"Tier 3: {why}; Tier 3 changes are never built.", None)
    return TriageDecision(True, best, f"Tier {best}: {why}.", None)


def _clean_paths(touched_paths: Iterable[str] | None) -> list[str]:
    return [str(p) for p in (touched_paths or []) if str(p).strip()]


def triage_paths(target_agent: str, requested_change: str, touched_paths: list[str], *,
                 tiers_path: Path, agents_path: Path, locked_path: Path) -> TriageDecision:
    """Tier one proposal from explicit config files. Locked paths and settings are rejected with a reason."""
    tiers_path, agents_path, locked_path = Path(tiers_path), Path(agents_path), Path(locked_path)
    return _decide(
        target_agent, requested_change, _clean_paths(touched_paths),
        _all_locks(locked_path), _rules_from(_read(tiers_path), target_agent),
        load_floors(agents_path), None,
    )


def assign_tier(
    target_agent: str,
    touched_paths: list[str],
    description: str,
    suggested: int | None = None,
    config_dir: Path | None = None,
) -> tuple[int, str]:
    """Return (tier, reason). Pure: reads only config files, never writes. Locked -> tier 3."""
    cd = _config_dir(config_dir)
    decision = _decide(
        target_agent, description, _clean_paths(touched_paths),
        _all_locks(cd / "locked.toml"), _rules_from(_read(cd / "tiers.toml"), target_agent),
        load_floors(cd / "agents.toml"), suggested,
    )
    return decision.tier, decision.reason
