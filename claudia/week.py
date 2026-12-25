"""The week in one page: who ran, what is new, what got better or worse, what it cost. No AI, no cost. 4.17.0.

Everything is counted from what is already on this computer: the record of who ran when, the change history, the
measured proposals, the agents' logs and the two spending records. A number that is not known is left out, never guessed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from . import builds, files, problems, telemetry, uptime
from .changes import Change
from .fleet import parse_ts, read_json

WEEK = timedelta(days=7)
LATE = timedelta(hours=36)               # a weekly message whose time passed while she was off still comes for this long
TIMES = {"6 18": "Sunday at 6 PM", "0 8": "Monday at 8 AM", "4 17": "Friday at 5 PM", "5 9": "Saturday at 9 AM"}
BACK = 4                                 # the record of who ran when is kept for five weeks


@dataclass
class Ran:
    """How one agent did, this week and the one before."""
    name: str
    spans: list = field(default_factory=list)
    share: float | None = None           # of the time it should run, in percent; None: nobody looked long enough
    before: float | None = None
    downs: int = 0
    down: timedelta = timedelta()


@dataclass
class Line:
    tone: str                            # good | bad | warn | muted
    agent: str
    text: str
    page: str = ""                       # where the window opens it
    target: str = ""


@dataclass
class Week:
    start: datetime
    end: datetime
    back: int = 0
    ran: list[Ran] = field(default_factory=list)
    new: list[Line] = field(default_factory=list)        # versions and results
    trouble: list[Line] = field(default_factory=list)    # problems that keep coming, and those that stopped
    keeps: int = 0
    keeps_new: int = 0
    gone: int = 0
    versions: int = 0
    versions_before: int = 0
    usd: float = 0.0
    usd_before: float = 0.0
    built_usd: float = 0.0
    seen: timedelta = WEEK               # for how much of the week there is a record of who ran

    def dates(self) -> str:
        a, b = self.start.astimezone(), self.end.astimezone()
        return f"{a:%B} {a.day} to " + (f"{b.day}" if a.month == b.month else f"{b:%B} {b.day}")

    def share(self, before: bool = False) -> float | None:
        got = [r.before if before else r.share for r in self.ran]
        got = [g for g in got if g is not None]
        return sum(got) / len(got) if got else None

    def tone(self) -> str:
        low = min((r.share for r in self.ran if r.share is not None), default=100.0)
        return "bad" if low < 90 else "warn" if low < 99 or self.keeps_new else "good"

    def headline(self) -> str:
        """The one sentence to read when there is time for one."""
        known = [r for r in self.ran if r.share is not None]
        fell = sorted((r for r in known if r.downs), key=lambda r: r.share or 0)
        if not known:
            return "Nobody kept a record of who ran that week."
        if not fell:
            return "Every agent ran all the time it should." if len(known) > 1 else f"{known[0].name} ran all the time it should."
        first = fell[0]
        text = f"{first.name} was down for {uptime.length_words(first.down)}" + (f" in {first.downs} outages" if first.downs > 1 else "")
        if len(fell) > 1:
            return text + f", and {_names([r.name for r in fell[1:]])} went down too."
        return text + ("; the others ran all the time they should." if len(known) > 1 else ".")

    def rest(self) -> str:
        """The second sentence: what else is worth knowing, shortest first."""
        out = [f"{_count(self.versions, 'new version')}" if self.versions else "No new versions"]
        if self.keeps:
            out.append(f"{_count(self.keeps, 'problem')} that keep{'s' if self.keeps == 1 else ''} coming back" + (f", {self.keeps_new} of them new" if self.keeps_new else ""))
        if self.gone:
            out.append(f"{_count(self.gone, 'problem')} gone")
        text = "; ".join(out) + "."
        return text + (f" Claudia was looking for {uptime.length_words(self.seen)} of the week." if timedelta() < self.seen < 0.9 * WEEK else "")

    def text(self, limit: int = 1900) -> str:
        """For Discord and for the clipboard."""
        out = [f"**The week, {self.dates()}**", self.headline(), self.rest()]
        if any(r.share is not None for r in self.ran):
            out += ["", "**On when it should be**"] + [f"{r.name}: {share_words(r)}" for r in self.ran if r.share is not None]
        mark = {"good": "🟢", "bad": "🔴", "warn": "🟡"}
        for title, rows in (("What is new", self.new), ("What keeps going wrong", self.trouble)):
            if rows:
                out += ["", f"**{title}**"] + [f"{mark.get(x.tone, '⚪')} {x.agent}: {x.text}" for x in rows[:6]]
                if len(rows) > 6:
                    out.append(f"...and {len(rows) - 6} more.")
        out += ["", f"Spent: ${self.usd:,.2f}" + (f", ${self.built_usd:,.2f} of it on builds" if self.built_usd else "") + f" (the week before: ${self.usd_before:,.2f})"]
        text = "\n".join(out)
        return text if len(text) <= limit else text[:limit - 3].rsplit("\n", 1)[0] + "\n..."


def weekly(home: Path) -> str:
    """When the owner wants the week in one message without asking: a key of TIMES, or "" for never. 4.71.0."""
    from .config import load_toml
    try:
        got = str((load_toml(Path(home) / "config" / "claudia.toml").get("schedule") or {}).get("week_message", ""))
    except Exception:  # noqa: BLE001 - blank, damaged or missing: never
        return ""
    return got if got in TIMES else ""


def due(home: Path, now: datetime) -> str:
    """The name of the weekly message that should have gone out by now, "" when there is none. It is the same name until the next one."""
    got = weekly(home)
    if not got:
        return ""
    day, hour = map(int, got.split())
    here = now.astimezone().replace(tzinfo=None)            # by the clock on the wall, also in the week summer time ends
    at = (here - timedelta(days=(here.weekday() - day) % 7)).replace(hour=hour, minute=0, second=0, microsecond=0)
    if at > here:
        at -= WEEK
    return f"week:{at:%Y-%m-%d}" if here - at < LATE else ""


def _count(n: int, what: str) -> str:
    return f"{'one' if n == 1 else n} {what}{'' if n == 1 else 's'}"


def _names(names: list[str]) -> str:
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def share_words(r: Ran) -> str:
    if r.share is None:
        return "no record"
    text = "all the time" if not r.downs else f"{min(99.9, r.share):.1f}%, down {'once' if r.downs == 1 else 'twice' if r.downs == 2 else f'{r.downs} times'} for {uptime.length_words(r.down)}"
    if r.before is not None and abs(r.share - r.before) >= 0.5:
        text += f" ({'up' if r.share > r.before else 'down'} from {r.before:.1f}%)".replace("100.0", "100")
    return text


def _share(spans: list) -> float | None:
    up = sum((s.length for s in spans if s.kind == uptime.UP), timedelta())
    down = sum((s.length for s in spans if s.kind == uptime.DOWN), timedelta())
    return 100 * up / (up + down) if up + down >= timedelta(hours=1) else None


def _ran(names: list[str], logs: Path, end: datetime) -> list[Ran]:
    now, old = uptime.spans(logs, end), uptime.spans(logs, end - WEEK)
    out = []
    for n in names:
        s = now.get(n) or []
        downs = [x for x in s if x.kind == uptime.DOWN]
        out.append(Ran(n, s, _share(s), _share(old.get(n) or []), len(downs), sum((x.length for x in downs), timedelta())))
    return out


def _versions(changes: Iterable[Change], logs: Path, start: datetime, end: datetime) -> list[tuple[datetime, Line]]:
    """One line for every version that went live or was written: the newest thing known about it."""
    got: dict[tuple[str, str], tuple[datetime, Line]] = {}
    title: dict[tuple[str, str], str] = {}
    for c in changes:
        key = (c.agent, c.version)
        if c.kind == "release" and c.version:
            title.setdefault(key, c.title)
        if start < c.when <= end and c.version and c.kind in ("release", "deploy") and key not in got:
            waits = c.status == "built, not switched on"
            got[key] = (c.when, Line("muted" if waits else "good", c.agent, "built, not switched on" if waits else "", "history", c.agent))
    for agent, moves in uptime.switches(logs, end).items():
        for when, old, new in moves:
            if start < when <= end:
                back = telemetry_key(new) < telemetry_key(old)
                got[(agent, new)] = (when, Line("warn" if back else "good", agent, f"went back from {old}" if back else "", "history", agent))
    out = []
    for (agent, version), (when, line) in got.items():
        words = [w for w in (title.get((agent, version), ""), line.text) if w]
        line.text = f"{version}" + (f", {' ('.join(words)}{')' if len(words) > 1 else ''}" if words else "")
        out.append((when, line))
    return out


def telemetry_key(version: str) -> tuple:
    from .fleet import version_key
    return version_key(version or "0")


def _results(home: Path, start: datetime, end: datetime) -> list[tuple[datetime, Line]]:
    """The 7-day measurements that came in."""
    out = []
    for f in sorted((Path(home) / "proposals" / "queue").glob("*.json")):
        p = read_json(f, {})
        m = p.get("measurement") if isinstance(p, dict) else None
        if not isinstance(m, dict) or not isinstance(m.get("verdict"), str):
            continue
        when = parse_ts(m.get("measured_at"))
        if when is None or not start < when <= end:
            continue
        verdict, metric = m["verdict"], str(p.get("metric") or "").replace("_", " ")
        words = f"{verdict}: {metric} was typically {m['before']}, now {m['after']}" if metric and m.get("before") is not None and m.get("after") is not None else verdict
        out.append((when, Line("good" if verdict == "better" else "bad" if m.get("worse") is True else "muted", str(p.get("target_agent") or "?"),
                               f"{str(p.get('change') or 'a change')[:90]} ({words})", "proposals", str(p.get("id") or ""))))
    return out


def _spent(home: Path, start: datetime, end: datetime) -> tuple[float, float]:
    """(Claudia's own answers, builds)"""
    def cost(row: dict, key: str) -> float:
        try:
            when, usd = parse_ts(row.get("ts")), float(row.get(key) or 0)
        except (TypeError, ValueError, AttributeError):
            return 0.0
        return usd if when is not None and start < when <= end and 0 <= usd < 1e6 else 0.0
    own = 0.0
    for raw in telemetry.tail_lines(Path(home) / "logs" / "usage.jsonl", 50_000, 12_000_000):
        try:
            row: Any = files.loads(raw)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("stage") != "evolve":
            own += cost(row, "cost")
    return own, sum(cost(r, "cost_usd") for r in builds._usage_rows(Path(home)))


def look(agents: Iterable[tuple[str, Iterable[Path]]], home: Path, changes: Iterable[Change], now: datetime, back: int = 0) -> Week:
    """agents: (name, folders). back: how many weeks ago."""
    agents, changes, logs = list(agents), list(changes), Path(home) / "logs"
    back = min(max(0, back), BACK)
    end = now - back * WEEK
    start = end - WEEK
    w = Week(start, end, back, _ran([n for n, _ in agents if n != "Claudia"], logs, end))
    w.seen = max((sum((s.length for s in r.spans if s.kind != uptime.UNKNOWN), timedelta()) for r in w.ran), default=timedelta())
    fresh = _versions(changes, logs, start, end)
    w.versions = sum(x.tone == "good" for _, x in fresh)
    w.versions_before = sum(x.tone == "good" for _, x in _versions(changes, logs, start - WEEK, start))
    w.new = [x for _, x in sorted(fresh + _results(home, start, end), key=lambda t: t[0], reverse=True)]
    for p in problems.scan(agents, end, gone=True):
        if not p.times:
            w.gone += 1
            w.trouble.append(Line("good", p.agent, f"gone, it came {p.before} times the week before: {p.said}", "logs", p.agent))
            continue
        w.keeps += 1
        w.keeps_new += p.trend() == "new this week"
        w.trouble.append(Line("bad" if p.error else "warn", p.agent, f"{p.words()}: {p.said}", "logs", p.agent))
    w.trouble.sort(key=lambda x: x.tone == "good")
    own, built = _spent(home, start, end)
    own_b, built_b = _spent(home, start - WEEK, start)
    w.usd, w.usd_before, w.built_usd = own + built, own_b + built_b, built
    return w
