"""Model-free dispatch of ! commands. The owner check runs before any handler."""

from __future__ import annotations

import logging
import math
import os
import re
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

from . import auth, moved
from .limits import LimitError
from .proposals import utcnow
from .settings_edit import SetError, set_value

log = logging.getLogger(__name__)

HELP = """Commands (owner-only ones marked *):
!fleet [agent] - live status of every agent, read from its own files (add a name for full detail)
!changes [agent] - every change to the agents, wherever it was made (chats, Claude Code, apps, me)
!problems [agent] - what keeps going wrong: the same problem in a log, counted over 7 days
!today - when each agent should work today, when it did, and what comes next
!week [1-4] - the last 7 days in one message, or the week that many weeks back
!month - how each agent held out over the last 30 days, and what stands out
!backups [agent] - the kept versions: whether each zip opens, and room on the disk
!backup <agent>* - pack an agent's running version now; "all" packs every one that has no good backup of it
!note <agent> [words | -]* - what I should keep in mind about an agent (- takes it away)
!find <words>* - everything that holds these words: versions, ideas, what was said, notes
!builds - the builder: recent builds and this week's spend
!meeting [plans|memory] - the agents' meeting room: who is there, today's talk, plans, my notes (read-only)
!estop zapp|meowth|all* - EMERGENCY STOP for the trading agents (stops only; sells nothing; works even when I'm frozen)
!queue - proposals waiting or in progress
!status - freeze state, Evolve limits, build modes, Tier 1 graduation
!why <id> - why a proposal got its tier
!diff <id> - what a finished build changes, before you switch it on
!approve <id>* / !reject <id>* - decide a held proposal
!edit <id> <new description>* - rewrite a held proposal (it is triaged again)
!mode <id> anthropic_only|tri_provider* - choose the provider mode of a proposal before it is built
!evolve <agent>: <request> [--anthropic-only | --tri-provider]* - have my builder make a change in that mode
!settings [evolve.provider_mode <anthropic_only|tri_provider>]* - show or change my default build mode
!topup <id> <usd>* - more budget for an escalated build (max 2x its cap, within the monthly allowance)
!package <id>* - write an escalation package under escalations/<id>/ for you to take to Claude by hand
!resume <id>* - resume an escalated build in its original provider mode, within the remaining budget
!set <agent> <key> <value>* - change an editable setting
!restart <agent>* - restart an agent
!freeze [agent]* / !unfreeze [agent]* - stop / resume all new actions, or only one agent's
!deploy <id>* - deploy the finished release of a proposal (e.g. one completed by hand)
!rollback <agent> [version|list]* - restore the previous version, or any retained backup
!measure <id> - how a change is doing so far, or its 7-day result
!usage (or !spend, !budgets) - model spend, Evolve budget, build spend per provider and mode
!whatsnew [1-5] - what changed in me lately, in plain words
!help - this list"""

