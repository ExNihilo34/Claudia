"""How well each agent has kept going, not only whether it runs right now. 4.11.0.

The watch looks at every agent once a minute. This writes down only what changes, in logs/uptime.jsonl:
    {"ts": ..., "agent": "Key", "is": "down"}          up, rest (off by its schedule, or starting) or down
    {"ts": ..., "watch": "on", "last": ...}            Claudia began to look again; between "last" and now nobody looked
Time in which Claudia herself was off is unknown, and is never counted for or against an agent.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

UP, REST, DOWN, UNKNOWN = "up", "rest", "down", "unknown"
FILE, ALIVE = "uptime.jsonl", "uptime_alive.json"
GAP = timedelta(minutes=5)             # looks further apart than this leave a hole
DAYS = 7
KEEP = timedelta(days=35)
MAX_BYTES = 1_500_000


@dataclass(frozen=True)
class Span:
    start: datetime
    end: datetime
    kind: str

    @property
    def length(self) -> timedelta:
        return self.end - self.start


def _ts(value: Any) -> datetime | None:
    from .proposals import parse_ts
    t = parse_ts(value) if isinstance(value, str) else None
    return t if t is None or t.tzinfo else t.replace(tzinfo=timezone.utc)


def _rows(path: Path) -> list[dict]:
    out = []
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return out
    for line in text.splitlines():
        try:
            row = json.loads(line)
        except ValueError:
            continue
        when = _ts(row.get("ts")) if isinstance(row, dict) else None
        if when is not None:
            out.append({**row, "at": when})
    return out


def kind_of(agent: Any, state: str) -> str:
    """up, rest or down for one look. An agent somebody stopped on purpose rests: its silence is not a fault."""
    if state == "running":
        return UP
    stopped = any(str(f).startswith(("HALTED", "STOP requested")) for f in getattr(agent, "flags", ()))
    return REST if stopped or state in ("off", "starting", "elsewhere") else DOWN


class Recorder:
    """Writes the record. Told once a minute what each agent is doing."""

    def __init__(self, logs: Path, guard: Any = None) -> None:
        self.path, self.alive, self.guard = Path(logs) / FILE, Path(logs) / ALIVE, guard
        self.seen: dict[str, str] = {}
        self.last: datetime | None = None
        self.versions: dict[str, str] | None = None
        self.told: set[tuple[str, str]] = set()          # (agent, version) whose first days were already remarked on

    def _write(self, path: Path, text: str, add: bool = False) -> None:
        if self.guard is not None:
            (self.guard.append if add else self.guard.write_text)(path, text)
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a" if add else "w", encoding="utf-8", newline="") as fh:
            fh.write(text)

    def note(self, states: dict[str, str], now: datetime, versions: dict[str, str] | None = None) -> None:
        """states: agent -> up, rest or down. An agent that is left out keeps what was last known. Never raises."""
        try:
            lines = []
            if self.last is None or not timedelta(0) <= now - self.last <= GAP:
                if self.last is None:
                    try:
                        self.last = _ts(json.loads(self.alive.read_text(encoding="utf-8")).get("ts"))
                    except (OSError, ValueError, AttributeError):
                        self.last = None
                    self._trim(now)
                lines.append({"ts": now.isoformat(), "watch": "on", "last": self.last.isoformat() if self.last else None})
                self.seen.clear()
            for agent, kind in states.items():
                if self.seen.get(agent) != kind:
                    lines.append({"ts": now.isoformat(), "agent": agent, "is": kind})
                    self.seen[agent] = kind
            if self.versions is None:
                self.versions = {}
                for r in _rows(self.path):
                    if isinstance(r.get("agent"), str):
                        if r.get("version"):
                            self.versions[r["agent"]] = str(r["version"])
                        if r.get("told"):
                            self.told.add((r["agent"], str(r["told"])))
            for agent, version in (versions or {}).items():
                if version and self.versions.get(agent) != version:
                    lines.append({"ts": now.isoformat(), "agent": agent, "version": version})
                    self.versions[agent] = version
            if lines:
                self._write(self.path, "".join(json.dumps(x) + "\n" for x in lines), add=True)
            self._write(self.alive, json.dumps({"ts": now.isoformat()}))
            self.last = now
        except Exception:  # noqa: BLE001 - a full disk must not stop the watch
            log.exception("uptime: could not write the record")

    def tell(self, agent: str, version: str, now: datetime) -> bool:
        """True the first time for this version, also over restarts."""
        if (agent, version) in self.told:
            return False
        self.told.add((agent, version))
        try:
            self._write(self.path, json.dumps({"ts": now.isoformat(), "agent": agent, "told": version}) + "\n", add=True)
        except Exception:  # noqa: BLE001
            log.exception("uptime: could not write the record")
        return True

    def _trim(self, now: datetime) -> None:
        if not self.path.is_file() or self.path.stat().st_size < MAX_BYTES:
            return
        kept = [r for r in _rows(self.path) if r["at"] >= now - KEEP]
        self._write(self.path, "".join(json.dumps({k: v for k, v in r.items() if k != "at"}) + "\n" for r in kept))


def spans(logs: Path, now: datetime, days: int = DAYS) -> dict[str, list[Span]]:
    """What each agent did over the last days, oldest first, without holes: a time nobody looked is `unknown`."""
    start = now - timedelta(days=days)
    rows = sorted((r for r in _rows(Path(logs) / FILE) if r["at"] <= now), key=lambda r: r["at"])
    try:
        looked = _ts(json.loads((Path(logs) / ALIVE).read_text(encoding="utf-8")).get("ts"))
    except (OSError, ValueError, AttributeError):
        looked = None
    marks: dict[str, list[tuple[datetime, str]]] = {}
    for r in rows:
        agent, kind = r.get("agent"), r.get("is")
        if isinstance(agent, str) and kind in (UP, REST, DOWN):
            marks.setdefault(agent, []).append((r["at"], kind))
        elif r.get("watch") == "on":
            for m in marks.values():
                m.append((min(r["at"], max(_ts(r.get("last")) or r["at"], m[-1][0])), UNKNOWN))
    stop = min(now, looked + GAP) if looked else now
    out = {}
    for agent, m in marks.items():
        got: list[Span] = []
        at, kind = start, UNKNOWN
        for when, what in [*m, (stop, UNKNOWN), (now, UNKNOWN)]:
            when = min(max(when, start), now)
            if when > at:
                if got and got[-1].kind == kind:
                    got[-1] = Span(got[-1].start, when, kind)
                else:
                    got.append(Span(at, when, kind))
                at = when
            kind = what
        out[agent] = got
    return out


def switches(logs: Path, now: datetime) -> dict[str, list[tuple[datetime, str, str]]]:
    """For every agent: when it began to run another version, (time, old, new), oldest first."""
    out: dict[str, list[tuple[datetime, str, str]]] = {}
    last: dict[str, str] = {}
    for r in sorted((r for r in _rows(Path(logs) / FILE) if r["at"] <= now), key=lambda r: r["at"]):
        agent, version = r.get("agent"), r.get("version")
        if isinstance(agent, str) and isinstance(version, str) and version:
            if agent in last and last[agent] != version:
                out.setdefault(agent, []).append((r["at"], last[agent], version))
            last[agent] = version
    return out


def length_words(d: timedelta) -> str:
    m = round(d.total_seconds() / 60)
    if m < 60:
        return f"{max(1, m)} min"
    h, m = divmod(m, 60)
    if h < 48:
        return f"{h} h" + (f" {m} min" if m and h < 10 else "")
    return f"{h // 24} days"


def words(got: list[Span]) -> str:
    """One line: "On 99.2% of the time it should be. Down once, for 1 h 5 min.\""""
    up = sum((s.length for s in got if s.kind == UP), timedelta())
    downs = [s for s in got if s.kind == DOWN]
    down = sum((s.length for s in downs), timedelta())
    if up + down < timedelta(hours=1):
        return ""
    if not downs:
        text = "On all the time it should be"
    else:
        share = 100 * up / (up + down)
        text = f"On {min(99.9, share):.1f}% of the time it should be. Down " + (
            f"once, for {length_words(down)}" if len(downs) == 1 else
            f"{'twice' if len(downs) == 2 else f'{len(downs)} times'}, the longest for {length_words(max(s.length for s in downs))}")
    seen = sum((s.length for s in got if s.kind != UNKNOWN), timedelta())
    if got and seen < 0.9 * (got[-1].end - got[0].start):
        text += f". Claudia was looking for {length_words(seen)} of them"
    return text + "."


def last_down(got: list[Span]) -> Span | None:
    return next((s for s in reversed(got) if s.kind == DOWN), None)


def add_rows(cards: list[dict], logs: Path, now: datetime) -> list[dict]:
    """The same lines for !fleet <agent> and for the answers."""
    from . import outages
    try:
        got = recent(logs, now)
        for c in cards:
            text = words(got.get(c["name"], []))
            if text:
                c["rows"].append((f"Last {DAYS} days", text))
                last = outages.row(c, got)
                if last:
                    c["rows"].append(last)
    except Exception:  # noqa: BLE001 - an odd record must not cost the owner an answer
        log.exception("uptime: could not read the record")
    return cards


_cache: dict[tuple, dict[str, list[Span]]] = {}


def recent(logs: Path, now: datetime) -> dict[str, list[Span]]:
    """`spans`, read again only when the record changed or a minute has passed."""
    try:
        st = (Path(logs) / FILE).stat()
    except OSError:
        return {}
    key = (str(logs), st.st_mtime_ns, st.st_size, int(now.timestamp() // 60))
    if key not in _cache:
        _cache.clear()
        _cache[key] = spans(logs, now)
    return _cache[key]
