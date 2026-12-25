"""The day in one picture: when each agent should work, when it really did, and what comes next. No AI, no cost. 4.25.0.

What should happen comes from the fleet's own schedule file, what did happen from the record of who ran when. Times are
this computer's. Nothing here is a new rule: whether an agent is late or down is still decided in one place, fleet.py.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from . import agent_schedule as S
from . import quiet, uptime
from .fleet import utcnow

AHEAD = timedelta(hours=24)
MANY = 12                                # planned starts in one day that are still drawn one by one


@dataclass
class Lane:
    """One agent's day."""
    name: str
    state: str                           # the state fleet.py gives it now
    always: bool = True                  # should run the whole day
    plan: list[tuple[datetime, datetime]] = field(default_factory=list)      # when it should run, within the day
    spans: list[uptime.Span] = field(default_factory=list)                   # when it did, within the day so far
    marks: list[tuple[datetime, str]] = field(default_factory=list)          # another version began to run
    plan_words: str = ""
    stopped: bool = False
    downs: int = 0
    down: timedelta = timedelta()

    def words(self, now: datetime) -> str:
        """One line: what matters about this day so far."""
        if self.state == "elsewhere":
            return "On another computer"
        if self.stopped:
            return "Stopped on request"
        if self.downs:
            long = uptime.length_words(self.down)
            return f"Down for {long}" if self.downs == 1 else f"Down {'twice' if self.downs == 2 else f'{self.downs} times'}, {long} in all"
        coming = next((a for a, _ in self.plan if a > now), None)
        if not self.always:
            inside = next((b for a, b in self.plan if a <= now < b), None)
            if inside:
                return f"Working until {clock(inside)}"
            return f"Next at {clock(coming)}" if coming else "Nothing more today"
        return "No record of today" if not any(s.kind != uptime.UNKNOWN for s in self.spans) else "No trouble today"

    def tone(self) -> str:
        return "muted" if self.state == "elsewhere" else "bad" if self.downs and self.spans and self.spans[-1].kind == uptime.DOWN else "warn" if self.downs else "good"


@dataclass
class Next:
    when: datetime
    who: str
    text: str


@dataclass
class Today:
    start: datetime
    end: datetime
    now: datetime
    lanes: list[Lane] = field(default_factory=list)
    next: list[Next] = field(default_factory=list)

    def headline(self) -> str:
        now_down = [x.name for x in self.lanes if x.tone() == "bad"]
        fell = [x.name for x in self.lanes if x.downs and x.name not in now_down]
        if now_down:
            return f"{_names(now_down)} {'is' if len(now_down) == 1 else 'are'} down now"
        if fell:
            return f"{_names(fell)} {'was' if len(fell) == 1 else 'were'} down for a while today"
        return "A quiet day so far" if any(x.spans for x in self.lanes) else "There is no record of today yet"

    def tone(self) -> str:
        got = {x.tone() for x in self.lanes}
        return "bad" if "bad" in got else "warn" if "warn" in got else "good" if any(x.spans for x in self.lanes) else "muted"

    def text(self) -> str:
        """The same page as a message."""
        out = [f"**Today, {self.now.astimezone():%A}. {self.headline()}.**"]
        out += [f"- {x.name}: {x.words(self.now)[0].lower() + x.words(self.now)[1:]}" + (f" ({x.plan_words})" if x.plan_words and x.state != "elsewhere" else "") for x in self.lanes]
        if self.next:
            out += ["**Next**"] + [f"- {day_clock(n.when, self.now)}: {n.who + ' ' if n.who else ''}{n.text}" for n in self.next[:8]]
        return "\n".join(out)


def _names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def clock(when: datetime) -> str:
    return S.clock(when.astimezone())


def day_clock(when: datetime, now: datetime) -> str:
    here = when.astimezone()
    return clock(when) if here.date() == now.astimezone().date() else f"tomorrow {clock(when)}" if here.date() == (now.astimezone() + timedelta(days=1)).date() else f"{here:%A} {clock(when)}"


def _clip(a: datetime, b: datetime, lo: datetime, hi: datetime) -> tuple[datetime, datetime] | None:
    a, b = max(a, lo), min(b, hi)
    return (a, b) if b > a else None


def look(agents: Iterable[Any], schedule: S.Schedule | None, logs: Path, now: datetime | None = None, home: Path | None = None, read_hour: int | None = None) -> Today:
    """agents need .name and .state (what fleet.discover gives)."""
    now = now or utcnow()
    here = now.astimezone()
    start = datetime(here.year, here.month, here.day).astimezone()
    after = here.date() + timedelta(days=1)
    end = datetime(after.year, after.month, after.day).astimezone()        # 23 or 25 hours on the day the clock changes
    t = Today(start, end, now)
    did, changed = uptime.recent(logs, now), uptime.switches(logs, now)
    for a in agents:
        plan = schedule.plan_for(a.name) if schedule is not None else None
        lane = Lane(a.name, a.state, stopped=bool(getattr(a, "stopped", None)), plan_words="" if plan is None else S.describe(plan))
        if a.state == "elsewhere":
            t.lanes.append(lane)
            continue
        if plan is not None and plan.kind in ("window", "runs_at"):
            lane.always = False
            around = [(x.astimezone(), y.astimezone()) for x, y in S._windows_around(plan, here.replace(tzinfo=None))]
            lane.plan = [c for x, y in around if (c := _clip(x, y, start, end))]
            for x, _ in [w for w in around if now < w[0] <= now + AHEAD][:MANY]:
                t.next.append(Next(x, a.name, "starts"))
        lane.spans = [uptime.Span(*c, s.kind) for s in did.get(a.name, []) if (c := _clip(s.start, s.end, start, now))]
        downs = [s for s in lane.spans if s.kind == uptime.DOWN]
        lane.downs, lane.down = len(downs), sum((s.length for s in downs), timedelta())
        lane.marks = [(when, f"{old} to {new}") for when, old, new in changed.get(a.name, []) if start <= when <= now]
        t.lanes.append(lane)
    if read_hour is not None:
        t.next.append(Next(_coming(read_hour, here), "Claudia", "reads the break room"))
    hours = quiet.hours(home) if home is not None else None
    if hours:
        t.next += [Next(_coming(hours[0], here), "", "quiet hours begin"), Next(_coming(hours[1], here), "", "quiet hours end, and what happened comes in one message")]
    t.next.sort(key=lambda n: n.when)
    return t


def _coming(hour: int, here: datetime) -> datetime:
    """The next time it is that hour."""
    day = here.date() if here.hour < hour else here.date() + timedelta(days=1)
    return datetime(day.year, day.month, day.day, hour).astimezone()


def of_home(home: Path, now: datetime | None = None, agents: Iterable[Any] | None = None) -> Today:
    """Today for a home folder: what !today, the command line and the window all show."""
    from . import config, fleet
    home = Path(home)
    if agents is None:
        agents = fleet.discover(home.parent, home / "config" / "agents.toml", now=now)
        schedule = fleet.last_schedule
    else:
        schedule = fleet.load_schedule(home.parent)
    try:
        hour = int((config.load_toml(home / "config" / "claudia.toml").get("schedule") or {}).get("scribe_hour", 6))
        hour = hour if 0 <= hour <= 23 else 6
    except (config.ConfigError, AttributeError, OSError, TypeError, ValueError):
        hour = 6
    return look(agents, schedule, home / "logs", now, home, hour)
