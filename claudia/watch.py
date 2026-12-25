"""Fleet watch: runs every minute inside the bot (new in 3.0.0).

Posts to #claudia, once each:
* an agent's heartbeat went quiet, or came back;
* an emergency stop / halt was set or cleared on Zapp or Meowth (by anyone, anywhere);
* a change to an agent that was made outside Claudia (new release folder, changelog entry, CURRENT moved,
  a setting the agent changed itself, a settings edit in an agent's app).

Watching keeps going while Claudia is frozen or a STOP file exists: those only stop her from acting.

3.3.1 (the agents' schedule, C:\\AI Agent\\_schedules\\agent_schedule.toml, read by claudia/fleet.py):
* "off" and "starting" are good news like "running": Key's scheduled 9:00 start and 9:30 stop are silent.
* A missed window is one red alert, and the green comes only when the agent really runs again.
* For 6 minutes after she starts watching (or wakes up after the PC slept) she posts no red, so an agent that
  is just starting too is not reported; one that stays down is reported once the 6 minutes are over.
* A window missed before she was watching is not her news (the PC or Claudia was off then).

Fix round 1:
* The quiet time and the sleep test use real elapsed time (aware datetimes), so the night the clocks go back an
  hour does not make her quiet for an hour (C2).
* An agent with an every-N-minutes plan gets a longer quiet time, N minutes plus 2 (12 minutes for Morpheus), so
  its first run after she starts or wakes is not reported as down (C3).
* When her passes stopped for more than 5 minutes over the start of an agent's window (the PC slept, or her
  loop was busy), the agent counts as starting for 10 minutes after the passes resume (C4).

Fix round 2:
* With no usable schedule file, an agent whose heartbeat is written once per run (Morpheus) gets the same 12-minute
  quiet time as an every-10-minutes plan, so its first run after a long sleep is not a false red (CL-1). Agents
  with a ts/timestamp heartbeat (Zapp, Meowth and the others) keep 6 minutes.

Fix round 4:
* An agent with an every-N-minutes plan also inside on-windows (Morpheus with MorpheusSchedule v1.1.0: every 10
  minutes from 6:30 AM to 1:00 PM on weekdays) gets N + 2 minutes of quiet after she starts or the PC wakes too
  (12 minutes for Morpheus; Key and Smith Rooms stay at 6), and when its window began while her passes had stopped
  it counts as starting for those 12 minutes, not 10 (CL-3). Windows starts one missed run about 10 minutes after
  the PC is back. Known cost: if Morpheus is dead and she starts or the PC wakes in the last ~12 minutes of its
  window (12:48 to 1:00 PM), she reports it the next weekday at 6:35 AM.
* The red for an every-N-minutes agent says how long it has not checked in and when Windows should start it,
  instead of "open the Morpheus app (or its window)": there is none, and its runs are short (CL-4).
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from claudia import aftercare
from claudia import agent_schedule as S
from claudia import changes as changes_mod
from claudia import fleet, month, outages, uptime, week

log = logging.getLogger(__name__)

CHANGES_EVERY = timedelta(minutes=10)
HABITS_EVERY = timedelta(hours=6)
MAX_LINES = 8
QUIET_AFTER_START = timedelta(minutes=6)     # 3.3.1: no red in the first 6 minutes of watching
ASLEEP_AFTER = timedelta(minutes=10)         # 3.3.1: a longer gap between passes = the PC slept; start over
EVERY_EXTRA_QUIET = timedelta(minutes=2)     # fix round 1 (C3): every-N-minutes plans are quiet for N + 2 minutes
PER_RUN_EVERY = timedelta(minutes=10)        # fix round 2 (CL-1): a per-run heartbeat with no plan (Morpheus with
                                             # no usable schedule file) is quiet as if it ran every 10 minutes
GAP_AFTER = timedelta(minutes=5)             # fix round 1 (C4): a longer gap between passes may hide a window start
LATE_START = timedelta(minutes=10)           # fix round 1 (C4): ... so the agent may start up to 10 minutes late


def _clock_minute(minute: int) -> str:
    return S.clock(datetime(2000, 1, 1) + timedelta(minutes=minute % (24 * 60)))


def span_words(plan) -> str:
    """'from 6:30 AM to 1:00 PM on weekdays': a plan's on-windows and days in words (fix round 4, CL-4; the same
    words as Smith's plans.span_words). Empty for a plan without on-windows."""
    if plan is None or not getattr(plan, "windows", None):
        return ""
    parts = [f"from {_clock_minute(s)} to {_clock_minute(s + n)}" for s, n in sorted(plan.windows)]
    days = ""
    if plan.days is not None and len(plan.days) < 7:
        days = (" on weekdays" if tuple(sorted(plan.days)) == (0, 1, 2, 3, 4)
                else " on " + ", ".join(S.DAY_NAMES[d].capitalize() for d in sorted(plan.days)))
    return " and ".join(parts) + days


