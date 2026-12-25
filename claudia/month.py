"""The last 30 days, day by day: how each agent held out, and what stands out. 4.63.0.

A week shows a bad night. Only a month shows a habit: down at the same hour, down more often than it used to be, or down ever
since one version was switched on. Those three are looked for, by counting, without a model. Reads logs/uptime.jsonl and
nothing else, so what Claudia did not see stays unknown and counts neither for nor against an agent.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from . import uptime
from .fleet import utcnow

DAYS, LATELY = 30, 10
FEW = 3                                 # fewer times down than this is no habit
SEEN = timedelta(days=5)                # less than this seen before is no "before"
HOURS = 2                               # a habit fits into this many hours of the day


@dataclass
class Day:
    date: date
    start: datetime
    end: datetime
    up: timedelta = timedelta()
    rest: timedelta = timedelta()
    down: timedelta = timedelta()
    downs: list = field(default_factory=list)          # the times down, cut at midnight
    marks: list = field(default_factory=list)          # (when, old version, new version)

    def kind(self) -> str:
        return uptime.DOWN if self.downs else uptime.UP if self.up else uptime.REST if self.rest else uptime.UNKNOWN

    def bad(self) -> float:
        """The part of the time it should have run that it was down, 0 to 1."""
        return self.down / (self.up + self.down) if self.downs else 0.0

    def words(self) -> str:
        said = [f"switched from {old} to {new} at {clock(when)}" for when, old, new in self.marks]
        if self.downs:
            many = len(self.downs)
            each = "; ".join(f"from {clock(s.start)} for {uptime.length_words(s.length)}" for s in self.downs[:4])
            said.insert(0, f"down {times(many)}, {each}" + (f"; and {many - 4} more" if many > 4 else ""))
        elif self.up:
            said.insert(0, "no trouble")
        elif self.rest:
            said.insert(0, "resting all day")
        else:
            said.insert(0, "nobody looked")
        return ", ".join(said)

    def title(self) -> str:
        return f"{self.date:%A, %B} {self.date.day}"


@dataclass
class Row:
    name: str
    days: list[Day]
    downs: list = field(default_factory=list)          # whole, not cut at midnight
    state: str = ""

    @property
    def down(self) -> timedelta:
        return sum((s.length for s in self.downs), timedelta())

    @property
    def up(self) -> timedelta:
        return sum((d.up for d in self.days), timedelta())

    def words(self) -> str:
        if self.up + self.down < timedelta(hours=1):
            return "On another computer" if self.state == "elsewhere" else "No record yet"
        if not self.downs:
            return "No trouble"
        return f"Down {times(len(self.downs))}, {uptime.length_words(self.down)}"

    def share(self) -> float | None:
        seen = self.up + self.down
        return 100 * self.up / seen if seen >= timedelta(hours=1) else None


@dataclass
class Note:
    agent: str
    tone: str                            # good, warn
    text: str


@dataclass
class Month:
    start: datetime
    now: datetime
    rows: list[Row] = field(default_factory=list)
    notes: list[Note] = field(default_factory=list)

    def worst(self) -> Row | None:
        return max((r for r in self.rows if r.downs), key=lambda r: (r.down, len(r.downs)), default=None)

    def headline(self) -> str:
        if not any(r.share() is not None for r in self.rows):
            return "No record yet: Claudia writes it while she runs"
        w = self.worst()
        if w is None:
            return "No agent was down in the last 30 days"
        others = sum(bool(r.downs) for r in self.rows) - 1
        return f"{w.name} was down the longest: {times(len(w.downs))}, {uptime.length_words(w.down)} in all" + (
            "" if others else ". Every other agent had no trouble")

    def tone(self) -> str:
        return "warn" if any(n.tone == "warn" for n in self.notes) else "good" if any(r.share() is not None for r in self.rows) else "muted"

    def text(self, limit: int = 1900) -> str:
        lines = [f"**The last {DAYS} days, up to {self.now.astimezone():%B} {self.now.astimezone().day}**", self.headline() + ".", ""]
        for r in self.rows:
            share = r.share()
            bad = max((d for d in r.days if d.downs), key=lambda d: d.down, default=None)
            lines.append(f"**{r.name}**: {r.words()[:1].lower()}{r.words()[1:]}" + (f" (on {min(99.9, share):.1f}% of the time it should be; worst day {bad.date:%B} {bad.date.day})" if bad and share is not None else ""))
        if self.notes:
            lines += ["", "**What stands out**", *(f"- {n.agent} {n.text}" for n in self.notes)]
        out = "\n".join(lines)
        return out if len(out) <= limit else out[:limit - 2].rsplit("\n", 1)[0] + "\n…"


def times(n: int) -> str:
    return "once" if n == 1 else "twice" if n == 2 else f"{n} times"


def clock(when: datetime) -> str:
    return f"{when.astimezone():%I:%M %p}".lstrip("0")


def _midnight(d: date) -> datetime:
    return datetime(d.year, d.month, d.day).astimezone()


def _days(now: datetime) -> list[Day]:
    today = now.astimezone().date()
    dates = [today - timedelta(days=i) for i in range(DAYS - 1, -1, -1)]
    return [Day(d, _midnight(d), min(now, _midnight(d + timedelta(days=1)))) for d in dates]       # 23 or 25 hours when the clock changes


def _row(name: str, state: str, spans: list, moves: list, now: datetime) -> Row:
    days, i = _days(now), 0
    row = Row(name, days, state=state)
    for s in spans:
        if s.kind == uptime.UNKNOWN or s.end <= days[0].start:
            continue
        if s.kind == uptime.DOWN:
            row.downs.append(uptime.Span(max(s.start, days[0].start), s.end, s.kind))
        while i < len(days) - 1 and days[i].end <= s.start:
            i += 1
        for d in days[i:]:
            if d.start >= s.end:
                break
            cut = uptime.Span(max(s.start, d.start), min(s.end, d.end), s.kind)
            if cut.length <= timedelta():
                continue
            if s.kind == uptime.DOWN:
                d.downs.append(cut)
                d.down += cut.length
            elif s.kind == uptime.UP:
                d.up += cut.length
            else:
                d.rest += cut.length
    for when, old, new in moves:
        d = next((d for d in days if d.start <= when < d.end), None)
        if d is not None:
            d.marks.append((when, old, new))
    return row


def _same_hour(row: Row) -> Note | None:
    """Most of its times down began within the same two hours of the day, on different days."""
    if len(row.downs) < FEW:
        return None
    at = [(s.start.astimezone(), s.start.astimezone().hour + s.start.astimezone().minute / 60) for s in row.downs]
    best = max(range(24), key=lambda h: len({w.date() for w, x in at if (x - h) % 24 < HOURS}))
    hits = [w for w, x in at if (x - best) % 24 < HOURS]
    if len({w.date() for w in hits}) < FEW or len(hits) < 0.7 * len(at):
        return None
    name = lambda h: f"{(h % 24) % 12 or 12} {'AM' if h % 24 < 12 else 'PM'}"  # noqa: E731
    many = "all" if len(hits) == len(at) else str(len(hits))
    return Note(row.name, "warn", f"goes down at the same time of day: {many} of its {len(at)} times began between {name(best)} and {name(best + HOURS)}. "
                                  "Look at what runs on the computer then")


def _since(row: Row, now: datetime) -> Note | None:
    """Down ever since one version, more often than before, or not any more."""
    def seen(a: datetime, b: datetime) -> timedelta:
        return sum((d.up + d.down for d in row.days if a <= d.start and d.end <= b), timedelta())
    begin = row.days[0].start
    for when, _old, new in [m for d in row.days for m in d.marks][::-1]:
        after = [s for s in row.downs if s.start >= when]
        if len(after) >= FEW and len(after) == len(row.downs) and seen(begin, when) >= SEEN:
            return Note(row.name, "warn", f"was never down before {new}, and {times(len(after))} since it was switched on")
    cut = row.days[-LATELY].start
    late = [s for s in row.downs if s.start >= cut]
    old = [s for s in row.downs if s.start < cut]
    seen_late, seen_old = seen(cut, now), seen(begin, cut)
    if seen_old < SEEN or seen_late < SEEN:
        return None
    if len(late) >= FEW and len(late) / (seen_late / timedelta(days=1)) >= 2 * len(old) / (seen_old / timedelta(days=1)):
        return Note(row.name, "warn", f"is down more often than it was: {times(len(late))} in the last {LATELY} days, " + (f"{times(len(old))} in the {DAYS - LATELY} before" if old else f"never in the {DAYS - LATELY} before"))
    if len(old) >= FEW and not late:
        return Note(row.name, "good", f"has not been down in the last {LATELY} days, after {times(len(old))} in the {DAYS - LATELY} before")
    return None


def look(agents: Iterable[Any], logs: Path, now: datetime | None = None) -> Month:
    """agents need .name and .state (what fleet.discover gives). Claudia herself has no record: she is the one who looks."""
    now = now or utcnow()
    spans, moves = uptime.spans(logs, now, DAYS), uptime.switches(logs, now)
    out = Month(_days(now)[0].start, now)
    for a in agents:
        if a.name == "Claudia":
            continue
        row = _row(a.name, str(getattr(a, "state", "")), spans.get(a.name, []), moves.get(a.name, []), now)
        out.rows.append(row)
        out.notes += [n for n in (_since(row, now), _same_hour(row)) if n]
    out.notes.sort(key=lambda n: n.tone != "warn")
    return out


def of_home(home: Path, now: datetime | None = None, agents: Iterable[Any] | None = None) -> Month:
    from . import fleet
    home = Path(home)
    return look(fleet.discover(home.parent, home / "config" / "agents.toml", now=now) if agents is None else agents, home / "logs", now)
