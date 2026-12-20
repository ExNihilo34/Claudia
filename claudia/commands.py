"""Model-free dispatch of ! commands. The owner check runs before any handler."""

from __future__ import annotations

import logging
import os
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import auth
from .limits import LimitError
from .proposals import utcnow
from .settings_edit import SetError, set_value

log = logging.getLogger(__name__)

HELP = """Commands (owner-only ones marked *):
!fleet [agent] - live status of every agent, read from its own files (add a name for full detail)
!changes [agent] - every change to the agents, wherever it was made (chats, Claude Code, apps, me)
!builds - the builder: recent three-model builds and this week's spend
!meeting [plans|memory] - the agents' meeting room: who is there, today's talk, plans, my notes (read-only)
!estop zapp|meowth|all* - EMERGENCY STOP for the trading agents (stops only; sells nothing; works even when I'm frozen)
!queue - proposals waiting or in progress
!status - freeze state, Evolve limits, Tier 1 graduation
!why <id> - why a proposal got its tier
!approve <id>* / !reject <id>* - decide a held proposal
!evolve <agent>: <request>* - have my builder make a change (only when you choose to run it through me)
!set <agent> <key> <value>* - change an editable setting
!restart <agent>* - restart an agent
!freeze* / !unfreeze* - stop / resume all new actions
!deploy <id>* - deploy the finished release of a proposal (e.g. one completed by hand)
!rollback <agent>* - restore the previous version
!measure <id> - run the 7-day comparison now
!usage - model spend and Evolve budget
!help - this list"""

ACTIVE = ("new", "awaiting_certification", "triaged", "awaiting_approval", "approved",
          "building", "escalated", "built", "deploying")


def _env_int(name: str) -> int | None:
    raw = os.environ.get(name, "").strip()
    return int(raw) if raw.isdigit() else None


@dataclass
class Context:
    settings: Any
    registry: Any
    store: Any
    state: Any
    limits: Any
    guard: Any = None
    ledger: Any = None
    messenger: Any = None
    proc: Any = None
    claudia_channel_id: int | None = None
    break_room_channel_id: int | None = None
    config_dir: Path | None = None
    clock: Callable[[], datetime] = field(default=lambda: datetime.now(timezone.utc))
    background: Callable[[Callable[[], None], str], None] | None = None

    @classmethod
    def create(cls, settings: Any = None) -> "Context":
        return build_context(settings)

    def now(self) -> datetime:
        return self.clock()

    def spawn(self, fn: Callable[[], None], name: str) -> None:
        if self.background is not None:
            self.background(fn, name)
            return

        def runner() -> None:
            try:
                fn()
            except Exception:  # noqa: BLE001
                log.exception("background job %s failed", name)
                self.say(f"{name} failed unexpectedly; see logs/claudia.log.")

        threading.Thread(target=runner, name=name, daemon=True).start()

    def say(self, text: str, key: str | None = None) -> None:
        if self.messenger is not None:
            try:
                self.messenger.send(self.claudia_channel_id, text, key)
            except Exception:  # noqa: BLE001
                log.exception("could not post to #claudia")


