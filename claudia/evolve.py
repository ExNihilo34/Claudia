"""Evolve job: write a Triumvirate upgrade spec and run Triumvirate's build command.

Claudia never edits agent source files. She only writes a specification and asks
Triumvirate to build a new, versioned folder. Escalations are reported, never resumed.
"""

from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from claudia import config
from claudia.proposals import Proposal, utcnow

log = logging.getLogger(__name__)

WAIT_TIMEOUT = 120.0
_VERSION_RE = re.compile(r"(\d+)\.(\d+)\.(\d+)")
_RUN_ID_RE = re.compile(r"run[ _-]?id\s*[:=]\s*(\S+)", re.IGNORECASE)
# Triumvirate's real build output names the run as "Building NineS (run 20261108-025522-nines)."
_RUN_PAREN_RE = re.compile(r"\(run\s+([0-9]{8}-[0-9]{6}-[A-Za-z0-9_.\-]+)\)")
_RELEASED_RE = re.compile(r"released(?:\s+folder|\s+to)?\s*[:=]\s*(.+)", re.IGNORECASE)
_COST_RE = re.compile(r"(?:final|total)\s+cost\s*[:=]\s*\$?\s*([0-9]+(?:\.[0-9]+)?)", re.IGNORECASE)
_ESCALATE_RE = re.compile(r"escalat", re.IGNORECASE)
_NOT_ESCALATED_RE = re.compile(r"(no\s+escalat|escalat\w*\s*[:=]\s*(false|no|none|0)\b)", re.IGNORECASE)
_PROGRESS_RE = re.compile(r"(stage|run id|escalat|released|final cost|error|failed|passed)", re.IGNORECASE)
# How far before the build command started a run folder may have been created and still count as ours.
_RUN_START_SLACK_S = 300.0


def _log_event(kind: str, **fields: Any) -> None:
    try:
        from claudia.logjson import log_event
        log_event(kind, **fields)
    except Exception:  # logging must never break an action path
        log.info("event %s %s", kind, {k: v for k, v in fields.items() if k != "text"})


@dataclass
class RunResult:
    run_id: str | None = None
    version_folder: str | None = None
    final_cost: float = 0.0
    escalated: bool = False
    returncode: int | None = None
    error: str = ""
    dry_run: bool = False
    lines: list[str] = field(default_factory=list)
    escalation_reason: str = ""      # from the run's state.json, when Triumvirate escalated
    state_path: str | None = None    # the run's state.json that confirmed the outcome, if found
    cost_known: bool = False         # False -> the limits count the whole cap, conservatively

    @property
    def ok(self) -> bool:
        return (not self.escalated and not self.error and self.returncode == 0
                and bool(self.version_folder))

    @property
    def resume_command(self) -> str:
        rid = self.run_id or "<RUN_ID>"
        return f'python -m triumvirate resume {rid} --note "your guidance"'


