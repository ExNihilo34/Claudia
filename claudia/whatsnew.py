"""What changed since a version the owner last saw, read from CHANGELOG.md in plain words.

The developer lines (file names, test files, how something is measured) are left out: this is for the person who
uses Claudia, not the one who changes her."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

_HEAD = re.compile(r"^- v(\d+)\.(\d+)\.(\d+)\S*\s*\|\s*(\d{4}-\d{2}-\d{2})\s*\|\s*(.*)$")
_POINT = re.compile(r"^  - (.*)$")
_CODE_LINE = re.compile(r"^[A-Za-z0-9_./\\]+\.(py|toml|cfg|txt|md)\b", re.I)
_PACKAGE = re.compile(r"\s*Package version:\s*[\d.]+\.?\s*$")


@dataclass
class Entry:
    version: tuple[int, int, int]
    date: str
    title: str
    points: list[str] = field(default_factory=list)

    @property
    def version_text(self) -> str:
        return ".".join(str(n) for n in self.version)


def _looks_technical(text: str) -> bool:
    """A point that is a file list, not a sentence for the owner."""
    words = text.split(",")
    return all(_CODE_LINE.match(w.strip()) for w in words) or bool(_CODE_LINE.match(text))


def read(path: Path) -> list[Entry]:
    """Every entry in CHANGELOG.md, newest first, exactly as written there; empty when it cannot be read."""
    try:
        text = Path(path).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out: list[Entry] = []
    current: Entry | None = None
    for raw in text.splitlines():
        m = _HEAD.match(raw)
        if m:
            major, minor, patch, date, title = m.groups()
            title = _PACKAGE.sub("", title).strip().rstrip(".") + "."
            current = Entry((int(major), int(minor), int(patch)), date, title)
            out.append(current)
            continue
        if current is None:
            continue
        pm = _POINT.match(raw)
        if pm:
            text_line = pm.group(1).strip()
            current.points.append(text_line)
        elif raw.strip() and current.points and raw.startswith("    "):
            current.points[-1] += " " + raw.strip()
    for e in out:
        e.points = [p for p in e.points if not _looks_technical(p)]
    return out


def parse_version(text: str) -> tuple[int, int, int] | None:
    m = re.match(r"^(\d+)\.(\d+)\.(\d+)", text or "")
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def since(path: Path, version: str) -> list[Entry]:
    """Entries newer than *version*, newest first. All of them when *version* cannot be read as one."""
    floor = parse_version(version)
    entries = read(path)
    if floor is None:
        return entries
    return [e for e in entries if e.version > floor]