def build_context(settings: Any = None) -> Context:
    """Wire the real adapters from config and the environment."""
    from .config import load_env, load_settings
    from .ledger import UsageLedger
    from .limits import Limits
    from .llm import LLMAdapter
    from .process import ProcessControl
    from .proposals import ProposalStore
    from .registry import Registry
    from .safety import FileGuard
    from .state import State

    load_env()
    settings = settings or load_settings()
    base = Path(settings.base_dir)
    registry = Registry.load(settings.agents_toml)
    dry = bool(getattr(settings, "dry_run", False))

    def intent(action: str, path: Path) -> None:
        log.info("DRY-RUN intended %s: %s", action, path)

    # The Evolve job writes Triumvirate spec files into <Triumvirate_runs>\specs; nothing else outside.
    specs_dir = Path(getattr(settings, "triumvirate_runs_dir", base.parent / "Triumvirate_runs")) / "specs"
    guard = FileGuard(base, Path(settings.backups_dir), registry, config_dir=base / "config",
                      extra_dirs=[specs_dir], dry_run=dry, on_intent=intent)
    state = State.load(settings.state_path, guard=guard)
    model = getattr(settings, "model", None)
    prices = {}
    if getattr(settings, "model_input_usd_per_mtok", None) is not None:
        prices["input_price_per_mtok"] = float(settings.model_input_usd_per_mtok)
    if getattr(settings, "model_output_usd_per_mtok", None) is not None:
        prices["output_price_per_mtok"] = float(settings.model_output_usd_per_mtok)
    ledger = UsageLedger(Path(settings.logs_dir) / "usage.jsonl", LLMAdapter(model),
                         monthly_cap=float(getattr(settings, "monthly_model_cap_usd", getattr(settings, "monthly_model_cap", 10.0))),
                         guard=guard, **({"model": model} if model else {}), **prices)
    return Context(
        settings=settings, registry=registry,
        store=ProposalStore(settings.queue_dir, guard=guard), state=state,
        limits=Limits.from_settings(settings, state), guard=guard, ledger=ledger,
        proc=ProcessControl(), claudia_channel_id=_env_int("CLAUDIA_CHANNEL_ID"),
        break_room_channel_id=_env_int("BREAK_ROOM_CHANNEL_ID"), config_dir=base / "config",
    )


def _dry_tag(ctx: Context) -> str:
    try:
        from .config import is_dry_run
        return " [DRY RUN]" if is_dry_run() else ""
    except Exception:  # noqa: BLE001
        return ""


def _load(ctx: Context, pid: str) -> Any:
    from .proposals import valid_id
    if not pid or not valid_id(pid) or not ctx.store.exists(pid):
        raise ValueError(f"no proposal with id '{pid}'")
    return ctx.store.load(pid)


def _refresh_card(ctx: Context, p: Any) -> None:
    if ctx.messenger is None:
        return
    from .triage import render_card
    final = p.status not in ("awaiting_approval", "triaged", "new", "awaiting_certification")
    try:
        ctx.messenger.update_card(p.id, render_card(p), final=final)
    except Exception:  # noqa: BLE001
        log.exception("card update failed for %s", p.id)


# ---------------------------------------------------------------- handlers

def _cmd_queue(ctx: Context, args: str) -> str:
    items = [p for p in ctx.store.all() if p.status in ACTIVE]
    if not items:
        return f"The queue is empty.\nSource: {ctx.settings.queue_dir}"
    lines = [f"{p.id} {p.target_agent} T{p.tier if p.tier is not None else '?'} {p.status}: {p.change[:80]}"
             for p in items[:25]]
    return "\n".join(lines) + f"\nSource: {ctx.settings.queue_dir}"


def _cmd_status(ctx: Context, args: str) -> str:
    from .deployer import heartbeat_time
    lines = [f"Frozen: {'yes' if ctx.limits.frozen() else 'no'}"
             + ("; STOP file present" if ctx.limits.stopped() else "") + _dry_tag(ctx)]
    now = ctx.now()
    for name in ctx.registry.fleet():
        try:
            entry = ctx.registry.get(name)
            hb = heartbeat_time(Path(entry.health_file()))
            age = f"{int((now - hb).total_seconds() // 60)} min ago" if hb else "no heartbeat"
            grad = ctx.state.graduation(name)
            mode = "auto-unless-cross" if ctx.state.graduated(name) else "owner approval"
            blocked = " BLOCKED (needs owner)" if ctx.state.is_blocked(name) else ""
            from .answers import log_line
            lines.append(f"{name} v{entry.current_version()}: heartbeat {age}; {log_line(entry)}; Tier 1 {mode} "
                         f"({grad.get('count', 0)}/10 clean){blocked}")
        except Exception as exc:  # noqa: BLE001
            lines.append(f"{name}: could not read status ({exc})")
    s = ctx.limits.summary(ctx.registry.fleet())
    job = ctx.limits.in_flight()
    lines.append(f"Evolve this week: ${ctx.limits.spent_this_week():.2f} spent, "
                 f"${ctx.limits.remaining_budget():.2f} left; in flight: {job.get('agent') if job else 'none'}")
    if s.get("per_agent"):
        lines.append("Jobs per agent this week: " + ", ".join(f"{k} {v}" for k, v in s["per_agent"].items()))
    lines.append("Source: state.json, health.json files")
    return "\n".join(lines)


