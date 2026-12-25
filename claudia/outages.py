"""What happened when an agent went down: read from its log, its versions and the other agents. No AI, no cost. 4.13.0.

For every outage in the record (uptime.py) this looks at the minutes before it and says, in this order:
 1. did others go down at the same time (then it was the PC or the internet, not this agent),
 2. was a new version switched on shortly before,
 3. what was the last problem in its log, and is that an outside failure,
 4. or did the log simply stop.
It also says when several outages look alike. It names a suspect, never a verdict.
"""

from __future__ import annotations

import logging
import re
from functools import lru_cache
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from .outside import PATTERN, log_files, when_of
from .safety import redact
from .uptime import DOWN, UP, Span

log = logging.getLogger(__name__)

BEFORE = timedelta(minutes=45)          # how far back the log is read for each outage
FRESH = timedelta(hours=24)             # a version this new is a suspect
TOGETHER = timedelta(minutes=5)
SHOW = 8
_BAD = re.compile(r"\b(ERROR|CRITICAL|FATAL)\b|Traceback|^\s*[\w.]*(?:Error|Exception|Interrupt|Exit)\b\s*:", re.M)
_WARN = re.compile(r"\bWARN(?:ING)?\b")
_OUTSIDE = re.compile(PATTERN, re.I)
_HEAD = re.compile(r"^\W{0,2}\d{4}-\d\d-\d\d[ T][\d:.,]+\s?(?:Z|[+-]\d\d:?\d\d)?\W*(?:(?:DEBUG|INFO|WARN(?:ING)?|ERROR|CRITICAL|FATAL)\b\W*)?")

_PART = re.compile(r"^\w+(?:\.\w+)+:\s+")


def plain(words: str) -> str:
    """"nines.main: map server did not answer" without the name of the part of the program that wrote it."""
    return _PART.sub("", str(words))


@dataclass
class Outage:
    agent: str
    start: datetime
    end: datetime
    going: bool                                       # still down now
    lines: list[str] = field(default_factory=list)    # the end of the log before it, keys blanked
    trouble: str = ""                                 # the last problem in the log, without its time
    outside: bool = False
    version: str = ""                                 # switched on shortly before
    together: list[str] = field(default_factory=list)
    has_log: bool = True
    cause: str = ""


@lru_cache(maxsize=20_000)
def alike(text: str) -> str:
    """The same problem with other numbers, names and paths is the same problem."""
    t = re.sub(r"'[^']*'|\"[^\"]*\"|[A-Za-z]:\\\S+|/\S+", "x", text.lower())
    return re.sub(r"\d+(?:\.\d+)?", "#", t)[:90].strip()


def _read(folders: Iterable[Path], since: datetime) -> list[tuple[datetime, str]]:
    """(time, line) from every log, oldest first. A line without a time (a traceback) has the time of the one above it."""
    from .telemetry import tail_lines
    out: list[tuple[datetime, str]] = []
    for f in log_files([Path(x) for x in folders], since):
        at = None
        for line in tail_lines(f, 400_000, 12_000_000):
            at = when_of(line) or at
            if at is not None and at >= since and line.strip():
                out.append((at, line))
    out.sort(key=lambda x: x[0])                      # stable, so a traceback stays in one piece
    return out


def _trouble(lines: list[str]) -> str:
    """The most telling line: of a traceback the last one, else the last error, else the last warning."""
    for rx in (_BAD, _WARN):
        for i in range(len(lines) - 1, -1, -1):
            if rx.search(lines[i]):
                line = lines[i]
                if "Traceback" in line:                # its last line was cut off; say what the lines below it say
                    line = lines[-1]
                return redact(_HEAD.sub("", line).strip())[:220]
    return ""


def _versions(agent: str, changes: Iterable[Any], start: datetime) -> str:
    """The version switched on shortly before. Only a deploy has a real time; a changelog names just the day."""
    got = [c for c in changes if c.agent == agent and c.kind == "deploy" and c.version and timedelta(0) <= start - c.when <= FRESH]
    return max(got, key=lambda c: c.when).version if got else ""


