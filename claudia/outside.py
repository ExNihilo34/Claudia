"""Readings an outside failure explains: a map server that timed out, a Discord outage, no internet. 4.10.0.

A slow answer while somebody else's server is down says nothing about a change to the agent. The agent's own log knows
those minutes. Readings taken in them are left out of the comparison, on both sides of a change, and the result says how
many. They are never dropped quietly, and never because of their value: only the log decides.

A change can also be what causes the failures. So readings are kept when the failures on one side are both spread over
most of its days and at least twice as common as on the other, or when they would take more than a third of a side. The
result then says that too.

In agents.toml a metric source may say  outside = "your own pattern"  or  outside = false  to switch this off.
"""

from __future__ import annotations

import bisect
import logging
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

PATTERN = (r"timed[ -]?out|time-?out(?:error|exception)|(?:connect|read|pool)timeout|connection ?(?:error|reset|refused|aborted)|"
           r"getaddrinfo|name or service not known|temporary failure in name|max retries exceeded|(?:remote|server) ?disconnected|"
           r"service unavailable|bad gateway|gateway time-?out|\b(?:http|status|code)\b\W{0,3}(?:1\.1 )?(?:429|50[234])\b|rate.?limited")
WAS = timedelta(minutes=5)              # a reading up to this long after a failure is explained by it
SOON = timedelta(seconds=30)            # or just before it: some agents log the failure after the slow answer
MOST = 1 / 3                            # never leave out more than this share of a side
MANY_DAYS = 0.6                         # failures on more of a side's days than this are no passing outage
MAX_BYTES = 12_000_000                  # per log file, from its end
MAX_FILES = 12
LOGS = ("*.log", "logs/*.log", "data/*.log", "data/logs/*.log", "logs/*.log.[0-9]", "*.log.[0-9]")
_TIME = re.compile(r"^\W{0,2}(\d{4}-\d\d-\d\d[ T]\d\d:\d\d:\d\d)(?:[.,]\d+)?\s?(Z|[+-]\d\d:?\d\d)?")

Reading = tuple[datetime, float]


def when_of(line: str) -> datetime | None:
    m = _TIME.match(line)
    if not m:
        return None
    try:
        t = datetime.fromisoformat(m.group(1).replace(" ", "T") + (m.group(2) or "").replace("Z", "+00:00"))
        return t.astimezone(timezone.utc)            # with no zone written, a log is in this computer's own time
    except (ValueError, OverflowError, OSError):
        return None


def log_files(folders: list[Path], since: datetime) -> list[Path]:
    """The logs in these folders that were written after `since`, newest first."""
    files: dict[Path, float] = {}
    for folder in folders:
        for glob in LOGS:
            for f in Path(folder).glob(glob):
                try:
                    if f.is_file() and f.stat().st_mtime >= since.timestamp():
                        files[f.resolve()] = f.stat().st_mtime
                except OSError:
                    continue
    return sorted(files, key=files.get, reverse=True)[:MAX_FILES]


def failures(folders: list[Path], start: datetime, end: datetime, pattern: str = PATTERN) -> list[datetime]:
    """When the logs in these folders speak of an outside failure, oldest first. Read only."""
    from .telemetry import tail_lines
    try:
        seek = re.compile(pattern, re.I)
    except re.error as exc:
        log.warning("outside: a pattern in agents.toml cannot be used (%s)", exc)
        return []
    out: set[datetime] = set()
    for f in log_files(folders, start):
        for line in tail_lines(f, 400_000, MAX_BYTES):
            if seek.search(line[:600]):
                t = when_of(line)
                if t is not None and start - WAS <= t <= end:
                    out.add(t)
    return sorted(out)


def split(rows: list[Reading], moments: list[datetime]) -> tuple[list[Reading], list[Reading]]:
    """(kept, explained by an outside failure)."""
    kept, out = [], []
    for row in rows:
        i = bisect.bisect_left(moments, row[0] - WAS)
        (out if i < len(moments) and moments[i] <= row[0] + SOON else kept).append(row)
    return kept, out


def _spread(out: list[Reading], side: list[Reading], share: float, other: float) -> bool:
    """All through the days rather than in an outage or two, and at least twice as common as on the other side."""
    days = len({t.date() for t, _ in side})
    return len({t.date() for t, _ in out}) > MANY_DAYS * days and share >= 2 * other


def fair(before: list[Reading], after: list[Reading], moments: list[datetime]) -> dict:
    """What to compare: {"before", "after", "left_before", "left_after", "note"}."""
    whole = {"before": before, "after": after, "left_before": [], "left_after": [], "note": ""}
    if not moments:
        return whole
    moments = sorted(moments)
    kb, lb = split(before, moments)
    ka, la = split(after, moments)
    if not lb and not la:
        return whole
    sb, sa = len(lb) / max(1, len(before)), len(la) / max(1, len(after))
    if _spread(la, after, sa, sb):
        return {**whole, "note": f"Outside failures were more common after the change ({len(la)} of {len(after)} readings, on several days). "
                                 "The change may be the cause, so nothing was left out."}
    if _spread(lb, before, sb, sa):
        return {**whole, "note": f"Outside failures were more common before the change ({len(lb)} of {len(before)} readings, on several days). "
                                 "The change may have cured them, so nothing was left out."}
    if max(sb, sa) > MOST:
        return {**whole, "note": f"Outside failures touch {len(lb)} readings before and {len(la)} after. That is too many to leave out, so read this result with care."}
    n = len(lb) + len(la)
    return {"before": kb, "after": ka, "left_before": lb, "left_after": la,
            "note": f"{n} reading{' was' if n == 1 else 's were'} left out ({len(lb)} before, {len(la)} after): the log shows an outside failure in those minutes."}


def for_source(entry: Any, source: dict, before: list[Reading], after: list[Reading], start: datetime, end: datetime) -> dict:
    """`fair` for one agent's metric. Any trouble with the logs means: compare everything, as before."""
    want = source.get("outside", True)
    if want is False or not (before or after):
        return fair(before, after, [])
    try:
        folders = [Path(entry.folder)]
        try:
            folders.append(Path(entry.current_folder()))
        except Exception:  # noqa: BLE001 - an agent without a CURRENT file still has its folder
            pass
        moments = failures(folders, start, end, want if isinstance(want, str) and want.strip() else PATTERN)
    except Exception as exc:  # noqa: BLE001
        log.warning("outside: could not read the logs of %s (%s)", getattr(entry, "name", "?"), type(exc).__name__)
        moments = []
    return fair(before, after, moments)
