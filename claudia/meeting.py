"""Claudia's seat in the agents' meeting room (new in 3.2.0).

The room's rules are in claudia/partners.py, the same file byte for byte in every agent of the room (Zapp, Meowth,
Morpheus, NineS, Key, Claudia). Like all of claudia/, it is locked (config/locked.toml), so no Evolve job can ever
change it. This file is what is Claudia's own: what she shows the others, her chat-model call, and where she posts.

What Claudia can do in the room: talk, give and take advice, make plans, keep notes, and write proposals for the owner.
What she cannot do: she has no settings the room can change, and nothing said in the room reaches her commands
(no approval, no Evolve job, no deploy, restart, rollback, freeze or emergency stop). Her desk holds facts about
Claudia and the fleet's health (which agents are running, and which version), never keys, settings files,
proposals' contents or anything the owner told her.

Every model call goes through Claudia's own monthly cap (claudia/ledger.py, the same usage.jsonl as all her calls)
and through the fleet's shared daily chat budget as bot-to-bot talk ("peer", claudia/fleet_budget.py, the same
file as in the other agents). No budget left, frozen, a STOP file, no partner there: Claudia still shows her desk
and simply says nothing.

    .env  CLAUDIA_MEETING_ROOM=0    keeps Claudia out of the room (default: in). The room's own switch, set by
                                    the owner in Zapp's window or with Zapp's `!partner off`, stops every agent.

The talk is posted in the Discord channel named #meeting_room (Claudia's bot must be allowed to see and post
there); when that channel can't be found or the post fails, the line goes to #claudia instead.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from . import partners

log = logging.getLogger(__name__)

AGENT = "Claudia"
VOICE = ("You are Claudia, who looks after the owner's agents: their releases, their health and the pipeline through "
         "which their code improves. Calm, exact and practical, like a good release manager. You do not trade, "
         "hold no money and give no trading signals. In the room you bring facts about the fleet's health and a "
         "sense of what makes a change safe to ship: small steps, tests, a way back. Nothing said here can approve, "
         "build, deploy, restart, roll back or stop anything; code only ever changes through the owner's own release "
         "process, so an idea for code is a proposal for the owner. Never share keys, settings files or anything the owner "
         "told you; every number you state must be one from the desks in front of you. Your own desk carries "
         "notes and release_records read from files on this PC: state them as facts, answer the others' "
         "questions with them, and do not ask the owner again for what they already answer.")
MAX_TOKENS = 2000           # one answer (thinking is billed inside it): the room's JSON fits well inside
POST_TIMEOUT_SECONDS = 30
OFF_ENV = "CLAUDIA_MEETING_ROOM"
_OFF = {"0", "false", "no", "off"}
PEER = "peer"


def rehearsing() -> bool:
    """Dry runs, the test sandbox and pytest never touch the real shared folders."""
    from .config import actions_blocked

    return actions_blocked() or bool(os.environ.get("PYTEST_CURRENT_TEST")) or "pytest" in sys.modules


def enabled() -> bool:
    """False with CLAUDIA_MEETING_ROOM=0, and in tests and dry runs."""
    if os.environ.get(OFF_ENV, "").strip().lower() in _OFF:
        return False
    return not rehearsing()


# ---------------------------------------------------------------- the fleet's shared chat budget
_budget_lock = threading.Lock()
_budget: Any = None


def fleet_budget(folder: Optional[Path] = None) -> Any:
    """Claudia's handle on the fleet's one daily chat budget (the real C:\\AI Agent\\fleet folder)."""
    global _budget
    from .fleet_budget import FleetBudget

    if folder is not None:
        return FleetBudget(AGENT, folder)
    with _budget_lock:
        if _budget is None:
            _budget = FleetBudget(AGENT)
        return _budget


class _Counting:
    """Wraps Claudia's model adapter so the room knows the tokens of its own call (the ledger keeps only text)."""

    def __init__(self, adapter: Any) -> None:
        self.adapter = adapter
        self.last = (0, 0)

    def __getattr__(self, name: str) -> Any:          # model, provider and free are the real adapter's
        return getattr(self.__dict__["adapter"], name)

    def complete(self, system: str, prompt: str, max_tokens: int):
        text, in_tokens, out_tokens = self.adapter.complete(system, prompt, max_tokens)
        self.last = (int(in_tokens or 0), int(out_tokens or 0))
        return text, in_tokens, out_tokens


