"""What a new version of an agent changes, in plain words and line by line (new in 4.1.0).

Reads two code folders and never writes. Live data, logs, environments and anything that may hold a key are left out,
and lines that look like a key are hidden. `python -m claudia compare OLD NEW`, `!diff <proposal>` and the window's
"What it changes" all use this.
"""

from __future__ import annotations

import difflib
import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable

from . import safety, tiers

SKIP_DIRS = {".venv", "venv", "__pycache__", ".git", ".pytest_cache", ".ruff_cache", "node_modules", "logs", "data", "state",
             "memory", "inbox", "backups", "build", "dist"}
SKIP_FILES = {"health.json", "current", "state.json"}
TEXT = {".py", ".toml", ".json", ".md", ".txt", ".bat", ".cmd", ".ps1", ".cfg", ".ini", ".yaml", ".yml", ".html", ".css", ".js", ".csv", ".sql", ""}
MAX_FILES, MAX_BYTES, MAX_DIFF_LINES = 4000, 600_000, 3000
_URL = re.compile(r"\b(?:https?|wss?)://([A-Za-z0-9.-]+\.[A-Za-z]{2,})")
_TEST = re.compile(r"^\s*(?:async\s+)?def\s+(test_\w+)", re.M)
_VERSION_FILE = re.compile(r"(^|/)(changelog[^/]*|readme[^/]*|user_guide[^/]*|release_manifest\.json|version(\.txt)?)$", re.I)


@dataclass
class FileChange:
    path: str
    kind: str                       # added | removed | changed
    added: int = 0
    removed: int = 0
    tier: int = 1
    lines: list[str] = field(default_factory=list)       # unified diff, keys hidden
    note: str = ""                  # why there are no lines, or that they were cut


@dataclass
class Comparison:
    old: Path
    new: Path
    files: list[FileChange] = field(default_factory=list)
    settings: list[tuple[str, str, str, str]] = field(default_factory=list)      # file, name, before, after
    warnings: list[str] = field(default_factory=list)                            # worth a look before saying yes
    good: list[str] = field(default_factory=list)

    @property
    def added(self) -> int:
        return sum(f.added for f in self.files)

    @property
    def removed(self) -> int:
        return sum(f.removed for f in self.files)

    def headline(self) -> str:
        if not self.files:
            return "Nothing is different."
        n = len(self.files)
        return f"{n} file{'' if n == 1 else 's'} changed, {self.added} lines added, {self.removed} taken out."


def _files(root: Path) -> tuple[dict[str, Path], int]:
    """Relative path (forward slashes) -> file, and how many were left out because they may hold keys."""
    out: dict[str, Path] = {}
    secret = 0
    for base, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d.lower() not in SKIP_DIRS and not d.lower().endswith(".egg-info")
                         and not (Path(base) / d).is_symlink())
        for name in sorted(names):
            p = Path(base) / name
            if name.lower() in SKIP_FILES or name.lower().endswith((".pyc", ".log", ".lock", ".tmp")) or p.is_symlink():
                continue
            if name.lower() != ".env.example" and safety.is_secret_file(p) and p.suffix.lower() != ".py":
                secret += 1
                continue
            out[p.relative_to(root).as_posix()] = p
            if len(out) > MAX_FILES:
                raise ValueError(f"{root.name} has more than {MAX_FILES:,} files; that is too many to compare here.")
    return out, secret


def _text(path: Path | None) -> str | None:
    """The file's text; '' for no file; None when it is not text or too large to show."""
    if path is None:
        return ""
    if path.suffix.lower() not in TEXT or path.stat().st_size > MAX_BYTES:
        return None
    raw = path.read_bytes()
    if b"\0" in raw[:4096]:
        return None
    return raw.decode("utf-8-sig", errors="replace").replace("\r\n", "\n")


def _flat(value: Any, name: str = "") -> dict[str, Any]:
    if isinstance(value, dict):
        out: dict[str, Any] = {}
        for k, v in value.items():
            out.update(_flat(v, f"{name}.{k}" if name else str(k)))
        return out
    return {name: value}


def _settings(path: str, text: str) -> dict[str, Any]:
    try:
        data = tomllib.loads(text) if path.endswith(".toml") else json.loads(text)
    except (ValueError, RecursionError):
        return {}
    return _flat(data) if isinstance(data, dict) else {}


