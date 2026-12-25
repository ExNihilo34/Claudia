"""Command-line interface.

    python -m triumvirate                      start a planning conversation (same as 'chat')
    python -m triumvirate chat --attach PATH   attach files/folders at the start (repeatable)
    python -m triumvirate upgrade PATH         improve an existing agent (attaches it)
    python -m triumvirate build --spec FILE    build from a saved specification
    python -m triumvirate resume RUN_ID        continue a run after an escalation or interruption
    python -m triumvirate status [RUN_ID]      list runs / show one run
    python -m triumvirate usage                weekly spend per model against your limits
    python -m triumvirate estimate --spec FILE cost estimate for a saved specification
    python -m triumvirate backtest AGENT_DIR   re-check a released agent against its baseline
    python -m triumvirate improve [report|auto|rollback|lessons]
    python -m triumvirate doctor [--ping]      check your setup
    python -m triumvirate ui                   open the builder in the Claudia window (4.0.0)
Add --mock to any command to run offline with simulated models (free).
build and resume accept --provider-mode anthropic_only|tri_provider (flag > spec metadata > config > anthropic_only);
a resumed run keeps the mode it was started with.
"""

from __future__ import annotations

import argparse
import json
import platform
import sys
from datetime import datetime
from pathlib import Path

from triumvirate import __version__
from triumvirate.acknowledgement import require_acknowledgement
from triumvirate.attachments import AttachmentError, AttachmentSet
from triumvirate.config import Config, ConfigError, load_config
from triumvirate.council import Council
from triumvirate.estimate import estimate_build
from triumvirate.ledger import Ledger
from triumvirate.pipeline import Pipeline, RunState, new_run_id
from triumvirate.pricing import PriceBook, usd
from triumvirate.report import blocking_reasons, estimate_report, run_cost_report, weekly_table
from triumvirate.runtime import SetupError, make_router, usage_tracker
from triumvirate.spec import AgentSpec, SpecError
from triumvirate.ui import ConsoleUI, UserStop
from triumvirate.usage import Budget

PROVIDER_MODE_CHOICES = ("anthropic_only", "tri_provider")
DEFAULT_PROVIDER_MODE = "anthropic_only"


def _parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="triumvirate", description="Build tested AI agents with Claude, Gemini and ChatGPT.")
    p.add_argument("--version", action="version", version=f"Triumvirate {__version__}")
    p.add_argument("--mock", action="store_true", help="use simulated models (offline, no cost)")
    p.add_argument("--config", type=Path, default=None, help="path to triumvirate.toml")
    sub = p.add_subparsers(dest="command")
    c = sub.add_parser("chat", help="planning conversation, then build")
    c.add_argument("--attach", action="append", default=[], metavar="PATH",
                   help="file or folder to attach (repeatable): existing agent, documents, data")
    c.add_argument("--note", default="", help="what the attached files are, in your words")
    u = sub.add_parser("upgrade", help="build an improved version of an existing agent")
    u.add_argument("path", help="the existing agent's folder (or script)")
    u.add_argument("--attach", action="append", default=[], metavar="PATH")
    b = sub.add_parser("build", help="build from a saved specification")
    b.add_argument("--spec", type=Path, required=True)
    b.add_argument("--yes", action="store_true", help="skip the confirmation prompt")
    b.add_argument("--cap", type=float, default=None, metavar="USD",
                   help="run cap in USD for this build only (default: [budget] max_usd_per_run)")
    b.add_argument("--provider-mode", dest="provider_mode", choices=PROVIDER_MODE_CHOICES, default=None,
                   help="anthropic_only or tri_provider (beats the spec's metadata and the config)")
    r = sub.add_parser("resume", help="continue an escalated or interrupted run")
    r.add_argument("run_id")
    r.add_argument("--note", default="", help="guidance for the models (added to every prompt)")
    r.add_argument("--cap", type=float, default=None, metavar="USD",
                   help="raise (or set) the run cap in USD for the resumed run")
    r.add_argument("--provider-mode", dest="provider_mode", choices=PROVIDER_MODE_CHOICES, default=None,
                   help="must match the mode the run was started with (a run never changes mode)")
    s = sub.add_parser("status", help="list runs or show one")
    s.add_argument("run_id", nargs="?")
    sub.add_parser("usage", help="weekly spend per model")
    e = sub.add_parser("estimate", help="cost estimate for a saved specification")
    e.add_argument("--spec", type=Path, required=True)
    bt = sub.add_parser("backtest", help="re-check a released agent")
    bt.add_argument("agent_dir", type=Path)
    im = sub.add_parser("improve", help="self-improvement")
    im.add_argument("action", nargs="?", default="report", choices=["report", "auto", "rollback", "lessons"])
    d = sub.add_parser("doctor", help="check your setup")
    d.add_argument("--ping", action="store_true", help="make one tiny call to each provider (costs < $0.001)")
    w = sub.add_parser("ui", help="open the builder in the Claudia window")
    # 4.0.0: the browser page is gone; these two are still accepted so older shortcuts keep working.
    w.add_argument("--port", type=int, default=0, help=argparse.SUPPRESS)
    w.add_argument("--no-browser", action="store_true", help=argparse.SUPPRESS)
    return p


