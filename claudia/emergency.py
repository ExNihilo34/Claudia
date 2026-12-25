"""Emergency stop for the two real-money agents, Zapp and Meowth (new in 3.0.0).

This is the ONLY control Claudia has over them, and it can only make things stop. It uses each agent's own
off switch, the same one its own app uses:

* Zapp:   the file <Zapp home>\\data\\control\\stop.request. Zapp finishes what it is doing, saves and exits;
          its supervisor does not start it again. The stop orders already at the broker stay there.
* Meowth: the file <Meowth home>\\HALT. Meowth keeps running but sends nothing to the broker: no buys, no
          sells. Orders already at the broker are not cancelled.

Nothing is sold and no order is touched. Claudia cannot undo a stop: Zapp is started again in the Zapp app
(with its LIVE confirmation), Meowth's halt is lifted in the Meowth window or with !unhalt in #meowth.
4.27.0: afterwards `follow` looks whether the agent really stopped, and says so loudly if it did not.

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
    """One plain line on whether a stop has taken effect yet. Kept for programs that use it; `follow` below knows more."""
    key = (agent or "").strip().lower()
    if key == "meowth":
        return "Meowth: halted (nothing goes to the broker)." if is_stopped(key, home) else "Meowth: not halted."
    if key == "zapp":
        if is_stopped(key, home):
            return "Zapp: stop requested, waiting for Zapp to pick it up."
        return "Zapp: still running." if running else "Zapp: stopped (no fresh heartbeat)."
    return ""


# ------------------------------------------------------------------------------------------ would it work? (4.62.0)
READY, SET, OFF, AWAY, UNSURE, BROKEN = "ready", "set", "off", "away", "unsure", "broken"
ROOM = 1_000_000                             # bytes: a stop is one small file, and on a full disk not even that can be written


@dataclass(frozen=True)
class Ready:
    agent: str
    state: str                               # one of the six above
    words: str


def ready(agent: str, home: Path, now: datetime | None = None, heartbeat: datetime | None = None) -> Ready:
    """Would an emergency stop work right now? Looked up beforehand, so that nobody finds out when it matters. It only reads:
    not even a test file is put in a trading agent's folder. Never raises."""
    import shutil

    from .moved import look
    key = (agent or "").strip().lower()
    name, now, home = key.capitalize(), now or datetime.now(timezone.utc), Path(home)
    path = stop_path(key, home)
    try:
        away = look(home)
        if away:
            return Ready(key, AWAY, f"{name} lives on {away.place}. A stop from here does not reach it: use the {name} app there.")
        if not home.is_dir():
            return Ready(key, BROKEN, f"{name}'s folder is not there, so its stop switch cannot be set. Use the {name} app.")
        folder = path.parent
        while not folder.exists() and folder != home:
            folder = folder.parent
        if not folder.is_dir() or not os.access(folder, os.W_OK | os.X_OK) or path.is_dir():
            return Ready(key, BROKEN, f"I may not write {name}'s stop switch ({path}). Use the {name} app until that is repaired.")
        if is_stopped(key, home):
            return Ready(key, SET, f"{name}'s stop switch is set.")
        if shutil.disk_usage(home).free < ROOM:
            return Ready(key, BROKEN, f"The disk is full, so {name}'s stop switch cannot be written. Make room now, or use the {name} app.")
    except (OSError, ValueError) as exc:
        return Ready(key, UNSURE, f"I cannot tell whether {name}'s stop switch can be set ({type(exc).__name__}). Keep the {name} app at hand.")
    alive = heartbeat is not None and (now - heartbeat).total_seconds() < PATIENCE_S
    if key == "meowth":                      # it looks for the file before every order, whatever else it does
        return Ready(key, READY, "Ready. Meowth looks at its switch before every order.") if alive else Ready(key, OFF, "Meowth does not run now. A halt can be set all the same and holds when it starts.")
    sup = supervisor(home)
    beat = sup.get("heartbeat")
    if beat is not None and (now - beat).total_seconds() < SUPERVISOR_STALE_S and sup.get("state") != "stopped":
        return Ready(key, READY, "Ready. Zapp looks at its switch every few seconds, and what watches over Zapp ends it if it hangs.")
    if alive:
        return Ready(key, UNSURE, "Zapp runs, but " + ("the record of what watches over it cannot be read" if sup.get("unreadable") else "nothing watches over it that would end it if it hangs") +
                     ". A stop is set as always; keep the Zapp app at hand.")
    return Ready(key, OFF, "Zapp does not run now, so there is nothing to stop.")


