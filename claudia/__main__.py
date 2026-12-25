"""Command line for Claudia: python -m claudia <command>."""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from claudia import __version__
from claudia.config import ConfigError, load_env, load_settings

log = logging.getLogger("claudia")


def _setup_logging(logs_dir: Path) -> None:
    root = logging.getLogger()
    if root.handlers:
        return
    root.setLevel(logging.INFO)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")
    console = logging.StreamHandler()
    console.setFormatter(fmt)
    root.addHandler(console)
    try:
        logs_dir.mkdir(parents=True, exist_ok=True)
        fh = logging.FileHandler(logs_dir / "claudia.log", encoding="utf-8")
        fh.setFormatter(fmt)
        root.addHandler(fh)
    except OSError:
        root.warning("Could not open logs/claudia.log; logging to the console only.")


def _positive_float(text: str) -> float:
    try:
        value = float(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"'{text}' is not a number") from exc
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError("must be a finite number above zero")
    return value


def _non_negative_float(text: str) -> float:
    """Caps accept zero (a zero cap refuses any spend); negative or non-finite values are refused."""
    try:
        value = float(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(f"'{text}' is not a number") from exc
    if not math.isfinite(value) or value < 0:
        raise argparse.ArgumentTypeError("must be a finite number of 0 or more")
    return value


def _mode_arg(text: str) -> str:
    from claudia.provider_mode import normalise_mode

    try:
        return normalise_mode(text)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(str(exc)) from exc


def _claudia_toml(settings) -> Path:
    return Path(settings.base_dir) / "config" / "claudia.toml"


def _readiness_lines(settings) -> list[str]:
    from claudia.provider_mode import MODE_LABELS, readiness, required_keys, resolve_provider_mode

    lines = ["Provider-mode readiness:"]
    try:
        default = resolve_provider_mode(_claudia_toml(settings))
        lines.append(f"  default mode: {default} (needs {', '.join(required_keys(default))})")
    except ValueError as exc:
        lines.append(f"  default mode: INVALID - {exc}")
    for mode, info in readiness().items():
        mark = "OK " if info["ready"] else "-- "
        lines.append(f"  {mark}{mode} readiness ({MODE_LABELS[mode]}): {info['detail']}")
    return lines


def _build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m claudia", description="Claudia: control panel, fleet supervisor and agent builder.")
    p.add_argument("--version", action="version", version=f"Claudia {__version__}")
    p.add_argument("--dry-run", action="store_true", help="log intended actions without performing them")
    sub = p.add_subparsers(dest="command", required=True)
    b = sub.add_parser("bot", help="start the Discord bot and its schedulers")
    b.add_argument("--check", action="store_true", help="only look whether it could start; starts and sends nothing")
    sub.add_parser("app", help="open Claudia's window (app --demo shows a made-up fleet)", add_help=False)
    s = sub.add_parser("scribe", help="run one Scribe pass now")
    s.add_argument("--since", type=_positive_float, default=24.0, help="hours of #break-room to read (default 24)")
    sub.add_parser("triage", help="score and post untriaged proposals now")
    e = sub.add_parser("evolve", help="run the Evolve job for an approved proposal")
    e.add_argument("proposal_id")
    e.add_argument("--cap", type=_non_negative_float, default=None, help="per-job cap in USD")
    e.add_argument("--provider-mode", type=_mode_arg, default=None, dest="provider_mode",
                   metavar="{anthropic_only,tri_provider}",
                   help="provider mode for this build (default: the proposal's mode, else [evolve].provider_mode)")
    bl = sub.add_parser("build", help="run the bundled builder on a spec with an explicit provider mode")
    bl.add_argument("--spec", required=True, help="path to the build spec JSON")
    bl.add_argument("--cap", type=_non_negative_float, required=True, help="per-job cap in USD (0 or more)")
    bl.add_argument("--provider-mode", type=_mode_arg, default=None, dest="provider_mode",
                    metavar="{anthropic_only,tri_provider}",
                    help="anthropic_only or tri_provider (default: [evolve].provider_mode, else anthropic_only)")
    d = sub.add_parser("deploy", help="deploy a built version folder (stop Claudia's bot first)")
    d.add_argument("agent")
    d.add_argument("version_folder")
    d.add_argument("--proposal", default=None, metavar="ID",
                   help="the proposal this folder was built for: it is marked shipped and measured after 7 days")
    r = sub.add_parser("rollback", help="restore the previous CURRENT and restart the agent")
    r.add_argument("agent")
    m = sub.add_parser("measure", help="run the 7-day measurement now")
    m.add_argument("proposal_id")
    sub.add_parser("install-startup", help="start Claudia hidden at logon (Task Scheduler)")
    sub.add_parser("uninstall-startup", help="remove the logon task")
    sub.add_parser("doctor", help="check the setup and print what is missing")
    sub.add_parser("room", help="what takes the room on the disk: versions, backups, logs of each agent (read-only)")
    sub.add_parser("computer", help="is this computer ready for her: Python, disk, start with Windows, the way to the iPhone (read-only)")
    f = sub.add_parser("fleet", help="live status of every agent, read from its own files (read-only)")
    f.add_argument("agent", nargs="?", default="")
    c = sub.add_parser("changes", help="every change to the agents, wherever it was made (read-only)")
    c.add_argument("agent", nargs="?", default="")
    sub.add_parser("today", help="when each agent should work today, when it did, and what comes next (read-only)")
    sub.add_parser("month", help="how each agent held out over the last 30 days, and what stands out (read-only)")
    c = sub.add_parser("week", help="the last 7 days in one page (read-only)")
    c.add_argument("agent", nargs="?", default="", metavar="weeks back", help="0 to 4")
    c = sub.add_parser("problems", help="what keeps going wrong, counted from the agents' logs (read-only)")
    c.add_argument("agent", nargs="?", default="")
    c = sub.add_parser("helpfile", help="everything known about one agent's trouble on one page, without keys, to give to Claude (read-only)")
    c.add_argument("agent")
    c.add_argument("--money", action="store_true", help="leave amounts of money in")
    c = sub.add_parser("backups", help="the kept versions, whether each zip opens, and room on the disk (read-only)")
    c.add_argument("agent", nargs="?", default="")
    sub.add_parser("builds", help="the builder's recent builds and weekly spend (read-only)")
    cp = sub.add_parser("compare", help="what a new version folder changes against an old one (read-only)")
    cp.add_argument("old")
    cp.add_argument("new")
    cp.add_argument("--agent", default="", help="the agent's name, for its own risk rules")
    x = sub.add_parser("estop", help="EMERGENCY STOP for Zapp and/or Meowth (stops only; sells nothing)")
    x.add_argument("agent", choices=["zapp", "meowth", "all"])
    b = sub.add_parser("builder", help="run the built-in builder (the former Triumvirate), e.g. builder doctor")
    b.add_argument("builder_args", nargs=argparse.REMAINDER)
    return p


def _read_json(path: Path) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _describe(result: object) -> str:
    message = getattr(result, "message", None)
    if isinstance(message, str) and message:
        return message
    return str(result)


def _context(settings):
    from claudia.commands import build_context

    return build_context(settings)


def _run(args: argparse.Namespace, settings) -> int:
    cmd = args.command

    if cmd == "install-startup":
        from claudia.process import install_startup

        print(install_startup(settings.startup_bat))
        return 0
    if cmd == "uninstall-startup":
        from claudia.process import uninstall_startup

        print(uninstall_startup())
        return 0

    if cmd in ("fleet", "changes", "problems", "today", "week", "month", "backups", "builds", "estop"):
        # These need no Discord and no keys: they read the agents' own files (estop writes one stop file).
        from types import SimpleNamespace

        from claudia import commands

        view = commands.Context(settings=settings, registry=None, store=None, state=None,
                                limits=SimpleNamespace(check_action=lambda name: None))
        handler = commands.HANDLERS[cmd]
        text = handler(view, getattr(args, "agent", "") or "")
        print(text.replace("**", ""))
        return 0
    if cmd == "helpfile":
        from claudia import fleet, helpfile

        try:
            print(helpfile.of_agent(args.agent, settings.base_dir, fleet.utcnow(), money=args.money))
        except ValueError as exc:
            print(exc)
            return 1
        return 0
    if cmd == "compare":
        from claudia import compare

        print(compare.text(compare.compare(Path(args.old), Path(args.new), agent=args.agent, config_dir=settings.config_dir)))
        return 0
    if cmd == "room":
        from claudia import fleet, room

        base = Path(settings.base_dir)
        here = [(a.name, a.home, a.code) for a in fleet.discover(base.parent, base / "config" / "agents.toml") if a.moved is None]
        print(room.text(room.look(here, base.parent, Path(getattr(settings, "backups_dir", None) or base.parent / "backups"))))
        return 0
    if cmd == "computer":
        from claudia import computer

        rows = computer.look(settings.base_dir)
        tone, words = computer.verdict(rows)
        print(f"{computer.text(rows)}\n\n{words}")
        return 1 if tone == computer.BAD else 0
    if cmd == "builder":
        os.environ.setdefault("CLAUDIA_HOME", str(settings.base_dir))
        from triumvirate.cli import main as builder_main

        return int(builder_main(list(args.builder_args)) or 0)

    ctx = _context(settings)

    if cmd == "bot":
        from claudia.bot import can_start, run_bot

        if args.check:
            code = can_start()
            print(f"Claudia {__version__} can start.")
            return code
        return run_bot(ctx) or 0

    if cmd == "doctor":
        from claudia.doctor import run_doctor

        lines = run_doctor(ctx)
        if not lines:
            print("Everything looks fine.")
        for line in lines:
            print(line)
        if not any("anthropic_only readiness" in str(line) for line in lines):
            for line in _readiness_lines(settings):
                print(line)
        return 0

    if cmd == "build":
        from claudia.evolve import run_build
        from claudia.provider_mode import resolve_provider_mode

        mode = resolve_provider_mode(_claudia_toml(settings), override=args.provider_mode)
        ctx.limits.check_action("build")
        cap = ctx.limits.check_cap(args.cap)
        spec = Path(args.spec)
        try:
            result = run_build(spec_path=spec, cap_usd=cap, provider_mode=mode, cwd=None)
        except RuntimeError as exc:
            print(f"Build refused: {exc}")
            return 1
        if result.dry_run:
            print(f"[dry-run] would run ({mode}): {' '.join(str(part) for part in result.command)}")
            return 0
        print(f"Build finished with exit code {result.returncode} (provider mode: {mode}).")
        return 0 if result.returncode == 0 else 1

    if cmd == "scribe":
        # Scribe needs the last 24 h of #break_room, which only the running bot can read from Discord.
        print("Scribe runs inside the bot, once a day; "
              "this command line has no Discord connection to read #break_room with.")
        return 1

    if cmd == "triage":
        from claudia.triage import triage_pending

        done = triage_pending(ctx.store, ctx.ledger, ctx.registry, ctx.state, messenger=None,
                              channel_id=ctx.claudia_channel_id, config_dir=ctx.config_dir, now=ctx.now())
        if not done:
            print("Nothing waiting for triage.")
        for p in done:
            print(f"{p.id}  tier {p.tier}  -> {p.status}")
        return 0

    if cmd == "evolve":
        from claudia.evolve import evolve_job

        proposal = ctx.store.load(args.proposal_id)
        if proposal.status != "approved":
            print(f"Proposal {proposal.id} is '{proposal.status}', not approved; nothing was built.")
            return 1
        cap = args.cap if args.cap is not None else settings.job_cap_usd
        result = evolve_job(proposal, ctx, cap, provider_mode=args.provider_mode)
        print(
            f"Run {getattr(result, 'run_id', '?')}: "
            f"{'ESCALATED - owner must resume' if getattr(result, 'escalated', False) else 'finished'}; "
            f"cost ${getattr(result, 'final_cost', 0.0) or 0.0:.2f}"
        )
        return 0

    if cmd == "deploy":
        from claudia.deployer import deploy

        entry = ctx.registry.get(args.agent)
        folder = Path(args.version_folder)
        proposal = None
        if args.proposal:
            proposal = ctx.store.load(args.proposal)
            if proposal.target_agent.lower() != entry.name.lower():
                print(f"Proposal {proposal.id} is for {proposal.target_agent}, not {entry.name}; nothing was deployed.")
                return 1
            proposal.version_folder = str(folder)
            if not proposal.run_id:
                manifest = _read_json(folder / "docs" / "RELEASE_MANIFEST.json")
                if manifest.get("run_id"):
                    proposal.run_id = str(manifest["run_id"])
        # The same store, state and limits the bot uses, so the proposal is marked shipped, the deploy is
        # counted and the 7-day measurement is scheduled. Run this while the bot is stopped: two processes
        # must not write state.json at the same time.
        result = deploy(
            args.agent,
            folder,
            ctx.registry,
            guard=ctx.guard,
            proc=ctx.proc,
            messenger=ctx.messenger,
            proposal=proposal,
            store=ctx.store,
            state=ctx.state,
            settings=ctx.settings,
            limits=ctx.limits,
            claudia_channel_id=ctx.claudia_channel_id,
        )
        print(_describe(result))
        return 0 if getattr(result, "ok", True) else 1

    if cmd == "rollback":
        from claudia.deployer import rollback

        ctx.limits.check_action("rollback")
        result = rollback(args.agent, ctx.registry, guard=ctx.guard, proc=ctx.proc, messenger=ctx.messenger)
        print(_describe(result))
        return 0 if getattr(result, "ok", True) else 1

    if cmd == "measure":
        from claudia.measure import measure

        proposal = ctx.store.load(args.proposal_id)
        result = measure(proposal, ctx, datetime.now(timezone.utc))
        print(json.dumps(result, indent=2, default=str))
        return 0

    print(f"Unknown command: {cmd}")
    return 2


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv[:1] == ["app"]:                      # the window opens even when the settings have a mistake: it can fix them
        from claudia_desktop.__main__ import main as window
        return window(argv[1:])
    args = parser.parse_args(argv)
    if args.dry_run:
        os.environ["DRY_RUN"] = "1"
    load_env()
    try:
        settings = load_settings()
    except ConfigError as exc:
        print(f"Configuration problem: {exc}")
        return 1
    _setup_logging(settings.logs_dir)
    if settings.dry_run:
        log.info("Dry-run mode: actions are logged, not performed.")
    try:
        return _run(args, settings)
    except KeyboardInterrupt:
        print("Stopped.")
        return 130
    except (KeyError, FileNotFoundError, ConfigError, ValueError) as exc:
        msg = exc.args[0] if isinstance(exc, KeyError) and exc.args else str(exc)
        print(f"Could not do that: {msg}")
        return 1
    except Exception as exc:  # noqa: BLE001 - last-resort guard; keep the message short
        log.exception("Command %s failed", args.command)
        print(f"Something went wrong ({exc.__class__.__name__}): {exc}. Details are in logs/claudia.log.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