OWNER_ONLY_EXTRA = frozenset({"settings", "mode", "topup", "package", "resume", "edit"})
EDITABLE_MODE_STATUSES = ("new", "awaiting_certification", "triaged", "awaiting_approval", "approved")
EDITABLE_TEXT_STATUSES = ("new", "awaiting_certification", "triaged", "awaiting_approval")
MAX_EDIT_CHARS = 2000
_MODE_FLAGS = {
    "--anthropic-only": "anthropic_only", "--anthropic_only": "anthropic_only",
    "--tri-provider": "tri_provider", "--tri_provider": "tri_provider",
}
_FLAG_RE = re.compile(r"(?<!\S)--[A-Za-z][\w-]*(?:provider|only)[\w-]*(?!\S)", re.IGNORECASE)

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
    leave: Callable[[], None] | None = None          # set while the bot runs: end, and be started again (claudia/one.py)
    trial: Callable[[Path], str] | None = None       # instead of one.trial, where nothing really starts again (the demo)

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
    from .llm import writer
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
    ledger = UsageLedger(Path(settings.logs_dir) / "usage.jsonl", writer(model),
                         monthly_cap=float(getattr(settings, "monthly_model_cap_usd", getattr(settings, "monthly_model_cap", 10.0))),
                         guard=guard, **({"model": model} if model else {}), **prices)
    store = ProposalStore(settings.queue_dir, guard=guard)
    store.dedup_days = getattr(settings, "dedup_days", None)                  # 4.20.0: both had no effect until then
    state.graduation_threshold = getattr(settings, "graduation_threshold", None)
    return Context(
        settings=settings, registry=registry,
        store=store, state=state,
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


def _label(mode: Any) -> str:
    try:
        from .evolve import mode_label
        return mode_label(mode)
    except Exception:  # noqa: BLE001
        return str(mode)


def _default_mode(ctx: Context) -> str:
    from .evolve import default_provider_mode
    from .provider_mode import normalise_mode
    return normalise_mode(default_provider_mode(ctx.settings))


def _safe_default(ctx: Context) -> str:
    try:
        return _label(_default_mode(ctx))
    except Exception as exc:  # noqa: BLE001
        return f"invalid setting ({exc})"


def _spend_lines(ctx: Context) -> list[str]:
    """Build spend this month per provider mode and per provider, from the spend book."""
    try:
        from .spend import book_for
        book = book_for(ctx)
        if book is None:
            return ["Build spend this month: no spend book yet."]
        since = ctx.limits.month_start()
        by_mode = book.by_mode(since)
        by_provider = book.by_provider(since)
    except Exception as exc:  # noqa: BLE001
        log.warning("build spend book unavailable: %s", type(exc).__name__)
        return ["Build spend per mode/provider: unavailable (see logs/claudia.log)."]
    lines: list[str] = []
    if by_mode:
        lines.append("Build spend this month by mode: "
                     + ", ".join(f"{_label(m)} ${float(v):.2f}" for m, v in sorted(by_mode.items())))
    if by_provider:
        lines.append("Build spend this month by provider: "
                     + ", ".join(f"{name} ${float(v):.2f}" for name, v in sorted(by_provider.items())))
    if not lines:
        lines.append("Build spend this month: none recorded.")
    return lines


def _readiness_line() -> str:
    try:
        from .provider_mode import readiness
        parts = []
        for mode, info in readiness().items():
            missing = info.get("missing") or []
            state = "ready" if info.get("ready") else f"not ready (missing {', '.join(missing) or 'setup'})"
            parts.append(f"{_label(mode)} {state}")
        return "Build modes: " + "; ".join(parts)
    except Exception as exc:  # noqa: BLE001
        return f"Build modes: could not check ({type(exc).__name__})"


def _parse_usd(raw: str) -> float:
    text = (raw or "").strip().lstrip("$")
    try:
        value = float(text)
    except ValueError:
        raise ValueError(f"'{raw}' is not an amount in dollars") from None
    if not math.isfinite(value) or value < 0:
        raise ValueError(f"'{raw}' is not a valid amount (it must be 0 or more)")
    return value


def parse_evolve_command(text: str) -> tuple[str, str, str | None]:
    """Split `!evolve <agent>: <request> [--anthropic-only | --tri-provider]` into (agent, request, mode).

    The mode is None when no flag is given (the configured default applies). Unknown or conflicting
    mode flags raise ValueError, so a typo never silently builds in the wrong mode.
    """
    body = (text or "").strip()
    if body.lower().startswith("!evolve"):
        body = body[len("!evolve"):]
    usage = "Usage: !evolve <agent>: <request> [--anthropic-only | --tri-provider]"
    if ":" not in body:
        raise ValueError(usage)
    agent, request = body.split(":", 1)
    agent = agent.strip()
    if not agent:
        raise ValueError(usage)
    modes: list[str] = []
    for match in _FLAG_RE.finditer(request):
        flag = match.group(0).lower()
        if flag not in _MODE_FLAGS:
            raise ValueError(f"unknown provider mode flag '{match.group(0)}'; use --anthropic-only or --tri-provider")
        modes.append(_MODE_FLAGS[flag])
    if len(set(modes)) > 1:
        raise ValueError("choose one provider mode: --anthropic-only or --tri-provider, not both")
    request = " ".join(_FLAG_RE.sub(" ", request).split()) if modes else request.strip()
    if not request:
        raise ValueError("Please describe the change after the colon.")
    return agent, request, (modes[0] if modes else None)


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
    why = str((getattr(ctx.state, "data", None) or {}).get("frozen_why") or "")
    lines = [f"Frozen: {'yes' if ctx.limits.frozen() else 'no'}" + (f" ({why})" if why else "")
             + ("; STOP file present" if ctx.limits.stopped() else "") + _dry_tag(ctx)]
    now = ctx.now()
    plans = _schedule_words(ctx)
    for name in ctx.registry.fleet():
        try:
            entry = ctx.registry.get(name)
            hb = heartbeat_time(Path(entry.health_file()))
            age = f"{int((now - hb).total_seconds() // 60)} min ago" if hb else "no heartbeat"
            if plans.get(name.lower()):
                age += f" ({plans[name.lower()]})"          # 3.3.1: e.g. "Off by schedule until 9:00 PM (runs ...)"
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
    blocked = [n for n in ctx.registry.fleet() if ctx.state.is_blocked(n)]
    if blocked:
        lines.append("Frozen agents: " + ", ".join(blocked))
    lines.append(f"Default build mode: {_safe_default(ctx)}")
    lines.append(_readiness_line())
    lines.extend(_spend_lines(ctx))
    lines.append("Source: state.json, health.json files, evolve/build_spend.json")
    return "\n".join(lines)


def _cmd_why(ctx: Context, args: str) -> str:
    from .triage import tier_reason
    p = _load(ctx, args.strip())
    return (f"{p.id} -> {p.target_agent}, Tier {p.tier}: {tier_reason(p)}\n"
            f"impact {p.impact}/5, effort {p.effort}/5, status {p.status}\n"
            f"Source: {ctx.store.path_for(p.id)}")


def _cmd_diff(ctx: Context, args: str) -> str:
    """4.1.0: read-only."""
    from . import compare
    p = _load(ctx, args.strip())
    if p.status not in ("built", "escalated", "deploying", "shipped", "measured"):
        return f"{p.id} is '{p.status}': there is no finished build to look at yet."
    return compare.text(compare.for_proposal(p.to_dict(), Path(ctx.settings.base_dir)), 1850)


def _decide(ctx: Context, pid: str, approve: bool) -> str:
    from .triage import apply_decision
    p = _load(ctx, pid)
    if approve and p.tier == 3:
        return f"{p.id} is Tier 3 (locked) and can never be built."
    if approve and p.status == "awaiting_approval" and getattr(p, "provider_mode", None) is None:
        p.provider_mode = _default_mode(ctx)   # the mode is fixed when the owner approves
    if approve:
        try:
            home = getattr(ctx.registry.get(p.target_agent), "folder", None)
        except Exception:  # noqa: BLE001 - an unknown agent is reported by the build itself
            home = None
        moved.refuse(p.target_agent, home, "build for it")
    before = p.status
    p = apply_decision(p, approve, ctx.store, now=ctx.now(), note="owner")
    _refresh_card(ctx, p)
    if p.status == before:
        return f"{p.id} is already {p.status}; nothing changed."
    if not approve:
        return f"{p.id} rejected."
    mode = getattr(p, "provider_mode", None)
    text = f"{p.id} approved; it will build in {_label(mode)} mode."
    try:
        from .provider_mode import missing_keys
        missing = missing_keys(mode) if mode else []
    except Exception:  # noqa: BLE001
        missing = []
    if missing:
        text += f" Note: {', '.join(missing)} missing, so the build will be refused until they are set."
    return text


def _cmd_evolve(ctx: Context, args: str) -> str:
    from . import followup
    from .evolve import evolve_job, refuse_missing_keys
    from .provider_mode import normalise_mode
    from .scribe import make_proposal
    from .tiers import assign_tier, SELF_NAME
    agent_raw, request, override = parse_evolve_command(args)
    try:
        entry = ctx.registry.get(agent_raw)
    except Exception:
        return f"Unknown agent '{agent_raw}'."
    agent = entry.name
    moved.refuse(agent, getattr(entry, "folder", None), "build for it")
    missing = entry.missing_fields()
    if missing:
        return f"{agent}'s registry entry is incomplete (missing: {', '.join(missing)}); fix config/agents.toml first."
    if ctx.state.is_blocked(agent):
        return f"Refused: {agent} is frozen. Use !unfreeze {agent} first."
    mode = normalise_mode(override) if override is not None else _default_mode(ctx)
    try:
        refuse_missing_keys(mode)        # R10: before any spend; never switches mode
    except RuntimeError as exc:
        return f"Refused: {exc}"
    tier, reason = assign_tier(agent, [], request, config_dir=ctx.config_dir)
    if agent.lower() == SELF_NAME.lower() and tier < 2:
        tier, reason = 2, reason + "; changes to Claudia are Tier 2 minimum"
    if tier >= 3:
        return f"Refused: Tier 3 (locked). {reason}"
    if agent.lower() == SELF_NAME.lower() and ctx.limits.deploys_in_progress():
        return "Refused: another agent's deploy is in progress; Claudia never evolves in the same window."
    cap = getattr(ctx.limits, "per_job_cap", None)
    if cap is None:
        cap = getattr(ctx.settings, "job_cap_usd", None)
    if cap is None:
        cap = 8.0
    cap = float(cap)
    ctx.limits.check_evolve(agent, cap)
    now = ctx.now()
    pid = ctx.store.new_id(now)
    about = followup.subject(request)            # 4.18.0: a named problem can be counted again once the change is live
    p = make_proposal(
        id=pid, created_at=now.isoformat(), author="owner", target_agent=agent,
        problem=request, change=request, expected_gain="owner request",
        metric=followup.METRIC[about[0]] if about else "owner judgement after 7 days", source_message_ids=[], certifications={},
        tier=tier, status="new", provider_mode=mode,
        approval={"by": "owner (!evolve)", "at": now.isoformat(), "mode": mode, "proposal_id": pid, "tier": tier},
    )
    p.provider_mode = mode
    p.approval = {"by": "owner (!evolve)", "at": now.isoformat(), "mode": mode, "proposal_id": p.id, "tier": tier}
    p.set_status("approved", note=f"owner !evolve; tier {tier}: {reason}; mode {mode}", now=now)
    ctx.store.save(p)
    ctx.spawn(lambda: evolve_job(p, ctx, cap, provider_mode=mode), f"evolve-{p.id}")
    return (f"Filed {p.id} for {agent} (Tier {tier}: {reason}). Starting the Evolve job in {_label(mode)} mode, "
            f"cap ${cap:.2f}.{_dry_tag(ctx)}")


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
    if args.strip().lower() == ctx.limits.self_name.lower():
        return _restart_herself(ctx)
    from . import restarts
    entry = ctx.registry.get(args.strip())
    ctx.limits.check_deploy(entry.name)
    if _dry_tag(ctx):
        ctx.proc.restart(entry)
        return f"I would restart {entry.name} now.{_dry_tag(ctx)}"
    r = restarts.begin(ctx, entry.name, Path(entry.folder), getattr(entry, "heartbeat_path", None))
    try:
        ctx.proc.restart(entry)
    except Exception as exc:
        restarts.end(ctx, r, restarts.FAILED, f"{entry.name} could not be started: {exc}")
        raise ValueError(f"{entry.name} could not be started: {exc}") from exc
    ctx.spawn(lambda: restarts.watch(ctx, r, Path(entry.folder), getattr(entry, "heartbeat_path", None)), f"restart-{entry.name}")
    return f"Restarting {entry.name}. I watch for its first sign of life and tell you when it is back, or that it is not."


def _restart_herself(ctx: Context) -> str:
    """4.45.0: "Restart Claudia" started a second one and left the first running. Now the new code first shows that it can start."""
    from . import one, restarts
    if _dry_tag(ctx):
        return f"I would restart now.{_dry_tag(ctx)}"
    busy = ctx.limits.in_flight()
    if busy:
        raise ValueError(f"a build for {busy.get('agent', 'an agent')} is running, and a restart would cut it off. Ask me again when it is done")
    if ctx.limits.deploys_in_progress():
        raise ValueError(f"I am switching {', '.join(ctx.limits.deploys_in_progress())} right now. Ask me again when that is done")
    home = Path(ctx.settings.base_dir)
    trial = getattr(ctx, "trial", None)
    if ctx.leave is None or not (trial or one.can_return(home)):
        raise ValueError("nobody would start me again from here. Close me and open start_claudia.bat")
    wrong = (trial or one.trial)(home)
    if wrong:
        raise ValueError(f"I stay, because the new start would fail: {wrong}")
    restarts.begin(ctx, ctx.limits.self_name, home)
    ctx.leave()
    return "I am restarting. The agents go on without me; I tell you when I am back."


def _cmd_freeze(ctx: Context, args: str) -> str:
    name = args.strip()
    if name:
        entry = ctx.registry.get(name)
        ctx.state.block_agent(entry.name)
        ctx.state.save()
        return (f"{entry.name} is frozen: no Evolve job, deploy or restart for it until !unfreeze {entry.name}. "
                "A step already running finishes.")
    ctx.state.set_frozen(True)
    ctx.state.save()
    return "Frozen: no new actions until !unfreeze. A job already running finishes its current step."


def _cmd_unfreeze(ctx: Context, args: str) -> str:
    name = args.strip()
    if name:
        entry = ctx.registry.get(name)
        ctx.state.unblock_agent(entry.name)
        ctx.state.save()
        return f"{entry.name} is unfrozen."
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
    from .deployer import _minutes, deploy, patience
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
            f"heartbeat (up to {_minutes(patience(ctx.settings))}) and roll back if it does not come.{_dry_tag(ctx)}")


