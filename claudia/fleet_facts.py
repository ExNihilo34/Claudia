"""Plain facts about the fleet that Claudia reads from files on this PC and shows on her desk (new in 3.4.1).

Why: in the original fleet the meeting room once spent a week of talk on three questions that files on the PC
already answer, and that no agent could see:

  * "Tank shows as running and nobody knows it. Treat it as an intruder." Tank is the owner's own update installer.
  * "There is no release record for the versions that run." Each agent's CURRENT file says since
    when it names that version, and Tank keeps a record of every release it installed or failed to install.
  * "Zapp is not responding." Zapp stopped when the PC restarted. By design it never starts live trading by
    itself, and its own start-up log says so each time the PC starts.

Everything here is read-only and never raises. It reads only: each agent's CURRENT file (its date, not more),
Tank's own release record (titles, results, dates) and the last line of Zapp's start-up log. It never reads keys,
.env files, settings, sign-in files, trades or balances, and it never writes anything.
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

MAX_RECORDS = 12            # newest release records shown on the desk
NOTE_CHARS = 200            # a record's note is cut to this length
TAIL_BYTES = 4096           # how much of a log's end is read
WAITING_MARK = "not started: no standing confirmation"

TANK_NOTE = ("Tank is the owner's own update installer on this PC. The owner installed it. It is not a member of "
             "this room and it is not an intruder. It installs the releases that the owner's release process placed "
             "and keeps the record shown under release_records.")
ZAPP_WAITING_NOTE = ("Zapp stopped when the PC restarted and has not been started since. This is by design, not a "
                     "crash: Zapp never starts real-money trading by itself. Only the owner starts it, in the Zapp "
                     "window (Start LIVE). Nothing here can or should start it.")


def _day(ts: float) -> str:
    try:
        return datetime.fromtimestamp(float(ts)).strftime("%Y-%m-%d")
    except (OverflowError, OSError, ValueError, TypeError):
        return ""


def _one_line(text: Any, limit: int = NOTE_CHARS) -> str:
    return " ".join(str(text or "").split())[:limit]


def since(home: Path) -> str:
    """The day since which the agent's CURRENT file names the version it names now ("" when unknown)."""
    try:
        return _day(os.path.getmtime(Path(home) / "CURRENT"))
    except OSError:
        return ""


def tank_home(fleet_root: Path) -> Path | None:
    home = Path(fleet_root) / "Tank"
    try:
        return home if (home / "CURRENT").is_file() else None
    except OSError:
        return None


def release_records(fleet_root: Path) -> dict:
    """Tank's own record of releases, newest last: {} when Tank is not there or its record cannot be read."""
    home = tank_home(fleet_root)
    if home is None:
        return {}
    try:
        raw = json.loads((home / "data" / "releases.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(raw, dict):
        return {}
    cards = raw.get("cards")
    rows = []
    for card in (cards.values() if isinstance(cards, dict) else []):
        if not isinstance(card, dict) or not card.get("title"):
            continue
        try:
            ts = float(card.get("ts") or 0)
        except (TypeError, ValueError):
            ts = 0.0
        row = {"release": _one_line(card.get("title"), 60), "result": _one_line(card.get("status"), 30),
               "when": _one_line(card.get("when"), 20)}
        if row["result"] != "installed" and card.get("note"):
            row["note"] = _one_line(card.get("note"))
        rows.append((ts, row))
    rows.sort(key=lambda pair: pair[0])
    out: dict = {"kept_by": "Tank", "records": [row for _, row in rows[-MAX_RECORDS:]]}
    halted = _one_line(raw.get("halted"), 120)
    if halted:
        out["automatic_installs"] = ("off: Tank switched them off by itself after '" + halted + "'. Later releases "
                                     "wait until the owner switches automatic installs on again in Tank's window.")
    elif str(raw.get("mode") or "").lower() == "off" or raw.get("off"):
        out["automatic_installs"] = "off: switched off in Tank's window"
    else:
        out["automatic_installs"] = "on"
    return out


def _last_line(path: Path) -> str:
    try:
        with open(path, "rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - TAIL_BYTES))
            lines = fh.read().decode("utf-8", "replace").splitlines()
    except OSError:
        return ""
    for line in reversed(lines):
        if line.strip():
            return line.strip()
    return ""


def zapp_waits_for_jacob(home: Path, heartbeat_ts: float | None) -> bool:
    """True when Zapp's own start-up log says, after its last heartbeat, that it did not start because only the owner
    may start it. False when the log is missing, says something else, or is older than the heartbeat."""
    path = Path(home) / "data" / "autostart_log.txt"
    if WAITING_MARK not in _last_line(path):
        return False
    if heartbeat_ts is None:
        return True
    try:
        return os.path.getmtime(path) >= float(heartbeat_ts)
    except (OSError, TypeError, ValueError):
        return False


def notes(agents: Iterable[Any]) -> dict:
    """{agent name: {"since": day, "note": words}} for the desk. Only what the files say; an agent without
    anything to add is left out."""
    out: dict = {}
    for a in agents:
        try:
            name = str(a.name)
            entry: dict = {}
            day = since(a.home)
            if day:
                entry["on_this_version_since"] = day
            low = name.lower()
            if low == "tank":
                entry["note"] = TANK_NOTE
            elif low == "zapp" and getattr(a, "state", "") != "running":
                beat = getattr(a, "heartbeat", None)
                beat_ts = beat.timestamp() if beat is not None else None
                if zapp_waits_for_jacob(a.home, beat_ts):
                    entry["note"] = ZAPP_WAITING_NOTE
            if entry:
                out[name] = entry
        except Exception:  # noqa: BLE001  a desk fact is never worth a failed round
            continue
    return out


__all__ = ["TANK_NOTE", "ZAPP_WAITING_NOTE", "notes", "release_records", "since", "tank_home",
           "zapp_waits_for_jacob"]
