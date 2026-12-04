"""Evolve risk tiers, decided from paths by config files.

The rules, in order:
1. If any touched path matches config/locked.toml, the tier is 3.
2. Otherwise the tier is the highest one in config/tiers.toml with a matching pattern.
3. Otherwise the tier is the model's suggestion, if one was given.
4. The result is never below the agent's tier floor in config/agents.toml.
5. Claudia herself is never below tier 2.

The description is free text and is never used to lower a tier.
"""

from __future__ import annotations

import fnmatch
import math
import tomllib
from pathlib import Path
from typing import Iterable

SELF_NAME = "claudia"
SELF_MIN_TIER = 2
DEFAULT_UNMATCHED_TIER = 1


def _config_dir(config_dir: Path | None) -> Path:
    return Path(config_dir) if config_dir is not None else Path.cwd() / "config"


def _read(path: Path) -> dict:
    if not path.is_file():
        return {}
    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError):
        return {}


def normalise_path(path: str) -> str:
    p = str(path).strip().replace("\\", "/").lower()
    while "//" in p:
        p = p.replace("//", "/")
    while p.startswith("./"):
        p = p[2:]
    return p


def _is_absolute(p: str) -> bool:
    return p.startswith("/") or (len(p) > 1 and p[1] == ":")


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


# 3.0.0: Claudia's own code (which now includes the builder) and the builder's settings are locked in code,
# on top of whatever the owner lists in config/locked.toml. No Evolve job may automate a change to them.
BUILTIN_LOCKED = ("**/Claudia_v*/**", "**/triumvirate/**", "**/config/triumvirate.toml")


def locked_patterns(config_dir: Path | None = None) -> list[str]:
    return _owner_locked_patterns(config_dir) + list(BUILTIN_LOCKED)


def _owner_locked_patterns(config_dir: Path | None = None) -> list[str]:
    data = _read(_config_dir(config_dir) / "locked.toml")
    section = data.get("locked", data)
    pats: list[str] = []
    if isinstance(section, dict):
        pats.extend(_patterns(section.get("patterns")))
        for key, val in section.items():
            if key != "patterns":
                pats.extend(_patterns(val))
    return pats


def first_locked_match(path: str, patterns: Iterable[str]) -> str | None:
    for pat in patterns:
        if match_pattern(path, pat):
            return pat
    return None


def is_locked(path: str, config_dir: Path | None = None) -> bool:
    return first_locked_match(str(path), locked_patterns(config_dir)) is not None


def _tier_patterns(target_agent: str, config_dir: Path | None) -> dict[int, list[str]]:
    data = _read(_config_dir(config_dir) / "tiers.toml")
    section = data.get("tiers", {})
    out: dict[int, list[str]] = {0: [], 1: [], 2: []}

    def take(table: object) -> None:
        if not isinstance(table, dict):
            return
        for tier in (0, 1, 2):
            out[tier].extend(_patterns(table.get(f"tier{tier}")))

    take(section)
    if isinstance(section, dict):
        for key, val in section.items():
            if isinstance(val, dict) and key.lower() == target_agent.lower():
                take(val)
    agents = data.get("agents", {})
    if isinstance(agents, dict):
        for key, val in agents.items():
            if isinstance(val, dict) and key.lower() == target_agent.lower():
                take(val)
    return out


def _valid_tier(value: object) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value if 0 <= value <= 3 else None
    if isinstance(value, float) and math.isfinite(value) and value.is_integer():
        return _valid_tier(int(value))
    return None


def tier_floor(target_agent: str, config_dir: Path | None = None) -> int:
    data = _read(_config_dir(config_dir) / "agents.toml")
    agents = data.get("agents", {})
    floor = 0
    if isinstance(agents, dict):
        for key, val in agents.items():
            if isinstance(val, dict) and key.lower() == target_agent.lower():
                f = _valid_tier(val.get("tier_floor", 0))
                floor = f if f is not None else 2  # malformed floor -> conservative
    if target_agent.strip().lower() == SELF_NAME:
        floor = max(floor, SELF_MIN_TIER)
    return floor


def assign_tier(
    target_agent: str,
    touched_paths: list[str],
    description: str,
    suggested: int | None = None,
    config_dir: Path | None = None,
) -> tuple[int, str]:
    """Return (tier, reason). Pure: reads only config files, never writes."""
    paths = [str(p) for p in (touched_paths or []) if str(p).strip()]
    locked = locked_patterns(config_dir)
    for p in paths:
        pat = first_locked_match(p, locked)
        if pat is not None:
            return 3, f"Tier 3 (locked): '{p}' matches locked pattern '{pat}'; this is never automated."

    tiers = _tier_patterns(target_agent, config_dir)
    best: int | None = None
    why = ""
    for tier in (2, 1, 0):
        for p in paths:
            for pat in tiers[tier]:
                if match_pattern(p, pat):
                    best, why = tier, f"'{p}' matches tier {tier} pattern '{pat}'"
                    break
            if best is not None:
                break
        if best is not None:
            break

    if best is None:
        s = _valid_tier(suggested)
        if s is not None:
            best, why = s, f"no path rule matched; using the suggested tier {s}"
        else:
            best, why = DEFAULT_UNMATCHED_TIER, (
                f"no path rule matched; defaulting to tier {DEFAULT_UNMATCHED_TIER}"
            )

    floor = tier_floor(target_agent, config_dir)
    if best < floor:
        why += f"; raised to {target_agent}'s tier floor {floor}"
        best = floor
    return best, f"Tier {best}: {why}."