def _cmd_rollback(ctx: Context, args: str) -> str:
    from .deployer import DeployError, backup_target, retained_backups, rollback
    parts = args.split()
    if not parts:
        return "Usage: !rollback <agent> [version|list]"
    entry = ctx.registry.get(parts[0])
    choice = parts[1] if len(parts) > 1 else ""
    if choice.lower() == "list":
        zips = retained_backups(entry.name, settings=ctx.settings, guard=ctx.guard)
        if not zips:
            return f"No retained backups of {entry.name}."
        return f"Retained backups of {entry.name} (newest first):\n" + "\n".join(z.name for z in zips)
    ctx.limits.check_deploy(entry.name)
    target = None
    if choice:
        try:
            target = backup_target(entry, choice, settings=ctx.settings, guard=ctx.guard)
        except DeployError as exc:
            return f"Refused: {exc}"

    def job() -> None:
        try:
            res = rollback(entry.name, ctx.registry, guard=ctx.guard, proc=ctx.proc, messenger=ctx.messenger,
                           store=ctx.store, state=ctx.state, settings=ctx.settings, limits=ctx.limits,
                           claudia_channel_id=ctx.claudia_channel_id,
                           **({"target": choice} if target else {}))
            ctx.say(f"Rollback of {entry.name}: {getattr(res, 'message', None) or getattr(res, 'outcome', res)}")
        except Exception as exc:  # noqa: BLE001 - report, never crash the worker
            log.exception("!rollback %s failed", entry.name)
            ctx.say(f"Rollback of {entry.name} failed: {exc}")

    ctx.spawn(job, f"rollback-{entry.name}")
    where = target if target else "the previous version"
    return f"Rolling {entry.name} back to {where}; I'll report when the heartbeat is back.{_dry_tag(ctx)}"