def _cmd_why(ctx: Context, args: str) -> str:
    from .triage import tier_reason
    p = _load(ctx, args.strip())
    return (f"{p.id} -> {p.target_agent}, Tier {p.tier}: {tier_reason(p)}\n"
            f"impact {p.impact}/5, effort {p.effort}/5, status {p.status}\n"
            f"Source: {ctx.store.path_for(p.id)}")


def _decide(ctx: Context, pid: str, approve: bool) -> str:
    from .triage import apply_decision
    p = _load(ctx, pid)
    if approve and p.tier == 3:
        return f"{p.id} is Tier 3 (locked) and can never be built."
    before = p.status
    p = apply_decision(p, approve, ctx.store, now=ctx.now(), note="owner")
    _refresh_card(ctx, p)
    if p.status == before:
        return f"{p.id} is already {p.status}; nothing changed."
    return f"{p.id} {'approved' if approve else 'rejected'}."


def _cmd_evolve(ctx: Context, args: str) -> str:
    from .evolve import evolve_job
    from .scribe import make_proposal
    from .tiers import assign_tier, SELF_NAME
    if ":" not in args:
        return "Usage: !evolve <agent>: <request in plain words>"
    agent_raw, request = args.split(":", 1)
    request = request.strip()
    if not request:
        return "Please describe the change after the colon."
    try:
        entry = ctx.registry.get(agent_raw.strip())
    except Exception:
        return f"Unknown agent '{agent_raw.strip()}'."
    agent = entry.name
    missing = entry.missing_fields()
    if missing:
        return f"{agent}'s registry entry is incomplete (missing: {', '.join(missing)}); fix config/agents.toml first."
    tier, reason = assign_tier(agent, [], request, config_dir=ctx.config_dir)
    if agent.lower() == SELF_NAME.lower() and tier < 2:
        tier, reason = 2, reason + "; changes to Claudia are Tier 2 minimum"
    if tier >= 3:
        return f"Refused: Tier 3 (locked). {reason}"
    if agent.lower() == SELF_NAME.lower() and ctx.limits.deploys_in_progress():
        return "Refused: another agent's deploy is in progress; Claudia never evolves in the same window."
    cap = float(getattr(ctx.limits, "per_job_cap", None) or getattr(ctx.settings, "job_cap_usd", 8.0))
    ctx.limits.check_evolve(agent, cap)
    now = ctx.now()
    p = make_proposal(
        id=ctx.store.new_id(now), created_at=now.isoformat(), author="owner", target_agent=agent,
        problem=request, change=request, expected_gain="owner request",
        metric="owner judgement after 7 days", source_message_ids=[], certifications={},
        tier=tier, status="new",
    )
    p.set_status("approved", note=f"owner !evolve; tier {tier}: {reason}", now=now)
    ctx.store.save(p)
    ctx.spawn(lambda: evolve_job(p, ctx, cap), f"evolve-{p.id}")
    return f"Filed {p.id} for {agent} (Tier {tier}: {reason}). Starting the Evolve job, cap ${cap:.2f}.{_dry_tag(ctx)}"