class FleetWatch:
    def __init__(self) -> None:
        self.states: dict[str, str] = {}
        self.flags: dict[str, tuple[str, ...]] = {}
        self.twice: set[str] = set()                # agents seen running here although they live elsewhere
        self.versions: dict[str, str] = {}
        self.last_changes: datetime | None = None
        self.passes = 0
        self.watching_since: datetime | None = None    # PC-local time without zone: only for missed windows
        self.last_pass: datetime | None = None         # PC-local time without zone of the last pass
        self.started_at: datetime | None = None        # fix round 1 (C2): the same two, as real (aware) times
        self.last_pass_at: datetime | None = None
        self.gap: tuple | None = None                  # fix round 1 (C4): (last pass before, first pass after) the
        self.gap_end_at: datetime | None = None        # latest gap of more than 5 minutes, local; and its end, aware
        self.last_habits: datetime | None = None
        self.record: uptime.Recorder | None = None     # 4.11.0: what each agent did, kept for the Fleet page

    def _clock(self, now: datetime) -> datetime:
        """Start (or restart, after a sleep) the watch and return now as PC-local time without zone."""
        local = S.to_local_naive(now) or now
        if self.last_pass_at is not None and self.last_pass is not None and now - self.last_pass_at > GAP_AFTER:
            self.gap = (self.last_pass, local)
            self.gap_end_at = now
        if self.started_at is None or self.last_pass_at is None or now - self.last_pass_at > ASLEEP_AFTER:
            self.started_at = now
            self.watching_since = local
        self.last_pass_at = now
        self.last_pass = local
        return local

    def _quiet_for(self, a: fleet.AgentLive) -> timedelta:
        """How long after she starts watching a red for this agent waits (C3, CL-1, CL-3)."""
        plan = a.plan
        # Fix round 4 (CL-3a): every plan with every_minutes, also inside on-windows (Morpheus v1.1.0).
        if plan is not None and getattr(plan, "every_s", 0):
            return max(QUIET_AFTER_START, timedelta(seconds=float(plan.every_s)) + EVERY_EXTRA_QUIET)
        if plan is None and (a.limit_s or 0) > fleet.RUNNING_MAX_AGE_S:
            # Fix round 2 (CL-1): no plan, but fleet.py judged its heartbeat as written once per run (C1, the
            # 30-minute rule for Morpheus's last_check): quiet as long as an every-10-minutes plan would be.
            return max(QUIET_AFTER_START, PER_RUN_EVERY + EVERY_EXTRA_QUIET)
        return QUIET_AFTER_START

    def _late_start(self, a: fleet.AgentLive, now: datetime) -> bool:
        """True when a planned window agent is "not responding" only because her passes stopped over its window
        start: no heartbeat since the start, and less than 10 minutes since the passes resumed (C4); for an
        every-N-minutes agent N + 2 minutes when that is longer (fix round 4, CL-3b: 12 for Morpheus)."""
        if a.state != "not responding" or not a.planned or not a.window or self.gap is None:
            return False
        if self.gap_end_at is None or now - self.gap_end_at >= max(LATE_START, self._quiet_for(a)):
            return False
        start = a.window[0]
        if not (self.gap[0] < start <= self.gap[1]):
            return False
        beat = S.to_local_naive(a.heartbeat) if a.heartbeat else None
        return beat is None or beat < start

    def _seen_state(self, a: fleet.AgentLive) -> str:
        """The state as far as messages go: a window missed before she was watching is not her news."""
        if (a.state == "missed" and a.missed_window_start is not None and self.watching_since is not None
                and a.missed_window_start < self.watching_since):
            return "off"
        return a.state

    def _red(self, a: fleet.AgentLive, now: datetime) -> str:
        if a.state == "missed":
            return f"🔴 {a.name} {fleet.missed_text(a, now)}"
        every_s = getattr(a.plan, "every_s", 0) if a.planned else 0
        if every_s:
            # Fix round 4 (CL-4): a short run that Windows starts every N minutes (Morpheus): no app, never "on".
            n = int(every_s // 60)
            if a.heartbeat_age_s is None:
                since = "has not checked in at all"
            else:
                since = f"has not checked in for {fleet.age_text(a.heartbeat_age_s).removesuffix(' ago')}"
            windowed = a.plan.kind == "window"
            text = (f"🔴 {a.name} {since}. Windows should start it every {n} minutes"
                    f"{' ' + span_words(a.plan) if windowed else ''}. I only watch. If the PC was just asleep or "
                    f"off, give it {n + 5} minutes. If it stays like this, tell Claude.")
            if windowed and a.name.lower() == "morpheus":
                text += " Do not run start_morpheus.bat: that puts it back to running all day."
            return text
        text = (f"🔴 {a.name} is not responding: last heartbeat {fleet.age_text(a.heartbeat_age_s)}. "
                f"I only watch; open the {a.name} app (or its window) to check it.")
        if a.planned and a.window and a.plan.kind == "window":
            text += f" It should be on until {S.clock(a.window[1])}."
        return text + self._hint(a, now)

    @staticmethod
    def _hint(a: fleet.AgentLive, now: datetime) -> str:
        """4.13.0: the last problem in its log, so the message already says where to look."""
        since = a.heartbeat or now
        try:
            found = outages.look(a.name, {a.name: [uptime.Span(since, now, uptime.DOWN)]}, {a.home, a.code})
        except Exception:  # noqa: BLE001 - the message matters more than the hint
            return ""
        return f"\nThe last problem in its log: {found[0].trouble}" if found and found[0].trouble else ""

    def _aftercare(self, agents: list[fleet.AgentLive], home: Path, now: datetime, say: Any) -> None:
        """4.14.0: once per version, when its first days are worse than the week before."""
        by_name = {a.name: a for a in agents}
        for name, switch in aftercare.due(uptime.switches(home / "logs", now), now).items():
            a, (_, old, new) = by_name.get(name), switch
            if a is None or (name, new) in self.record.told:
                continue
            care = aftercare.check(name, switch, aftercare.folders_for(a.home, a.code, old), uptime.recent(home / "logs", now), now)
            if care.worry and self.record.tell(name, new, now):
                way = "its own app decides about versions, so go back there." if a.is_trader else f"to go back: !rollback {name.lower()} {old}"
                say(f"🟡 {name} {care.words(now)} I changed nothing; {way}", f"care-{name}-{new}")

    def _habits(self, agents: list[fleet.AgentLive], home: Path, now: datetime, say: Any) -> None:
        """4.65.0: what only a month shows, told once: down at the same hour, or ever since one version."""
        if self.last_habits is not None and now - self.last_habits < HABITS_EVERY:
            return
        self.last_habits = now
        here = [a for a in agents if a.moved is None]
        for name, n in month.habits(month.look(here, home / "logs", now, fleet.last_schedule)).items():
            told = n.key.startswith("since:") and (name, n.key[6:]) in self.record.told          # its first days were already spoken of
            if not told and self.record.tell(name, n.key, now):
                say(f"🟡 {name} {n.text}." + (f" {n.hint}" if n.hint else "") + " !month shows the days.", f"habit-{name}-{n.key}")

    def _week(self, ctx: Any, home: Path, now: datetime, say: Any) -> None:
        """4.71.0: the week in one message, at the time the owner chose. Off until then."""
        key = week.due(home, now)
        if not key or ("Claudia", key) in self.record.told:
            return
        from .commands import _cmd_week
        text = _cmd_week(ctx, "")                           # first made, then ticked off: a week that cannot be read is tried again
        if self.record.tell("Claudia", key, now):
            say(text, key)

    def tick(self, ctx: Any, now: datetime) -> list[str]:
        """One pass. Returns the messages it posted (also sent through ctx.say)."""
        said: list[str] = []
        home = Path(ctx.settings.base_dir)
        agents = fleet.discover(home.parent, getattr(ctx.settings, "agents_toml", None), now=now)
        self._clock(now)

        def say(text: str, key: str) -> None:
            said.append(text)
            ctx.say(text, key=key)

        first = self.passes == 0
        doing: dict[str, str] = {}
        from . import emergency
        sent = {agent for agent, _, _, _ in emergency.recent(home / "logs", now, 600)}     # its news comes from emergency.tick, once
        self.passes += 1
        for a in agents:
            if a.name.lower() == "claudia":
                continue
            key = a.name.lower()
            before = self.states.get(key)
            state = self._seen_state(a)
            if self._late_start(a, now):
                state = "starting"              # C4: its window began while she was not looking; give it time
            quiet = now - self.started_at < self._quiet_for(a)
            stamp = a.heartbeat.isoformat() if a.heartbeat else "none"
            kind = uptime.kind_of(a, state)
            if kind != uptime.DOWN or not quiet:        # as with the messages: not judged in the quiet time
                doing[a.name] = kind
            if state in fleet.BAD_STATES:
                if before in fleet.BAD_STATES:
                    self.states[key] = state    # bad -> bad: no second red
                elif not quiet:
                    say(self._red(a, now), f"hb-down-{key}-{stamp}")
                    self.states[key] = state
                # in the quiet time: nothing said and nothing stored; judged again on the next pass
            elif state == "running":
                if before in fleet.BAD_STATES:
                    say(f"🟢 {a.name} {a.version} is back (heartbeat {fleet.age_text(a.heartbeat_age_s)}).",
                        f"hb-up-{key}-{stamp}")
                self.states[key] = state
            elif state == fleet.ELSEWHERE:          # 4.23.0: said once, and never called dead for it
                if before not in (None, state):
                    say(f"📦 {a.name} lives on {a.moved.place} now. I no longer watch it from here and will not start it here.", f"moved-{key}-{a.moved.since}")
                self.states[key] = state
            elif before not in fleet.BAD_STATES:
                self.states[key] = state    # off/starting after good: silent (the scheduled start and stop)
            # off/starting after bad: no message, the bad state is kept (its green comes when it really runs)

            stops = tuple(f for f in a.flags if f.startswith(("HALTED", "STOP requested", "STOPPED")))
            if not first and stops != self.flags.get(key, ()) and key not in sent:
                if stops:
                    say(f"🛑 {a.name}: {stops[0]}", f"stop-{key}-{now.isoformat()}")
                elif a.is_trader:
                    say(f"{a.name}: the stop/halt is no longer set"
                        + (" and it is running." if a.running else " (Zapp exits after a stop; it stays off until you start it)." if key == "zapp" else "."),
                        f"stop-clear-{key}-{now.isoformat()}")
            self.flags[key] = stops
            twice = next((f for f in a.flags if f.startswith("RUNS HERE TOO")), "")
            if twice and key not in self.twice:
                say(f"🔴 {a.name} runs here{twice[len('RUNS HERE TOO'):].replace(': its', ', but its', 1)}.", f"twice-{key}-{a.moved.since}-{now:%Y-%m-%d}")
            (self.twice.add if twice else self.twice.discard)(key)

            if not first and a.running and a.version and self.versions.get(key) not in (None, a.version):
                say(f"🔁 {a.name} is now running {a.version} (was {self.versions[key]}).", f"ver-{key}-{a.version}")
            if a.running and a.version:
                self.versions[key] = a.version

        for key, text in emergency.tick(home / "logs", {a.name.lower(): a.heartbeat for a in agents}, now):
            say(text, key)

        if self.record is None:
            self.record = uptime.Recorder(home / "logs", getattr(ctx, "guard", None))
        self.record.note(doing, now, {a.name: a.version for a in agents if a.running and a.version and a.name.lower() != "claudia"})

        if self.last_changes is None or now - self.last_changes >= CHANGES_EVERY:
            self.last_changes = now
            try:
                self._aftercare(agents, home, now, say)
            except Exception:  # noqa: BLE001
                log.exception("the look at new versions failed")
            try:
                self._habits(agents, home, now, say)
            except Exception:  # noqa: BLE001
                log.exception("the look at the month failed")
            try:
                self._week(ctx, home, now, say)
            except Exception:  # noqa: BLE001
                log.exception("the weekly message failed")
            try:
                all_changes = changes_mod.collect(agents, home.parent, home,
                                                  backups_dir=getattr(ctx.settings, "backups_dir", None))
                writer = ctx.guard.write_text if getattr(ctx, "guard", None) is not None else None
                seen = changes_mod.SeenStore(home / "evolve" / "changes_seen.json", writer=writer)
                fresh = [c for c in seen.new(all_changes) if c.where not in ("Claudia (Evolve)", "Claudia (deploy)")]
                if fresh:
                    lines = [f"📝 Noticed {len(fresh)} change{'s' if len(fresh) != 1 else ''} made outside me:"]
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