def _cmd_measure(ctx: Context, args: str) -> str:
    from .measure import EARLY_AFTER, _counted, _deployed_at, early_look, measure, window
    span = window(ctx.settings)
    p = _load(ctx, args.strip())
    since = _deployed_at(p, ctx) if p.status == "shipped" else None
    if since is not None and ctx.now() < since + span:            # 4.4.0: looking early no longer closes the measurement
        final = f"The {span.days}-day result comes on {(since + span).astimezone():%B %d}."
        if ctx.now() < since + EARLY_AFTER:
            return f"{p.id}: too early to say anything; the first look is after {EARLY_AFTER.days} days. {final}"
        seen = early_look(p, ctx, ctx.now())
        counted = _counted(p, ctx.registry.get(p.target_agent), ctx, since, ctx.now())
        if counted:
            return f"{p.id} so far: {counted['reason']} {final}"
        if seen is None:
            return f"{p.id}: {p.target_agent} does not log '{p.metric}', so there is nothing to compare."
        return (f"{p.id} so far (day {seen['day']} of {span.days}): {seen['verdict']}. Typical value before {seen['before']}, after {seen['after']} "
                f"({seen['n_before']} readings before, {seen['n_after']} after). {seen['reason'][:1].upper()}{seen['reason'][1:]} {final}")
    result = measure(p, ctx, ctx.now())
    verdict = result.get("verdict") or result.get("result") or "done"
    text = (f"{p.id} {result.get('metric', p.metric)}: typical value before {result.get('before')}, after "
            f"{result.get('after')} -> {verdict} ({result.get('n_before', 0)} readings before, "
            f"{result.get('n_after', 0)} after)")
    return text + (f". {result['reason']}" if result.get("reason") else "")


