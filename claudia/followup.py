"""Did the fix work? 4.18.0.

A change that was asked for from "What keeps going wrong" or "What happened?" names its problem in the request. Once it is
live, the same problem can simply be counted again: how often in the seven days before, how often since. No model, no
metric file, no cost. Chance is ruled out with an exact test that knows how long the agent ran on each side.

What it cannot know: a line that has gone may also have been silenced. So it says that the line stopped, not that the
cause is gone, and it never triggers a rollback.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from . import problems, uptime
from .fleet import parse_ts
from .outages import _read, alike

WINDOW = timedelta(days=7)
SURE = 0.05
_PROBLEM = re.compile(r"shows this problem .*?: \"(.+)\"", re.S)
_OUTAGES = re.compile(r"\bIt went down (?:once|twice|\d+ times) in the last \d+ days\b")
METRIC = {"problem": "times this problem comes", "outage": "times it goes down"}


def subject(text: str) -> tuple[str, str] | None:
    """(kind, what to count) when a request names a problem, else None."""
    m = _PROBLEM.search(str(text or ""))
    if m:
        return "problem", alike(m.group(1))
    return ("outage", "") if _OUTAGES.search(str(text or "")) else None


@dataclass
class Outcome:
    kind: str
    before: int
    after: int
    since: timedelta                     # how long the change has been live, at most a week
    chance: float                        # that nothing changed and this came by luck
    days: int                            # how many days before the change were counted
    verdict: str                         # better | worse | no clear change | too early to say

    def words(self) -> str:
        what = "This problem came" if self.kind == "problem" else "It went down"
        n = lambda k: "not once" if not k else "once" if k == 1 else "twice" if k == 2 else f"{k} times"  # noqa: E731
        text = f"{what} {n(self.before)} in the {self.days} days before the change and {n(self.after)} in the {uptime.length_words(self.since)} since. "
        return text + {"better": "That is hardly chance: it helped." if self.after else "That is hardly chance: it stopped.",
                       "worse": "It comes more often than before.", "no clear change": "That can still be chance.",
                       "too early to say": "Too early to say whether it helped."}[self.verdict]


def chance(before: int, after: int, share: float) -> float:
    """How likely it is that at most `after` of all of them fall into the share of the time that came after."""
    n = before + after
    return sum(math.comb(n, k) * share ** k * (1 - share) ** (n - k) for k in range(after + 1)) if n else 1.0


def judge(kind: str, before: int, after: int, was: timedelta, since: timedelta, live: timedelta, window: timedelta = WINDOW) -> Outcome:
    share = since / (was + since) if was + since else 0.5
    less, more = chance(before, after, share), chance(after, before, 1 - share)
    verdict = "better" if less < SURE else "worse" if more < SURE else "no clear change" if live >= window else "too early to say"
    return Outcome(kind, before, after, min(live, window), min(less, more), window.days, verdict)


def _ran(spans: list, start: datetime, end: datetime) -> timedelta:
    return sum((max(timedelta(), min(s.end, end) - max(s.start, start)) for s in spans if s.kind in (uptime.UP, uptime.DOWN)), timedelta())


def look(text: str, agent: str, folders: Iterable[Path], logs: Path, deployed: datetime, now: datetime, window: timedelta = WINDOW) -> Outcome | None:
    """None when the request names no problem, or when the record does not reach back over the week before."""
    found = subject(text)
    if found is None or now <= deployed:
        return None
    kind, key = found
    start, end = deployed - window, min(now, deployed + window)
    spans = uptime.spans(logs, end, days=max(8, (end - start).days + 1)).get(agent) or []
    was, since = _ran(spans, start, deployed), _ran(spans, deployed, end)
    if kind == "outage":
        if was < window / 2:
            return None
        falls = [s.start for s in spans if s.kind == uptime.DOWN]
        return judge(kind, sum(start < t <= deployed for t in falls), sum(deployed < t <= end for t in falls), was, since, now - deployed, window)
    rows = _read(folders, start)
    if not rows or rows[0][0] > deployed - timedelta(days=1):
        return None
    if was < window / 2:                              # no record of when it ran: take the clock
        was, since = window, end - deployed
    times = [t for t, _bad, words in problems.events(rows) if alike(problems.redact(words)[:300]) == key and t <= end]
    return judge(kind, sum(t <= deployed for t in times), sum(t > deployed for t in times), was, since, now - deployed, window)


def live_since(p: dict) -> datetime | None:
    """When a proposal went live, from the proposal alone."""
    got = parse_ts(p.get("deployed_at"))
    if got is None:
        rows = [h for h in p.get("history") or [] if isinstance(h, dict) and "shipped" in (h.get("to"), h.get("status"))]
        got = parse_ts(rows[-1].get("ts") or rows[-1].get("at")) if rows else None
    return got


def asked(proposals: Iterable[dict], agent: str, text: str) -> dict | None:
    """The newest request about this very problem."""
    key = alike(text)
    for p in sorted(proposals, key=lambda p: str(p.get("created_at") or ""), reverse=True):
        if str(p.get("target_agent")) == agent and subject(p.get("change") or "") == ("problem", key):
            return p
    return None


def result(o: Outcome, **more: Any) -> dict:
    """For Proposal.measurement. `worse` stays False: a count in a log never undoes a version."""
    return {"metric": METRIC[o.kind], "before": o.before, "after": o.after, "n_before": o.before, "n_after": o.after, "p_value": round(o.chance, 6),
            "method": "count, exact test", "worse": False, "verdict": o.verdict, "reason": o.words(), **more}
