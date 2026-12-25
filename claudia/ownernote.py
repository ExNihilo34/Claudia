"""What the owner wants kept in mind about an agent: "Leave Key alone until January", "Never shorten the trip summary". 4.57.0.

One small text file per agent, `notes/<agent>.txt` in Claudia's folder, which can also be edited by hand. The note stands under the
agent in the window and goes along whenever a model answers about that agent, scores an idea for it or builds a change to it. It
is a wish in words, not a lock: limits, locked settings and approvals stay where they are and do not depend on it.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

from . import files
from .safety import redact

FOLDER = "notes"
MOST = 600                         # characters: it goes into every prompt about the agent


def path_of(base: Path, agent: str) -> Path:
    name = re.sub(r"[^\w.-]+", "_", str(agent)).strip("._")[:60]
    if not name:
        raise ValueError("Which agent is the note about?")
    return Path(base) / FOLDER / f"{name}.txt"


def read(base: Path, agent: str) -> str:
    """The note, or "". Never raises: a note is a help, not a condition."""
    try:
        return redact(files.text(path_of(base, agent)).strip())[:MOST]
    except (OSError, ValueError):
        return ""


def everyone(base: Path, agents: Iterable[str]) -> dict[str, str]:
    """{agent: note} for those that have one."""
    try:
        if not any((Path(base) / FOLDER).iterdir()):
            return {}
    except OSError:
        return {}
    return {a: note for a in agents if (note := read(base, a))}


def save(base: Path, agent: str, text: str, guard: Any = None) -> str:
    """Write the note and return it. Empty text takes it away. Raises ValueError with words for the owner."""
    path = path_of(base, agent)
    text = "\n".join(line.rstrip() for line in str(text or "").replace("\x00", "").strip().splitlines())
    if len(text) > MOST:
        raise ValueError(f"That is {len(text):,} characters. A note holds {MOST}, because it goes along with every question about {agent}.")
    if redact(text) != text:
        raise ValueError("That holds something that looks like a key or a password. It was not saved.")
    if not text:
        if path.exists():
            guard.unlink(path) if guard else path.unlink()
        return ""
    if guard:
        guard.write_text(path, text + "\n")
        return text
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text + "\n", encoding="utf-8")
    files.swap(tmp, path)
    return text


def line(base: Path, agent: str, most: int = MOST) -> str:
    """On one line, for a prompt or a card."""
    return " ".join(read(base, agent).split())[:most]