def _cmd_set(ctx: Context, args: str) -> str:
    parts = args.split(None, 2)
    if len(parts) != 3:
        return "Usage: !set <agent> <key> <value>"
    agent, key, raw = parts
    try:
        old, new = set_value(agent, key, raw, ctx.registry, ctx.guard)
    except SetError as exc:
        return f"Refused: {exc}"
    return f"{agent} {key}: {old} -> {new}{_dry_tag(ctx)}"


def _cmd_restart(ctx: Context, args: str) -> str:
    entry = ctx.registry.get(args.strip())
    ctx.limits.check_deploy(entry.name)
    ctx.proc.restart(entry)
    return f"Restarted {entry.name}.{_dry_tag(ctx)}"


def _cmd_freeze(ctx: Context, args: str) -> str:
    ctx.state.set_frozen(True)
    ctx.state.save()
    return "Frozen: no new actions until !unfreeze. A job already running finishes its current step."


def _cmd_unfreeze(ctx: Context, args: str) -> str:
    ctx.state.set_frozen(False)
    ctx.state.save()
    extra = " (but a STOP file still exists in my folder)" if ctx.limits.stopped() else ""
    return "Unfrozen." + extra


def find_release(entry: Any, proposal: Any) -> Path:
    """The release folder for a proposal: a sibling of the agent's folder whose docs/RELEASE_MANIFEST.json
    names this agent and this proposal's Triumvirate run (or, with no run recorded, the only undeployed one)."""
    import json

    home = Path(entry.folder)
    current = ""
    try:
        current = (home / "CURRENT").read_text(encoding="utf-8-sig").strip()
    except OSError:
        pass
    matches: list[Path] = []
    for folder in sorted(home.parent.iterdir()):
        manifest = folder / "docs" / "RELEASE_MANIFEST.json"
        if not folder.is_dir() or folder == home or not manifest.is_file():
            continue
        try:
            data = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if str(data.get("agent", "")).lower() != str(entry.name).lower():
            continue
        run_id = getattr(proposal, "run_id", None)
        if run_id:
            if str(data.get("run_id")) == str(run_id):
                matches.append(folder)
        elif folder.name != current:
            matches.append(folder)
    if not matches:
        raise ValueError(f"I found no finished release folder for {proposal.id} next to {home} "
                         "(it needs docs\\RELEASE_MANIFEST.json with this agent and run).")
    if len(matches) > 1:
        raise ValueError(f"more than one release folder matches {proposal.id}: "
                         + ", ".join(m.name for m in matches))
    return matches[0]


def _cmd_deploy(ctx: Context, args: str) -> str:
    from .deployer import deploy
    p = _load(ctx, args.strip())
    if p.status not in ("approved", "escalated", "built"):
        raise ValueError(f"{p.id} is '{p.status}'; only an approved, built or escalated proposal can be deployed")
    entry = ctx.registry.get(p.target_agent)
    ctx.limits.check_deploy(entry.name)
    folder = find_release(entry, p)

    def job() -> None:
        try:
            res = deploy(entry.name, folder, ctx.registry, guard=ctx.guard, proc=ctx.proc, messenger=ctx.messenger,
                         proposal=p, store=ctx.store, state=ctx.state, settings=ctx.settings, limits=ctx.limits,
                         claudia_channel_id=ctx.claudia_channel_id)
            ctx.say(f"Deploy of {entry.name} ({p.id}): {getattr(res, 'message', None) or getattr(res, 'outcome', res)}")
        except Exception as exc:  # noqa: BLE001 - report, never crash the worker
            log.exception("!deploy %s failed", p.id)
            ctx.say(f"Deploy of {entry.name} ({p.id}) failed: {exc}")

    ctx.spawn(job, f"deploy-{p.id}")
    return (f"Deploying {entry.name} from {folder.name} for {p.id}: backup, switch, restart, then I wait for the "
            f"heartbeat (up to 15 minutes) and roll back if it does not come.{_dry_tag(ctx)}")