def bump_version(v: str, tier: int) -> str:
    """Patch bump for Tier 0, minor bump otherwise. Unversioned agents start from 1.0.0."""
    m = _VERSION_RE.search(v or "")
    major, minor, patch = (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else (1, 0, 0)
    if int(tier) <= 0:
        return f"{major}.{minor}.{patch + 1}"
    return f"{major}.{minor + 1}.0"


def _package_name(name: str) -> str:
    pkg = re.sub(r"[^a-z0-9_]", "_", name.lower()).strip("_")
    if not pkg or pkg[0].isdigit():
        pkg = "agent_" + pkg
    return pkg


def _settings(settings: Any = None) -> Any:
    if settings is not None:
        return settings
    try:
        return config.load_settings()
    except Exception:  # pragma: no cover - fall back to defaults
        return None


def _specs_dir(settings: Any) -> Path:
    d = getattr(settings, "specs_dir", None) if settings is not None else None
    if d:
        return Path(d)
    return config.runs_dir_default() / "specs"


def _proposal_docs_dir(settings: Any) -> Path:
    d = getattr(settings, "proposals_dir", None) if settings is not None else None
    base = Path(d) if d else config.base_dir() / "proposals"
    return base / "docs"


def _write(path: Path, text: str, guard: Any) -> None:
    if guard is not None:
        guard.write_text(path, text)
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def write_upgrade_spec(proposal: Proposal, registry: Any, *, settings: Any = None,
                       guard: Any = None) -> Path:
    """Write a Triumvirate upgrade spec for the proposal and return its path."""
    entry = registry.get(proposal.target_agent)
    settings = _settings(settings)
    tier = int(proposal.tier if proposal.tier is not None else 1)
    if tier >= 3:
        raise ValueError(f"Proposal {proposal.id} is Tier 3 (locked) and is never built.")
    new_version = bump_version(entry.current_version(), tier)
    current = entry.current_folder()

    md_path = _proposal_docs_dir(settings) / f"{proposal.id}.md"
    _write(md_path, proposal.to_markdown(), guard)

    change = (proposal.change or "").strip() or "the improvement described in the attached proposal"
    metric = (proposal.metric or "").strip()
    requirements = [
        {"id": "R1", "text": f"Implement this change: {change}", "verification": "test"},
        {"id": "R2", "text": ("Keep every existing behaviour, test and backtest metric of the current "
                              "version that this change does not explicitly alter (no regressions)."),
         "verification": "test"},
        {"id": "R3", "text": ("Keep writing health.json every 60 seconds and posting the '<Agent> vX.Y.Z up' "
                              "message on start (heartbeat patch)."), "verification": "test"},
        {"id": "R4", "text": ("Do not change risk caps, budgets, credentials, .env handling or any locked "
                              "configuration."), "verification": "inspection"},
    ]
    if metric:
        requirements.append({"id": "R5", "text": f"Make this metric measurable from the agent's logs: {metric}",
                             "verification": "test"})

    summary = f"{entry.name} {new_version}: {change}"[:400]
    spec = {
        "name": entry.name,
        "package": _package_name(entry.name),
        "summary": summary,
        "purpose": (proposal.problem or change)[:1000],
        "version": new_version,
        "side_effect_tier": int(getattr(entry, "side_effect_tier", 0) or 0),
        "requirements": requirements,
        "functions": [change[:500]],
        "exclusions": ["Do not touch risk caps, budgets or credentials"],
    }
    doc = {
        "spec": spec,
        "attachments": {
            "paths": [str(current), str(md_path)],
            "base_index": 0,
            "note": (f"Upgrade of {entry.name} (current version {entry.current_version() or 'unversioned'}) "
                     f"for Claudia proposal {proposal.id}, Evolve tier {tier}. The agent folder is the base; "
                     f"the proposal is reference material."),
        },
    }
    spec_path = _specs_dir(settings) / f"{proposal.id}_{entry.name}_v{new_version}.json"
    _write(spec_path, json.dumps(doc, indent=2, ensure_ascii=False), guard)
    _log_event("spec_written", proposal=proposal.id, agent=entry.name, version=new_version,
               path=str(spec_path))
    return spec_path


def _interpreter() -> tuple[Path, Path]:
    return config.triumvirate_dir(), config.triumvirate_python()


def _parse_line(line: str, result: RunResult) -> None:
    m = _RUN_ID_RE.search(line)
    if m and not result.run_id:
        result.run_id = m.group(1).strip().strip(".,;'\"")
    m = _RUN_PAREN_RE.search(line)
    if m and not result.run_id:
        result.run_id = m.group(1)
    m = _RELEASED_RE.search(line)
    if m:
        result.version_folder = m.group(1).strip().strip("'\"")
    m = _COST_RE.search(line)
    if m:
        try:
            value = float(m.group(1))
            if value >= 0 and value == value and value != float("inf"):
                result.final_cost = value
                result.cost_known = True
        except ValueError:
            pass
    if _ESCALATE_RE.search(line) and not _NOT_ESCALATED_RE.search(line):
        result.escalated = True


def _runs_dir() -> Path:
    try:
        settings = config.load_settings()
        d = getattr(settings, "triumvirate_runs_dir", None)
        if d:
            return Path(d)
    except Exception:  # pragma: no cover - settings missing in some tests
        pass
    return config.runs_dir_default()


def _load_json(path: Path) -> Any:
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def read_run_state(run_dir: Path) -> dict | None:
    """The run's own state.json (written by Triumvirate after every stage), or None."""
    data = _load_json(Path(run_dir) / "state.json")
    return data if isinstance(data, dict) and data.get("run_id") else None


def _ledger_total(run_dir: Path) -> float | None:
    """Sum of cost_usd over the run's ledger.jsonl; None when there is no ledger."""
    path = Path(run_dir) / "ledger.jsonl"
    if not path.is_file():
        return None
    total = 0.0
    try:
        for raw in path.read_text(encoding="utf-8", errors="replace").splitlines():
            raw = raw.strip()
            if not raw:
                continue
            try:
                item = json.loads(raw)
            except ValueError:
                continue
            if isinstance(item, dict):
                try:
                    value = float(item.get("cost_usd", 0.0) or 0.0)
                except (TypeError, ValueError):
                    continue
                if value == value and value not in (float("inf"), float("-inf")):
                    total += value
    except OSError:
        return None
    return total


def _state_created(state: dict) -> float | None:
    raw = state.get("created") or state.get("approved_at")
    if not raw:
        return None
    try:
        from datetime import datetime
        return datetime.fromisoformat(str(raw)).timestamp()
    except ValueError:
        return None


def find_run_dir(runs_dir: Path, spec_path: Path, started: float) -> Path | None:
    """Fallback when the run id was not seen in the output: the newest run folder made for this spec
    after the build command started (matched by the proposal id in the spec file name, else by the
    spec's agent name and version)."""
    runs_dir = Path(runs_dir)
    if not runs_dir.is_dir():
        return None
    marker = Path(spec_path).stem.split("_")[0].strip()
    if len(marker) < 8:  # too short to be a proposal id; match on the spec's name and version only
        marker = ""
    spec_doc = _load_json(spec_path) if Path(spec_path).is_file() else None
    spec = (spec_doc or {}).get("spec", {}) if isinstance(spec_doc, dict) else {}
    want = (str(spec.get("name", "")).lower(), str(spec.get("version", "")))
    best: tuple[float, Path] | None = None
    for d in runs_dir.iterdir():
        if not d.is_dir() or d.name == "specs":
            continue
        state = read_run_state(d)
        if state is None:
            continue
        created = _state_created(state)
        if created is not None and created < started - _RUN_START_SLACK_S:
            continue
        blob = json.dumps(state.get("attachments", {}), default=str)
        run_spec = state.get("spec", {}) if isinstance(state.get("spec"), dict) else {}
        have = (str(run_spec.get("name", "")).lower(), str(run_spec.get("version", "")))
        if not ((marker and marker in blob) or (want[0] and want == have)):
            continue
        key = created if created is not None else 0.0
        if best is None or key > best[0]:
            best = (key, d)
    return best[1] if best else None


def apply_run_state(result: RunResult, state: dict, run_dir: Path) -> None:
    """Let the run's own state.json decide the outcome; the console text only hints at it."""
    result.state_path = str(Path(run_dir) / "state.json")
    if not result.run_id:
        result.run_id = str(state.get("run_id"))
    status = str(state.get("status") or "").lower()
    release = state.get("release_dir")
    escalation = state.get("escalation") if isinstance(state.get("escalation"), dict) else {}
    if status == "done" and release:
        result.version_folder = str(release)
        result.escalated = False
    elif status == "escalated" or escalation:
        result.escalated = True
        result.escalation_reason = str(escalation.get("reason", "") or "")
    cost = _ledger_total(run_dir)
    if cost is None:
        history = state.get("history") if isinstance(state.get("history"), list) else []
        if history and isinstance(history[-1], dict):
            try:
                cost = float(history[-1].get("cost_so_far", 0.0))
            except (TypeError, ValueError):
                cost = None
    if cost is not None and cost == cost and cost >= 0 and cost != float("inf"):
        result.final_cost = cost
        result.cost_known = True


def attach_run_state(result: RunResult, spec_path: Path, started: float, runs_dir: Path | None = None) -> None:
    """Find the run folder (by id, else by spec) and apply its state.json. Never raises."""
    try:
        runs = Path(runs_dir) if runs_dir is not None else _runs_dir()
        run_dir: Path | None = None
        if result.run_id:
            candidate = runs / result.run_id
            if read_run_state(candidate) is not None:
                run_dir = candidate
        if run_dir is None:
            run_dir = find_run_dir(runs, spec_path, started)
        if run_dir is None:
            return
        state = read_run_state(run_dir)
        if state is not None:
            apply_run_state(result, state, run_dir)
    except Exception:  # reading the state must never break the job
        log.exception("could not read the Triumvirate run state")


def run_triumvirate(spec_path: Path, cap_usd: float, on_line: Callable[[str], None]) -> RunResult:
    """Run 'python -m triumvirate build --spec <file> --yes --cap <usd>' once. Never resumes."""
    cap = float(cap_usd)
    if not (cap == cap and cap not in (float("inf"), float("-inf")) and cap > 0):
        return RunResult(error=f"Invalid cap {cap_usd!r}; it must be a positive finite number.")
    tdir, python = _interpreter()
    if not python.exists():
        return RunResult(error=f"Triumvirate's Python was not found at {python}.")
    command = [str(python), "-m", "triumvirate", "build", "--spec", str(spec_path), "--yes", "--cap", str(cap)]
    kwargs: dict[str, Any] = {
        "cwd": str(tdir),
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        # The builder is part of Claudia now: it reads its settings, keys and spend ledger from her home folder.
        "env": {**os.environ, "CLAUDIA_HOME": str(config.base_dir())},
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    _log_event("triumvirate_build", spec=str(spec_path), cap=cap)
    result = RunResult()
    started = time.time()
    try:
        proc = subprocess.Popen(command, **kwargs)
    except OSError as exc:
        result.error = f"Could not start Triumvirate: {exc}"
        return result
    try:
        for raw in proc.stdout:
            line = raw.rstrip("\r\n")
            result.lines.append(line)
            if len(result.lines) > 400:
                del result.lines[:100]
            _parse_line(line, result)
            try:
                on_line(line)
            except Exception:
                log.exception("on_line callback failed")
        result.returncode = proc.wait(timeout=WAIT_TIMEOUT)
    except subprocess.TimeoutExpired:
        result.error = "Triumvirate did not exit after its output ended."
        try:
            proc.kill()
        except Exception:
            pass
    # The console text is only a hint; the run's own state.json (status, release_dir, escalation,
    # ledger cost) is the source of truth when it can be found.
    attach_run_state(result, spec_path, started)
    if result.returncode not in (0, None) and not result.error:
        result.error = f"Triumvirate exited with code {result.returncode}."
    if not result.escalated and not result.error and not result.version_folder:
        result.error = ("Triumvirate finished without reporting a released folder"
                        + (" (and no state.json was found for the run)." if not result.state_path else "."))
    _log_event("triumvirate_done", run_id=result.run_id, cost=result.final_cost,
               escalated=result.escalated, released=result.version_folder, error=result.error,
               state=result.state_path)
    if result.returncode not in (0, None):
        # R8 boundary: a failed build fails loudly, exactly once, with the parsed details attached.
        # Nothing here retries or resumes; evolve_job catches this and reports it to the owner.
        failure = subprocess.CalledProcessError(result.returncode, command, output="\n".join(result.lines))
        failure.run_result = result  # type: ignore[attr-defined]
        raise failure
    return result


def evolve_job(proposal: Proposal, ctx: Any, cap_usd: float | None = None, *,
               runner: Callable[..., RunResult] | None = None, deploy_after: bool = True) -> RunResult:
    """Run the Evolve job for an approved proposal with every gate applied in code."""
    registry = getattr(ctx, "registry")
    store = getattr(ctx, "store", None)
    limits = getattr(ctx, "limits", None)
    messenger = getattr(ctx, "messenger", None)
    settings = getattr(ctx, "settings", None)
    guard = getattr(ctx, "guard", None)
    runner = runner or run_triumvirate

    def say(text: str, key: str | None = None) -> None:
        if messenger is not None:
            try:
                messenger.send(None, text, key=key)
            except Exception:
                log.exception("could not post evolve message")

    entry = registry.get(proposal.target_agent)
    missing = entry.missing_fields()
    if missing:
        raise ValueError(f"{entry.name}'s registry entry is incomplete (missing: {', '.join(missing)}).")
    self_name = getattr(limits, "self_name", "Claudia") if limits is not None else "Claudia"
    tier = int(proposal.tier if proposal.tier is not None else 1)
    if entry.name.lower() == str(self_name).lower() and tier < 2:
        tier = 2
        proposal.tier = 2
    if tier >= 3:
        proposal.set_status("refused", "Tier 3 is locked and never built")
        if store is not None:
            store.save(proposal)
        raise ValueError(f"Proposal {proposal.id} is Tier 3 (locked); it will not be built.")
    if proposal.status != "approved":
        raise ValueError(f"Proposal {proposal.id} is '{proposal.status}', not approved.")

    if limits is not None:
        limits.check_action("evolve")
        cap = limits.check_cap(cap_usd if cap_usd is not None else getattr(limits, "per_job_cap", 8.0))
        limits.check_evolve(entry.name, cap)
    else:
        cap = float(cap_usd if cap_usd is not None else 8.0)

    spec_path = write_upgrade_spec(proposal, registry, settings=settings, guard=guard)

    if config.is_dry_run():
        _log_event("dry_run_intent", action="triumvirate_build", proposal=proposal.id,
                   spec=str(spec_path), cap=cap)
        say(f"[DRY RUN] Would run Triumvirate for {proposal.id} ({entry.name}) with cap ${cap:.2f}.")
        return RunResult(dry_run=True, returncode=0)

    run_key = f"evolve:{proposal.id}"
    if limits is not None:
        limits.start_job(entry.name, run_key, cap)
    proposal.set_status("building", f"Triumvirate build, cap ${cap:.2f}")
    if store is not None:
        store.save(proposal)
    say(f"Building {proposal.id} for {entry.name} with Triumvirate (cap ${cap:.2f}).")

    def on_line(line: str) -> None:
        if _PROGRESS_RE.search(line):
            say(f"[{proposal.id}] {line[:300]}")

    result = RunResult(error="Triumvirate run did not complete.")
    try:
        try:
            result = runner(spec_path, cap, on_line)
        except subprocess.CalledProcessError as exc:
            parsed = getattr(exc, "run_result", None)
            if isinstance(parsed, RunResult):
                result = parsed
            else:
                result = RunResult(
                    returncode=exc.returncode,
                    error=f"Triumvirate exited with code {exc.returncode}.",
                )
    finally:
        if limits is not None:
            # an unknown cost is passed as None: the limits then count the whole cap against the week
            limits.finish_job(entry.name, result.final_cost if result.cost_known else None)

    proposal.run_id = result.run_id
    if result.ok:
        proposal.version_folder = str(result.version_folder)
        proposal.set_status("built", f"cost ${result.final_cost:.2f}")
        if store is not None:
            store.save(proposal)
        say(f"Built {proposal.id}: {result.version_folder} (cost ${result.final_cost:.2f}).")
        if deploy_after:
            if tier >= 2:
                say(f"{proposal.id} is Tier {tier}: deploy needs a successful dry run of the built agent"
                    f"{' and a backtest no worse than now' if entry.name.lower() == 'zapp' else ''}. "
                    f"When checked, run: python -m claudia deploy {entry.name} \"{result.version_folder}\" "
                    f"--proposal {proposal.id}")
            else:
                from claudia import deployer
                deployer.deploy(entry.name, Path(result.version_folder), registry, guard=guard,
                                proc=getattr(ctx, "proc", None), messenger=messenger, proposal=proposal,
                                store=store, state=getattr(ctx, "state", None), settings=settings,
                                limits=limits)
    else:
        proposal.set_status("escalated", result.error or "Triumvirate escalated")
        if store is not None:
            store.save(proposal)
        why = result.error
        if result.escalated:
            why = "Triumvirate needs you" + (f" ({result.escalation_reason})" if result.escalation_reason else "")
        say(f"{proposal.id} stopped: {why}. "
            f"Run id: {result.run_id or 'unknown'}. To continue yourself, in Claudia's folder run: "
            f"{result.resume_command}  (Claudia will not resume it.)")
    return result


_ = utcnow  # re-exported for callers that build timestamps alongside RunResult