def main(argv: list[str] | None = None) -> int:
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[attr-defined]
    except (AttributeError, ValueError):
        pass
    args = _parser().parse_args(argv)
    ui = ConsoleUI()
    try:
        cfg = load_config(args.config)
    except ConfigError as exc:
        ui.say(f"Configuration problem:\n{exc}")
        return 2
    for w in cfg.warnings:
        ui.say(f"Warning: {w}")
    command = args.command or "chat"
    try:
        if command == "chat":  # also the default when no command is given
            return cmd_chat(cfg, args, ui, attach=getattr(args, "attach", []) or [],
                            note=getattr(args, "note", "") or "")
        if command == "upgrade":
            return cmd_chat(cfg, args, ui, attach=[args.path] + args.attach,
                            note="The first attachment is my existing agent; build an improved version of it.")
        if command == "build":
            return cmd_build(cfg, args, ui)
        if command == "resume":
            return cmd_resume(cfg, args, ui)
        if command == "status":
            return cmd_status(cfg, args, ui)
        if command == "usage":
            return cmd_usage(cfg, args, ui)
        if command == "estimate":
            return cmd_estimate(cfg, args, ui)
        if command == "backtest":
            from triumvirate.backtest import backtest_agent

            ok, text = backtest_agent(args.agent_dir, cfg)
            ui.say(text)
            return 0 if ok else 1
        if command == "improve":
            return cmd_improve(cfg, args, ui)
        if command == "doctor":
            return cmd_doctor(cfg, args, ui)
        if command == "ui":
            return cmd_ui(args, ui)
    except SetupError as exc:
        ui.say(str(exc))
        return 2
    except KeyboardInterrupt:
        ui.say("\nInterrupted. Progress is saved; use 'python -m triumvirate status' to find the run id and "
               "'python -m triumvirate resume <run id>' (add --mock for a simulated run) to continue.")
        return 130
    return 0


def cmd_ui(args, ui: ConsoleUI) -> int:
    """Open the builder page of the native Claudia window (the browser interface was retired in 4.0.0)."""
    try:
        from claudia_desktop.__main__ import main as desktop_main
    except ImportError as exc:
        ui.say(f"The Claudia window is not available here ({exc}).\nPlan in this console instead: "
               "python -m triumvirate chat")
        return 2
    argv = ["--page", "builder"]
    if args.mock:
        argv.append("--mock")
    if args.config:
        argv += ["--builder-config", str(args.config)]
    return desktop_main(argv)


# ---------------------------------------------------------------------- chat / build
def _load_attachments(cfg: Config, paths: list[str], ui: ConsoleUI, note: str = "") -> AttachmentSet:
    atts = AttachmentSet(max_file_bytes=int(cfg.get("attachments", "max_file_bytes", 1_500_000)),
                         max_files=int(cfg.get("attachments", "max_files", 400)))
    atts.note = note
    for p in paths:
        try:
            a = atts.add(p)
            ui.say(f"Attached: {a.source} ({len(a.files)} files){' - existing agent' if a.is_agent else ''}")
            if a.skipped_secrets:
                ui.say(f"  Skipped secret files (never read): {', '.join(a.skipped_secrets[:6])}")
        except AttachmentError as exc:
            ui.say(f"Could not attach {p}: {exc}")
    if atts:
        ui.say("Note: attached file contents (keys in common formats redacted) are sent to Anthropic, Google and OpenAI.")
    return atts


