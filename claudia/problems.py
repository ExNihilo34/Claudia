"""What keeps going wrong: the same problem in an agent's log, counted. No AI, no cost. 4.15.0.

Every agent writes its troubles down and nobody reads them. This reads the last two weeks of every log, puts together the
lines that say the same with other numbers and names, and says how often each came this week, on how many days, and
whether that is more than the week before. An error counts from the third time, a warning from the tenth.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable

from . import logbook
from .outages import _BAD, _HEAD, _WARN, alike, plain
from .outside import PATTERN, log_files, when_of
from .safety import redact

WEEK = timedelta(days=7)
ERRORS, WARNINGS = 3, 10
_OUTSIDE = re.compile(PATTERN, re.I)


@dataclass
class Problem:
    agent: str
    key: str                       # stays the same while the problem does
    text: str                      # the newest one, in full
    error: bool
    times: int                     # in the last 7 days
    before: int                    # in the 7 days before that
    days: int                      # on how many of the last 7 days
    first: datetime
    last: datetime
    per_day: list[int] = field(default_factory=list)       # 14 days, oldest first
    known: bool = True             # the log reaches back over both weeks

    @property
    def outside(self) -> bool:
        return bool(_OUTSIDE.search(self.text))

    @property
    def said(self) -> str:
        """For people. `text` keeps the name of the part that wrote it, for whoever repairs it."""
        return plain(self.text)

    @property
    def id(self) -> str:
        return f"{self.agent}|{self.key}"

    def trend(self) -> str:
        if not self.known:
            return ""
        if not self.before:
            return "new this week"
        if self.times >= 1.5 * self.before:
            return f"up from {self.before}"
        if self.times <= self.before / 1.5:
            return f"down from {self.before}"
        return "about as often as the week before"

    def words(self) -> str:
        t = self.trend()
        return f"{self.times} times{self.spread()}" + (f", {t}" if t else "")

    def spread(self) -> str:
        return ", every day" if self.days >= 7 else " on one day" if self.days == 1 else f" on {self.days} days"


def events(rows: Iterable[tuple[datetime, str]]) -> list[tuple[datetime, bool, str]]:
    """(when, is it an error, what it says) for every problem. An error and the traceback below it are one problem."""
    out: list[tuple[datetime, bool, str]] = []
    open_ = False
    for when, line in rows:
        own_time = when_of(line) is not None
        if own_time:
            bad = bool(_BAD.search(line))
            open_ = bad
            if bad or _WARN.search(line):
                out.append((when, bad, _HEAD.sub("", line).strip()))
        elif logbook.LAST.match(line.strip()) and out and open_:
            head = out[-1][2]
            out[-1] = (out[-1][0], True, f"{head.split(' (', 1)[0].rstrip(':')}: {line.strip()}" if "Traceback" not in head else line.strip())
    return out


def scan(agents: Iterable[tuple[str, Iterable[Path]]], now: datetime, gone: bool = False) -> list[Problem]:
    """agents: (name, folders). The problems worth a look, most often this week first. gone: also those that came often
    enough the week before and not once this week."""
    out: list[Problem] = []
    for name, folders in agents:
        since = now - 2 * WEEK
        try:
            books = [logbook.read(f) for f in log_files([Path(x) for x in folders], since)]
        except Exception:  # noqa: BLE001 - one unreadable log must not hide the others
            continue
        starts = [t for b in books if (t := b.oldest(since))]
        if not starts:
            continue
        got: dict[str, list[tuple[datetime, bool, str]]] = {}
        for e in sorted((e for b in books for e in b.events if since <= e[0] <= now), key=lambda e: e[0]):
            got.setdefault(alike(e[2]), []).append(e)
        today = now.astimezone().date()
        writes = any(now - timedelta(days=2) < t for b in books if (t := b.newest()))          # an agent that is silent has solved nothing
        for key, es in got.items():
            week = [e for e in es if e[0] > now - WEEK]
            error = any(e[1] for e in es)
            enough = ERRORS if error else WARNINGS
            left = gone and not week and len(es) >= enough and writes
            if len(week) < enough and not left:
                continue
            per = [0] * 14
            for e in es:
                ago = (today - e[0].astimezone().date()).days
                if 0 <= ago < 14:
                    per[13 - ago] += 1
            out.append(Problem(name, key, redact(es[-1][2])[:300], error, len(week), len(es) - len(week), len({(now - e[0]).days for e in week}),
                               es[0][0], es[-1][0], per, known=min(starts) <= now - WEEK - timedelta(days=5)))
    return sorted(out, key=lambda p: (not p.error, -p.times, p.agent))


def of_agents(agents: Iterable, now: datetime) -> list[Problem]:
    """For the list fleet.discover() gives."""
    return scan([(a.name, {Path(a.home), Path(a.code)}) for a in agents], now)


def fix_text(p: Problem) -> str:
    """A first draft for the change request, which the owner reads and changes before it is sent."""
    how = "Handle it so that the agent carries on well when it happens, and does not write the same line again and again." if p.outside else \
        "Find the cause and fix it."
    return f"Its log shows this problem {p.words()}: \"{p.text}\". {how}"


def discord_text(found: list[Problem], agent: str = "") -> str:
    if not found:
        return f"Nothing keeps going wrong{' in ' + agent if agent else ''}: no problem came three times or more in the last 7 days."
    lines = [f"**What keeps going wrong{' in ' + agent if agent else ''}, last 7 days**"]
    for p in found[:10]:
        lines.append(f"{'🔴' if p.error else '🟡'} {p.agent}: {p.words()}: {p.said[:140]}")
    if len(found) > 10:
        lines.append(f"...and {len(found) - 10} more: open Logs in the Claudia window.")
    return "\n".join(lines)[:1900]