def _cmd_usage(ctx: Context, args: str) -> str:
    spent = ctx.ledger.spent_this_month() if ctx.ledger else 0.0
    remaining = ctx.ledger.remaining() if ctx.ledger else 0.0
    lines = [f"Model spend this month: ${spent:.2f} (${remaining:.2f} left).",
             f"Evolve this week: ${ctx.limits.spent_this_week():.2f} spent, "
             f"${ctx.limits.remaining_budget():.2f} left, {ctx.limits.evolves_this_week()} jobs.",
             f"Default build mode: {_safe_default(ctx)}"]
    lines.extend(_spend_lines(ctx))
    try:
        lines.append(f"Top-up allowance left this month: ${float(ctx.limits.topup_allowance_left()):.2f}")
    except Exception:  # noqa: BLE001 - an unreadable book is reported by !topup itself
        pass
    lines.append("Source: logs/usage.jsonl, state.json, evolve/build_spend.json")
    return "\n".join(lines)


def _live_fleet(ctx: Context) -> list:
    from . import fleet
    return fleet.discover(Path(ctx.settings.base_dir).parent, getattr(ctx.settings, "agents_toml", None), now=ctx.now())


def _schedule_words(ctx: Context) -> dict[str, str]:
    """3.3.1: agent name (lower case) -> its schedule in words, for agents listed in the schedule file."""
    try:
        return {a.name.lower(): a.schedule_words for a in _live_fleet(ctx) if a.planned and a.schedule_words}
    except Exception:  # noqa: BLE001 - !status must answer even if the fleet cannot be read
        log.exception("schedule words for !status failed")
        return {}


def _cmd_fleet(ctx: Context, args: str) -> str:
    from . import fleet, telemetry, uptime
    agents = _live_fleet(ctx)
    root = Path(ctx.settings.base_dir).parent
    name = args.strip()
    if name:
        agent = fleet.find(agents, name)
        if agent is None:
            return f"No agent named '{name}'. I can see: {', '.join(a.name for a in agents) or 'none'}."
        return telemetry.discord_detail(uptime.add_rows([telemetry.card(agent, root, now=ctx.now())], Path(ctx.settings.base_dir) / "logs", ctx.now())[0])
    text = telemetry.discord_summary(telemetry.cards(agents, root, now=ctx.now()))
    notes = fleet.schedule_problem_lines(fleet.last_schedule)          # 3.3.1: a mistake in the schedule file
    return (text + "".join(f"\nnote: {n}" for n in notes[:3]))[:1900] if notes else text


def _cmd_problems(ctx: Context, args: str) -> str:
    from . import fleet, problems
    agents, name = _live_fleet(ctx), args.strip()
    if name:
        one = fleet.find(agents, name)
        if one is None:
            return f"No agent named '{name}'. I can see: {', '.join(a.name for a in agents) or 'none'}."
        agents, name = [one], one.name
    return problems.discord_text(problems.of_agents(agents, ctx.now()), name)


def _cmd_today(ctx: Context, args: str) -> str:
    from . import today
    return today.of_home(Path(ctx.settings.base_dir), ctx.now(), _live_fleet(ctx)).text()


def _cmd_week(ctx: Context, args: str) -> str:
    from . import changes, week
    word = args.strip()
    if word and word not in ("0", "1", "2", "3", "4"):
        return "Usage: !week, or !week 1 for the week before (up to 4 weeks back)."
    agents, base = _live_fleet(ctx), Path(ctx.settings.base_dir)
    found = changes.collect(agents, base.parent, base, backups_dir=getattr(ctx.settings, "backups_dir", None))
    return week.look([(a.name, {Path(a.home), Path(a.code)}) for a in agents if a.moved is None], base, found, ctx.now(), int(word or 0)).text()


def _cmd_month(ctx: Context, args: str) -> str:
    from . import month
    return month.of_home(Path(ctx.settings.base_dir), ctx.now(), _live_fleet(ctx)).text()


def _backups(ctx: Context) -> tuple[list, Path]:
    base = Path(ctx.settings.base_dir)
    return _live_fleet(ctx), Path(getattr(ctx.settings, "backups_dir", None) or base.parent / "backups")


def _cmd_backups(ctx: Context, args: str) -> str:
    from . import vault
    agents, folder = _backups(ctx)
    rows, name = vault.everyone([(a.name, a.version) for a in agents], folder), args.strip()
    if name:
        rows = [r for r in rows if r[0].lower() == name.lower()]
        if not rows:
            return f"No agent named '{name}'. I can see: {', '.join(a.name for a in agents) or 'none'}."
    return vault.text(vault.shelves(rows, folder), vault.room(folder), ctx.now(), name)