def cmd_chat(cfg: Config, args, ui: ConsoleUI, *, attach: list[str], note: str = "") -> int:
    run_id = new_run_id("session")
    run_dir = cfg.runs_dir / run_id
    conv_budget = Budget(float(cfg.get("budget", "max_usd_per_conversation", 1.5)), "conversation")
    router = make_router(cfg, mock=args.mock, run_dir=run_dir, run_id=run_id, budget=conv_budget, use_cache=False)
    if args.mock:
        ui.say("MOCK MODE: simulated models, no API calls, no charges. The simulation always plans and builds the "
               "same small WordCount agent, whatever you type; it is a rehearsal of the screens, not of the models.\n")
    atts = _load_attachments(cfg, attach, ui, note)
    council = Council(router, ui, attachments=atts, budget=conv_budget, specs_dir=cfg.runs_dir / "specs",
                      checkpoint_dir=run_dir,
                      preflight=lambda est, spec: _preflight(cfg, est, router.usage, ui,
                                                             conversation_usd=conv_budget.spent, mock=args.mock,
                                                             tier=int(spec.side_effect_tier)))
    result = council.run()
    if not result.spec:
        ui.say(f"\nNo agent was built. Conversation cost: {usd(result.conversation_usd)}")
        return 0
    if not result.approved:
        ui.say(f"\nNot building. The specification is saved; build it later with:\n"
               f"  python -m triumvirate {_mock_flag(args.mock)}build --spec \"{result.spec_path}\"\n"
               f"Conversation cost: {usd(result.conversation_usd)}")
        return 0
    return _start_build(cfg, router, ui, run_dir, run_id, result.spec, atts, result.conversation_usd,
                        estimate=result.estimate)


def _mock_flag(mock: bool) -> str:
    return "--mock " if mock else ""


def _run_cap(cfg: Config, override: float | None = None) -> float:
    """The run cap: the --cap value for this build when given, else [budget] max_usd_per_run."""
    cap = float(cfg.get("budget", "max_usd_per_run", 15.0))
    if override is not None and override > 0:
        cap = float(override)
    return cap


# ---------------------------------------------------------------------- provider modes
def _norm_mode(value) -> str | None:
    """Canonical provider mode, None for no value. Raises ValueError for an unknown mode."""
    if value is None:
        return None
    text = str(value).strip().lower().lstrip("-").replace("-", "_")
    if not text:
        return None
    if text not in PROVIDER_MODE_CHOICES:
        raise ValueError(f"unknown provider mode {value!r}; use anthropic_only or tri_provider")
    return text


def _config_mode(cfg: Config) -> str | None:
    """[evolve].provider_mode, else [provider].mode / provider_mode, from the active settings."""
    for section, key in (("evolve", "provider_mode"), ("provider", "mode"), ("provider", "provider_mode")):
        value = cfg.get(section, key, None)
        if value is not None and str(value).strip():
            return _norm_mode(value)
    return None


def _spec_file_mode(path: Path) -> str | None:
    """metadata.provider_mode from a saved spec file (top level or inside a wrapped 'spec')."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    for holder in (data, data.get("spec") if isinstance(data.get("spec"), dict) else None):
        if not isinstance(holder, dict):
            continue
        meta = holder.get("metadata")
        if isinstance(meta, dict) and meta.get("provider_mode") is not None:
            mode = _norm_mode(meta.get("provider_mode"))
            if mode is not None:
                return mode
    return None


def _resolve_mode(cfg: Config, cli_value, spec_value) -> str:
    """Precedence: --provider-mode, then spec metadata, then config, then anthropic_only."""
    for candidate in (cli_value, spec_value):
        mode = _norm_mode(candidate)
        if mode is not None:
            return mode
    configured = _config_mode(cfg)
    if configured is not None:
        return configured
    return DEFAULT_PROVIDER_MODE


def _apply_mode(cfg: Config, mode: str) -> Config:
    """Route every stage and council step through the mode's profile. Never switches modes silently."""
    from triumvirate import config as tconfig

    apply = getattr(tconfig, "apply_provider_mode", None)
    if apply is None:
        if mode == "tri_provider":
            return cfg
        raise SetupError(f"This builder cannot route a {mode} build (provider profiles are not supported); "
                         "nothing was started.")
    try:
        return apply(cfg, mode)
    except ConfigError as exc:
        raise SetupError(f"Provider mode {mode} cannot be used: {exc}") from exc


def _stored_mode(state: RunState) -> str | None:
    """The mode a run was started with (state field, else the spec metadata kept in state.json)."""
    value = getattr(state, "provider_mode", None)
    if value is not None and str(value).strip():
        return _norm_mode(value)
    spec = state.spec if isinstance(state.spec, dict) else {}
    meta = spec.get("metadata")
    if isinstance(meta, dict):
        return _norm_mode(meta.get("provider_mode"))
    return None


def _record_mode(state: RunState, mode: str) -> None:
    """Keep the mode in the run's state.json so status, reports and resume see it."""
    if not isinstance(state.spec, dict):
        state.spec = {}
    meta = state.spec.get("metadata")
    meta = dict(meta) if isinstance(meta, dict) else {}
    meta["provider_mode"] = mode
    state.spec["metadata"] = meta
    try:
        state.provider_mode = mode
    except AttributeError:  # pragma: no cover - a RunState without the field
        pass


