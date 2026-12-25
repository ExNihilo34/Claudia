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

from . import agent_schedule as S
from . import uptime
from .fleet import utcnow

DAYS, LATELY = 30, 10
FEW = 3                                 # fewer times down than this is no habit
SEEN = timedelta(days=5)                # less than this seen before is no "before"
HOURS = 2                               # a habit fits into this many hours of the day
TOGETHER = timedelta(minutes=10)        # two agents that go down this close to each other went down together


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
    key: str = ""                        # hour:3, since:2.10.0, often, better: stays the same while the habit does
    hint: str = ""                       # where to look, when the records say so

    def words(self) -> str:
        return f"{self.text[:1].upper()}{self.text[1:]}." + (f" {self.hint}" if self.hint else "")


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
            lines += ["", "**What stands out**", *(f"- {n.agent} {n.text}." + (f" {n.hint}" if n.hint else "") for n in self.notes)]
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


def _hour(h: int) -> str:
    return f"{(h % 24) % 12 or 12} {'AM' if h % 24 < 12 else 'PM'}"


def _same_hour(row: Row) -> Note | None:
    """Most of its times down began within the same two hours of the day, on different days."""
    if len(row.downs) < FEW:
        return None
    at = [(s.start.astimezone(), s.start.astimezone().hour + s.start.astimezone().minute / 60) for s in row.downs]
    def fits(h: int) -> tuple[int, float]:              # the most days, then the hours that have them in the middle
        there = [(x - h) % 24 for _, x in at if (x - h) % 24 < HOURS]
        return len({w.date() for w, x in at if (x - h) % 24 < HOURS}), -abs(sum(there) / len(there) - HOURS / 2) if there else 0.0
    best = max(range(24), key=fits)
    hits = [w for w, x in at if (x - best) % 24 < HOURS]
    if len({w.date() for w in hits}) < FEW or len(hits) < 0.7 * len(at):
        return None
    many = "all" if len(hits) == len(at) else str(len(hits))
    return Note(row.name, "warn", f"goes down at the same time of day: {many} of its {len(at)} times began between {_hour(best)} and {_hour(best + HOURS)}", f"hour:{best}")


def _where(row: Row, note: Note, rows: list[Row], schedule: Any, now: datetime) -> str:
    """What else happens at that hour: agents that fall over together, or an agent whose day begins then."""
    begin = int(note.key.partition(":")[2])
    hits = [s.start for s in row.downs if (s.start.astimezone().hour + s.start.astimezone().minute / 60 - begin) % 24 < HOURS]
    with_it = []
    for other in rows:
        near = sum(any(abs(s.start - at) <= TOGETHER for s in other.downs) for at in hits) if other is not row else 0
        if near >= 2 and near >= 0.6 * len(hits):
            with_it.append(other.name)
    if with_it:
        return f"{_names(with_it)} went down with it, so look at the computer (an update, a backup, sleep), not at the agent."
    starts = []
    for other in rows if schedule is not None else ():
        plan = schedule.plan_for(other.name)
        if other is row or plan is None or plan.kind not in ("window", "runs_at"):
            continue
        local = now.astimezone().replace(tzinfo=None)
        at = next((a for a, _ in S._windows_around(plan, local) if (a.hour + a.minute / 60 - begin + 0.25) % 24 < HOURS + 0.25), None)
        if at is not None:
            starts.append(f"{other.name} starts at {f'{at:%I:%M %p}'.lstrip('0')}")
    return f"{_names(starts)}, and may be in its way." if starts else "Look at what else runs on the computer then."


def _names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"


def _since(row: Row, now: datetime) -> Note | None:
    """Down ever since one version, more often than before, or not any more."""
    def seen(a: datetime, b: datetime) -> timedelta:
        return sum((d.up + d.down for d in row.days if a <= d.start and d.end <= b), timedelta())
    begin = row.days[0].start
    for when, _old, new in [m for d in row.days for m in d.marks][::-1]:
        after = [s for s in row.downs if s.start >= when]
        if len(after) >= FEW and len(after) == len(row.downs) and seen(begin, when) >= SEEN:
            return Note(row.name, "warn", f"was never down before {new}, and {times(len(after))} since it was switched on", f"since:{new}")
    cut = row.days[-LATELY].start
    late = [s for s in row.downs if s.start >= cut]
    old = [s for s in row.downs if s.start < cut]
    seen_late, seen_old = seen(cut, now), seen(begin, cut)
    if seen_old < SEEN or seen_late < SEEN:
        return None
    if len(late) >= FEW and len(late) / (seen_late / timedelta(days=1)) >= 2 * len(old) / (seen_old / timedelta(days=1)):
        return Note(row.name, "warn", f"is down more often than it was: {times(len(late))} in the last {LATELY} days, " + (f"{times(len(old))} in the {DAYS - LATELY} before" if old else f"never in the {DAYS - LATELY} before"), "often")
    if len(old) >= FEW and not late:
        return Note(row.name, "good", f"has not been down in the last {LATELY} days, after {times(len(old))} in the {DAYS - LATELY} before", "better")
    return None


def look(agents: Iterable[Any], logs: Path, now: datetime | None = None, schedule: Any = None) -> Month:
    """agents need .name and .state (what fleet.discover gives). Claudia herself has no record: she is the one who looks."""
    now = now or utcnow()
    spans, moves = uptime.spans(logs, now, DAYS), uptime.switches(logs, now)
    out = Month(_days(now)[0].start, now)
    for a in agents:
        if a.name == "Claudia":
            continue
        row = _row(a.name, str(getattr(a, "state", "")), spans.get(a.name, []), moves.get(a.name, []), now)
        out.rows.append(row)
        lately = _since(row, now)
        out.notes += [n for n in (lately, None if lately and lately.key == "better" else _same_hour(row)) if n]
    for n in out.notes:
        if n.key.startswith("hour:"):
            n.hint = _where(next(r for r in out.rows if r.name == n.agent), n, out.rows, schedule, now)
    out.notes.sort(key=lambda n: n.tone != "warn")
    return out


def of_home(home: Path, now: datetime | None = None, agents: Iterable[Any] | None = None) -> Month:
    from . import fleet
    home = Path(home)
    if agents is None:
        agents = fleet.discover(home.parent, home / "config" / "agents.toml", now=now)
    return look(agents, home / "logs", now, fleet.load_schedule(home.parent))


def habits(m: Month) -> dict[str, Note]:
    """What is worth telling the owner without being asked: the same hour every time, or ever since one version. The rest is
    said where the owner looks, because "more often" is already said by the count of the week."""
    return {n.agent: n for n in reversed(m.notes) if n.tone == "warn" and n.key.startswith(("hour:", "since:"))}
