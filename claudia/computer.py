"""Is this computer ready for her? One look at everything around Claudia that she cannot repair herself. New in 4.53.0.

Her own settings and the agents are the doctor's work (python -m claudia doctor). This is about the computer: Python and its
parts, writing in her folder, room on the disk, starting with Windows, and the way to the iPhone. It changes nothing, sends
nothing, and every check stands by itself: one that fails says so and the others go on."""

from __future__ import annotations

import os
import re
import statistics
import sys
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from importlib import metadata
from pathlib import Path
from typing import Any, Callable

GOOD, WARN, BAD, OFF = "good", "warn", "bad", "muted"           # the window's colours; OFF: not in use, so nothing to repair
SLOW_MS = 150.0
CODE = Path(__file__).resolve().parents[1]
CHECK = re.compile(r"^([A-Za-z0-9._-]+)\s*(?:>=\s*([0-9.]+))?")


@dataclass(frozen=True)
class Finding:
    name: str
    tone: str
    words: str


def _numbers(version: str) -> tuple[int, ...]:
    return tuple(int(x) for x in re.findall(r"\d+", version)[:3])


def python(_home: Path) -> tuple[str, str]:
    v = ".".join(map(str, sys.version_info[:3]))
    own = sys.prefix != sys.base_prefix
    if sys.version_info < (3, 11):
        return BAD, f"Python {v} is too old for her. She needs 3.11 or newer."
    return (GOOD, f"Python {v}, set up only for her.") if own else (WARN, f"Python {v}, shared with other programs. setup_and_test.bat gives her one of her own.")


def parts(_home: Path, wanted: Path | None = None, version: Callable[[str], str] = metadata.version) -> tuple[str, str]:
    """Every line of requirements.txt, except what only the tests need."""
    missing, old, there = [], [], 0
    for line in (wanted or CODE / "requirements.txt").read_text(encoding="utf-8").splitlines():
        m = CHECK.match(line.strip())
        if not m or m[1].lower() == "pytest":
            continue
        try:
            got = version(m[1])
        except metadata.PackageNotFoundError:
            missing.append(m[1])
            continue
        there += 1
        if m[2] and _numbers(got) < _numbers(m[2]):
            old.append(f"{m[1]} {got} (needs {m[2]})")
    if missing or old:
        return BAD, "; ".join(x for x in (f"Missing: {', '.join(missing)}" if missing else "", f"Too old: {', '.join(old)}" if old else "") if x) + ". Run setup_and_test.bat once."
    return GOOD, f"All {there} of them are here."


def folder(home: Path) -> tuple[str, str]:
    """Writes and swaps a small file the way she does, five times, and takes it away again."""
    from . import files
    home = Path(home)
    a, b = home / f".claudia-check-{os.getpid()}", home / f".claudia-check-{os.getpid()}.tmp"
    took = []
    try:
        for i in range(5):
            t = time.perf_counter()
            b.write_text(f"{i}\n" * 200, encoding="utf-8")
            files.swap(b, a)
            if a.read_text(encoding="utf-8") != f"{i}\n" * 200:
                return BAD, "What she writes does not come back the same. Look at the disk."
            took.append((time.perf_counter() - t) * 1000)
    except OSError as exc:
        return BAD, f"She cannot write in her folder ({exc.strerror or type(exc).__name__})."
    finally:
        for p in (a, b):
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
    ms = statistics.median(took)
    return (WARN, f"Writing works but is slow ({ms:.0f} ms a file). A virus scanner or a cloud folder may be in the way.") if ms > SLOW_MS else (GOOD, "She can write in her folder.")


def disk(home: Path) -> tuple[str, str]:
    from . import vault
    space = vault.room(home)
    if space is None:
        return OFF, "Windows does not say how much room there is."
    return (WARN if vault.tight(space) else GOOD), f"{vault.size_text(space[0])} free of {vault.size_text(space[1])}."


