"""Agents that live on another computer now. 4.23.0. Standard library only.

When an agent is moved to the Mac mini, the move leaves a note in its folder on this PC, MOVED_TO_MAC_MINI.txt, and its
start file refuses while the note is there: an agent must never run on two machines at once. Claudia did not know that
note. She called such an agent dead, offered to restart it, and could have built and switched on a version of it here.

Now a folder with such a note is shown as living elsewhere. She does not start it, switch it, or build for it, and she says
so when the agent is seen running here all the same. An emergency stop still sets the switch in this folder, and says
plainly that the switch does not reach the other computer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from . import files

_NAME = re.compile(r"^MOVED_TO_(.+)\.txt$", re.I)
_DATE = re.compile(r"\b(20\d\d-\d\d-\d\d)\b")
_WORDS = {"mac": "Mac", "macbook": "MacBook", "air": "Air", "pro": "Pro", "pc": "PC", "windows": "Windows"}


class MovedError(ValueError):
    """Refused, because the agent lives on another computer."""


@dataclass(frozen=True)
class Moved:
    place: str                     # "the Mac mini"
    since: date | None
    note: Path
    written: datetime | None = None

    def words(self) -> str:
        return f"Lives on {self.place}" + (f" since {self.since:%b %d}" if self.since else "")


def look(home: Path) -> Moved | None:
    """The note in this agent's own folder, or None. Never raises. Its name alone counts: a note that is there but cannot be
    read or looked at right now (Windows locks files) must not make the agent startable here."""
    try:
        note = next((p for p in sorted(Path(home).glob("[Mm][Oo][Vv][Ee][Dd]_[Tt][Oo]_*")) if _NAME.match(p.name) and not files.is_dir(p)), None)
    except (OSError, ValueError):
        return None
    if note is None:
        return None
    raw, written = "", None
    try:
        written = datetime.fromtimestamp(note.stat().st_mtime).astimezone()
        raw = files.text(note)[:4000]
    except (OSError, ValueError):
        pass
    parts = _NAME.match(note.name)[1].replace("-", "_").split("_")
    place = " ".join(_WORDS.get(w.lower(), w.lower()) for w in parts if w) or "another computer"
    since = written.date() if written else None
    m = _DATE.search(raw)
    if m:
        try:
            since = date.fromisoformat(m[1])
        except ValueError:
            pass
    return Moved(place if place.startswith("another") else f"the {place}", since, note, written)


def refuse(name: str, home: Path | None, what: str) -> None:
    """Raise when this agent lives elsewhere. `what` ends the sentence "I do not ..."."""
    found = look(home) if home else None
    if found:
        raise MovedError(f"{name} lives on {found.place} now, so I do not {what} here: it must never run on two computers. The note is {found.note.name} in its folder.")