def _cmd_backup(ctx: Context, args: str) -> str:
    from . import fleet, vault
    name = args.strip()
    if not name:
        return "Usage: !backup <agent>, or !backup all for every agent that has none of what runs now. `!backups` lists the ones there are."
    agents, folder = _backups(ctx)
    if name.lower() == "all":
        return vault.make_missing([(a.name, a.version or "", Path(a.code)) for a in agents if a.moved is None and (a.version or "").strip("?")], folder, ctx.guard, ctx.now())
    agent = fleet.find(agents, name)
    if agent is None:
        return f"No agent named '{name}'. I can see: {', '.join(a.name for a in agents) or 'none'}."
    try:
        got = vault.make(agent.name, agent.version, Path(agent.code), folder, ctx.guard, ctx.now())
    except OSError as exc:
        return f"No backup of {agent.name}: {exc.strerror or exc.__class__.__name__}. Nothing was changed."
    if got is None:
        return f"[DRY RUN] Would pack {agent.name} {agent.version}; nothing was written."
    return f"Packed {agent.name} {agent.version}: {got.files} files, {vault.size_text(got.size)}, and it opens. Keys are left out. {got.path.name}"


def _cmd_note(ctx: Context, args: str) -> str:
    """4.57.0: what the owner wants kept in mind about an agent."""
    from . import fleet, ownernote
    base = Path(ctx.settings.base_dir)
    name, _, words = args.strip().partition(" ")
    agents = _live_fleet(ctx)
    if not name:
        have = ownernote.everyone(base, [a.name for a in agents])
        return "\n".join(f"**{a}**: {' '.join(t.split())}" for a, t in have.items())[:1900] or "No notes yet. `!note Key Leave the shopping list as it is.` writes one."
    agent = fleet.find(agents, name.rstrip(":"))
    if agent is None:
        return f"No agent named '{name}'. I can see: {', '.join(a.name for a in agents) or 'none'}."
    if not words.strip():
        return f"**{agent.name}**: {ownernote.read(base, agent.name) or 'no note yet.'}"
    gone = words.strip() == "-"
    if getattr(ctx.guard, "dry_run", False):
        return f"[DRY RUN] Would {'take the note about' if gone else 'keep that in mind about'} {agent.name}{' away' if gone else ''}."
    try:
        ownernote.save(base, agent.name, "" if gone else words, ctx.guard)
    except ValueError as exc:
        return str(exc)
    except OSError as exc:
        return f"The note was not saved: {exc.strerror or exc.__class__.__name__}."
    return f"The note about {agent.name} is gone." if gone else f"I keep that in mind about {agent.name}: with every answer, every idea I score and every change I build for it."


def _cmd_find(ctx: Context, args: str) -> str:
    """4.60.0: what was that again? Reads what is on this computer, asks no model."""
    from . import changes, find, inbox, ownernote
    words = " ".join(args.split())
    if len(words) < 2:
        return "Say what to look for, such as `!find shopping list`."
    agents, base = _live_fleet(ctx), Path(ctx.settings.base_dir)
    made = changes.collect(agents, base.parent, base, backups_dir=getattr(ctx.settings, "backups_dir", None))
    said = inbox.everything(base)
    if said and said[-1].get("who") == "owner" and words.lower() in str(said[-1].get("text")).lower():
        said = said[:-1]                                    # this very question
    ideas = [p.to_dict() for p in ctx.store.all()]
    return find.discord_text(find.gather(made, ideas, said, ownernote.everyone(base, [a.name for a in agents])), words)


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
            if not result.already and not result.dry_run:
                emergency.remember(Path(ctx.settings.base_dir) / "logs", name, agent.home, ctx.now())
                if name == "zapp" and agent.running:
                    out.append("I look every minute whether Zapp has really stopped, and tell you.")
            if name == "zapp" and not agent.running and not result.dry_run:
                out.append("Note: Zapp had no fresh heartbeat, so it was probably not running already.")
        except emergency.EstopError as exc:
            out.append(str(exc))
    return "\n".join(out)


def _cmd_meeting(ctx: Context, args: str) -> str:
    """3.2.0: a read-only look at the agents' meeting room (#meeting_room). Nothing said there acts here."""
    from . import meeting
    return meeting.overview(args.strip() or "status")


def _cmd_settings(ctx: Context, args: str) -> str:
    from .settings_edit import set_claudia_setting
    parts = args.split()
    if not parts:
        auto = getattr(ctx.settings, "auto_approve_tier0", None)
        return (f"evolve.provider_mode = {_safe_default(ctx)}\n"
                f"evolve.auto_approve_tier0 = {'on' if auto else 'off'}\n"
                "Change with !settings evolve.provider_mode <anthropic_only|tri_provider>.")
    if len(parts) != 2:
        return "Usage: !settings evolve.provider_mode <anthropic_only|tri_provider>"
    key, raw = parts
    path = getattr(ctx.settings, "claudia_toml", None)
    if path is None:
        path = Path(ctx.settings.base_dir) / "config" / "claudia.toml"
    try:
        old, new = set_claudia_setting(key, raw, Path(path), ctx.guard)
    except SetError as exc:
        return f"Refused: {exc}"
    from .config import is_dry_run
    if not is_dry_run():
        try:
            setattr(ctx.settings, key.split(".", 1)[-1], new)
        except Exception:  # noqa: BLE001 - frozen settings: the file is the source of truth on restart
            log.info("settings object is read-only; %s takes effect from the file", key)
    text = f"{key}: {old} -> {new}{_dry_tag(ctx)}"
    if key == "evolve.provider_mode":
        text = f"{key}: {_label(old)} -> {_label(new)}{_dry_tag(ctx)}. Proposals already approved keep their mode."
        try:
            from .provider_mode import missing_keys
            missing = missing_keys(str(new))
        except Exception:  # noqa: BLE001
            missing = []
        if missing:
            text += f" Note: {', '.join(missing)} missing; builds in this mode are refused until set."
    return text