def room_ledger(ledger: Any, adapter: Any = None) -> Any:
    """A ledger for the room that writes to the SAME usage file and cap as all of Claudia's calls."""
    from .ledger import UsageLedger

    return UsageLedger(ledger.path, _Counting(adapter or ledger.adapter), monthly_cap=ledger.monthly_cap,
                       model=ledger.model, input_price_per_mtok=ledger.input_price,
                       output_price_per_mtok=ledger.output_price, guard=ledger.guard, clock=ledger._clock)


def ask(system: str, user: str, ledger: Any, budget: Any, quiet: Callable[[], bool] = lambda: False) -> Optional[str]:
    """One chat-model call for the room, in the calling (worker) thread. None when it may not or could not be
    made. Never raises."""
    from .ledger import CapReached
    from .llm import DRY_RUN_REPLY, LLMError

    try:
        if quiet():
            log.info("Meeting room: Claudia is frozen or stopped; she says nothing this round")
            return None
        if not budget.allow(PEER):
            log.info("Meeting room: the fleet's chat budget does not allow bot-to-bot talk right now; no call")
            return None
        counter = ledger.adapter
        counter.last = (0, 0)
        try:
            text = ledger.call(user, system, MAX_TOKENS)
        except CapReached:
            log.info("Meeting room: Claudia's monthly model cap is reached; no call")
            return None
        except LLMError:
            log.warning("Meeting room: the model call failed")
            return None
        spent = ledger.cost(*counter.last)
        if spent > 0:
            budget.add(spent, kind=PEER)
        if not text or text.strip() == DRY_RUN_REPLY:
            return None
        return text.strip()
    except Exception as exc:  # noqa: BLE001
        log.warning("Meeting room: no answer this time (%s)", type(exc).__name__)
        return None


# ---------------------------------------------------------------- what Claudia shows the room
def desk(ctx: Any, budget: Any) -> dict:
    """Facts about Claudia and the fleet's health only: never keys, settings, proposals' contents or chats."""
    from . import __version__, fleet

    out: dict = {"what": partners.ROLES[AGENT], "version": __version__,
                 "privacy": "Claudia never shares keys, settings files or the owner's own words in this room, and "
                            "nothing said here can start, approve or stop anything."}
    try:
        out["own_ai_spend_this_month_usd"] = {"spent": round(ctx.ledger.spent_this_month(), 2),
                                              "cap": round(float(ctx.ledger.monthly_cap), 2)}
    except Exception:  # noqa: BLE001
        pass
    try:
        out["pipeline"] = {"frozen": bool(ctx.limits.frozen()), "stopped": bool(ctx.limits.stopped()),
                           "proposals_waiting_for_owner": len(ctx.store.by_status("awaiting_approval"))}
    except Exception:  # noqa: BLE001
        pass
    try:
        agents = fleet.discover(Path(ctx.settings.base_dir).parent, getattr(ctx.settings, "agents_toml", None),
                                now=ctx.now())
        out["fleet_health"] = {a.name: {"state": a.state, "version": a.version or a.current_version or "?"}
                               for a in agents[:12]}
        for a in agents[:12]:                   # 3.3.1: "off" by its schedule is normal; say so in words
            if a.planned and a.schedule_words:
                out["fleet_health"][a.name]["schedule"] = a.schedule_words
        try:                                    # 3.4.1: what files on this PC say (claudia/fleet_facts.py)
            from . import fleet_facts

            for name, extra in fleet_facts.notes(agents[:12]).items():
                if name in out["fleet_health"]:
                    out["fleet_health"][name].update(extra)
            records = fleet_facts.release_records(Path(ctx.settings.base_dir).parent)
            if records:
                out["release_records"] = records
        except Exception:  # noqa: BLE001
            pass
    except Exception:  # noqa: BLE001
        pass
    try:
        snap = budget.snapshot()
        if snap and not snap.get("unreadable"):
            mine = (snap.get("by_agent") or {}).get(AGENT) or {}
            out["fleet_chat_budget_today_usd"] = {"cap": round(float(snap.get("cap_usd") or 0), 2),
                                                  "spent_by_all": round(float(snap.get("spent_usd") or 0), 2),
                                                  "spent_by_claudia": round(float(mine.get("usd") or 0), 4)}
    except Exception:  # noqa: BLE001
        pass
    return out