def look(agent: str, spans: dict[str, list[Span]], folders: Iterable[Path], changes: Iterable[Any] = ()) -> list[Outage]:
    """Every outage of one agent in the record, newest first, each with a suspect."""
    mine = spans.get(agent, [])
    downs = [s for s in mine if s.kind == DOWN]
    if not downs:
        return []
    try:
        rows = _read(folders, downs[0].start - BEFORE)
    except Exception as exc:  # noqa: BLE001 - without a log there is still the rest
        log.warning("outages: could not read the logs of %s (%s)", agent, type(exc).__name__)
        rows = []
    out = []
    for i, s in enumerate(downs):
        o = Outage(agent, s.start, s.end, going=s.end >= mine[-1].end)
        near = [line for t, line in rows if s.start - BEFORE <= t <= s.start]
        o.has_log = bool(near)
        o.lines = [redact(x[:300]) for x in near[-SHOW:]]
        o.trouble = _trouble(near)
        o.outside = bool(o.trouble and _OUTSIDE.search(o.trouble))
        o.version = _versions(agent, changes, s.start)
        for other, theirs in spans.items():
            if other != agent and any(b.kind == DOWN and a.kind == UP and abs(b.start - s.start) <= TOGETHER for a, b in zip(theirs, theirs[1:])):
                o.together.append(other)
        o.cause = _cause(o)
        out.append(o)
    return out[::-1]


def _cause(o: Outage) -> str:
    if len(o.together) >= 2:
        return f"{', '.join(o.together[:-1])} and {o.together[-1]} went down at the same moment. That points to the PC or its internet, not to {o.agent}."
    said = f"\"{plain(o.trouble)}\"" if o.trouble else ""
    if o.version:
        return f"{o.version} had been switched on less than a day before. Suspect that first." + (f" The last problem in the log: {said}" if said else "")
    if said and o.outside:
        return f"Something outside failed just before, and {o.agent} may not have coped with it: {said}"
    if said:
        return f"The last problem in its log: {said}"
    if o.has_log:
        return "Its log shows nothing wrong and then simply stops. It was probably closed, or the PC slept or restarted."
    return "No log from those minutes was found."


def pattern(found: list[Outage]) -> str:
    """What several outages have in common, or an empty string."""
    if len(found) < 2:
        return ""
    same: dict[str, list[Outage]] = {}
    for o in found:
        if o.trouble and len(o.together) < 2:
            same.setdefault(alike(o.trouble), []).append(o)
    most = max(same.values(), key=len, default=[])
    if len(most) >= 2:
        n = len(found)
        which = ("both outages" if n == 2 else f"all {n} outages") if len(most) == n else f"{len(most)} of the {n} outages"
        return f"The same problem came before {which}: \"{most[0].trouble}\""
    if len(found) >= 3:
        at = sorted((o.start.astimezone().hour * 60 + o.start.astimezone().minute) for o in found)
        gaps = [(b - a) % 1440 for a, b in zip(at, at[1:] + [at[0] + 1440])]
        if 1440 - max(gaps) <= 60:                      # the arc of the day that holds them all is an hour or less
            first = at[(gaps.index(max(gaps)) + 1) % len(at)]
            clock = f"{datetime(2000, 1, 1, first // 60, first % 60):%I:%M %p}".lstrip("0")
            return f"They all began at about the same time of day, near {clock}. Something that runs at that time may be the cause."
    return ""


def fix_text(found: list[Outage], days: int = 7) -> str:
    """A first draft for the change request, which the owner reads and changes before it is sent."""
    if not found:
        return ""
    n = len(found)
    out = f"It went down {'once' if n == 1 else 'twice' if n == 2 else f'{n} times'} in the last {days} days. "
    why = pattern(found) or found[0].cause
    return out + why.rstrip(".") + ". Find the cause and change it so that it keeps running when this happens."


def row(card: dict, spans: dict[str, list[Span]]) -> tuple[str, str] | None:
    """One line about the last outage, for !fleet <agent> and the answers."""
    from .uptime import length_words
    found = look(card["name"], spans, {Path(card[k]) for k in ("home", "code") if card.get(k)})
    if not found:
        return None
    o = found[0]
    when = f"{o.start.astimezone():%b %d, %I:%M %p}".replace(" 0", " ")
    return ("Last outage", f"{when}, " + ("still down. " if o.going else f"for {length_words(o.end - o.start)}. ") + (pattern(found) or o.cause))