def _show(name: str, value: Any) -> str:
    if value is None:
        return ""
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False)
    if re.search(r"key|token|secret|password", name, re.I) and text:
        return "(hidden)"
    text = safety.redact(text)
    return text if len(text) <= 90 else text[:87] + "..."


def _packages(text: str) -> set[str]:
    out = set()
    for line in text.splitlines():
        m = re.match(r"\s*([A-Za-z0-9][A-Za-z0-9._-]*)", line.split("#")[0])
        if m:
            out.add(re.sub(r"[-_.]+", "-", m.group(1)).lower())
    return out


def _some(items: Iterable[str], most: int = 4) -> str:
    items = list(items)
    return ", ".join(items[:most]) + (f" and {len(items) - most} more" if len(items) > most else "")


def compare(old: Path, new: Path, *, agent: str = "", expected: Iterable[str] = (), config_dir: Path | None = None) -> Comparison:
    """Compare two code folders. `expected` are the paths the proposal said it would touch."""
    old, new = Path(old), Path(new)
    for p in (old, new):
        if not p.is_dir():
            raise ValueError(f"There is no folder {p}.")
    if old.resolve() == new.resolve():
        raise ValueError("That is the same folder twice.")
    a, _ = _files(old)
    b, secret = _files(new)
    out = Comparison(old, new)
    hosts_before: set[str] = set()
    hosts_after: set[str] = set()
    tests_before: set[str] = set()
    tests_after: set[str] = set()
    for path in sorted(set(a) | set(b)):
        pa, pb = a.get(path), b.get(path)
        ta, tb = _text(pa), _text(pb)
        if path.endswith(".py"):
            if re.search(r"(^|/)tests?/|(^|/)test_", path):
                tests_before |= {f"{path}:{t}" for t in _TEST.findall(ta or "")}
                tests_after |= {f"{path}:{t}" for t in _TEST.findall(tb or "")}
            else:
                hosts_before |= set(_URL.findall(ta or ""))
                hosts_after |= set(_URL.findall(tb or ""))
        if pa and pb and (ta == tb if ta is not None and tb is not None else pa.read_bytes() == pb.read_bytes()):
            continue
        f = FileChange(path, "added" if pa is None else "removed" if pb is None else "changed")
        f.tier = tiers.assign_tier(agent, [path], "", config_dir=config_dir)[0] if config_dir else 1
        if ta is None or tb is None:
            f.note = "Not a text file, or too large to show."
        else:
            rows = [r.rstrip("\n") for r in difflib.unified_diff(ta.splitlines(), tb.splitlines(), n=3, lineterm="")][2:]
            f.added = sum(1 for r in rows if r.startswith("+"))
            f.removed = sum(1 for r in rows if r.startswith("-"))
            if len(rows) > MAX_DIFF_LINES:
                f.note = f"The first {MAX_DIFF_LINES:,} of {len(rows):,} lines."
            f.lines = [safety.redact(r) for r in rows[:MAX_DIFF_LINES]]
            if path.endswith((".toml", ".json")) and pa and not _VERSION_FILE.search(path) and not path.startswith("tests/"):
                before, after = _settings(path, ta), _settings(path, tb)
                for name in sorted(set(before) | set(after)):
                    if before.get(name) != after.get(name):
                        out.settings.append((path, name, _show(name, before.get(name)), _show(name, after.get(name))))
        out.files.append(f)

    warn = out.warnings
    locked = [f.path for f in out.files if f.tier == 3]
    money = [f.path for f in out.files if f.tier == 2 and not f.path.startswith("tests/")]
    if locked:
        warn.append(f"It changes files that are locked for automated work: {_some(locked)}.")
    if money:
        warn.append(f"It changes files on the path to money or orders: {_some(money)}.")
    expected = [tiers.normalise_path(x) for x in expected or ()]
    if expected:
        extra = [f.path for f in out.files if not any(tiers.match_pattern(f.path, x) for x in expected)
                 and not re.search(r"(^|/)(tests?|docs|evals)/", f.path) and not _VERSION_FILE.search(f.path)
                 and Path(f.path).name not in ("pyproject.toml", "__init__.py", "requirements.txt")]
        if extra:
            warn.append(f"It also changes files the proposal did not name: {_some(extra)}.")
    gone = sorted(tests_before - tests_after)
    if gone:
        warn.append(f"{len(gone)} test{'' if len(gone) == 1 else 's'} of the old version {'is' if len(gone) == 1 else 'are'} gone: {_some(t.split(':')[1] for t in gone)}.")
    elif len(tests_after) > len(tests_before):
        n = len(tests_after - tests_before)
        out.good.append(f"{n} new test{'' if n == 1 else 's'}, and every old one is still there.")
    if a.get("requirements.txt") or b.get("requirements.txt"):
        fresh = sorted(_packages(_text(b.get("requirements.txt")) or "") - _packages(_text(a.get("requirements.txt")) or ""))
        if fresh:
            warn.append(f"It needs {len(fresh)} new package{'' if len(fresh) == 1 else 's'}: {_some(fresh)}.")
    sites = sorted(hosts_after - hosts_before)
    if sites:
        warn.append(f"It talks to {len(sites)} new internet address{'' if len(sites) == 1 else 'es'}: {_some(sites)}.")
    if secret:
        out.good.append(f"{secret} file{'' if secret == 1 else 's'} that may hold keys {'was' if secret == 1 else 'were'} not opened.")
    return out