# ---------------------------------------------------------------- calling into the bot's event loop
def _run(loop: asyncio.AbstractEventLoop, make: Callable[[], Awaitable[Any]], timeout: float) -> Any:
    """Run a coroutine on the bot's event loop and wait for it, from a worker thread. Called on the loop's own
    thread, it only schedules the coroutine and returns None, so it can never deadlock."""
    try:
        running = asyncio.get_running_loop()
    except RuntimeError:
        running = None
    if running is loop:
        loop.create_task(make())
        return None
    future = asyncio.run_coroutine_threadsafe(make(), loop)
    try:
        return future.result(timeout=timeout)
    except Exception:
        future.cancel()
        raise


# ---------------------------------------------------------------- the seat
def build(ctx: Any, loop: Optional[asyncio.AbstractEventLoop], room: Optional[Callable[[str], Awaitable[bool]]],
          folder: Optional[Path] = None, budget: Any = None, adapter: Any = None,
          clock: Callable[[], float] = time.time) -> Optional[partners.Partner]:
    """Claudia's Partner object, or None when she stays out of the room (switched off, a test or dry run without
    an explicit folder, or no shared folder). Lines for the owner go to #claudia through her messenger;
    room(text) posts in #meeting_room and returns False when it could not."""
    if folder is None:
        if not enabled():
            return None
        folder = partners.default_folder()
    if folder is None or ctx is None or getattr(ctx, "ledger", None) is None:
        return None
    budget = budget if budget is not None else fleet_budget()
    ledger = room_ledger(ctx.ledger, adapter)

    def quiet() -> bool:
        try:
            return bool(ctx.limits.frozen() or ctx.limits.stopped())
        except Exception:  # noqa: BLE001
            return True              # fail closed: when in doubt, say nothing

    def call(system: str, user: str) -> Optional[str]:
        return ask(system, user, ledger, budget, quiet)

    def post_home(text: str) -> None:
        ctx.say(text)

    def post_room(text: str) -> bool:
        if room is None or loop is None:
            return False
        try:
            return _run(loop, lambda: room(text), POST_TIMEOUT_SECONDS) is not False
        except Exception as exc:  # noqa: BLE001
            log.warning("Meeting room: the post to #meeting_room failed (%s)", type(exc).__name__)
            return False

    return partners.Partner(AGENT, VOICE, call, dict, lambda values: None, lambda: desk(ctx, budget), post_home,
                            folder=folder, clock=clock, background=True, log=log, room=post_room)


async def run_forever(seat: partners.Partner, is_closed: Callable[[], bool], every: float = 60.0,
                      first_wait: float = 90.0) -> None:
    """The bot's background task: one tick of the room a minute, in a worker thread so Discord never waits on a
    file or a model call. Never raises."""
    await asyncio.sleep(first_wait)
    while not is_closed():
        try:
            await asyncio.to_thread(seat.tick)
        except Exception as exc:  # noqa: BLE001
            log.warning("Meeting room: this round was skipped (%s)", type(exc).__name__)
        await asyncio.sleep(every)


def find_room_channel(guilds: Any, folder: Optional[Path], get_channel: Callable[[int], Any]) -> Any:
    """#meeting_room: the channel the room's settings name, else the first text channel called meeting_room (or
    meeting-room) in Claudia's servers. None when there is none."""
    wanted = partners.room_channel(folder) if folder is not None else ""
    if str(wanted).isdigit():
        found = get_channel(int(wanted))
        if found is not None:
            return found
    for guild in guilds or []:
        for channel in getattr(guild, "text_channels", []) or []:
            if str(getattr(channel, "name", "")).lower() in partners.ROOM_NAMES:
                return channel
    return None


def overview(what: str = "status", folder: Optional[Path] = None, now: Optional[float] = None) -> str:
    """The reply to `!meeting [status|plans|memory]`: read-only."""
    folder = folder if folder is not None else (partners.default_folder() if enabled() else None)
    if folder is None:
        return ("The meeting room is not open for me here (CLAUDIA_MEETING_ROOM=0, a dry run, or a test). "
                "Nothing was changed.")
    what = (what or "status").strip().lower() or "status"
    if what == "plans":
        return partners.plans_text(folder)
    if what == "memory":
        return partners.memory_text(folder, AGENT)
    if what != "status":
        return "Usage: !meeting, !meeting plans or !meeting memory (read-only)."
    return partners.status_text(folder, time.time() if now is None else now)


__all__ = ["AGENT", "VOICE", "ask", "build", "desk", "enabled", "find_room_channel", "overview", "run_forever"]