def _set_mode(ctx: Context, pid: str, raw: str) -> str:
    from .provider_mode import missing_keys, normalise_mode
    p = _load(ctx, pid)
    mode = normalise_mode(raw)
    if p.status == "escalated":
        return f"{p.id} is escalated; a resumed build always keeps its original mode ({_label(p.provider_mode)})."
    if p.status not in EDITABLE_MODE_STATUSES:
        return f"{p.id} is '{p.status}'; its provider mode can no longer change."
    p.provider_mode = mode
    approval = getattr(p, "approval", None)
    if isinstance(approval, dict):
        approval = dict(approval)
        approval["mode"] = mode
        p.approval = approval
    ctx.store.save(p)
    _refresh_card(ctx, p)
    text = f"{p.id} will build in {_label(mode)} mode."
    missing = missing_keys(mode)
    if missing:
        text += f" Note: {', '.join(missing)} missing; the build will be refused until they are set."
    return text


def _cmd_mode(ctx: Context, args: str) -> str:
    parts = args.split()
    if len(parts) != 2:
        return "Usage: !mode <id> anthropic_only|tri_provider"
    return _set_mode(ctx, parts[0], parts[1])


def _cmd_edit(ctx: Context, args: str) -> str:
    pid, _, text = args.strip().partition(" ")
    text = text.strip()
    if not pid or not text:
        return "Usage: !edit <id> <new description of the change>"
    if len(text) > MAX_EDIT_CHARS:
        return f"Refused: keep the description under {MAX_EDIT_CHARS} characters."
    p = _load(ctx, pid)
    if p.status not in EDITABLE_TEXT_STATUSES:
        return f"{p.id} is '{p.status}'; only a proposal that is not yet approved can be edited."
    p.change = text
    p.approval = None
    if p.status in ("awaiting_approval", "triaged"):
        p.tier = None
        p.set_status("triaged", "edited by the owner; triaged again", now=ctx.now())
    ctx.store.save(p)
    _refresh_card(ctx, p)
    return f"{p.id} edited. I'll triage it again and post a fresh card."


def _cmd_topup(ctx: Context, args: str) -> str:
    from .escalation import EscalationError, apply_topup
    parts = args.split()
    if len(parts) != 2:
        return "Usage: !topup <id> <usd>"
    p = _load(ctx, parts[0])
    amount = _parse_usd(parts[1])
    try:
        return apply_topup(p, amount, ctx)
    except EscalationError as exc:
        return f"Refused: {exc}"


def _cmd_package(ctx: Context, args: str) -> str:
    from .escalation import EscalationError, make_package
    p = _load(ctx, args.strip())
    base = Path(ctx.settings.base_dir)
    runs = getattr(ctx.settings, "triumvirate_runs_dir", None)
    if runs is None:
        runs = base.parent / "Triumvirate_runs"
    out = getattr(ctx.settings, "escalations_dir", None)
    if out is None:
        out = base / "escalations"
    try:
        folder = make_package(p, Path(runs), Path(out))
    except EscalationError as exc:
        return f"Refused: {exc}"
    return (f"Escalation package for {p.id} is in {folder}. I never send it anywhere; "
            f"take it to Claude yourself.{_dry_tag(ctx)}")


def _cmd_resume(ctx: Context, args: str) -> str:
    from .escalation import EscalationError, resume
    p = _load(ctx, args.strip())
    if p.status != "escalated":
        return f"{p.id} is '{p.status}'; only an escalated build can be resumed."
    if ctx.limits.in_flight():
        return "Refused: another Evolve job is in flight; resume when it has finished."
    mode = getattr(p, "provider_mode", None)

    def job() -> None:
        try:
            res = resume(p, ctx)
            status = "finished" if getattr(res, "ok", False) else "stopped again"
            ctx.say(f"Resume of {p.id} ({_label(mode)}): {status}.", key=f"resume-done-{p.id}-{getattr(res, 'run_id', '')}")
        except EscalationError as exc:
            ctx.say(f"Resume of {p.id} refused: {exc}")
        except Exception as exc:  # noqa: BLE001 - report, never crash the worker
            log.exception("resume of %s failed", p.id)
            ctx.say(f"Resume of {p.id} failed: {exc}")

    ctx.spawn(job, f"resume-{p.id}")
    return (f"Resuming {p.id} in its original {_label(mode)} mode with the remaining authorized budget."
            f"{_dry_tag(ctx)}")