def _cmd_rollback(ctx: Context, args: str) -> str:
    from .deployer import rollback
    entry = ctx.registry.get(args.strip())
    ctx.limits.check_deploy(entry.name)

    def job() -> None:
        res = rollback(entry.name, ctx.registry, guard=ctx.guard, proc=ctx.proc, messenger=ctx.messenger,
                       store=ctx.store, state=ctx.state, settings=ctx.settings, limits=ctx.limits,
                       claudia_channel_id=ctx.claudia_channel_id)
        ctx.say(f"Rollback of {entry.name}: {getattr(res, 'message', None) or getattr(res, 'outcome', res)}")

    ctx.spawn(job, f"rollback-{entry.name}")
    return f"Rolling {entry.name} back to the previous version; I'll report when the heartbeat is back.{_dry_tag(ctx)}"


def _cmd_measure(ctx: Context, args: str) -> str:
    from .measure import measure
    p = _load(ctx, args.strip())
    result = measure(p, ctx, ctx.now())
    verdict = result.get("verdict") or result.get("result") or "done"
    text = (f"{p.id} {result.get('metric', p.metric)}: typical value before {result.get('before')}, after "
            f"{result.get('after')} -> {verdict} ({result.get('n_before', 0)} readings before, "
            f"{result.get('n_after', 0)} after)")
    return text + (f". {result['reason']}" if result.get("reason") else "")


def _cmd_usage(ctx: Context, args: str) -> str:
    spent = ctx.ledger.spent_this_month() if ctx.ledger else 0.0
    remaining = ctx.ledger.remaining() if ctx.ledger else 0.0
    return (f"Model spend this month: ${spent:.2f} (${remaining:.2f} left).\n"
            f"Evolve this week: ${ctx.limits.spent_this_week():.2f} spent, "
            f"${ctx.limits.remaining_budget():.2f} left, {ctx.limits.evolves_this_week()} jobs.\n"
            "Source: logs/usage.jsonl, state.json")


def _live_fleet(ctx: Context) -> list:
    from . import fleet
    return fleet.discover(Path(ctx.settings.base_dir).parent, getattr(ctx.settings, "agents_toml", None), now=ctx.now())


def _cmd_fleet(ctx: Context, args: str) -> str:
    from . import fleet, telemetry
    agents = _live_fleet(ctx)
    root = Path(ctx.settings.base_dir).parent
    name = args.strip()
    if name:
        agent = fleet.find(agents, name)
        if agent is None:
            return f"No agent named '{name}'. I can see: {', '.join(a.name for a in agents) or 'none'}."
        return telemetry.discord_detail(telemetry.card(agent, root, now=ctx.now()))
    return telemetry.discord_summary(telemetry.cards(agents, root, now=ctx.now()))


def _cmd_changes(ctx: Context, args: str) -> str:
    from . import changes, fleet
    agents = _live_fleet(ctx)
    name = args.strip()
    if name and fleet.find(agents, name) is None:
        return f"No agent named '{name}'. I can see: {', '.join(a.name for a in agents) or 'none'}."
    base = Path(ctx.settings.base_dir)
    found = changes.collect(agents, base.parent, base, backups_dir=getattr(ctx.settings, "backups_dir", None))
    return changes.discord_text(found, agent=fleet.find(agents, name).name if name else "", now=ctx.now())


def _cmd_builds(ctx: Context, args: str) -> str:
    from . import builds
    base = Path(ctx.settings.base_dir)
    return builds.discord_text(base, Path(getattr(ctx.settings, "triumvirate_runs_dir", base.parent / "Triumvirate_runs")))


