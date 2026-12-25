"""Discord client: #claudia and #break-room only, card buttons, reaction fallback, schedulers."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import certification
from .answers import answer
from .commands import Context, handle_button, handle_command
from .limits import LimitError
from .proposals import parse_ts

log = logging.getLogger(__name__)

# 3.3.2: asyncio keeps only a weak reference to a task, so one started with a bare create_task() can be collected
# while it runs ("Task was destroyed but it is pending"), and one that dies with an error stays silent until then.
# The message pump, the scheduler and the meeting-room seat are held here and say so in the log if they ever stop.
_BACKGROUND: set = set()


def _keep(coro: Any, name: str) -> Any:
    """Start a long-running background task, keep a reference to it, and log it if it ends with an error."""
    task = asyncio.create_task(coro, name=name)
    _BACKGROUND.add(task)

    def _done(t: Any) -> None:
        _BACKGROUND.discard(t)
        if t.cancelled():
            return
        exc = t.exception()
        if exc is not None:
            log.error("Claudia's %s stopped with an error: %r. Restart Claudia to bring it back.", name, exc,
                      exc_info=exc)

    task.add_done_callback(_done)
    return task

TICK_SECONDS = 60
SAY_S = 2.0
LEAVE_S = 20.0                     # how long a restart waits for something she is still doing
NO_TOKEN = "DISCORD_BOT_TOKEN is missing in .env; run 'python -m claudia doctor'."
CUSTOM_ID_RE = re.compile(
    r"^claudia:(approve|deny|reject|edit|mode|mode_anthropic_only|mode_tri_provider):([A-Za-z0-9_\-]+)$")
MODE_OPTIONS = (("Anthropic-only", "anthropic_only", "Claude models only (default)"),
                ("Tri-provider", "tri_provider", "Anthropic, OpenAI and Gemini"))


def card_interaction(custom_id: str, values: Any = None) -> tuple[str, str] | None:
    """(proposal id, action) for a card control, or None when it is not one of Claudia's.

    Buttons carry the action in the custom id; the mode selector carries the chosen mode in `values`.
    """
    match = CUSTOM_ID_RE.match(str(custom_id or ""))
    if not match:
        return None
    kind, pid = match.group(1), match.group(2)
    if kind == "mode":
        if not isinstance(values, (list, tuple)) or not values:
            return None
        return pid, f"mode_{str(values[0])[:40]}"
    return pid, kind
APPROVE_EMOJI = {"\u2705", "\u2714\ufe0f", "\u2714", "\U0001F44D"}
DENY_EMOJI = {"\u274c", "\u274e", "\U0001F44E"}


def _shipped_at(p: Any) -> datetime | None:
    for attr in ("shipped_at", "deployed_at"):
        ts = parse_ts(getattr(p, attr, None))
        if ts:
            return ts
    for item in reversed(getattr(p, "history", None) or []):
        # history rows are {"ts", "from", "to", "note"}; older notes used "status"/"at"
        if isinstance(item, dict) and (item.get("to") == "shipped" or item.get("status") == "shipped"):
            return parse_ts(item.get("at") or item.get("ts") or item.get("time"))
    return None


def _make_view_factory(discord: Any):
    def factory(proposal_id: str) -> Any:
        view = discord.ui.View(timeout=None)
        view.add_item(discord.ui.Button(label="Approve", style=discord.ButtonStyle.success,
                                        custom_id=f"claudia:approve:{proposal_id}", row=0))
        view.add_item(discord.ui.Button(label="Reject", style=discord.ButtonStyle.danger,
                                        custom_id=f"claudia:deny:{proposal_id}", row=0))
        view.add_item(discord.ui.Button(label="Edit", style=discord.ButtonStyle.secondary,
                                        custom_id=f"claudia:edit:{proposal_id}", row=0))
        view.add_item(discord.ui.Select(
            custom_id=f"claudia:mode:{proposal_id}",
            placeholder="Provider mode: Anthropic-only or Tri-provider",
            min_values=1, max_values=1, row=1,
            options=[discord.SelectOption(label=label, value=value, description=desc)
                     for label, value, desc in MODE_OPTIONS],
        ))
        return view
    return factory


def _model_paused(ctx: Context, action: str) -> bool:
    """True when the monthly model cap pauses this model-using job (chat, Scribe, Triage)."""
    check = getattr(ctx.limits, "check_model_budget", None)
    if check is None or ctx.ledger is None:
        return False
    try:
        check(action, ctx.ledger)
        return False
    except LimitError:
        log.debug("%s paused: monthly model cap reached", action)
        return True
    except Exception:  # noqa: BLE001
        log.exception("model budget check for %s failed", action)
        return False


def _card_owner(ctx: Context, cards: Any, message_id: int) -> str | None:
    for p in ctx.store.all():
        info = cards.get(p.id)
        if info and int(info.get("message_id", 0)) == int(message_id):
            return p.id
    return None


def scribe_due(ctx: Context, now: datetime) -> bool:
    """Once a day, at the hour in Settings (4.20.0: until then the hour had no effect; it was every 24 hours)."""
    from .fleet import parse_ts
    last = parse_ts((getattr(ctx.state, "data", {}).get("last_run") or {}).get("scribe"))
    hour = getattr(getattr(ctx, "settings", None), "scribe_hour", None)
    local = now.astimezone()
    turn = local.replace(hour=6 if hour is None else int(hour), minute=0, second=0, microsecond=0)
    return last is None or last < (turn if local >= turn else turn - timedelta(days=1))


def scheduler_tick(ctx: Context, messages: list[dict] | None, now: datetime) -> None:
    """One pass of the background jobs (blocking; run in a worker thread)."""
    from .measure import early_due, early_look, measure, window
    from .scribe import run_scribe
    from .triage import promote_graduated, reminder_text, triage_pending
    settings = getattr(ctx, "settings", None)

    try:                                   # 3.0.0: watching continues even when frozen or stopped
        from .watch import fleet_watch
        fleet_watch(ctx, now)
    except Exception:  # noqa: BLE001
        log.exception("fleet watch failed")
    if ctx.limits.stopped():
        return
    try:
        wait = certification.hours(settings)
        for p in certification.expire_stale(ctx.store, now, wait):
            ctx.say(f"{p.id} expired: not certified within {wait:g} h.")
    except Exception:  # noqa: BLE001
        log.exception("certification expiry failed")

    if messages is not None and scribe_due(ctx, now):
        try:
            if _model_paused(ctx, "scribe"):
                log.info("Scribe skipped this window: monthly model cap reached.")
            elif not ctx.limits.frozen():
                written = run_scribe(messages, ctx.store, ctx.ledger, ctx.registry, now)
                for p in written:
                    if certification.needs_certification(p, ctx.registry):
                        certification.request(p, ctx.registry, ctx.messenger, ctx.store,
                                              channel_id=ctx.break_room_channel_id, now=now, hours_left=wait)
            ctx.state.mark_run("scribe", now)
            ctx.state.save()
        except Exception:  # noqa: BLE001
            log.exception("scribe pass failed")

    if not ctx.limits.frozen():
        if not _model_paused(ctx, "triage"):
            try:
                triage_pending(ctx.store, ctx.ledger, ctx.registry, ctx.state, messenger=ctx.messenger,
                               channel_id=ctx.claudia_channel_id, config_dir=ctx.config_dir, now=now)
            except Exception:  # noqa: BLE001
                log.exception("triage failed")
        try:
            for p in promote_graduated(ctx.store, ctx.state, now, float(getattr(settings, "graduation_veto_hours", None) or 24)):
                ctx.say(f"{p.id} approved automatically (graduated Tier 1, no cross in 24 h).")
        except Exception:  # noqa: BLE001
            log.exception("graduation promotion failed")

    if ctx.state.due("backups", now, 24):         # 4.21.0: does every backup open, is there room for the next
        try:
            from . import vault
            from .commands import _backups
            agents, folder = _backups(ctx)
            for key, text in vault.tick(vault.everyone([(a.name, a.version) for a in agents], folder), folder, now):
                ctx.say(text, key=key)
            ctx.state.mark_run("backups", now)
            ctx.state.save()
        except Exception:  # noqa: BLE001
            log.exception("looking at the backups failed")

    if ctx.state.due("reminder", now, float(getattr(settings, "reminder_hours", None) or 24)):
        try:
            text = reminder_text(ctx.store)
            if text:
                ctx.say(text, key=f"reminder-{now:%Y-%m-%d}")
            ctx.state.mark_run("reminder", now)
            ctx.state.save()
        except Exception:  # noqa: BLE001
            log.exception("reminder failed")

    # Unanswered escalations: wait indefinitely, one deduplicated reminder per interval.
    try:
        from .escalation import due_reminders
        interval = getattr(ctx.settings, "reminder_interval_hours", None)
        interval = 24.0 if interval is None else float(interval)
        for key, text in due_reminders(ctx.store, ctx.state, now, interval):
            ctx.say(text, key=key)
    except Exception:  # noqa: BLE001
        log.exception("escalation reminders failed")

    for p in ctx.store.by_status("shipped"):
        when = _shipped_at(p)
        if when and now - when >= window(settings) and not getattr(p, "measurement", None):
            try:
                measure(p, ctx, now)
            except Exception:  # noqa: BLE001
                log.exception("measurement of %s failed", p.id)
        elif when and not getattr(p, "measurement", None) and early_due(p, now):
            try:
                early_look(p, ctx, now)
            except Exception:  # noqa: BLE001
                log.exception("early look at %s failed", p.id)

    if ctx.limits.frozen() or ctx.limits.in_flight() or ctx.limits.deploys_in_progress():
        return
    for p in ctx.store.by_status("approved"):
        if ctx.state.is_blocked(p.target_agent) or _waits_for_room(p, ctx, now):
            continue
        # The build (10-40 min) and the deploy's heartbeat wait (up to 15 min) run in their own thread, so
        # certification expiry, Scribe, triage, reminders and measurement keep their 60 s rhythm meanwhile.
        # The in_flight gate above keeps it to one job at a time.
        ctx.spawn(lambda p=p: _run_evolve(p, ctx), f"evolve-{p.id}")
        break


WAIT_AT_MOST = timedelta(days=14)


def _waits_for_room(p: Any, ctx: Context, now: datetime) -> bool:
    """4.61.0: an approved build that does not fit into this week's limits waits and starts by itself. Before, it was stopped
    as failed and the approval was lost. The limits stay exactly as they are, and the owner is told once."""
    ask = getattr(ctx.limits, "waits", None)
    try:
        got = ask(p.target_agent) if ask else None
    except Exception:  # noqa: BLE001 - the start itself checks everything again
        log.exception("could not tell whether %s has to wait", p.id)
        return False
    said = getattr(p, "approval", None)
    since = parse_ts(said.get("at")) if isinstance(said, dict) else None
    if not got or (since is not None and now - since > WAIT_AT_MOST):
        return False
    until, why = got
    ctx.say(f"{p.id} ({p.target_agent}) is approved and waits: {why}. It starts by itself about {until.astimezone():%a, %b} {until.astimezone().day}. "
            f"!reject {p.id} takes it back.", key=f"evolve-waits-{p.id}")
    return True


def _run_evolve(p: Any, ctx: Context) -> None:
    from .evolve import evolve_job

    try:
        evolve_job(p, ctx, provider_mode=getattr(p, "provider_mode", None))
    except Exception as exc:  # noqa: BLE001
        # Mark it so the scheduler does not retry the same failure every minute; the owner can !approve again.
        log.warning("evolve of %s not started: %s", p.id, exc)
        try:
            fresh = ctx.store.load(p.id)
            if fresh.status in ("approved", "building"):
                fresh.set_status("escalated", f"could not run: {exc}")
                ctx.store.save(fresh)
        except Exception:  # noqa: BLE001
            log.exception("could not mark %s", p.id)
        ctx.say(f"Could not run {p.id}: {exc}. Fix the cause, then !approve {p.id} to try again.",
                key=f"evolve-refused-{p.id}")


def can_start() -> int:
    """What run_bot needs before it can do anything (`bot --check`). Raises, with the reason, when something is missing."""
    import discord  # noqa: F401

    from . import discord_io, heartbeat, inbox, link, meeting, phone, quiet, recover, restarts  # noqa: F401
    if not os.environ.get("DISCORD_BOT_TOKEN", "").strip():
        raise SystemExit(NO_TOKEN)
    return 0


def run_bot(ctx: Context) -> int:
    """Runs until she is closed. The exit code: 0, or one of those in claudia/one.py."""
    import discord

    from .discord_io import CardIndex, DiscordMessenger

    token = os.environ.get("DISCORD_BOT_TOKEN", "").strip()
    if not token:
        raise SystemExit(NO_TOKEN)
    from . import one
    from . import __version__ as _claudia_version
    try:                                     # 4.45.0: before anything is read or written, because the other one is in the middle of things
        held = one.hold(Path(ctx.settings.base_dir), str(_claudia_version))
    except one.Already as exc:
        log.warning("%s", exc)
        print(exc)
        return one.ALREADY

    intents = discord.Intents.default()
    intents.message_content = True
    intents.members = True
    intents.reactions = True
    client = discord.Client(intents=intents)
    from . import link, recover
    recovery = recover.Recovery()
    line = link.Line(Path(ctx.settings.base_dir), ctx.guard)
    cards = CardIndex(Path(ctx.settings.base_dir) / "state_cards.json", guard=ctx.guard)
    messenger = DiscordMessenger(client, ctx.claudia_channel_id, cards=cards,
                                 view_factory=_make_view_factory(discord))
    # 3.1.0: everything said in #claudia is also kept in logs/said.jsonl, so the Claudia app can show it.
    from . import inbox as _inbox
    home_dir = Path(ctx.settings.base_dir)
    from . import quiet
    hush = quiet.Quiet(messenger, home_dir, ctx.claudia_channel_id, ctx.guard)
    ctx.messenger = _inbox.Tee(hush, home_dir, ctx.claudia_channel_id)
    messenger = ctx.messenger
    work_lock = asyncio.Lock()
    allowed = {ctx.claudia_channel_id, ctx.break_room_channel_id}

    async def run_blocking(fn, *args):
        async with work_lock:
            return await asyncio.to_thread(fn, *args)

    async def fetch_break_room() -> list[dict] | None:
        hours = float(getattr(ctx.settings, "scribe_window_hours", None) or 24)
        channel = client.get_channel(ctx.break_room_channel_id) if ctx.break_room_channel_id else None
        if channel is None:
            return None
        after = datetime.now(timezone.utc) - timedelta(hours=hours)
        out: list[dict] = []
        try:
            async for m in channel.history(limit=500, after=after, oldest_first=True):
                out.append({"id": str(m.id), "author": m.author.display_name, "author_id": str(m.author.id),
                            "text": m.content, "content": m.content, "ts": m.created_at.isoformat(),
                            "created_at": m.created_at.isoformat()})
        except Exception as exc:  # noqa: BLE001
            log.warning("could not read #break-room: %s", exc)
            return None
        return out

    async def scheduler() -> None:
        while True:                          # 4.16.0: from the start, whether or not Discord can be reached
            try:
                line.look()
                hush.tick()
                now = ctx.now()
                await run_blocking(recovery.tick, ctx, now)
                msgs = await fetch_break_room() if scribe_due(ctx, now) else []
                await run_blocking(scheduler_tick, ctx, msgs, now)
            except Exception:  # noqa: BLE001
                log.exception("scheduler tick failed")
            await asyncio.sleep(TICK_SECONDS)

    ignored_channels: set[int] = set()
    started = {"done": False}        # on_ready fires again after every reconnect; schedulers start once

    # A job or deploy that was running when Claudia last stopped cannot be finished by this process.
    stale = ctx.state.reset_transient()
    if ctx.state.data.get("frozen_why"):          # 4.24.0: she paused herself; say why, and write the good memory back
        ctx.state.save()
        ctx.say(f"URGENT: {ctx.state.data['frozen_why']} (!unfreeze)", key=f"memory-{ctx.now():%Y-%m-%d}")
    if stale:
        log.warning("Cleared stale state from the previous run: %s", stale)

    # Claudia's own heartbeat (the Deployer watches it when she is the one being deployed).
    try:
        from . import heartbeat as _heartbeat
        _heartbeat.start(Path(ctx.settings.base_dir), str(_claudia_version))
    except Exception:  # noqa: BLE001
        log.exception("Claudia's own heartbeat did not start")

    from . import inuse
    inuse.write(home_dir, ctx.settings, ctx.guard)

    # 3.1.0: the app inbox. Its own thread, so the app's buttons work even while Discord is unreachable.
    try:
        _inbox.start(ctx, home_dir)
    except Exception:  # noqa: BLE001
        log.exception("the app inbox did not start")
    from . import phone, restarts
    try:                                     # 4.46.0: the app on the iPhone; does nothing until the owner switches it on
        phone.Link(ctx, home_dir).run()
    except Exception:  # noqa: BLE001
        log.exception("the line to the iPhone did not start")
    try:
        restarts.resume(ctx)
    except Exception:  # noqa: BLE001
        log.exception("could not look after the last restarts")

    # 3.2.0: Claudia's seat in the agents' meeting room (claudia/meeting.py + the shared claudia/partners.py).
    seat: dict[str, Any] = {"partner": None}
    no_pings = discord.AllowedMentions.none()

    async def _post_room(text: str) -> bool:
        """Post one line of the room's talk in #meeting_room; False when the channel is missing or refuses."""
        from . import meeting as _meeting
        partner = seat["partner"]
        channel = _meeting.find_room_channel(client.guilds,
                                             getattr(partner, "folder", None), client.get_channel)
        if channel is None:
            return False
        try:
            await channel.send(text[:1900], allowed_mentions=no_pings)
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("could not post in #meeting_room (%s)", type(exc).__name__)
            return False

    def _start_meeting_room() -> None:
        from . import meeting as _meeting
        try:
            partner = _meeting.build(ctx, asyncio.get_running_loop(), _post_room)
        except Exception:  # noqa: BLE001
            log.exception("the meeting room seat did not start")
            return
        if partner is None:
            log.info("Meeting room: Claudia stays out (CLAUDIA_MEETING_ROOM=0, or a dry run).")
            return
        seat["partner"] = partner
        _keep(_meeting.run_forever(partner, client.is_closed), "meeting room")
        log.info("Meeting room: Claudia has her seat (%s).", partner.folder)

    @client.event
    async def on_ready() -> None:
        log.info("Claudia connected as %s", client.user)
        line.set()
        if started["done"]:
            log.info("Reconnected to Discord; schedulers already running.")
            return
        started["done"] = True
        try:
            mine = restarts.read(home_dir).get("Claudia")
            if mine is None or ctx.now() - mine.at > timedelta(minutes=5):          # else she has just said that she is back
                messenger.send(ctx.claudia_channel_id, f"Claudia v{_claudia_version} up")
        except Exception:  # noqa: BLE001
            log.exception("could not post the startup line")
        names = ", ".join(g.name for g in client.guilds) or "none"
        log.info("Servers: %s | listening in #claudia=%s and #break_room=%s",
                 names, ctx.claudia_channel_id, ctx.break_room_channel_id)
        if not client.guilds:
            log.warning("Claudia is not in any Discord server yet: invite her bot to your Discord server.")
        _keep(messenger.run_pump(), "message pump")
        _start_meeting_room()

    @client.event
    async def on_disconnect() -> None:
        line.dropped()

    @client.event
    async def on_resumed() -> None:
        line.set()

    @client.event
    async def on_message(message: Any) -> None:
        if message.author == client.user:
            return
        if message.channel.id not in allowed:
            if message.channel.id not in ignored_channels:  # once per channel, so a wrong id is easy to spot
                ignored_channels.add(message.channel.id)
                log.info("Ignoring channel %s (#%s): not #claudia or #break_room",
                         message.channel.id, getattr(message.channel, "name", "?"))
            return
        try:
            if message.channel.id == ctx.claudia_channel_id:
                text = message.content.strip()
                if text.startswith("!") or str(message.author.id) == str(os.environ.get("OWNER_DISCORD_ID", "")):
                    _inbox.record(home_dir, "owner" if str(message.author.id) == str(os.environ.get("OWNER_DISCORD_ID", ""))
                                  else str(getattr(message.author, "display_name", "someone")), text, via="discord")
                if text.startswith("!"):
                    reply = await asyncio.to_thread(handle_command, text, message.author.id, ctx)
                elif text and str(message.author.id) == str(os.environ.get("OWNER_DISCORD_ID", "")):
                    reply = await asyncio.to_thread(answer, text, ctx)
                else:
                    return
                messenger.send(ctx.claudia_channel_id, reply)
            elif message.channel.id == ctx.break_room_channel_id:
                # Data only: certification answers from registered agent bots. Never commands.
                await asyncio.to_thread(certification.handle_message, message.content,
                                        message.author.id, ctx.registry, ctx.store)
        except Exception as exc:  # noqa: BLE001
            log.exception("message handler failed")
            messenger.send(ctx.claudia_channel_id, f"Something went wrong ({type(exc).__name__}); see logs.")

    @client.event
    async def on_interaction(interaction: Any) -> None:
        data = getattr(interaction, "data", None) or {}
        parsed = card_interaction(str(data.get("custom_id", "")), data.get("values"))
        if parsed is None:
            return
        pid, action = parsed
        reply = await asyncio.to_thread(handle_button, pid, action, interaction.user.id, ctx)
        try:
            await interaction.response.send_message(reply, ephemeral=True)
        except Exception as exc:  # noqa: BLE001
            log.warning("interaction reply failed: %s", exc)

    @client.event
    async def on_raw_reaction_add(payload: Any) -> None:
        if payload.channel_id != ctx.claudia_channel_id or (client.user and payload.user_id == client.user.id):
            return
        emoji = str(payload.emoji)
        if emoji not in APPROVE_EMOJI and emoji not in DENY_EMOJI:
            return
        pid = await asyncio.to_thread(_card_owner, ctx, cards, payload.message_id)
        if not pid:
            return
        reply = await asyncio.to_thread(handle_button, pid, emoji in APPROVE_EMOJI, payload.user_id, ctx)
        messenger.send(ctx.claudia_channel_id, reply)

    restart = {"asked": False}

    async def main() -> None:
        gone, loop = asyncio.Event(), asyncio.get_running_loop()

        def leave() -> None:
            restart["asked"] = True
            loop.call_soon_threadsafe(gone.set)
        ctx.leave = leave
        if ctx.proc is not None:
            ctx.proc.leave = leave
        async with client:
            _keep(scheduler(), "scheduler")
            stay, bye = asyncio.create_task(link.stay(client, token, line)), asyncio.create_task(gone.wait())
            await asyncio.wait({stay, bye}, return_when=asyncio.FIRST_COMPLETED)
            if stay.done() and not bye.done() and stay.result():
                await gone.wait()                        # no Discord until she is restarted; the rest of her goes on
            bye.cancel()
            if restart["asked"]:
                await asyncio.sleep(SAY_S)               # the answer to whoever asked is written and sent first
                for _ in range(20):
                    if not _inbox.working(home_dir):
                        break
                    await asyncio.sleep(0.5)
                late = threading.Timer(LEAVE_S, lambda: _end(home_dir, held))
                late.daemon = True
                late.start()
            stay.cancel()

    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        return 0
    if restart["asked"]:
        return _go_again(home_dir, held)
    return 0


def _go_again(home: Path, held: Any) -> int:
    from . import one
    held.close()
    logging.shutdown()
    return one.again(home)


def _end(home: Path, held: Any) -> None:
    """She wants to restart, and something she was doing (a slow answer from a model) keeps her: leave without it."""
    os._exit(_go_again(home, held))