def one_of_her(home: Path) -> tuple[str, str]:
    from . import one
    from .fleet import age_text, parse_ts
    now = one.read(home)
    if not now.get("pid") or one.ended(home, now["pid"]):
        return OFF, "She is not running now."
    ts = parse_ts(now.get("since") or now.get("ts"))
    return GOOD, "One Claudia is running" + (f", started {age_text((datetime.now(timezone.utc) - ts).total_seconds())}" if ts else "") + f". Her number in the Task Manager is {now['pid']}."


def comes_back(home: Path) -> tuple[str, str]:
    from . import one
    if one.can_return(home):
        return GOOD, "After a restart her start file brings her back."
    return WARN, "There is no start_claudia.bat, so a restart cannot bring her back."


def with_windows(_home: Path) -> tuple[str, str]:
    if os.name != "nt":
        return OFF, "Only on Windows."
    from .process import startup_task_exists
    return (GOOD, "She starts when you log on.") if startup_task_exists() else (OFF, "She does not start by herself. There is a button for it here in Tools.")


def tailscale(home: Path) -> tuple[str, str]:
    from . import phone
    at = phone.tailscale_address()
    if at:
        return GOOD, f"Running. This computer is {at} there."
    return (BAD, "Not running, so the iPhone cannot reach her.") if phone.wanted(home).get("on") else (OFF, "Not running. Only the iPhone needs it.")


def iphone(home: Path) -> tuple[str, str]:
    from . import one, phone
    now = one.read(home)
    tone, words = phone.words(home, bool(now.get("pid")) and not one.ended(home, now["pid"]))
    if tone == GOOD and os.name == "nt" and not phone.rule_there(phone.state(home)["port"]):
        return WARN, f"{words} The Windows firewall has no rule for it yet: press \"Connect an iPhone\" in Settings."
    return tone, words


def stops(home: Path) -> tuple[str, str]:
    """4.62.0: would the emergency stop work, for each agent that trades?"""
    from . import emergency, fleet
    agents = [a for a in fleet.discover(home.parent) if a.is_trader]
    if not agents:
        return OFF, "No agent that trades is on this computer."
    rows = [emergency.ready(a.name, a.home, heartbeat=a.heartbeat) for a in agents]
    tone = BAD if any(r.state == emergency.BROKEN for r in rows) else WARN if any(r.state == emergency.UNSURE for r in rows) else GOOD if any(r.state in (emergency.READY, emergency.SET) for r in rows) else OFF
    return tone, " ".join(r.words for r in rows)


CHECKS: list[tuple[str, Callable[[Path], tuple[str, str]]]] = [
    ("Python", python), ("Its parts", parts), ("Writing", folder), ("Disk", disk), ("Running", one_of_her), ("After a restart", comes_back),
    ("Emergency stop", stops), ("Start with Windows", with_windows), ("Tailscale", tailscale), ("iPhone", iphone)]


def look(home: Path, checks: Any = None) -> list[Finding]:
    out = []
    for name, check in checks or CHECKS:
        try:
            out.append(Finding(name, *check(Path(home))))
        except Exception as exc:  # noqa: BLE001 - one check that breaks must not hide the others
            out.append(Finding(name, WARN, f"This could not be checked ({type(exc).__name__}: {exc})."))
    return out


def text(rows: list[Finding]) -> str:
    mark = {GOOD: "ok  ", WARN: "LOOK", BAD: "BAD ", OFF: "-   "}
    wide = max((len(r.name) for r in rows), default=0)
    return "\n".join(f"{mark[r.tone]}  {r.name.ljust(wide)}  {r.words}" for r in rows)


def verdict(rows: list[Finding]) -> tuple[str, str]:
    bad, warn = sum(r.tone == BAD for r in rows), sum(r.tone == WARN for r in rows)
    if bad:
        return BAD, f"{bad} thing{'' if bad == 1 else 's'} must be repaired."
    return (WARN, f"She works. {warn} thing{'' if warn == 1 else 's'} could be better.") if warn else (GOOD, "Everything is as it should be.")
