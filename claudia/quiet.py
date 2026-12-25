"""Quiet hours: at night Claudia collects her news and says it in one message in the morning. 4.20.0.

Off unless the owner chooses hours ([schedule] quiet_from / quiet_to in claudia.toml, or Settings in the window).
What cannot wait is said at once: anything about an agent that trades real money going down or stopping, and a switch
that went wrong. Whoever writes to her at night is awake: for half an hour everything comes at once, answers included.
The window shows everything live, quiet or not. What is held is on the disk, so a restart loses nothing.
"""

from __future__ import annotations

import json
import logging
import re
import threading
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from .emergency import AGENTS as REAL_MONEY
from .fleet import parse_ts, read_json

log = logging.getLogger(__name__)

FILE = "held.json"
AWAKE = timedelta(minutes=30)
MOST = 200                               # more than this in one night is a fault, not news
_heard: list[datetime] = []              # when the owner last wrote or pressed something, at most one entry


def heard_owner(now: datetime | None = None) -> None:
    _heard[:] = [now or datetime.now(timezone.utc)]


def hours(home: Path) -> tuple[int, int] | None:
    """(from, to) as hours of this computer's clock, or None when quiet hours are off."""
    from .config import load_toml
    try:
        s = load_toml(Path(home) / "config" / "claudia.toml").get("schedule") or {}
        a, b = str(s.get("quiet_from", "")).strip(), str(s.get("quiet_to", "")).strip()
        a, b = int(a), int(b) if b else 7
    except Exception:  # noqa: BLE001 - blank, damaged or missing: never quiet
        return None
    return (a, b) if 0 <= a <= 23 and 0 <= b <= 23 and a != b else None


def clock(h: int) -> str:
    return f"{h % 12 or 12} {'AM' if h < 12 else 'PM'}"


def is_quiet(span: tuple[int, int] | None, now: datetime) -> bool:
    if span is None:
        return False
    (a, b), t = span, now.astimezone().time()
    return time(a) <= t < time(b) if a < b else t >= time(a) or t < time(b)


def cannot_wait(text: str) -> bool:
    low = re.sub(r"^\[dry run\]\s*", "", text.strip().lower())
    if low.startswith(("urgent", "rollback:")):
        return True
    return low.startswith(("🔴", "🛑", "🟢")) and any(re.search(rf"\b{name}\b", low[:60]) for name in REAL_MONEY)


class Quiet:
    """Sits between Claudia and Discord. Everything it does not hold goes straight through."""

    def __init__(self, inner: Any, home: Path, channel_id: Any, guard: Any = None, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.inner, self.home, self.channel_id, self.guard, self.clock = inner, Path(home), channel_id, guard, clock
        self.path = self.home / "logs" / FILE
        self._lock = threading.RLock()
        data = read_json(self.path, [])
        self.held: list[dict] = [r for r in data if isinstance(r, dict) and isinstance(r.get("text"), str) and parse_ts(r.get("ts"))] if isinstance(data, list) else []

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def _save(self) -> None:
        text = json.dumps(self.held, ensure_ascii=False)
        try:
            if self.guard is not None:
                self.guard.write_text(self.path, text)
            else:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(text, encoding="utf-8")
        except Exception:  # noqa: BLE001
            log.exception("could not write %s", FILE)

    def now_quiet(self) -> bool:
        now = self.clock()
        return is_quiet(hours(self.home), now) and not (_heard and now - _heard[0] < AWAKE) and len(self.held) < MOST

    def _hold(self, **row: Any) -> bool:
        with self._lock:
            if row.get("key") and any(r.get("key") == row["key"] for r in self.held):
                return False
            self.held.append({"ts": self.clock().isoformat(), **{k: v for k, v in row.items() if v is not None}})
            self._save()
        return True

    # ------------------------------------------------------------------ what Claudia calls
    def send(self, channel_id: Any, text: str, key: str | None = None) -> bool:
        from .safety import redact
        if channel_id and self.channel_id and channel_id != self.channel_id or cannot_wait(text) or not self.now_quiet():
            return self.inner.send(channel_id, text, key)
        return self._hold(text=redact(text), key=key)

    def post_card(self, proposal_id: str, text: str, channel_id: Any = None) -> bool:
        if not self.now_quiet():
            return self.inner.post_card(proposal_id, text, channel_id)
        return self._hold(text=text, card=proposal_id, channel=channel_id, key=f"card:{proposal_id}")

    def update_card(self, proposal_id: str, text: str, final: bool = False) -> bool:
        with self._lock:
            mine = next((r for r in self.held if r.get("card") == proposal_id), None)
            if mine is None:
                return self.inner.update_card(proposal_id, text, final)
            if final:
                self.held.remove(mine)            # decided in the window before it was ever posted
            else:
                mine["text"] = text
            self._save()
            return True

    # ------------------------------------------------------------------ the morning
    def tick(self) -> int:
        """Once a minute: when the quiet hours are over, everything that was held goes out. Returns how many."""
        with self._lock:
            if not self.held or self.now_quiet():
                return 0
            rows, self.held = self.held, []
            for text in digest([r for r in rows if not r.get("card")]):
                self.inner.send(self.channel_id, text, None)
            for r in rows:
                if r.get("card"):
                    self.inner.post_card(r["card"], r["text"], r.get("channel"))
            self._save()
            return len(rows)


def digest(rows: list[dict], limit: int = 1850) -> list[str]:
    """One message, or as few as it takes."""
    if not rows:
        return []
    say = lambda r: f"{parse_ts(r['ts']).astimezone():%I:%M %p}".lstrip("0")  # noqa: E731
    head = f"**While it was quiet** ({'one thing' if len(rows) == 1 else f'{len(rows)} things'}, {say(rows[0])} to {say(rows[-1])})" if len(rows) > 1 else "**While it was quiet**"
    out, now = [], head
    for r in rows:
        text = r["text"].strip()
        line = f"{say(r)}  {text if len(text) <= 600 else text[:597] + '...'}"
        if len(now) + len(line) + 1 > limit:
            out.append(now)
            now = line
        else:
            now += "\n" + line
    return out + [now]


def words(home: Path, now: datetime) -> str:
    """For the window: "Quiet until 7 AM, 3 messages wait.", or an empty string."""
    span = hours(home)
    data = read_json(Path(home) / "logs" / FILE, [])
    n = len(data) if isinstance(data, list) else 0
    if not is_quiet(span, now):
        return ""
    return f"Quiet until {clock(span[1])}" + (f", {n} message{'s wait' if n != 1 else ' waits'}" if n else "") + "."
