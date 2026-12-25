"""Staying up without Discord. 4.16.0.

Until 4.15.0 Claudia ended when Discord could not be reached at start (no internet yet, an outage, a refused token) and
Windows started her again every minute. Watching the agents, building, measuring and the buttons in the window need no
Discord, so now they run from the start, and the line to Discord is tried again in the background.

logs/discord.json says how the line is: {"ts", "ok", "why"}. The window reads it.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable

log = logging.getLogger(__name__)

FILE = "discord.json"
FIRST_WAIT, LONGEST_WAIT = 15.0, 300.0
QUIET = timedelta(minutes=2)                 # Discord drops and takes up the line many times a day; that is no news

NO_NET = "Discord cannot be reached."
REFUSED = "Discord does not accept the bot token in .env. Put in a new one, then restart Claudia."
INTENTS = ("Discord refuses the bot because \"Message Content\" and \"Server Members\" are off on its page in the Discord "
           "Developer Portal. Switch both on, then restart Claudia.")


class Line:
    """How the line to Discord is, written down whenever that changes."""

    def __init__(self, home: Path, guard: Any = None, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self.path, self.guard, self.clock = Path(home) / "logs" / FILE, guard, clock
        self.why: str | None = None          # None: nothing written yet
        self.gone: datetime | None = None    # when the line dropped, while it has not come back

    def set(self, why: str = "") -> None:
        self.gone = None
        if why == self.why:
            return
        self.why = why
        text = json.dumps({"ts": self.clock().isoformat(), "ok": not why, "why": why})
        try:
            if self.guard is not None:
                self.guard.write_text(self.path, text)
            else:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(text, encoding="utf-8")
        except Exception:  # noqa: BLE001 - only a note
            log.exception("could not write %s", FILE)

    def dropped(self) -> None:
        self.gone = self.gone or self.clock()

    def look(self) -> None:
        """Once a minute: a line that has been gone for a while is worth saying."""
        if self.gone is not None and self.clock() - self.gone >= QUIET:
            gone = self.gone
            self.set(NO_NET)
            self.gone = gone


async def _fresh(client: Any) -> None:
    """After a failed login the client keeps a used-up session; the next try needs a new one."""
    from discord.utils import MISSING
    try:
        await client.http.close()
        client.http.connector = MISSING
    except Exception:  # noqa: BLE001
        log.debug("could not close the old session", exc_info=True)


async def stay(client: Any, token: str, line: Line, *, sleep: Callable[[float], Awaitable[Any]] = asyncio.sleep) -> str:
    """Log in, as often as it takes, and stay connected. Returns only when trying again is useless, with the reason."""
    import aiohttp
    import discord
    wait = FIRST_WAIT
    while True:
        try:
            await client.login(token)
            break
        except discord.LoginFailure:
            line.set(REFUSED)
            log.error("Discord does not accept the bot token.")
            return REFUSED
        except (discord.HTTPException, aiohttp.ClientError, OSError, asyncio.TimeoutError) as exc:
            line.set(NO_NET)
            log.warning("Discord cannot be reached (%s); trying again in %.0f s. Everything else goes on.", type(exc).__name__, wait)
            await _fresh(client)
            await sleep(wait)
            wait = min(LONGEST_WAIT, wait * 2)
    try:
        await client.connect(reconnect=True)          # takes up a dropped line by itself
    except discord.PrivilegedIntentsRequired:
        line.set(INTENTS)
        log.error("Discord refuses the bot: privileged intents are off.")
        return INTENTS
    return ""


def read(home: Path) -> str:
    """Why Discord is away, or an empty string (also when nothing is known)."""
    from .fleet import read_json
    data = read_json(Path(home) / "logs" / FILE, {})
    return str(data.get("why") or "") if isinstance(data, dict) and data.get("ok") is False else ""


def connected(home: Path) -> bool:
    from .fleet import read_json
    data = read_json(Path(home) / "logs" / FILE, {})
    return isinstance(data, dict) and data.get("ok") is True