def _start_build(cfg: Config, router, ui: ConsoleUI, run_dir: Path, run_id: str, spec: AgentSpec,
                 atts: AttachmentSet | None, already_spent: float, *, estimate=None,
                 run_cap: float | None = None, provider_mode: str = "") -> int:
    run_cap = _run_cap(cfg, run_cap)
    budget = Budget(run_cap, "run")
    budget.spent = already_spent
    router.budget = budget
    router.cache_dir = run_dir / "cache"
    if estimate is None:
        estimate = estimate_build(spec, cfg, router.prices)
    state = RunState(run_id=run_id, spec=spec.to_dict(), approved_at=datetime.now().isoformat(timespec="seconds"),
                     upgrade=bool(atts and atts.base), base_source=str(atts.base.source) if atts and atts.base else "",
                     attachments=atts.to_state() if atts else {}, mock=bool(router.mock), run_cap=run_cap,
                     estimate={"expected": round(estimate.expected_usd, 4), "low": round(estimate.low_usd, 4),
                               "high": round(estimate.high_usd, 4), "conversation": round(already_spent, 4)})
    if provider_mode:
        _record_mode(state, provider_mode)
    run_dir.mkdir(parents=True, exist_ok=True)
    pipe = Pipeline(cfg, router, ui, run_dir, state, attachments=atts)
    pipe.save()
    ui.data("run", {"run_id": run_id, "run_dir": str(run_dir), "name": spec.name, "version": spec.version,
                    "run_cap": run_cap, "estimate": state.estimate, "mock": bool(router.mock),
                    "provider_mode": provider_mode})
    if provider_mode:
        ui.say(f"Provider mode: {provider_mode}.")
    ui.say(f"\nBuilding {spec.name} (run {run_id}). A real build usually takes 10-40 minutes; progress is saved "
           "after every stage.")
    try:
        ok = pipe.run()
    except (KeyboardInterrupt, UserStop):
        pipe.state.status = "interrupted"
        pipe.save()
        ui.say(f"\nInterrupted. Progress is saved. To continue later:\n"
               f"  python -m triumvirate {_mock_flag(router.mock)}resume {run_id}")
        return 130
    return 0 if ok else 1


def _preflight(cfg: Config, est, tracker, ui: ConsoleUI, *, conversation_usd: float = 0.0,
               yes: bool = False, mock: bool = False, tier: int = 0, run_budget: float | None = None) -> bool:
    """The pre-build gate: refuse when a needed model is already over its weekly limit or the run cap is
    below the expected cost; show the one-time notice before the first paid build (a typed "yes");
    otherwise ask (twice above the confirmation threshold)."""
    run_budget = _run_cap(cfg, run_budget)
    reasons = blocking_reasons(est, run_budget=run_budget, tracker=tracker, conversation_usd=conversation_usd)
    if reasons:
        ui.say("\nNOT STARTING THIS BUILD:\n" + "\n".join(f"- {r}" for r in reasons))
        return False
    if not require_acknowledgement(cfg.memory_dir, ui, mock=mock, tier=tier, run_cap=run_budget,
                                   weekly_total=sum(cfg.weekly_limits.values()), interactive=not yes):
        return False
    if yes:
        return True
    if not ui.confirm("\nBegin building this agent?"):
        return False
    threshold = float(cfg.get("budget", "confirm_if_estimate_over", 5.0))
    if est.expected_usd > threshold:
        return ui.confirm(f"The estimate ({usd(est.expected_usd)}) is above your {usd(threshold)} confirmation "
                          "threshold. Build anyway?")
    return True