def _cmd_estop(ctx: Context, args: str) -> str:
    """Emergency stop for Zapp and/or Meowth. Owner only; allowed while frozen or stopped; stops, never trades."""
    from . import emergency, fleet
    target = args.strip().lower()
    if target not in ("zapp", "meowth", "all"):
        return ("Usage: !estop zapp | !estop meowth | !estop all. It sets the agent's own off switch: nothing is "
                "sold, and only you can switch it back on in the agent's own app.")
    agents = _live_fleet(ctx)
    dry = bool(getattr(ctx.settings, "dry_run", False))
    out = []
    for name in (emergency.AGENTS if target == "all" else (target,)):
        agent = fleet.find(agents, name)
        if agent is None:
            out.append(f"{name.capitalize()}: I cannot find its folder, so I could NOT stop it. Use its own app now.")
            continue
        try:
            result = emergency.estop(name, agent.home, by="the owner via Claudia (Discord)", reason="emergency stop from #claudia",
                                     now=ctx.now(), dry_run=dry)
            out.append(result.message)
            if name == "zapp" and not agent.running and not result.dry_run:
                out.append("Note: Zapp had no fresh heartbeat, so it was probably not running already.")
        except emergency.EstopError as exc:
            out.append(str(exc))
    return "\n".join(out)


def _cmd_meeting(ctx: Context, args: str) -> str:
    """3.2.0: a read-only look at the agents' meeting room (#meeting_room). Nothing said there acts here."""
    from . import meeting
    return meeting.overview(args.strip() or "status")


def _cmd_help(ctx: Context, args: str) -> str:
    return HELP


HANDLERS: dict[str, Callable[[Context, str], str]] = {
    "queue": _cmd_queue, "status": _cmd_status, "why": _cmd_why,
    "approve": lambda c, a: _decide(c, a.strip(), True),
    "reject": lambda c, a: _decide(c, a.strip(), False),
    "evolve": _cmd_evolve, "set": _cmd_set, "restart": _cmd_restart,
    "freeze": _cmd_freeze, "unfreeze": _cmd_unfreeze, "rollback": _cmd_rollback, "deploy": _cmd_deploy,
    "measure": _cmd_measure, "usage": _cmd_usage, "help": _cmd_help,
    "fleet": _cmd_fleet, "changes": _cmd_changes, "builds": _cmd_builds, "estop": _cmd_estop,
    "meeting": _cmd_meeting,
}


def handle_command(text: str, user_id: Any, ctx: Context) -> str:
    """Run one ! command. Always returns a one-message reply; never raises."""
    body = (text or "").strip()
    if not body.startswith("!"):
        return "Commands start with '!'. Try !help."
    name, _, args = body[1:].partition(" ")
    name = name.lower().strip()
    handler = HANDLERS.get(name)
    if handler is None:
        return f"Unknown command '!{name}'. Try !help."
    refusal = auth.authorize(user_id, name)
    if refusal:
        log.warning("refused !%s from non-owner %s", name, user_id)
        return refusal
    try:
        ctx.limits.check_action(name)
        return handler(ctx, args)
    except LimitError as exc:
        return f"Refused: {exc}"
    except (ValueError, KeyError) as exc:
        return f"Sorry: {exc}"
    except Exception as exc:  # noqa: BLE001
        log.exception("!%s failed", name)
        return f"!{name} failed unexpectedly ({type(exc).__name__}); details are in logs/claudia.log."


def handle_button(proposal_id: str, approve: bool, user_id: Any, ctx: Context) -> str:
    action = "approve" if approve else "reject"
    refusal = auth.authorize(user_id, action)
    if refusal:
        log.warning("refused %s button on %s from %s", action, proposal_id, user_id)
        return f"owner only. {refusal}"
    try:
        ctx.limits.check_action(action)
        return _decide(ctx, proposal_id, approve)
    except LimitError as exc:
        return f"Refused: {exc}"
    except ValueError as exc:
        return f"Sorry: {exc}"
    except Exception as exc:  # noqa: BLE001
        log.exception("button %s on %s failed", action, proposal_id)
        return f"That didn't work ({type(exc).__name__}); details are in logs/claudia.log."


_ = utcnow  # re-exported helper used by callers that build proposals