def for_proposal(proposal: dict, home: Path) -> Comparison:
    """The version built for a proposal against the one that runs now (or ran before it was switched on)."""
    from .commands import find_release
    from .fleet import read_json
    from .proposals import Proposal
    from .registry import Registry

    home = Path(home)
    config = home / "config"
    entry = Registry.load(config / "agents.toml").get(str(proposal.get("target_agent") or ""))
    folder = Path(str(proposal.get("version_folder") or ""))
    new = folder if proposal.get("version_folder") and folder.is_dir() else find_release(entry, Proposal.from_dict(proposal))
    old = Path(entry.current_folder())
    if old.resolve() == new.resolve():                      # already switched on: compare with the version before
        rows = read_json(home / "evolve" / "deploys.json", {})
        flat = [r for rec in (rows.values() if isinstance(rows, dict) else []) for r in (rec if isinstance(rec, list) else [rec])]
        before = next((r.get("old_version") for r in flat if isinstance(r, dict) and r.get("proposal_id") == proposal.get("id")), "")
        old = version_folder(Path(entry.folder), str(before or "")) or old
        if old.resolve() == new.resolve():
            raise ValueError("The version before it is no longer on disk, so there is nothing to compare with.")
    return compare(old, new, agent=entry.name, expected=proposal.get("touched_paths") or [], config_dir=config)


def version_folder(home: Path, version: str) -> Path | None:
    """The folder of one version of an agent, wherever the agent keeps its versions."""
    from .fleet import release_folders, version_key, version_of
    if not version:
        return None
    want = version_key(version_of(version) or version)
    return next((f for f in release_folders(home) if version_key(version_of(f)) == want), None)


def folders_of(home: Path, before: str, after: str) -> tuple[Path, Path]:
    """(old, new) code folders for two versions. Without `before`: the newest version on disk below `after`."""
    from .fleet import release_folders, version_key, version_of
    new = version_folder(home, after)
    if new is None:
        raise ValueError(f"version {after or '?'} is no longer on disk.")
    if before:
        old = version_folder(home, before)
        if old is None:
            raise ValueError(f"version {before}, the one before it, is no longer on disk.")
        return old, new
    older = [f for f in release_folders(home) if version_key(version_of(f)) < version_key(version_of(new))]
    if not older:
        raise ValueError(f"no version older than {after} is on disk, so there is nothing to compare with.")
    return older[-1], new


def text(c: Comparison, limit: int = 0) -> str:
    """The summary for Discord and the command line."""
    lines = [f"{c.old.name} -> {c.new.name}: {c.headline()}"]
    lines += [f"! {w}" for w in c.warnings] + [f"+ {g}" for g in c.good]
    if c.settings:
        lines.append("Settings:")
        lines += [f"  {n}: {a or '(not set)'} -> {b or '(removed)'}  ({f})" for f, n, a, b in c.settings[:12]]
        if len(c.settings) > 12:
            lines.append(f"  and {len(c.settings) - 12} more")
    if c.files:
        lines.append("Files:")
        shown = sorted(c.files, key=lambda f: (-f.tier, -(f.added + f.removed)))
        lines += [f"  {f.kind:<8} {f.path}  +{f.added} -{f.removed}" + ("  (money or orders)" if f.tier == 2 else "  (locked)" if f.tier == 3 else "")
                  for f in shown[:15]]
        if len(shown) > 15:
            lines.append(f"  and {len(shown) - 15} more")
    out = "\n".join(lines)
    return out if not limit or len(out) <= limit else out[:limit - 4].rsplit("\n", 1)[0] + "\n..."