def _read_spec_file(path: Path) -> tuple[AgentSpec, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    att_state = {}
    if isinstance(data, dict) and "spec" in data and isinstance(data["spec"], dict):
        att_state = data.get("attachments") or {}
        data = data["spec"]
    spec = AgentSpec.from_dict(data)
    spec.apply_safety_requirements()
    return spec, att_state


def cmd_build(cfg: Config, args, ui: ConsoleUI) -> int:
    try:
        spec, att_state = _read_spec_file(args.spec)
    except (OSError, json.JSONDecodeError, SpecError) as exc:
        ui.say(f"Could not read the specification: {exc}")
        return 2
    atts = AttachmentSet.from_state(att_state) if att_state else None
    try:
        mode = _resolve_mode(cfg, getattr(args, "provider_mode", None), _spec_file_mode(args.spec))
    except ValueError as exc:
        ui.say(f"Provider mode problem: {exc}")
        return 2
    cfg = _apply_mode(cfg, mode)
    run_id = new_run_id(spec.package)
    run_dir = cfg.runs_dir / run_id
    router = make_router(cfg, mock=args.mock, run_dir=run_dir, run_id=run_id)
    if args.mock:
        ui.say("MOCK MODE: simulated models, no API calls, no charges. The simulation always builds the same small "
               "WordCount agent, whatever the specification says.\n")
    ui.say(spec.render_description())
    est = estimate_build(spec, cfg, router.prices)
    run_cap = _run_cap(cfg, getattr(args, "cap", None))
    if getattr(args, "cap", None):
        ui.say(f"Run cap for this build: {usd(run_cap)} (--cap).")
    ui.say("\n" + estimate_report(est, conversation_usd=0.0, run_budget=run_cap, tracker=router.usage, cfg=cfg))
    from triumvirate.council import estimate_payload

    ui.data("spec", {"spec": spec.to_dict(), "added": [], "path": str(args.spec), "upgrade_of": ""})
    ui.data("estimate", estimate_payload(est, conversation_usd=0.0, run_budget=run_cap, tracker=router.usage))
    if not _preflight(cfg, est, router.usage, ui, yes=args.yes, mock=args.mock, tier=int(spec.side_effect_tier),
                      run_budget=run_cap):
        return 0
    return _start_build(cfg, router, ui, run_dir, run_id, spec, atts, 0.0, estimate=est, run_cap=run_cap,
                        provider_mode=mode)


def cmd_resume(cfg: Config, args, ui: ConsoleUI) -> int:
    run_dir = cfg.runs_dir / args.run_id
    state_file = run_dir / "state.json"
    if not state_file.exists():
        ui.say(f"No run named {args.run_id}. See: python -m triumvirate status")
        return 2
    state = RunState.load(state_file)
    if state.status == "done":
        ui.say(f"Run {args.run_id} is already finished: {state.release_dir}")
        return 0
    ledger = Ledger(run_dir)
    was_mock = bool(state.mock) or (bool(ledger.calls()) and all(c.mock for c in ledger.calls()))
    if was_mock and not args.mock:
        ui.say(f"Run {state.run_id} was a simulation (mock mode). It stays a simulation: resume it with\n"
               f"  python -m triumvirate --mock resume {state.run_id}\n"
               "No paid model was called.")
        return 2
    if args.mock and not was_mock and ledger.calls():
        ui.say(f"Run {state.run_id} used the real models; it cannot be continued in mock mode. "
               f"Resume it without --mock.")
        return 2
    try:
        stored_mode = _stored_mode(state)
        requested_mode = _norm_mode(getattr(args, "provider_mode", None))
    except ValueError as exc:
        ui.say(f"Provider mode problem: {exc}")
        return 2
    if stored_mode and requested_mode and requested_mode != stored_mode:
        ui.say(f"Run {state.run_id} was started in {stored_mode} mode and keeps that mode; it cannot be resumed "
               f"with --provider-mode {requested_mode}. Nothing was started.")
        return 2
    mode = stored_mode or requested_mode or ""
    if mode:
        cfg = _apply_mode(cfg, mode)
        _record_mode(state, mode)
        ui.say(f"Provider mode: {mode}" + (" (kept from the original run)." if stored_mode else "."))
    cap_arg = getattr(args, "cap", None)
    if cap_arg is not None and cap_arg > 0:
        state.run_cap = float(cap_arg)
        ui.say(f"Run cap for {state.run_id} is now {usd(state.run_cap)} (--cap).")
    run_cap = float(state.run_cap) if state.run_cap and state.run_cap > 0 else _run_cap(cfg)
    budget = Budget(run_cap, "run")
    budget.spent = ledger.total_cost()
    if budget.spent >= run_cap:
        ui.say(f"Run {state.run_id} has already spent {usd(budget.spent)} of its {usd(run_cap)} cap. Resume it with a "
               f"higher cap, for example:\n  python -m triumvirate {_mock_flag(args.mock)}resume {state.run_id} "
               f"--cap {run_cap + 2:.0f}")
        return 2
    router = make_router(cfg, mock=args.mock, run_dir=run_dir, run_id=state.run_id, budget=budget)
    router.human_note = args.note
    if not args.note and state.status == "escalated" and state.escalation.get("forget_cache"):
        router.forget(state.escalation.get("forget_cache"))   # do not replay the answer that failed
    atts = AttachmentSet.from_state(state.attachments) if state.attachments else None
    if atts is not None and atts.dropped:
        ui.say("Attachments that could not be found any more (they are skipped): " + ", ".join(atts.dropped))
    if args.note:
        state.history.append({"stage": state.stage, "human_note": args.note,
                              "time": datetime.now().isoformat(timespec="seconds")})
    ui.say(f"Resuming {state.run_id} at stage '{state.stage}' (spent so far {usd(budget.spent)})."
           + (" MOCK MODE." if args.mock else ""))
    ui.data("run", {"run_id": state.run_id, "run_dir": str(run_dir), "name": state.spec.get("name"),
                    "version": state.spec.get("version"), "run_cap": run_cap, "estimate": state.estimate,
                    "mock": bool(args.mock), "resumed_at": state.stage, "spent": round(budget.spent, 4),
                    "provider_mode": mode})
    pipe = Pipeline(cfg, router, ui, run_dir, state, attachments=atts)
    try:
        ok = pipe.run()
    except (KeyboardInterrupt, UserStop):
        pipe.state.status = "interrupted"
        pipe.save()
        ui.say(f"\nInterrupted. Progress is saved. To continue later:\n"
               f"  python -m triumvirate {_mock_flag(args.mock)}resume {state.run_id}")
        return 130
    return 0 if ok else 1


# ---------------------------------------------------------------------- reporting
def cmd_status(cfg: Config, args, ui: ConsoleUI) -> int:
    runs = sorted((p for p in cfg.runs_dir.glob("*/state.json")), reverse=True) if cfg.runs_dir.exists() else []
    if args.run_id:
        f = cfg.runs_dir / args.run_id / "state.json"
        if not f.exists():
            ui.say("No such run.")
            return 2
        st = RunState.load(f)
        ledger = Ledger(f.parent)
        ui.say(f"Run {st.run_id}: {st.spec.get('name')} v{st.spec.get('version')} - {st.status} at stage {st.stage}")
        if st.escalation and st.status == "escalated":
            ui.say(f"Escalation: {st.escalation.get('reason')}\nRecommended: {st.escalation.get('recommendation')}")
        if st.release_dir:
            ui.say(f"Released to: {st.release_dir}\nGuide: {st.guide_path}")
        ui.say("\n" + run_cost_report(ledger.calls(), PriceBook(cfg.pricing), usage_tracker(cfg, mock=args.mock), cfg,
                                      title="COST OF THIS RUN (USD)", events=ledger.events()))
        return 0
    if not runs:
        ui.say("No builds yet. Start one with: python -m triumvirate")
        return 0
    ui.say(f"{'RUN':34} {'AGENT':24} {'STATUS':11} {'STAGE':13} COST")
    for f in runs[:30]:
        st = RunState.load(f)
        cost = Ledger(f.parent).total_cost()
        ui.say(f"{st.run_id:34} {str(st.spec.get('name'))[:24]:24} {st.status:11} {st.stage:13} {usd(cost)}")
    return 0


def cmd_usage(cfg: Config, args, ui: ConsoleUI) -> int:
    tracker = usage_tracker(cfg, mock=args.mock)
    ui.say(weekly_table(tracker, cfg))
    allrec = tracker.records()
    if allrec:
        total = sum(r.cost_usd for r in allrec)
        by_run: dict[str, float] = {}
        for r in allrec:
            by_run[r.run_id] = by_run.get(r.run_id, 0.0) + r.cost_usd
        ui.say(f"\nAll-time spend through Triumvirate: {usd(total)} across {len(by_run)} session(s).")
        ui.say("Most recent sessions: " + ", ".join(f"{k} {usd(v)}" for k, v in list(by_run.items())[-5:]))
    ui.say("\nVendor dashboards (actual billing): console.anthropic.com/usage, platform.openai.com/usage, "
           "aistudio.google.com (Usage & Billing).")
    return 0


def cmd_estimate(cfg: Config, args, ui: ConsoleUI) -> int:
    try:
        spec, _ = _read_spec_file(args.spec)
    except (OSError, json.JSONDecodeError, SpecError) as exc:
        ui.say(f"Could not read the specification: {exc}")
        return 2
    est = estimate_build(spec, cfg, PriceBook(cfg.pricing))
    ui.say(estimate_report(est, conversation_usd=0.0, run_budget=float(cfg.get("budget", "max_usd_per_run", 15)),
                           tracker=usage_tracker(cfg, mock=args.mock), cfg=cfg))
    return 0


def cmd_improve(cfg: Config, args, ui: ConsoleUI) -> int:
    from triumvirate.improve import Overrides, RoutingStats, improve_auto
    from triumvirate.lessons import LessonStore

    if args.action == "report":
        stats = RoutingStats(cfg.memory_dir / "routing_stats.json")
        data = stats.load()
        ui.say(f"Builds recorded: {len(data.get('runs', []))}")
        for role, models in data.get("by_role", {}).items():
            for model, s in models.items():
                rate = f"{s['successes']}/{s['runs']} released"
                extra = f", first-pass {s['first_pass']}/{s['runs']}" if role == "builder" else ""
                ui.say(f"  {role:15} {model:20} {rate}{extra}, rounds {s['rounds']}, cost {usd(s['cost'])}")
        ui.say("\nSuggestions:\n" + "\n".join(f"- {x}" for x in stats.suggestions()))
        ov = Overrides(cfg.memory_dir / "overrides.json").load()
        ui.say("\nAdopted variants: " + (", ".join(ov["active"]) or "none"))
        ui.say(f"Lessons learned: {len(LessonStore(cfg.memory_dir / 'lessons.json').load())} "
               "(see: python -m triumvirate improve lessons)")
        return 0
    if args.action == "lessons":
        items = LessonStore(cfg.memory_dir / "lessons.json").load()
        ui.say("\n".join(f"[{x.get('count', 1)}x] {x['text']}" for x in items) or "No lessons yet.")
        return 0
    if args.action == "rollback":
        removed = Overrides(cfg.memory_dir / "overrides.json").rollback()
        ui.say(f"Rolled back: {removed}" if removed else "Nothing to roll back.")
        return 0
    from triumvirate.improve import benchmark_specs

    n_specs = len(benchmark_specs(cfg.app_root))
    n_variants = len(cfg.get("self_improvement", "candidates", []) or []) + 1
    if not args.mock:
        from triumvirate.acknowledgement import is_acknowledged
        from triumvirate.calibration import Calibration

        if not is_acknowledged(cfg.memory_dir):
            ui.say("Before any paid build Triumvirate shows a one-time notice that needs a typed \"yes\". Run one "
                   "build first (run_pilot.bat), accept it there, then come back to improve auto.")
            return 2
        real_builds = len(Calibration(cfg.memory_dir / "calibration.json").load())
        if real_builds < 3:
            ui.say(f"The advisory council asked that improve auto not run before three real builds exist "
                   f"(so far: {real_builds}). It spends real money on benchmark builds; the lessons it learns "
                   "are only as good as the ledger behind them.")
            if not ui.confirm("Run it anyway?"):
                return 0
        prices = PriceBook(cfg.pricing)
        per = 0.0
        for sf in benchmark_specs(cfg.app_root):
            spec, _ = _read_spec_file(sf)
            per += estimate_build(spec, cfg, prices).expected_usd
        ceiling = float(cfg.get("budget", "max_usd_per_improve", 20.0))
        ui.say(f"This runs {n_specs} benchmark build(s) x {n_variants} setup(s); expected cost about "
               f"{usd(per * n_variants)} (uncalibrated model figure). Hard ceiling for the whole session: "
               f"{usd(ceiling)} ([budget] max_usd_per_improve); each build also keeps the "
               f"{usd(float(cfg.get('budget', 'max_usd_per_run', 15.0)))} run cap.")
        if not ui.confirm("Run the self-improvement benchmark now?"):
            return 0
    ui.say(improve_auto(cfg, args.config, mock=args.mock, ui=ui))
    return 0


def cmd_doctor(cfg: Config, args, ui: ConsoleUI) -> int:
    import importlib.util
    import os

    from triumvirate.envfile import PROVIDER_KEYS, load_env_file

    problems = 0
    ui.say(f"Triumvirate {__version__} on Python {platform.python_version()} ({platform.system()} {platform.release()})")
    if sys.version_info < (3, 11):
        ui.say("  PROBLEM: Python 3.11 or newer is required.")
        problems += 1
    for mod, pkg in [("anthropic", "anthropic"), ("openai", "openai"), ("google.genai", "google-genai"),
                     ("pytest", "pytest"), ("pypdf", "pypdf (optional, for PDF attachments)")]:
        found = importlib.util.find_spec(mod.split(".")[0]) is not None and (
            mod != "google.genai" or importlib.util.find_spec("google.genai") is not None)
        ui.say(f"  {'ok     ' if found else 'MISSING'} {pkg}")
        if not found and "optional" not in pkg:
            problems += 1
    env_file = cfg.app_root / ".env"
    load_env_file(env_file)
    ui.say(f"  .env file: {'found' if env_file.exists() else 'NOT FOUND - copy .env.example to .env'} ({env_file})")
    from triumvirate.providers.claude_code_provider import find_executable
    from triumvirate.runtime import claude_code_settings

    cc = claude_code_settings(cfg)
    if cc["enabled"]:
        exe = find_executable(cc["executable"] or None)
        ui.say(f"  {'ok     ' if exe else 'MISSING'} Claude Code (Claude plan) for the Anthropic roles: "
               f"{exe or 'claude program not found - install Claude Code and sign in with /login'}")
        problems += 0 if exe else 1
    else:
        ui.say("  -       Claude Code (Claude plan): off - Anthropic roles use ANTHROPIC_API_KEY "
               "([claude_code] enabled = true switches it on)")
    for _provider, names in PROVIDER_KEYS.items():
        present = any(os.environ.get(n) for n in names)
        if _provider == "anthropic" and cc["enabled"] and not args.mock:
            ui.say(f"  -       {names[0]} (not needed: Claude Code is on)")
            continue
        if args.mock and not present:
            ui.say(f"  -       {names[0]} (not needed in mock mode)")
            continue
        ui.say(f"  {'ok     ' if present else 'MISSING'} {names[0]}")
        problems += 0 if present else 1
    for label, path in [("agents folder", cfg.output_root), ("guides folder", cfg.guides_dir),
                        ("runs folder", cfg.runs_dir), ("memory folder", cfg.memory_dir)]:
        try:
            path.mkdir(parents=True, exist_ok=True)
            probe = path / ".write_test"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            ui.say(f"  ok      {label}: {path}")
        except OSError as exc:
            ui.say(f"  PROBLEM {label}: {path} ({exc})")
            problems += 1
    ui.say("\nModel assignments:")
    for role in ("builder", "reviewer", "remediator", "debugger", "acceptance_author", "final_reviewer"):
        rc = cfg.role(role)
        esc = f" -> {rc.escalation_model}" if rc.escalation_model else ""
        ui.say(f"  {role:18} {rc.provider:9} {rc.model}{esc}")
    runs_ok = cfg.app_root.resolve() not in cfg.runs_dir.resolve().parents and cfg.runs_dir.resolve() != cfg.app_root.resolve()
    ui.say(f"  {'ok     ' if runs_ok else 'PROBLEM'} run folders are kept outside the Triumvirate folder "
           f"({cfg.runs_dir})" + ("" if runs_ok else " - set [paths] runs_dir to a folder outside it"))
    problems += 0 if runs_ok else 1
    if args.ping and problems == 0:
        ui.say("\nPinging every configured model with a tiny request (each role's own settings)...")
        run_dir = cfg.runs_dir / f"doctor-{datetime.now():%Y%m%d-%H%M%S}"
        router = make_router(cfg, mock=args.mock, run_dir=run_dir, run_id=run_dir.name, use_cache=False)
        total = 0.0
        for model, role, escalate, cap in _ping_plan(cfg):
            try:
                c = router.call(role, "ping", stage="doctor", max_output_tokens=cap, escalate=escalate, role_name=role)
                total += c.cost_usd
                text = c.text.strip()
                status = "ok     " if "OK" in text.upper() and not c.truncated else "ODD    "
                detail = "" if status.startswith("ok") else (
                    f" (reply: {text[:40]!r}{', cut off' if c.truncated else ''}; this role's cap is {cap} tokens"
                    f" - if the text is empty or cut off, raise [roles.{role}] max_output_tokens or lower its effort)")
                u = c.usage
                ui.say(f"  {status} {model:20} as {role:18} in {u.input_tokens + u.cached_input_tokens:>5} "
                       f"out {u.output_tokens:>5} tokens  {usd(c.cost_usd)}{detail}")
            except UserStop:
                raise
            except Exception as exc:  # noqa: BLE001 - report any provider failure plainly
                from triumvirate.providers.base import classify_provider_error

                kind, advice = classify_provider_error(str(exc))
                ui.say(f"  FAILED {model:20} as {role:18} [{kind}] {str(exc)[:300]}\n           -> {advice}")
                problems += 1
        ui.say(f"  Ping cost: {usd(total)}" + (" (mock)" if args.mock else ""))
    elif args.ping:
        ui.say("\n(Skipping the ping until the problems above are fixed.)")
    ui.say("\n" + ("Everything looks ready." if problems == 0 else f"{problems} problem(s) found - fix them above."))
    return 0 if problems == 0 else 1


def _ping_plan(cfg: Config) -> list[tuple[str, str, bool, int]]:
    """One (model, role, escalate, cap) entry per distinct model in use: every model gets exactly one ping
    with a real role's settings (effort, provider) and that role's own output cap. The role chosen is the one
    with the SMALLEST cap for that model, so a cap too small for the role's thinking shows up here (empty
    visible text or a cut-off answer) for a fraction of a cent, before any paid build (council, Round 2 G3)."""
    seen: dict[str, tuple[str, str, bool, int]] = {}
    for name, rc in cfg.roles.items():
        cap = int(rc.max_output_tokens)
        if rc.model not in seen or cap < seen[rc.model][3]:
            seen[rc.model] = (rc.model, name, False, cap)
        if rc.escalation_model and (rc.escalation_model not in seen or cap < seen[rc.escalation_model][3]):
            seen[rc.escalation_model] = (rc.escalation_model, name, True, cap)
    return [seen[m] for m in cfg.models_in_use() if m in seen]


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