def _cmd_whatsnew(ctx: Context, args: str) -> str:
    """4.33.0: the same plain-language notes the window shows after an update, for whoever only uses Discord."""
    from . import whatsnew
    try:
        n = max(1, min(5, int(args.strip()))) if args.strip() else 1
    except ValueError:
        return "Give a number of versions, such as !whatsnew 3, or leave it blank for the newest one."
    entries = whatsnew.read(Path(__file__).resolve().parents[1] / "CHANGELOG.md")[:n]
    if not entries:
        return "I do not have a changelog to read here."
    out = []
    for e in entries:
        out.append(f"**{e.version_text}** ({e.date}): {e.title}")
        out += [f"- {p}" for p in e.points[:3]]
    return "\n".join(out)


def _cmd_help(ctx: Context, args: str) -> str:
    return HELP


HANDLERS: dict[str, Callable[[Context, str], str]] = {
    "queue": _cmd_queue, "status": _cmd_status, "why": _cmd_why, "diff": _cmd_diff,
    "approve": lambda c, a: _decide(c, a.strip(), True),
    "reject": lambda c, a: _decide(c, a.strip(), False),
    "evolve": _cmd_evolve, "set": _cmd_set, "restart": _cmd_restart,
    "freeze": _cmd_freeze, "unfreeze": _cmd_unfreeze, "rollback": _cmd_rollback, "deploy": _cmd_deploy,
    "measure": _cmd_measure, "usage": _cmd_usage, "help": _cmd_help,
    "spend": _cmd_usage, "budgets": _cmd_usage,
    "fleet": _cmd_fleet, "changes": _cmd_changes, "problems": _cmd_problems, "today": _cmd_today, "week": _cmd_week, "month": _cmd_month, "backups": _cmd_backups, "backup": _cmd_backup, "note": _cmd_note, "find": _cmd_find, "builds": _cmd_builds, "estop": _cmd_estop,
    "meeting": _cmd_meeting,
    "settings": _cmd_settings, "mode": _cmd_mode, "edit": _cmd_edit,
    "topup": _cmd_topup, "package": _cmd_package, "resume": _cmd_resume,
    "whatsnew": _cmd_whatsnew,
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
    if not refusal and name in OWNER_ONLY_EXTRA and not auth.is_owner(user_id):
        refusal = f"Sorry, only the owner can use !{name}."
    if refusal:
        log.warning("refused !%s from non-owner %s", name, user_id)
        return refusal
    try:
        if not (name == "restart" and args.strip().lower() == ctx.limits.self_name.lower()):      # that starts nothing new, paused or not
            ctx.limits.check_action(name)
        return handler(ctx, args)
    except LimitError as exc:
        return str(exc) if str(exc).startswith("Refused") else f"Refused: {exc}"      # 4.0.0: never "Refused: Refused:"
    except (ValueError, KeyError) as exc:
        return f"Sorry: {exc}"
    except Exception as exc:  # noqa: BLE001
        log.exception("!%s failed", name)
        return f"!{name} failed unexpectedly ({type(exc).__name__}); details are in logs/claudia.log."


_BUTTON_ACTIONS = {"approve": "approve", "deny": "reject", "reject": "reject", "edit": "edit"}


def _button_action(value: bool | str) -> str | None:
    """'approve', 'reject', 'edit' or 'mode:<mode>'; None for anything unknown."""
    if isinstance(value, bool):
        return "approve" if value else "reject"
    raw = str(value or "").strip().lower()
    if raw in _BUTTON_ACTIONS:
        return _BUTTON_ACTIONS[raw]
    from .provider_mode import normalise_mode
    for prefix in ("mode:", "mode_"):
        if raw.startswith(prefix):
            raw = raw[len(prefix):]
            break
    try:
        return "mode:" + normalise_mode(raw)
    except ValueError:
        return None


def handle_button(proposal_id: str, approve: bool | str, user_id: Any, ctx: Context) -> str:
    if auth.is_owner(user_id):
        from . import quiet
        quiet.heard_owner()
    return _handle_button(proposal_id, approve, user_id, ctx)


def _handle_button(proposal_id: str, approve: bool | str, user_id: Any, ctx: Context) -> str:
    """A card control: approve/reject (bool or name), 'edit', or a provider mode from the selector."""
    action = _button_action(approve)
    if action is None:
        return "Sorry: that card control is not recognised."
    auth_name = "mode" if action.startswith("mode:") else action
    refusal = auth.authorize(user_id, auth_name)
    if not refusal and auth_name in ("mode", "edit") and not auth.is_owner(user_id):
        refusal = "Only the owner can do that."
    if refusal:
        log.warning("refused %s button on %s from %s", auth_name, proposal_id, user_id)
        return f"owner only. {refusal}"
    try:
        ctx.limits.check_action(auth_name)
        if action == "edit":
            p = _load(ctx, proposal_id)
            return (f"To edit {p.id}, send in #claudia: !edit {p.id} <new description of the change>. "
                    "It will be triaged again.")
        if action.startswith("mode:"):
            return _set_mode(ctx, proposal_id, action[len("mode:"):])
        return _decide(ctx, proposal_id, action == "approve")
    except LimitError as exc:
        return f"Refused: {exc}"
    except ValueError as exc:
        return f"Sorry: {exc}"
    except Exception as exc:  # noqa: BLE001
        log.exception("button %s on %s failed", action, proposal_id)
        return f"That didn't work ({type(exc).__name__}); details are in logs/claudia.log."


_ = utcnow  # re-exported helper used by callers that build proposals