# ------------------------------------------------------------------------------------------ did it stop? (4.27.0)
# How long a stop may take. Zapp looks at its switch every few seconds; its supervisor ends it after 90 s if it hangs, and
# gives it 20 s more to go. After that something is wrong and only the owner can deal with it.
PATIENCE_S = 150.0
SUPERVISOR_STALE_S = 30.0                    # Zapp's own measure (zapp/control.py)
RECORD = "estops.jsonl"
WAITING, STOPPED, IGNORED, AGAIN, UNKNOWN = "waiting", "stopped", "ignored", "again", "unknown"


@dataclass(frozen=True)
class Follow:
    """What became of a stop, a few seconds or minutes after it was sent."""
    agent: str
    state: str                               # WAITING, STOPPED, IGNORED, AGAIN (started again since) or UNKNOWN (look yourself)
    words: str

    @property
    def settled(self) -> bool:
        return self.state in (STOPPED, AGAIN)


def title(name: str, state: str) -> str:
    """What stands above the words of `follow`."""
    return {WAITING: f"{name} is stopping", STOPPED: f"{name} has stopped" if name != "Meowth" else "Meowth is halted",
            IGNORED: f"{name} has NOT stopped", UNKNOWN: f"{name}: look yourself", AGAIN: f"{name} runs again"}.get(state, name)


def supervisor(home: Path) -> dict:
    """What Zapp's supervisor last wrote about itself (data/supervisor.json), with its two times as datetimes. A file that is
    there but cannot be read says "unreadable": that is not the same as a supervisor that does not run."""
    import json

    from . import files
    try:
        got = json.loads(files.text(Path(home) / "data" / "supervisor.json"))
        got = dict(got) if isinstance(got, dict) else {"unreadable": True}
    except FileNotFoundError:
        got = {}
    except (OSError, ValueError):
        got = {"unreadable": True}
    for key in ("heartbeat", "since"):
        try:
            got[key] = datetime.fromtimestamp(float(got.get(key)), timezone.utc)
        except (TypeError, ValueError, OverflowError, OSError):
            got[key] = None
    return got


def _pids(sup: dict) -> str:
    """Which programs to end by hand, the one that would start the other again first."""
    ids = [str(p) for p in (sup.get("pid"), sup.get("child_pid")) if isinstance(p, int) and not isinstance(p, bool) and p > 0]
    return f" or, if that does not work, end {'these programs' if len(ids) > 1 else 'this program'} in Task Manager (Details, by PID): {', then '.join(ids)}" if ids else ""


