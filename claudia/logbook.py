"""The troubles in a log, read once. 4.28.0.

An agent's log grows by a few lines a minute and is asked about often: what keeps going wrong, the week, the help file.
Before, every question read all of it again, 12 MB of it if need be. Here a log is read once; after that only what was
added. If it was rotated, cut or rewritten, it is read afresh. Nothing is written, and only troubles are remembered.
"""

from __future__ import annotations

import re
import threading
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from .outages import _BAD, _HEAD, _WARN
from .outside import _TIME, MAX_BYTES, when_of

LAST = re.compile(r"^[\w.]*(?:Error|Exception|Interrupt|Exit)\b\s*(?::|$)")
LONGEST = 4000                            # characters kept of one line
KEEP_FILES = 200
MARK = 96                                 # bytes compared at both ends to see that it is still the same log

Event = tuple[datetime, bool, str]        # when, is it an error, what it says


@dataclass
class Book:
    """What one log says."""
    events: list[Event] = field(default_factory=list)
    days: dict[str, datetime] = field(default_factory=dict)      # the first line of each day
    last: str = ""                                               # the newest line that has a time
    open_: bool = False                                          # an error whose traceback may still follow
    at: int = 0                                                  # read up to here
    head: bytes = b""
    tail: bytes = b""

    def add(self, text: str) -> None:
        events, days, day = self.events, self.days, self.last[:10]
        for line in text.splitlines():
            m = _TIME.match(line)
            if m:
                try:
                    datetime.fromisoformat(m.group(1).replace(" ", "T"))
                except ValueError:
                    m = None
            if m:
                self.last = m.group(0).strip()
                if m.group(1)[:10] != day:
                    day = m.group(1)[:10]
                    if day not in days and (t := when_of(line)):
                        days[day] = t
                bad = bool(_BAD.search(line))
                self.open_ = bad
                if (bad or _WARN.search(line)) and (t := when_of(line)):
                    events.append((t, bad, _HEAD.sub("", line).strip()[:LONGEST]))
            elif self.open_ and events and LAST.match(line.strip()):
                when, _, head = events[-1]
                said = line.strip()[:LONGEST]
                events[-1] = (when, True, said if "Traceback" in head else f"{head.split(' (', 1)[0].rstrip(':')}: {said}")

    def newest(self) -> datetime | None:
        return when_of(self.last) if self.last else None

    def oldest(self, since: datetime) -> datetime | None:
        """The first line from `since` on, to the day."""
        got = [t for t in self.days.values() if t >= since]
        first = min(self.days.values(), default=None)
        if first is not None and first < since and any(t.astimezone().date() == since.astimezone().date() for t in self.days.values()):
            return since
        return min(got, default=None)


_books: "OrderedDict[str, Book]" = OrderedDict()
_lock = threading.Lock()


def read(path: Path) -> Book:
    """The troubles of this log up to now. An unreadable log is an empty one."""
    key = str(path)
    with _lock:
        try:
            with open(path, "rb") as fh:
                fh.seek(0, 2)
                size = fh.tell()
                old = _books.get(key)
                if old is not None and (size < old.at or not _same(fh, old)):
                    old = None
                if old is None:
                    old = Book(at=max(0, size - MAX_BYTES))
                    fh.seek(old.at)
                    if old.at:
                        old.at += len(fh.readline())            # the rest of a line that began before
                    fh.seek(0)
                    old.head = fh.read(min(MARK, size))
                fh.seek(old.at)
                raw = fh.read(max(0, size - old.at))
        except OSError:
            _books.pop(key, None)
            return Book()
        done = raw.rfind(b"\n") + 1
        if done:
            old.add(raw[:done].decode("utf-8", "replace"))
            old.at += done
            old.tail = raw[max(0, done - MARK):done]
        _books[key] = old
        _books.move_to_end(key)
        while len(_books) > KEEP_FILES:
            _books.popitem(last=False)
        shown = Book(list(old.events), dict(old.days), old.last, old.open_)
    if done < len(raw):                                          # a last line without its end: read, but read again next time
        shown.add(raw[done:].decode("utf-8", "replace"))
    return shown


def _same(fh, old: Book) -> bool:
    fh.seek(0)
    if fh.read(len(old.head)) != old.head:
        return False
    fh.seek(max(0, old.at - len(old.tail)))
    return fh.read(len(old.tail)) == old.tail


def offset_at(path: Path, when: datetime) -> int:
    """Where in the log the first line at or after `when` begins, found by halving: a long log is not read for it."""
    try:
        with open(path, "rb") as fh:
            fh.seek(0, 2)
            lo, hi = 0, fh.tell()
            while hi - lo > 4096:
                mid = (lo + hi) // 2
                fh.seek(mid)
                fh.readline()
                at, t = fh.tell(), None
                while t is None and fh.tell() < hi:
                    at = fh.tell()
                    t = when_of(fh.readline(LONGEST).decode("utf-8", "replace"))
                if t is None or t >= when:
                    hi = mid
                else:
                    lo = at
            fh.seek(lo)
            if lo:                                             # lo is the start of a line that is too early
                fh.readline()
            while True:
                at = fh.tell()
                raw = fh.readline()
                if not raw or ((t := when_of(raw[:200].decode("utf-8", "replace"))) and t >= when):
                    return at
    except OSError:
        return 0


def lines_from(path: Path, when: datetime, before: int = 6, limit: int = 1500) -> list[str]:
    """The lines from `when` on, with a few before it so that the cause is in sight."""
    at = offset_at(path, when)
    try:
        with open(path, "rb") as fh:
            start = max(0, at - 6000)
            fh.seek(start)
            lead = fh.read(at - start).decode("utf-8", "replace").splitlines()
            lead = lead[1:] if start else lead
            text = fh.read(limit * 600).decode("utf-8", "replace").splitlines()
    except OSError:
        return []
    return [*lead[-before:], *text[:limit]]
