"""Did it come back? 4.45.0.

"Restarted Key." used to be the answer the moment the start command was given, whether Key came up or not. Now the state
before a restart is written down, and the heartbeat is watched until a new process reports, or until it is clear that none
will. A heartbeat of the process that ran before proves nothing: that one was never stopped.

The record is `logs/restarts.json`: agent -> its last restart. Claudia writes it; her window reads it and judges for itself
with the same function, so it knows also when Claudia is the one that is away.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from dataclasses import asdict, dataclass, fields, replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from . import files, fleet, one

log = logging.getLogger(__name__)

FILE = "restarts.json"
WAITING, BACK, SAME, SILENT, UNKNOWN, FAILED = "waiting", "back", "same", "silent", "unknown", "failed"
BAD = (SAME, SILENT, UNKNOWN, FAILED)
OLD_GOES_S = 20.0                       # so long the old process may still report: start scripts take a moment to end it
LOOK_S = 2.0
LIMIT_S = 180.0                         # an agent reports in its first seconds and once a minute after that
SHOW_BACK_S, SHOW_BAD_S = 600.0, 86400.0
_write = threading.Lock()


@dataclass
class Sign:
    """What an agent's heartbeat file says right now."""
    beat: datetime | None = None
    pid: int | None = None
    version: str = ""
    unreadable: bool = False
    started: datetime | None = None     # only known of Claudia herself, from her lock


@dataclass
class Restart:
    agent: str
    sent: str
    limit_s: float = 180.0
    pid: int | None = None              # the process that ran before
    version: str = ""
    beats: bool = True                  # it wrote a heartbeat before
    off: bool = False                   # by its schedule it should not run at this hour
    state: str = WAITING
    words: str = ""
    ended: str = ""

    @property
    def at(self) -> datetime:
        return fleet.parse_ts(self.sent) or datetime.min.replace(tzinfo=timezone.utc)


def sign(home: Path, heartbeat_path: Path | None = None) -> Sign:
    paths = fleet.health_paths(home, fleet.resolve_current(home), heartbeat_path)
    where, data = fleet._freshest_health(paths)
    if where is None:
        return Sign(unreadable=any(p.is_file() for p in paths))
    pid = data.get("pid")
    held = one.read(home)
    return Sign(fleet.beat_time(data), pid if isinstance(pid, int) and not isinstance(pid, bool) else None, str(data.get("version") or ""),
                started=fleet.parse_ts(held.get("since")) if pid and held.get("pid") == pid else None)


def is_new(pid: int | None, version: str, now: Sign) -> bool:
    """Does this heartbeat come from another process than the one before? Without process numbers it has to be believed."""
    return pid is None or now.pid is None or now.pid != pid or bool(now.version and version and now.version != version)


def judge(r: Restart, s: Sign, now: datetime) -> tuple[str, str]:
    """(state, one or two plain sentences)."""
    if r.state != WAITING:
        return r.state, r.words
    name, since = r.agent, (now - r.at).total_seconds()
    fresh = s.beat is not None and s.beat > r.at
    if fresh and (is_new(r.pid, r.version, s) or (s.started is not None and s.started > r.at)):
        took = max(1, round((s.beat - r.at).total_seconds()))
        change = f" It now runs {s.version}; it was {r.version}." if s.version and r.version and s.version != r.version else ""
        return BACK, f"{name} is back, {took} s after the restart.{change}"
    old = fresh and (s.beat - r.at).total_seconds() > OLD_GOES_S
    if since < r.limit_s:
        return WAITING, (f"The {name} that ran before still reports. Waiting for it to end." if old else f"Waiting for {name}'s first sign of life.")
    minutes = f"{r.limit_s / 60:.0f} minutes" if r.limit_s >= 120 else f"{r.limit_s:.0f} seconds"
    if old:
        return SAME, (f"{name} did not restart: the process that ran before ({r.pid}) is still the one that reports. Its start file may have started a second one "
                      "next to it. Close the old one by hand.")
    if s.unreadable:
        return UNKNOWN, f"I cannot read {name}'s heartbeat file, so I do not know whether it is back. Look yourself."
    if not r.beats and s.beat is None:
        return UNKNOWN, f"{name} writes no heartbeat, so I cannot tell whether it is back. Look yourself."
    if r.off:
        return UNKNOWN, f"No sign of life from {name} {minutes} after the restart. By its schedule it is off at this hour, so that may be right."
    return SILENT, f"No sign of life from {name} {minutes} after the restart. Its log says why."


@dataclass
class Seen:
    """What a window shows of a restart."""
    agent: str
    state: str
    words: str
    seconds: int                        # since it was sent