def follow(agent: str, home: Path, sent: datetime, now: datetime | None = None, heartbeat: datetime | None = None) -> Follow:
    """Did it stop? Read from what the agent itself writes; nothing is sent, started or ended.

    Meowth looks for its HALT file before every order, so it is halted the moment the file is there. Zapp has to notice its
    switch, save and shut down, which its supervisor writes down."""
    key = (agent or "").strip().lower()
    now, home = now or datetime.now(timezone.utc), Path(home)
    if key == "meowth":
        if is_stopped(key, home):
            return Follow(key, STOPPED, "It checks this before every order, so nothing goes to the broker.")
        return Follow(key, AGAIN, "Meowth's halt has been lifted since.")
    if key != "zapp":
        raise EstopError(f"There is no emergency stop for '{agent}'.")
    sup, age = supervisor(home), (now - sent).total_seconds()
    beat, said = sup.get("heartbeat"), str(sup.get("state") or "")
    alive = beat is not None and (now - beat).total_seconds() < SUPERVISOR_STALE_S and said != "stopped"
    if alive and sup.get("since") and sup["since"] > sent:
        return Follow(key, AGAIN, "Zapp has been started again since.")
    if said == "stopped" and beat and (beat - sent).total_seconds() > -5:
        return Follow(key, STOPPED, f"Zapp saved and shut down{_at(beat)}. It stays off until you start it.")
    breathing = heartbeat is not None and heartbeat > sent and (now - heartbeat).total_seconds() < PATIENCE_S
    if not alive and not breathing and (heartbeat is None or sup.get("unreadable")):      # silence is no proof when I cannot hear
        if age < PATIENCE_S:
            return Follow(key, WAITING, "The stop is set. I cannot read yet whether Zapp has followed it.")
        return Follow(key, UNKNOWN, "The stop is set, but I cannot tell whether Zapp has stopped: " +
                      ("its own record cannot be read." if sup.get("unreadable") else "it has written no sign of life at all.") + " Look in the Zapp app now.")
    if not alive and not breathing and ((now - heartbeat).total_seconds() > PATIENCE_S or age > PATIENCE_S):
        return Follow(key, STOPPED, "Zapp is not running." + (" It was not running when the stop was sent." if (sent - heartbeat).total_seconds() > PATIENCE_S else ""))
    if age < PATIENCE_S:
        return Follow(key, WAITING, "The stop is set. Zapp has not noticed it yet; it looks every few seconds." if is_stopped(key, home) else
                      "Zapp has noticed the stop and is finishing its step.")
    return Follow(key, IGNORED, f"Zapp has NOT stopped, {int(age // 60)} minutes after the stop was sent. Stop it in the Zapp app now{_pids(sup)}.")


def _at(when: datetime) -> str:
    from .agent_schedule import clock
    return f" at {clock(when.astimezone())}"


def remember(logs: Path, agent: str, home: Path, now: datetime | None = None) -> None:
    """Write down that a stop was sent, so that somebody looks whether it worked. Never raises: a stop must not fail over this."""
    import json
    try:
        Path(logs).mkdir(parents=True, exist_ok=True)
        with open(Path(logs) / RECORD, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"ts": (now or datetime.now(timezone.utc)).isoformat(), "agent": agent.strip().lower(), "home": str(home)}) + "\n")
    except OSError:
        log.exception("could not write down that %s was stopped", agent)


def recent(logs: Path, now: datetime, within_s: float = 86400.0) -> list[tuple[str, Path, datetime, set[str]]]:
    """The last stop of each agent, if it is not older than a day: (agent, home, when, what was already said about it)."""
    import json

    from .fleet import parse_ts
    from .telemetry import tail_lines
    last: dict[str, tuple[str, Path, datetime, set[str]]] = {}
    for line in tail_lines(Path(logs) / RECORD, 200, 100_000):
        try:
            r = json.loads(line)
            agent, when = str(r["agent"]), parse_ts(r["ts"])
        except (ValueError, KeyError, TypeError):
            continue
        if when is None or agent not in AGENTS:
            continue
        if "told" in r:
            if agent in last and last[agent][2] == when:
                last[agent][3].add(str(r["told"]))
        elif r.get("home"):
            last[agent] = (agent, Path(str(r["home"])), when, set())
    return [x for x in last.values() if 0 <= (now - x[2]).total_seconds() <= within_s]


def tick(logs: Path, heartbeats: dict[str, datetime | None], now: datetime) -> list[tuple[str, str]]:
    """(key, message) for every stop there is news about: that it worked, once; that it did not, once and loudly."""
    import json
    out = []
    for agent, home, sent, told in recent(logs, now):
        if told & {STOPPED, AGAIN}:
            continue
        f = follow(agent, home, sent, now, heartbeats.get(agent))
        if f.state == WAITING or f.state in told:
            continue
        try:
            with open(Path(logs) / RECORD, "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"ts": sent.isoformat(), "agent": agent, "told": f.state}) + "\n")
        except OSError:                       # say it anyway: once too often is better than never
            log.exception("could not write down what became of the stop of %s", agent)
        words = f.words if agent.capitalize() in f.words else f"{agent.capitalize()} is halted. {f.words}"
        out.append((f"estop-{f.state}-{agent}-{sent.isoformat()}", f"URGENT 🔴 {words}" if f.state in (IGNORED, UNKNOWN) else f"🛑 {words}"))
    return out
