"""The first days of a new version, whoever switched it on: is it worse than the one before? 4.14.0.

A deploy is watched for a quarter of an hour. Plenty goes wrong later than that. For four days after an agent starts to
run another version, its log and its outages are compared with the week before. Three things count:
 - a problem in the log, three times or more, that the week before did not have,
 - an outage of this agent alone,
 - three times as many problems a day as before, and at least ten.
Nothing is ever changed here. The owner gets the facts, once per version, and the way back.
"""

from __future__ import annotations

import logging
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable

from .outages import _BAD, _HEAD, _read, alike, look, plain
from .safety import redact
from .uptime import Span, length_words

log = logging.getLogger(__name__)

LOOK = timedelta(days=4)
BEFORE = timedelta(days=7)
KNOWN = timedelta(hours=24)             # a log this long before the switch is enough to call a problem new
TIMES, MANY, WORSE = 3, 10, 3.0


@dataclass
class Care:
    agent: str
    old: str
    new: str
    since: datetime
    fresh: list[tuple[str, int]] = field(default_factory=list)      # (problem, times), most often first
    falls: int = 0
    a_day: tuple[float, float] = (0.0, 0.0)                         # problems in the log per day, before and since
    many: bool = False
    known: bool = True                                              # the log reaches far enough back to compare
    has_log: bool = True

    @property
    def worry(self) -> bool:
        return bool(self.fresh or self.falls or self.many)

    def words(self, now: datetime) -> str:
        on = f"{self.new} has been on for {length_words(now - self.since)}"
        if not self.worry:
            if not self.has_log:
                return f"{on}. No outage. It has no log to compare."
            return f"{on}. No outage" + (", and nothing new in its log." if self.known else ". Its log does not go back far enough to compare.")
        out = []
        if self.falls:
            out.append(f"it went down {'once' if self.falls == 1 else 'twice' if self.falls == 2 else f'{self.falls} times'}")
        if self.fresh:
            text, n = self.fresh[0]
            more = f", and {len(self.fresh) - 1} more like it" if len(self.fresh) > 1 else ""
            out.append(f"its log shows a problem {n} times that the week before did not have (\"{plain(text)}\"{more})")
        elif self.many:
            out.append(f"its log shows about {self.a_day[1]:.0f} problems a day, where it was {self.a_day[0]:.0f}")
        return f"{on}. Since then " + " and ".join(out) + "."


def folders_for(home: Path, code: Path, old: str) -> list[Path]:
    """Where its logs may be: its home, its code, and the folder of the version before."""
    out = [Path(home), Path(code)]
    if old:
        try:
            out += [d for d in Path(code).parent.iterdir() if d.is_dir() and d.name.endswith(f"_v{old}")][:2]
        except OSError:
            pass
    return list(dict.fromkeys(out))


def check(agent: str, switch: tuple[datetime, str, str], folders: Iterable[Path], spans: dict[str, list[Span]], now: datetime) -> Care:
    since, old, new = switch
    c = Care(agent, old, new, since)
    folders = list(folders)
    c.falls = sum(1 for o in look(agent, spans, folders) if o.start > since and len(o.together) < 2)
    rows = _read(folders, since - BEFORE)
    c.has_log = bool(rows)
    if not rows:
        return c
    c.known = rows[0][0] <= since - KNOWN
    was: Counter = Counter()
    now_: Counter = Counter()
    text: dict[str, str] = {}
    for when, line in rows:
        if not _BAD.search(line) or "Traceback" in line:
            continue
        said = redact(_HEAD.sub("", line).strip())[:200]
        key = alike(said)
        (was if when < since else now_)[key] += 1
        text[key] = said
    if c.known:
        c.fresh = [(text[k], n) for k, n in now_.most_common() if n >= TIMES and k not in was][:5]
        days = min(BEFORE, since - rows[0][0]).total_seconds() / 86400
        after = max(timedelta(hours=6), now - since).total_seconds() / 86400
        c.a_day = (sum(was.values()) / days, sum(now_.values()) / after)
        c.many = sum(now_.values()) >= MANY and c.a_day[1] >= WORSE * max(c.a_day[0], 1 / 7)
    return c


def due(switches: dict[str, list[tuple[datetime, str, str]]], now: datetime) -> dict[str, tuple[datetime, str, str]]:
    """The newest switch of every agent, while it is young. Going back to the version before ends the watch."""
    out = {}
    for agent, got in switches.items():
        when, old, new = got[-1]
        back = len(got) > 1 and got[-2][1] == new and when - got[-2][0] <= LOOK
        if now - when <= LOOK and not back:
            out[agent] = got[-1]
    return out
