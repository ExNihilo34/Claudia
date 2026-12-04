"""Fleet watch: runs every minute inside the bot (new in 3.0.0).

Posts to #claudia, once each:
* an agent's heartbeat went quiet, or came back;
* an emergency stop / halt was set or cleared on Zapp or Meowth (by anyone, anywhere);
* a change to an agent that was made outside Claudia (new release folder, changelog entry, CURRENT moved,
  a setting the agent changed itself, a settings edit in an agent's app).

Watching keeps going while Claudia is frozen or a STOP file exists: those only stop her from acting.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from claudia import changes as changes_mod
from claudia import fleet

log = logging.getLogger(__name__)

CHANGES_EVERY = timedelta(minutes=10)
MAX_LINES = 8


class FleetWatch:
    def __init__(self) -> None:
        self.states: dict[str, str] = {}
        self.flags: dict[str, tuple[str, ...]] = {}
        self.versions: dict[str, str] = {}
        self.last_changes: datetime | None = None

    def tick(self, ctx: Any, now: datetime) -> list[str]:
        """One pass. Returns the messages it posted (also sent through ctx.say)."""
        said: list[str] = []
        home = Path(ctx.settings.base_dir)
        agents = fleet.discover(home.parent, getattr(ctx.settings, "agents_toml", None), now=now)

        def say(text: str, key: str) -> None:
            said.append(text)
            ctx.say(text, key=key)

        first = not self.states
        for a in agents:
            if a.name.lower() == "claudia":
                continue
            key = a.name.lower()
            before = self.states.get(key)
            if a.state != before:
                stamp = a.heartbeat.isoformat() if a.heartbeat else "none"
                if a.state != "running" and (before == "running" or first):
                    say(f"🔴 {a.name} is not responding: last heartbeat {fleet.age_text(a.heartbeat_age_s)}. "
                        f"I only watch; open the {a.name} app (or its window) to check it.", f"hb-down-{key}-{stamp}")
                elif a.state == "running" and before in ("not responding", "no heartbeat"):
                    say(f"🟢 {a.name} {a.version} is back (heartbeat {fleet.age_text(a.heartbeat_age_s)}).",
                        f"hb-up-{key}-{stamp}")
            self.states[key] = a.state

            stops = tuple(f for f in a.flags if f.startswith(("HALTED", "STOP requested")))
            if not first and stops != self.flags.get(key, ()):
                if stops:
                    say(f"🛑 {a.name}: {stops[0]}", f"stop-{key}-{now.isoformat()}")
                elif a.is_trader:
                    say(f"{a.name}: the stop/halt is no longer set"
                        + (" and it is running." if a.running else " (Zapp exits after a stop; it stays off until you start it)." if key == "zapp" else "."),
                        f"stop-clear-{key}-{now.isoformat()}")
            self.flags[key] = stops

            if not first and a.running and a.version and self.versions.get(key) not in (None, a.version):
                say(f"🔁 {a.name} is now running {a.version} (was {self.versions[key]}).", f"ver-{key}-{a.version}")
            if a.running and a.version:
                self.versions[key] = a.version

        if self.last_changes is None or now - self.last_changes >= CHANGES_EVERY:
            self.last_changes = now
            try:
                all_changes = changes_mod.collect(agents, home.parent, home,
                                                  backups_dir=getattr(ctx.settings, "backups_dir", None))
                writer = ctx.guard.write_text if getattr(ctx, "guard", None) is not None else None
                seen = changes_mod.SeenStore(home / "evolve" / "changes_seen.json", writer=writer)
                fresh = [c for c in seen.new(all_changes) if c.where not in ("Claudia (Evolve)", "Claudia (deploy)")]
                if fresh:
                    lines = [f"📝 Noticed {len(fresh)} change(s) made outside me:"]
                    lines += [f"- {c.line()}" for c in fresh[:MAX_LINES]]
                    if len(fresh) > MAX_LINES:
                        lines.append(f"...and {len(fresh) - MAX_LINES} more: type !changes.")
                    say("\n".join(lines)[:1900], f"changes-{fresh[-1].key}")
                seen.mark(all_changes)
            except Exception:  # noqa: BLE001 - watching must never take the bot down
                log.exception("change tracking pass failed")
        return said


_WATCHERS: dict[str, FleetWatch] = {}


def fleet_watch(ctx: Any, now: datetime) -> list[str]:
    watcher = _WATCHERS.setdefault(str(getattr(ctx.settings, "base_dir", "")), FleetWatch())
    return watcher.tick(ctx, now)
