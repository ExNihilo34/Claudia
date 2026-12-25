"""Emergency stop for the two real-money agents, Zapp and Meowth (new in 3.0.0).

This is the ONLY control Claudia has over them, and it can only make things stop. It uses each agent's own
off switch, the same one its own app uses:

* Zapp:   the file <Zapp home>\\data\\control\\stop.request. Zapp finishes what it is doing, saves and exits;
          its supervisor does not start it again. The stop orders already at the broker stay there.
* Meowth: the file <Meowth home>\\HALT. Meowth keeps running but sends nothing to the broker: no buys, no
          sells. Orders already at the broker are not cancelled.

Nothing is sold and no order is touched. Claudia cannot undo a stop: Zapp is started again in the Zapp app
(with its LIVE confirmation), Meowth's halt is lifted in the Meowth window or with !unhalt in #meowth.
Standard library only, so the desktop app's buttons call exactly this code.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

log = logging.getLogger(__name__)

AGENTS = ("zapp", "meowth")

HOW_TO_UNDO = {
    "zapp": "To start Zapp again: open the Zapp app, press Start LIVE and type LIVE. I cannot start it.",
    "meowth": "To lift the halt: press 'Lift the halt' in the Meowth window, or type !unhalt in #meowth. I cannot lift it.",
}
WHAT_IT_DOES = {
    "zapp": ("Zapp will finish its current step, save and shut down (usually within seconds). Nothing is sold. "
             "The stop orders already at the broker stay in place and keep protecting the open positions."),
    "meowth": ("Meowth keeps running but sends nothing to the broker: no buys and no sells. Nothing is sold. "
               "Orders already at the broker are not cancelled."),
}


class EstopError(Exception):
    pass


@dataclass
class EstopResult:
    agent: str
    ok: bool
    path: Path
    already: bool = False
    dry_run: bool = False
    message: str = ""


def stop_path(agent: str, home: Path) -> Path:
    key = (agent or "").strip().lower()
    if key == "zapp":
        return Path(home) / "data" / "control" / "stop.request"
    if key == "meowth":
        return Path(home) / "HALT"
    raise EstopError(f"There is no emergency stop for '{agent}': only Zapp and Meowth trade real money.")


def is_stopped(agent: str, home: Path) -> bool:
    try:
        return stop_path(agent, home).exists()
    except EstopError:
        return False


def _clean(text: str, limit: int = 240) -> str:
    return " ".join(str(text or "").split())[:limit]


def stop_text(agent: str, by: str, reason: str, now: datetime) -> str:
    reason = _clean(reason) or "emergency stop"
    by = _clean(by, 60) or "Claudia"
    if agent == "zapp":
        # Same shape as zapp.control.request(): local time, then a note.
        return f"{now.astimezone().strftime('%Y-%m-%d %H:%M:%S')} emergency stop from {by}: {reason}\n"
    # Same shape as meowth.engine.set_halt(): the first line is shown as the halt reason.
    return f"Halted by {by} at {now.astimezone(timezone.utc).isoformat(timespec='seconds')}: {reason}\n"


def estop(agent: str, home: Path, *, by: str = "Claudia", reason: str = "", now: datetime | None = None,
          dry_run: bool = False) -> EstopResult:
    """Set one agent's own off switch. Idempotent: a stop that is already set is kept as it is."""
    key = (agent or "").strip().lower()
    home = Path(home)
    path = stop_path(key, home)
    name = key.capitalize()
    if not home.is_dir():
        raise EstopError(f"{name}'s folder was not found at {home}, so its stop switch could not be set. "
                         f"Use the {name} app.")
    if key == "meowth" and path.exists():
        return EstopResult(key, True, path, already=True,
                           message=f"Meowth is already halted. {HOW_TO_UNDO[key]}")
    if dry_run:
        return EstopResult(key, True, path, dry_run=True,
                           message=f"DRY RUN: would set {name}'s stop switch ({path}). Nothing was written.")
    text = stop_text(key, by, reason, now or datetime.now(timezone.utc))
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if key == "meowth":
            # Exclusive create: never overwrite a halt someone else set a moment ago (the first reason is kept).
            try:
                fd = os.open(str(path), os.O_WRONLY | os.O_CREAT | os.O_EXCL)
            except FileExistsError:
                return EstopResult(key, True, path, already=True,
                                   message=f"Meowth is already halted. {HOW_TO_UNDO[key]}")
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(text)
        else:
            with open(path, "w", encoding="utf-8") as fh:
                fh.write(text)
    except OSError as exc:
        log.error("EMERGENCY STOP for %s FAILED: %s", name, exc)
        raise EstopError(f"I could NOT set {name}'s stop switch ({exc.__class__.__name__}: {exc}). "
                         f"Stop it in the {name} app now.") from exc
    from .moved import look
    away = look(home)
    if away:                                        # 4.23.0: the switch here does not reach the other computer; never sound as if it did
        raise EstopError(f"{name} lives on {away.place}. I set its stop switch on this computer, but that does NOT stop it there. Stop it in the {name} app on {away.place} now.")
    log.warning("EMERGENCY STOP set for %s by %s: %s", name, by, _clean(reason) or "no reason given")
    head = "EMERGENCY STOP sent to Zapp." if key == "zapp" else "EMERGENCY HALT set for Meowth."
    return EstopResult(key, True, path, message=f"{head} {WHAT_IT_DOES[key]} {HOW_TO_UNDO[key]}")


def confirmed(agent: str, home: Path, heartbeat_age_s: float | None, running: bool) -> str:
    """One plain line on whether a stop has taken effect yet (read-only)."""
    key = (agent or "").strip().lower()
    if key == "meowth":
        return "Meowth: halted (nothing goes to the broker)." if is_stopped(key, home) else "Meowth: not halted."
    if key == "zapp":
        if is_stopped(key, home):
            return "Zapp: stop requested, waiting for Zapp to pick it up."
        return "Zapp: still running." if running else "Zapp: stopped (no fresh heartbeat)."
    return ""