def seen(r: Restart, s: Sign, now: datetime) -> Seen | None:
    """How it looks now. None: long enough ago that nobody needs it any more."""
    since = (now - r.at).total_seconds()
    state, words = judge(r, s, now)
    if state == BACK and r.state == WAITING:
        words = f"{r.agent} is back."                                # how long it took is for the one who saw its first heartbeat
    if state in (SAME, SILENT, UNKNOWN):                            # it may still have come, only later than anybody waited
        late, _ = judge(replace(r, state=WAITING, limit_s=float("inf")), s, now)
        if late == BACK:
            took = (s.beat - r.at).total_seconds()
            state, words = BACK, f"{r.agent} is back, but it took longer than usual." if took < 3600 else f"{r.agent} runs again."
    done = fleet.parse_ts(r.ended) or r.at
    if state == BACK and (now - done).total_seconds() > SHOW_BACK_S or since > SHOW_BAD_S:
        return None
    return Seen(r.agent, state, words, max(0, int(since)))


# ------------------------------------------------------------------------------------------------ the record
def read(home: Path) -> dict[str, Restart]:
    try:
        data = json.loads(files.read(Path(home) / "logs" / FILE))
    except (OSError, ValueError):
        return {}
    known, out = {f.name for f in fields(Restart)}, {}
    for name, row in (data.items() if isinstance(data, dict) else ()):
        try:
            r = Restart(**{k: v for k, v in row.items() if k in known})
            r.limit_s = float(r.limit_s)
            if fleet.parse_ts(r.sent) and isinstance(r.words, str):
                out[name] = r
        except (AttributeError, TypeError, ValueError):
            continue
    return out


def write(home: Path, r: Restart, guard: Any = None) -> None:
    """Never raises: a restart is not held up by its own record."""
    path = Path(home) / "logs" / FILE
    with _write:
        rows = read(home)
        rows[r.agent] = r
        text = json.dumps({k: asdict(v) for k, v in rows.items()}, indent=1)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if guard is not None:
                guard.write_text(path, text)
            else:
                tmp = path.with_suffix(".tmp")
                tmp.write_text(text, encoding="utf-8")
                files.swap(tmp, path)
        except Exception as exc:  # noqa: BLE001
            log.warning("could not write down the restart of %s: %s", r.agent, exc)


def begin(ctx: Any, name: str, folder: Path, heartbeat_path: Path | None = None) -> Restart:
    from .deployer import patience
    s, off = sign(folder, heartbeat_path), False
    try:
        root = Path(ctx.settings.base_dir).parent
        off = fleet.inspect(folder, now=ctx.now(), heartbeat_path=heartbeat_path, name=name, schedule=fleet.load_schedule(root)).state == "off"
    except Exception:  # noqa: BLE001 - only the wording depends on it
        log.debug("no schedule for %s", name, exc_info=True)
    r = Restart(name, ctx.now().isoformat(), min(LIMIT_S, patience(ctx.settings).total_seconds()), s.pid, s.version, s.beat is not None, off)
    write(ctx.settings.base_dir, r, ctx.guard)
    return r


def end(ctx: Any, r: Restart, state: str, words: str) -> None:
    r.state, r.words, r.ended = state, words, ctx.now().isoformat()
    write(ctx.settings.base_dir, r, ctx.guard)


def watch(ctx: Any, r: Restart, folder: Path, heartbeat_path: Path | None = None, *, sleep: Callable[[float], None] = time.sleep) -> str:
    """Look until it is clear, then write it down and say it."""
    while True:
        try:
            s = sign(folder, heartbeat_path)
        except Exception:  # noqa: BLE001 - whatever is wrong with the file, the restart gets its answer
            s = Sign(unreadable=True)
        state, words = judge(r, s, ctx.now())
        if state != WAITING:
            break
        sleep(LOOK_S)
    end(ctx, r, state, words)
    ctx.say(words, key=f"restart:{r.agent}:{r.sent}")
    return state


def resume(ctx: Any) -> int:
    """After Claudia's own start: go on looking for what an earlier one restarted, herself included."""
    n = 0
    for name, r in read(ctx.settings.base_dir).items():
        if r.state != WAITING:
            continue
        if ctx.now() - r.at > timedelta(hours=6):
            end(ctx, r, UNKNOWN, f"I was away while {name} restarted, so I did not see it come back.")
            continue
        try:
            entry = ctx.registry.get(name)
            folder, beat = Path(entry.folder), getattr(entry, "heartbeat_path", None)
        except Exception:  # noqa: BLE001 - Claudia herself need not be in the list
            if name.lower() != "claudia":
                continue
            folder, beat = Path(ctx.settings.base_dir), None
        ctx.spawn(lambda r=r, folder=folder, beat=beat: watch(ctx, r, folder, beat), f"restart-{name}")
        n += 1
    return n
