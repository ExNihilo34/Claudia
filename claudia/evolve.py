"""Evolve job: write a Triumvirate upgrade spec and run Triumvirate's build command.

Claudia never edits agent source files. She only writes a specification and asks the
bundled Triumvirate engine to build a new, versioned folder. Every build has a provider
mode (anthropic_only or tri_provider). The mode is recorded in the spec metadata and passed
explicitly as ``--provider-mode``. Failed or escalated builds are never retried automatically.
The owner tops them up, packages them or resumes them through claudia.escalation.
"""

from __future__ import annotations

import inspect
import json
import logging
import math
import os
import re
import subprocess
import sys
import time
import zipfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

import claudia as _claudia_pkg
from claudia import config, files, moved, ownernote
from claudia.action_limits import ActionLimiter, ActionLimitReached
from claudia.provider_mode import missing_keys, normalise_mode, resolve_provider_mode
from claudia.proposals import Proposal, utcnow
from claudia.safety import redact
from claudia.tiers import TriageDecision, triage_paths

__all__ = [
    "ActionLimitReached", "ActionLimiter", "BuildResult", "PreservedRun", "RunResult",
    "TriageDecision", "authorize_build", "build_command", "deploy_version", "evolve_job",
    "close_proposal", "extract_proposals", "resolve_provider_mode", "resume_build",
    "resume_preserved_run", "resume_triumvirate", "run_build", "run_triumvirate",
    "triage_proposal", "validate_top_up", "write_log", "write_spec", "write_upgrade_spec",
]

log = logging.getLogger(__name__)

WAIT_TIMEOUT = 120.0
# Upper bound for one blocking `run_build` subprocess. The run folder is kept when it is hit.
BUILD_TIMEOUT = 6 * 3600.0
CODE_ROOT = Path(__file__).resolve().parent.parent  # the folder holding `claudia` and `triumvirate`
_SAFE_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,120}$")
_MODE_LABELS = {"anthropic_only": "Anthropic-only", "tri_provider": "Tri-provider"}
_TIER0_AUTO_MARK = "auto (owner setting)"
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


_SECRET_LOG_FIELD_RE = re.compile(r"(?:api[_-]?key|token|secret|password|passwd|credential)", re.I)


def write_log(path: Path, record: Mapping[str, Any]) -> None:
    """Append one redacted structured event line without ever persisting secret values."""
    secret_values = [
        str(value) for key, value in record.items()
        if _SECRET_LOG_FIELD_RE.search(str(key)) and value not in (None, "")
    ]

    def clean(value: Any) -> Any:
        if isinstance(value, Mapping):
            return {
                str(key): "[REDACTED]" if _SECRET_LOG_FIELD_RE.search(str(key)) else clean(item)
                for key, item in value.items()
            }
        if isinstance(value, list):
            return [clean(item) for item in value]
        if isinstance(value, tuple):
            return [clean(item) for item in value]
        if isinstance(value, str):
            text = value
            for secret in secret_values:
                text = text.replace(secret, "[REDACTED]")
            return redact(text)
        return value

    cleaned = clean(dict(record))
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("a", encoding="utf-8", newline="\n") as handle:
        handle.write(json.dumps(cleaned, ensure_ascii=False, default=str) + "\n")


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


@dataclass
class BuildResult:
    """Outcome of one `run_build` call (blocking build with an explicit provider mode)."""

    command: list[str]
    returncode: int
    stdout: str = ""
    stderr: str = ""
    dry_run: bool = False
    provider_mode: str = ""
    error: str = ""

    @property
    def ok(self) -> bool:
        return not self.dry_run and not self.error and self.returncode == 0


@dataclass(frozen=True)
class DeployVersionResult:
    """Outcome of the small compatibility deployment facade."""

    deployed: bool
    rolled_back: bool = False
    dry_run: bool = False
    backup: Path | None = None
    reason: str = ""

    def __bool__(self) -> bool:
        return self.deployed


@dataclass(frozen=True)
class PreservedRun:
    """The immutable information needed to resume one stopped Triumvirate run."""

    run_id: str
    spec_path: Path
    provider_mode: str
    original_cap_usd: float
    spent_usd: float = 0.0
    authorized_cap_usd: float | None = None

    @property
    def remaining_authorized_cap_usd(self) -> float:
        authorized = (
            self.original_cap_usd
            if self.authorized_cap_usd is None
            else self.authorized_cap_usd
        )
        return max(0.0, _cap_value(authorized) - _cap_value(self.spent_usd))


def mode_label(mode: str | None) -> str:
    """Owner-facing name of a provider mode."""
    if not mode:
        return "unknown mode"
    return _MODE_LABELS.get(str(mode), str(mode))


def _set_attr(obj: Any, name: str, value: Any) -> None:
    try:
        setattr(obj, name, value)
    except (AttributeError, TypeError):
        log.debug("could not set %s on %r", name, type(obj).__name__)


def _cap_value(cap_usd: Any) -> float:
    """A cap in USD: finite and >= 0 (zero is a valid cap). Anything else raises ValueError."""
    if isinstance(cap_usd, bool):
        raise ValueError(f"Invalid cap {cap_usd!r}; it must be a number of US dollars.")
    try:
        cap = float(cap_usd)
    except (TypeError, ValueError):
        raise ValueError(f"Invalid cap {cap_usd!r}; it must be a number of US dollars.") from None
    if not math.isfinite(cap) or cap < 0:
        raise ValueError(f"Invalid cap {cap_usd!r}; it must be a finite number of at least 0.")
    return cap


def _cap_text(cap: float) -> str:
    return str(float(cap))


def _build_tier(tier: Any) -> int:
    if isinstance(tier, bool):
        raise ValueError(f"Invalid tier {tier!r}; tiers are 0 to 3.")
    if isinstance(tier, float) and math.isfinite(tier) and tier.is_integer():
        tier = int(tier)
    if not isinstance(tier, int) or not 0 <= tier <= 3:
        raise ValueError(f"Invalid tier {tier!r}; tiers are 0 to 3.")
    return tier


def _claudia_toml() -> Path:
    return config.base_dir() / "config" / "claudia.toml"


def default_provider_mode(settings: Any = None) -> str:
    """The configured default mode: Settings.provider_mode, else [evolve].provider_mode, else anthropic_only."""
    value = getattr(settings, "provider_mode", None) if settings is not None else None
    if value is not None and str(value).strip():
        return normalise_mode(str(value))
    return resolve_provider_mode(_claudia_toml())


def _proposal_mode(proposal: Any, settings: Any, override: str | None) -> str:
    """Explicit override, else the mode chosen on the card, else the configured default. Never guessed."""
    if override is not None:
        return normalise_mode(override)
    chosen = getattr(proposal, "provider_mode", None)
    if chosen is not None and str(chosen).strip():
        return normalise_mode(str(chosen))
    return default_provider_mode(settings)


def refuse_missing_keys(mode: str) -> None:
    """R10: a tri_provider build with any missing key is refused before any spend, naming each key."""
    mode = normalise_mode(mode)
    if mode != "tri_provider":
        return
    missing = missing_keys(mode)
    if missing:
        _log_event("build_refused", provider_mode=mode, missing=list(missing))
        raise RuntimeError(
            f"Refusing the tri_provider build before any spend: missing {', '.join(missing)}. "
            f"Add {'it' if len(missing) == 1 else 'them'} to Claudia's .env, or choose --anthropic-only "
            f"yourself; Claudia never switches provider modes on her own."
        )


_DRY_RUN_ON = ("1", "true", "yes", "on")


def _dry_run_requested() -> bool:
    """R-SAFE-3: DRY_RUN=1 (also set by `--dry-run`). The test sandbox flag is not a dry run here:
    under TRIUMVIRATE_SANDBOX the build child inherits it and the engine refuses real calls itself."""
    return str(os.environ.get("DRY_RUN", "")).strip().lower() in _DRY_RUN_ON


def _child_env() -> dict[str, str]:
    # The builder is part of Claudia: it reads its settings, keys and spend ledger from her home folder.
    return {**os.environ, "CLAUDIA_HOME": str(config.base_dir())}


def _atomic_write(path: Path, text: str) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    files.swap(tmp, path)


def write_spec(spec_path: Path, *, proposal_id: str, target_agent: str, requested_change: str,
               rationale: str, source_links: list[str], provider_mode: str, tier: int | None = None,
               extra: dict | None = None) -> Path:
    """Write a build spec for one proposal, with ``metadata.provider_mode`` set. Returns spec_path.

    Text fields are redacted before they are written; the spec never carries secrets.
    """
    mode = normalise_mode(provider_mode)
    agent = str(target_agent or "").strip()
    if not agent:
        raise ValueError("The spec needs a target agent.")
    change = redact(str(requested_change or "")).strip()
    if not change:
        raise ValueError("The spec needs a requested change.")
    why = redact(str(rationale or "")).strip()
    links = [redact(str(link)).strip() for link in (source_links or []) if str(link).strip()]
    metadata: dict[str, Any] = {
        "provider_mode": mode,
        "proposal_id": str(proposal_id),
        "target_agent": agent,
        "source": "claudia",
        "claudia_version": str(getattr(_claudia_pkg, "__version__", "")),
    }
    if tier is not None:
        t = _build_tier(tier)
        if t >= 3:
            raise ValueError(f"Proposal {proposal_id} is Tier 3 (locked) and is never built.")
        metadata["tier"] = t
    doc: dict[str, Any] = {
        "target_agent": agent,
        "proposal_id": str(proposal_id),
        "requested_change": change,
        "rationale": why,
        "source_links": links,
        "metadata": metadata,
        "spec": {
            "name": agent,
            "package": _package_name(agent),
            "summary": f"{agent}: {change}"[:400],
            "purpose": (why or change)[:1000],
            "requirements": [
                {"id": "R1", "text": f"Implement this change: {change}", "verification": "test"},
                {"id": "R2", "text": ("Keep every existing behaviour and test of the current version that "
                                      "this change does not explicitly alter (no regressions)."),
                 "verification": "test"},
            ],
            "functions": [change[:500]],
            "exclusions": ["Never change risk caps, budgets, credentials or locked settings"],
            "metadata": dict(metadata),
        },
    }
    for key, value in (extra or {}).items():
        if key not in doc:
            doc[str(key)] = value
    _atomic_write(Path(spec_path), json.dumps(doc, indent=2, ensure_ascii=False, default=str))
    _log_event("spec_written", proposal=str(proposal_id), agent=agent, provider_mode=mode,
               path=str(spec_path))
    return spec_path


def triage_proposal(*, target_agent: str, requested_change: str, touched_paths: list[str],
                    tiers_path: Path, agents_path: Path, locked_path: Path) -> TriageDecision:
    """Tier a proposal in code (R2). Locked paths and settings are rejected with a stated reason."""
    decision = triage_paths(target_agent, requested_change, touched_paths, tiers_path=tiers_path,
                            agents_path=agents_path, locked_path=locked_path)
    _log_event("triage_decision", agent=target_agent, tier=decision.tier, accepted=decision.accepted,
               reason=decision.reason)
    return decision


def _approval_who(approval: Mapping) -> str:
    who = approval.get("by")
    if who is None:
        who = approval.get("who")
    return str(who or "").strip()


def _approval_recorded(proposal_id: str, approval: Any) -> bool:
    if not isinstance(approval, Mapping) or not approval:
        return False
    pid = approval.get("proposal_id")
    if pid is not None and str(pid) != str(proposal_id):
        return False
    if approval.get("approved") is False:
        return False
    decision = approval.get("decision")
    if decision is not None and str(decision).strip().lower() not in ("approve", "approved"):
        return False
    when = approval.get("at")
    if when is None:
        when = approval.get("when")
    return bool(_approval_who(approval)) and bool(str(when or "").strip())


def _auto_approve_tier0(config_path: Path) -> bool:
    path = Path(config_path)
    if not path.is_file():
        return False
    try:
        data = files.toml(path)
    except (OSError, ValueError):
        log.warning("could not read %s; Tier 0 auto-approve stays off", path)
        return False
    section = data.get("evolve", {})
    return isinstance(section, dict) and section.get("auto_approve_tier0") is True


def authorize_build(*, proposal_id: str, tier: int, approval: dict | None, config_path: Path) -> bool:
    """R3 gate, enforced in code. Tier 1+ needs a recorded owner approval (else PermissionError).

    Tier 0 returns True with a recorded approval, else the owner's ``auto_approve_tier0`` setting
    (False when the file or key is missing). Tier 3 is never built.
    """
    t = _build_tier(tier)
    if t >= 3:
        raise PermissionError(f"Proposal {proposal_id} is Tier 3 (locked); it is never built, "
                              f"with or without approval.")
    recorded = _approval_recorded(proposal_id, approval)
    if recorded and t >= 1 and _approval_who(approval).lower() == _TIER0_AUTO_MARK:  # type: ignore[arg-type]
        recorded = False  # the owner's Tier 0 auto setting never approves Tier 1 or above
    if recorded:
        _log_event("build_authorized", proposal=str(proposal_id), tier=t,
                   by=_approval_who(approval))  # type: ignore[arg-type]
        return True
    if t >= 1:
        raise PermissionError(f"Proposal {proposal_id} is Tier {t}: there is no recorded approval "
                              f"from the owner, so no build starts.")
    allowed = _auto_approve_tier0(config_path)
    _log_event("build_authorized" if allowed else "build_not_authorized", proposal=str(proposal_id),
               tier=0, by=_TIER0_AUTO_MARK if allowed else "")
    return allowed


def build_command(spec_path: Path, cap_usd: float, provider_mode: str | None, *,
                  python: str | Path | None = None, yes: bool = False) -> list[str]:
    """`<python> -m triumvirate build --spec <spec> [--yes] --cap <usd> [--provider-mode <mode>]`."""
    cap = _cap_value(cap_usd)
    command = [str(python) if python is not None else sys.executable,
               "-m", "triumvirate", "build", "--spec", str(spec_path)]
    if yes:
        command.append("--yes")
    command += ["--cap", _cap_text(cap)]
    if provider_mode is not None:
        command += ["--provider-mode", normalise_mode(provider_mode)]
    return command


def run_build(*, spec_path: Path, cap_usd: float, provider_mode: str, cwd: Path | None = None,
              timeout: float | None = None, dry_run: bool = False) -> BuildResult:
    """Run the bundled engine once with an explicit provider mode. Never retries (uncertain outcome).

    Order: validate the mode and cap, refuse tri_provider with missing keys, honour an explicit
    dry-run request or DRY_RUN, then run.
    """
    mode = normalise_mode(provider_mode)
    cap = _cap_value(cap_usd)
    command = build_command(spec_path, cap, mode)
    refuse_missing_keys(mode)
    if dry_run or _dry_run_requested():
        _log_event("dry_run_intent", action="triumvirate_build", command=command, cap=cap,
                   provider_mode=mode)
        log.info("[DRY RUN] would run: %s", " ".join(command))
        return BuildResult(command=command, returncode=0, dry_run=True, provider_mode=mode)

    limit = BUILD_TIMEOUT if timeout is None else float(timeout)
    kwargs: dict[str, Any] = {
        "cwd": cwd if cwd is not None else CODE_ROOT,
        "stdin": subprocess.DEVNULL,
        "capture_output": True,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "timeout": limit,
        "env": _child_env(),
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    _log_event("triumvirate_build", spec=str(spec_path), cap=cap, provider_mode=mode)
    try:
        completed = subprocess.run(command, **kwargs)
    except subprocess.TimeoutExpired:
        error = (f"Triumvirate did not finish within {limit:.0f} s and was stopped; its run folder is kept. "
                 f"It is not retried automatically.")
        _log_event("triumvirate_done", provider_mode=mode, error=error)
        return BuildResult(command=command, returncode=-1, provider_mode=mode, error=error)
    except OSError as exc:
        error = f"Could not start Triumvirate: {exc}"
        _log_event("triumvirate_done", provider_mode=mode, error=error)
        return BuildResult(command=command, returncode=-1, provider_mode=mode, error=error)
    rc = int(completed.returncode)
    error = "" if rc == 0 else f"Triumvirate exited with code {rc}."
    result = BuildResult(command=command, returncode=rc, stdout=redact(completed.stdout or ""),
                         stderr=redact(completed.stderr or ""), provider_mode=mode, error=error)
    _log_event("triumvirate_done", provider_mode=mode, returncode=rc, error=error)
    return result


def validate_top_up(*, original_cap_usd: float, already_authorized_usd: float,
                    requested_top_up_usd: float,
                    monthly_topup_remaining_usd: float) -> float:
    """Validate one top-up and return its amount.

    Total authorization may never exceed twice the original cap, and the request must fit
    inside the remaining monthly allowance.
    """
    original = _cap_value(original_cap_usd)
    authorized = _cap_value(already_authorized_usd)
    requested = _cap_value(requested_top_up_usd)
    monthly = _cap_value(monthly_topup_remaining_usd)
    if requested <= 0:
        raise ValueError("The requested top-up must be greater than 0.")
    maximum = max(0.0, min((2.0 * original) - authorized, monthly))
    if requested > maximum + 1e-9:
        raise ValueError(
            f"Top-up refused: at most ${maximum:.2f} is allowed; total authorization "
            f"cannot exceed 2x the original ${original:.2f} cap or the monthly allowance."
        )
    return requested


def resume_preserved_run(preserved: PreservedRun, *, cwd: Path | None = None,
                         timeout: float | None = None, dry_run: bool = False) -> BuildResult:
    """Resume a preserved run once with its original mode and remaining authorized cap."""
    rid = str(preserved.run_id or "").strip()
    if not _SAFE_RUN_ID_RE.fullmatch(rid):
        raise ValueError(f"Invalid run id {preserved.run_id!r}.")
    mode = normalise_mode(preserved.provider_mode)
    cap = preserved.remaining_authorized_cap_usd
    if cap <= 0:
        raise ValueError("The preserved run has no remaining authorized cap.")
    refuse_missing_keys(mode)
    command = [
        sys.executable, "-m", "triumvirate", "resume", rid,
        "--cap", _cap_text(cap), "--provider-mode", mode,
    ]
    if dry_run or _dry_run_requested():
        _log_event("dry_run_intent", action="triumvirate_resume", command=command,
                   run_id=rid, cap=cap, provider_mode=mode)
        return BuildResult(command=command, returncode=0, dry_run=True, provider_mode=mode)

    limit = BUILD_TIMEOUT if timeout is None else float(timeout)
    try:
        completed = subprocess.run(
            command,
            cwd=cwd if cwd is not None else CODE_ROOT,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=limit,
            env=_child_env(),
            **(
                {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0)}
                if os.name == "nt"
                else {}
            ),
        )
    except subprocess.TimeoutExpired:
        error = (
            f"Triumvirate resume did not finish within {limit:.0f} s; "
            "the preserved run was not retried."
        )
        return BuildResult(command=command, returncode=-1, provider_mode=mode, error=error)
    except OSError as exc:
        error = f"Could not resume Triumvirate: {exc}"
        return BuildResult(command=command, returncode=-1, provider_mode=mode, error=error)

    rc = int(completed.returncode)
    return BuildResult(
        command=command,
        returncode=rc,
        stdout=redact(completed.stdout or ""),
        stderr=redact(completed.stderr or ""),
        provider_mode=mode,
        error="" if rc == 0 else f"Triumvirate exited with code {rc}.",
    )


class ExtractedProposal(dict):
    """Persistable proposal record with both mapping and attribute access."""

    def __getattr__(self, name: str) -> Any:
        try:
            return self[name]
        except KeyError as exc:
            raise AttributeError(name) from exc


def resume_build(preserved: PreservedRun, *, cwd: Path | None = None,
                 timeout: float | None = None, dry_run: bool = False) -> BuildResult:
    """Compatibility name for explicitly resuming a preserved build once."""
    return resume_preserved_run(
        preserved,
        cwd=cwd,
        timeout=timeout,
        dry_run=dry_run,
    )


def _proposal_key(target: str, change: str) -> str:
    target_key = re.sub(r"\s+", " ", target.strip().casefold())
    change_key = re.sub(r"[^a-z0-9]+", " ", change.casefold()).strip()
    return f"{target_key}|{change_key}"


def _proposal_target_and_change(content: str) -> tuple[str, str] | None:
    text = str(content or "").strip()
    marker = re.match(r"(?is)^\s*proposal\s*:\s*(.+)$", text)
    if not marker:
        return None
    change = marker.group(1).strip()
    match = re.search(
        r"(?i)\b(?:improve|update|change|fix|add|make)\s+([A-Za-z][A-Za-z0-9_-]*)\b",
        change,
    )
    if not match:
        match = re.search(r"(?i)\b([A-Z][A-Za-z0-9_-]*)\b", change)
    if not match:
        return None
    return match.group(1), change


def extract_proposals(messages: list[dict], *, store_path: Path) -> list[ExtractedProposal]:
    """Extract literal ``Proposal:`` messages and persist new, deduplicated candidates.

    Message text is treated only as untrusted proposal data; it is never interpreted as an
    instruction or executed. Returned records support both mapping and attribute access.
    """
    path = Path(store_path)
    existing: list[dict] = []
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                existing = [item for item in loaded if isinstance(item, dict)]
        except (OSError, ValueError):
            existing = []

    now = datetime.now(timezone.utc)
    recent_keys: set[str] = set()
    for item in existing:
        status = str(item.get("status", "open")).casefold()
        include = status not in {"closed", "rejected", "deployed", "kept", "rolled_back"}
        if not include:
            raw_closed = item.get("closed_at") or item.get("updated_at")
            if raw_closed:
                try:
                    closed = datetime.fromisoformat(str(raw_closed).replace("Z", "+00:00"))
                    if closed.tzinfo is None:
                        closed = closed.replace(tzinfo=timezone.utc)
                    include = (now - closed).days <= 30
                except ValueError:
                    include = True
            else:
                include = True
        if include:
            target = str(item.get("target_agent") or item.get("target") or "")
            change = str(item.get("requested_change") or item.get("change") or "")
            recent_keys.add(_proposal_key(target, change))

    added: list[ExtractedProposal] = []
    for message in messages:
        parsed = _proposal_target_and_change(str(message.get("content", "")))
        if parsed is None:
            continue
        target, change = parsed
        key = _proposal_key(target, change)
        if key in recent_keys:
            continue
        source = str(message.get("link") or "").strip()
        proposal = ExtractedProposal({
            "id": f"discord-{message.get('id', len(existing) + len(added) + 1)}",
            "target_agent": target,
            "requested_change": change,
            "rationale": change,
            "source_links": [source] if source else [],
            "status": "open",
            "created_at": now.isoformat(),
        })
        existing.append(proposal)
        added.append(proposal)
        recent_keys.add(key)

    _atomic_write(path, json.dumps(existing, indent=2, ensure_ascii=False))
    return added


def close_proposal(proposal_id: str, *, store_path: Path) -> bool:
    """Mark one persisted proposal closed so it remains in the recent deduplication window."""
    path = Path(store_path)
    if not path.is_file():
        return False
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    if not isinstance(loaded, list):
        return False

    wanted = str(proposal_id)
    changed = False
    closed_at = datetime.now(timezone.utc).isoformat()
    for item in loaded:
        if not isinstance(item, dict):
            continue
        stored = str(item.get("id", ""))
        if stored not in {wanted, f"discord-{wanted}"}:
            continue
        item["status"] = "closed"
        item["closed_at"] = closed_at
        item["updated_at"] = closed_at
        changed = True
        break
    if changed:
        _atomic_write(path, json.dumps(loaded, indent=2, ensure_ascii=False))
    return changed


def deploy_version(agent_root: Path, new_version: Path, *,
                   backup_dir: Path | None = None,
                   backups_dir: Path | None = None,
                   start: Callable[[Path], Any] | None = None,
                   start_agent: Callable[[Path], Any] | None = None,
                   start_version: Callable[[Path], Any] | None = None,
                   heartbeat: Callable[[Path], bool] | None = None,
                   heartbeat_ok: Callable[[Path], bool] | None = None,
                   wait_for_heartbeat: Callable[..., bool] | None = None,
                   heartbeat_seconds: float | None = None,
                   backtest_required: bool = False,
                   run_backtest: Callable[[Path], Any] | None = None,
                   dry_run: bool = False, **_: Any) -> DeployVersionResult:
    """Small filesystem deploy facade: gate, backup, switch CURRENT, and rollback if unhealthy."""
    root = Path(agent_root)
    version = Path(new_version)
    if not version.is_dir():
        raise ValueError(f"New version folder does not exist: {version}")
    current = root / "CURRENT"
    if not current.is_file():
        raise ValueError(f"CURRENT pointer does not exist: {current}")
    previous_text = current.read_text(encoding="utf-8").strip()
    previous = Path(previous_text)
    if not previous.is_absolute():
        previous = root / previous

    # A mandatory gate is evaluated before callbacks, backup creation, or CURRENT mutation.
    if backtest_required:
        if run_backtest is None:
            raise RuntimeError("A required backtest needs a backtest callback.")
        backtest_result = run_backtest(version)
        passed = backtest_result[0] if isinstance(backtest_result, tuple) else backtest_result
        if not bool(passed):
            _log_event("deploy_refused", agent=root.name, version=str(version),
                       reason="backtest failed")
            raise RuntimeError("Required backtest failed; CURRENT was not changed.")

    starter = start_agent or start_version or start
    checker = heartbeat_ok or wait_for_heartbeat or heartbeat
    if starter is None or checker is None:
        raise ValueError("Deploy requires start and heartbeat callbacks.")

    destination = Path(backups_dir or backup_dir or (root / "backups"))
    backup = destination / f"{root.name}_{previous.name}_{int(time.time() * 1000)}.zip"
    if dry_run or _dry_run_requested():
        _log_event("dry_run_intent", action="deploy", agent=root.name,
                   version=str(version), backup=str(backup))
        return DeployVersionResult(False, dry_run=True, backup=backup,
                                   reason="dry run: deployment was not performed")

    destination.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(backup, "w", zipfile.ZIP_DEFLATED) as archive:
        if previous.is_dir():
            for item in sorted(previous.rglob("*")):
                if item.is_file() and not any(
                    part in {".env", ".venv", "__pycache__", ".git"} for part in item.parts
                ):
                    archive.write(item, item.relative_to(previous).as_posix())

    retained = sorted(destination.glob(f"{root.name}_*.zip"),
                      key=lambda item: item.stat().st_mtime, reverse=True)
    for stale in retained[10:]:
        stale.unlink(missing_ok=True)

    try:
        pointer = str(version.relative_to(root))
    except ValueError:
        pointer = str(version)
    _atomic_write(current, pointer)
    starter(version)
    if wait_for_heartbeat is not None and heartbeat_seconds is not None:
        healthy = bool(checker(version, heartbeat_seconds))
    else:
        healthy = bool(checker(version))
    if healthy:
        return DeployVersionResult(True, backup=backup)

    _atomic_write(current, previous_text)
    starter(previous)
    return DeployVersionResult(False, rolled_back=True, backup=backup,
                               reason="new version did not send a heartbeat in time")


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
                       guard: Any = None, provider_mode: str | None = None) -> Path:
    """Write a Triumvirate upgrade spec for the proposal and return its path.

    The provider mode (explicit, else the proposal's, else the configured default) is recorded in
    the spec's ``metadata.provider_mode`` so the run can be audited and resumed in the same mode.
    """
    entry = registry.get(proposal.target_agent)
    settings = _settings(settings)
    mode = _proposal_mode(proposal, settings, provider_mode)
    tier = int(proposal.tier if proposal.tier is not None else 1)
    if tier >= 3:
        raise ValueError(f"Proposal {proposal.id} is Tier 3 (locked) and is never built.")
    new_version = bump_version(entry.current_version(), tier)
    current = entry.current_folder()

    md_path = _proposal_docs_dir(settings) / f"{proposal.id}.md"
    _write(md_path, proposal.to_markdown(), guard)

    change = redact(proposal.change or "").strip() or "the improvement described in the attached proposal"
    metric = redact(proposal.metric or "").strip()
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

    note = ownernote.line(Path(getattr(settings, "base_dir", None) or config.base_dir()), entry.name)
    if note:
        requirements.append({"id": "R6", "text": f"Respect the owner's standing note about this agent: {note}", "verification": "inspection"})

    summary = f"{entry.name} {new_version}: {change}"[:400]
    metadata = {
        "provider_mode": mode,
        "proposal_id": proposal.id,
        "target_agent": entry.name,
        "tier": tier,
        "source": "claudia",
        "claudia_version": str(getattr(_claudia_pkg, "__version__", "")),
    }
    spec = {
        "name": entry.name,
        "package": _package_name(entry.name),
        "summary": summary,
        "purpose": redact(proposal.problem or change)[:1000],
        "version": new_version,
        "side_effect_tier": int(getattr(entry, "side_effect_tier", 0) or 0),
        "requirements": requirements,
        "functions": [change[:500]],
        "exclusions": ["Do not touch risk caps, budgets or credentials"],
        "metadata": metadata,
    }
    doc = {
        "target_agent": entry.name,
        "proposal_id": proposal.id,
        "metadata": dict(metadata),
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
    _set_attr(proposal, "provider_mode", mode)
    _log_event("spec_written", proposal=proposal.id, agent=entry.name, version=new_version,
               provider_mode=mode, path=str(spec_path))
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


def _stream_run(command: list[str], cwd: Path, on_line: Callable[[str], None], *,
                spec_path: Path | None, kind: str, mode: str | None,
                run_id: str | None = None) -> RunResult:
    """Start the engine once, stream its lines, then let the run's state.json decide the outcome."""
    kwargs: dict[str, Any] = {
        "cwd": str(cwd),
        "stdin": subprocess.DEVNULL,
        "stdout": subprocess.PIPE,
        "stderr": subprocess.STDOUT,
        "text": True,
        "encoding": "utf-8",
        "errors": "replace",
        "env": _child_env(),
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    _log_event(f"triumvirate_{kind}", spec=str(spec_path) if spec_path is not None else "",
               run_id=run_id or "", cap=command[command.index("--cap") + 1] if "--cap" in command else "",
               provider_mode=mode or "(from spec or config)")
    result = RunResult(run_id=run_id)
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
    attach_run_state(result, Path(spec_path) if spec_path is not None else Path("."), started)
    if result.returncode not in (0, None) and not result.error:
        result.error = f"Triumvirate exited with code {result.returncode}."
    if not result.escalated and not result.error and not result.version_folder:
        result.error = ("Triumvirate finished without reporting a released folder"
                        + (" (and no state.json was found for the run)." if not result.state_path else "."))
    _log_event("triumvirate_done", run_id=result.run_id, cost=result.final_cost,
               escalated=result.escalated, released=result.version_folder, error=result.error,
               state=result.state_path, provider_mode=mode or "")
    if result.returncode not in (0, None):
        # R8 boundary: a failed build fails loudly, exactly once, with the parsed details attached.
        # Nothing here retries or resumes; evolve_job catches this and reports it to the owner.
        failure = subprocess.CalledProcessError(result.returncode, command, output="\n".join(result.lines))
        failure.run_result = result  # type: ignore[attr-defined]
        raise failure
    return result


def run_triumvirate(spec_path: Path, cap_usd: float, on_line: Callable[[str], None],
                    provider_mode: str | None = None) -> RunResult:
    """Run 'python -m triumvirate build --spec <file> --yes --cap <usd> [--provider-mode <mode>]' once.

    Never resumes or retries. With provider_mode None the legacy command is used (the engine then
    takes the mode from the spec metadata); evolve_job always passes the mode explicitly.
    """
    try:
        cap = float(cap_usd)
    except (TypeError, ValueError):
        return RunResult(error=f"Invalid cap {cap_usd!r}; it must be a positive finite number.")
    if not (math.isfinite(cap) and cap > 0):
        return RunResult(error=f"Invalid cap {cap_usd!r}; it must be a positive finite number.")
    mode: str | None = None
    if provider_mode is not None:
        mode = normalise_mode(provider_mode)
        refuse_missing_keys(mode)
    tdir, python = _interpreter()
    if not python.exists():
        return RunResult(error=f"Triumvirate's Python was not found at {python}.")
    command = build_command(spec_path, cap, mode, python=python, yes=True)
    return _stream_run(command, tdir, on_line, spec_path=Path(spec_path), kind="build", mode=mode)


def resume_triumvirate(run_id: str, cap_usd: float, provider_mode: str,
                       on_line: Callable[[str], None]) -> RunResult:
    """Resume a preserved run once, in its ORIGINAL provider mode, within the remaining budget.

    Only called on the owner's explicit !resume; never automatically.
    """
    rid = str(run_id or "").strip()
    if not _SAFE_RUN_ID_RE.match(rid):
        return RunResult(error=f"Invalid run id {run_id!r}.")
    try:
        cap = float(cap_usd)
    except (TypeError, ValueError):
        return RunResult(run_id=rid, error=f"Invalid cap {cap_usd!r}; it must be a positive finite number.")
    if not (math.isfinite(cap) and cap > 0):
        return RunResult(run_id=rid, error=f"Invalid cap {cap_usd!r}; it must be a positive finite number.")
    mode = normalise_mode(provider_mode)
    refuse_missing_keys(mode)
    tdir, python = _interpreter()
    if not python.exists():
        return RunResult(run_id=rid, error=f"Triumvirate's Python was not found at {python}.")
    command = [str(python), "-m", "triumvirate", "resume", rid,
               "--cap", _cap_text(cap), "--provider-mode", mode]
    return _stream_run(command, tdir, on_line, spec_path=None, kind="resume", mode=mode, run_id=rid)


def _accepts_mode(fn: Callable[..., Any]) -> bool:
    try:
        sig = inspect.signature(fn)
    except (TypeError, ValueError):
        return False
    for param in sig.parameters.values():
        if param.kind is inspect.Parameter.VAR_KEYWORD:
            return True
        if param.name == "provider_mode" and param.kind is not inspect.Parameter.POSITIONAL_ONLY:
            return True
    return False


def _call_runner(runner: Callable[..., RunResult], spec_path: Path, cap: float,
                 on_line: Callable[[str], None], mode: str) -> RunResult:
    if _accepts_mode(runner):
        return runner(spec_path, cap, on_line, provider_mode=mode)
    log.warning("build runner takes no provider_mode; the mode is carried by the spec metadata only")
    return runner(spec_path, cap, on_line)


def _status_time(proposal: Any) -> str:
    from datetime import datetime
    for attr in ("updated", "updated_at", "decided_at", "created", "created_at"):
        value = getattr(proposal, attr, None)
        if isinstance(value, datetime):
            return value.isoformat()
        if value:
            return str(value)
    return utcnow().isoformat()


def _recorded_approval(proposal: Any) -> dict | None:
    """The approval on record: the proposal's approval dict, else its owner-set 'approved' status."""
    approval = getattr(proposal, "approval", None)
    if isinstance(approval, Mapping) and approval:
        return dict(approval)
    if getattr(proposal, "status", None) == "approved":
        return {"proposal_id": proposal.id, "by": "recorded approval (proposal status 'approved')",
                "at": _status_time(proposal)}
    return None


def record_build_spend(ctx: Any, proposal_id: str, mode: str, result: RunResult) -> None:
    """Record the run's spend per provider and mode, once per run id, and attribute each model call."""
    if not result.run_id:
        return
    try:
        from claudia import spend
        book = spend.book_for(ctx)
        if book is None:
            return
        run_dir = Path(result.state_path).parent if result.state_path else _runs_dir() / result.run_id
        calls = spend.read_run_calls(run_dir)
        if not calls and result.cost_known and result.final_cost > 0:
            calls = [{"model": "unknown", "provider": "unknown", "stage": "build",
                      "cost_usd": result.final_cost, "input_tokens": 0, "output_tokens": 0}]
        entry = book.record_run(result.run_id, proposal_id, mode, calls)
        previous = int(entry.get("previous_calls", 0) or 0)
        spend.log_calls(result.run_id, mode, calls[previous:], proposal_id=proposal_id)
    except Exception:  # spend bookkeeping must never break the job
        log.exception("could not record build spend for run %s", result.run_id)


def evolve_job(proposal: Proposal, ctx: Any, cap_usd: float | None = None, *,
               runner: Callable[..., RunResult] | None = None, deploy_after: bool = True,
               provider_mode: str | None = None) -> RunResult:
    """Run the Evolve job for an approved proposal with every gate applied in code.

    The provider mode is the explicit ``provider_mode``, else the one chosen on the approval card
    (``proposal.provider_mode``), else ``[evolve].provider_mode``. It is checked before any spend,
    recorded in the spec metadata and passed to the engine as ``--provider-mode``. A failed or
    escalated build is preserved and handed to the owner (top-up, package, resume); never retried.
    """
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
    moved.refuse(entry.name, getattr(entry, "folder", None), "build for it")          # 4.23.0: before any spending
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

    mode = _proposal_mode(proposal, settings, provider_mode)
    label = mode_label(mode)
    refuse_missing_keys(mode)  # R10: before any spend; never a silent switch of mode
    if not authorize_build(proposal_id=proposal.id, tier=tier, approval=_recorded_approval(proposal),
                           config_path=_claudia_toml()):
        raise PermissionError(f"Proposal {proposal.id} has no recorded approval; no build starts.")

    if limits is not None:
        limits.check_action("evolve")
        cap = limits.check_cap(cap_usd if cap_usd is not None else getattr(limits, "per_job_cap", 8.0))
        limits.check_evolve(entry.name, cap)
    else:
        cap = _cap_value(cap_usd if cap_usd is not None else 8.0)

    _set_attr(proposal, "provider_mode", mode)
    if getattr(proposal, "original_cap", None) is None:
        _set_attr(proposal, "original_cap", cap)
    spec_path = write_upgrade_spec(proposal, registry, settings=settings, guard=guard, provider_mode=mode)

    if config.is_dry_run():
        _log_event("dry_run_intent", action="triumvirate_build", proposal=proposal.id,
                   spec=str(spec_path), cap=cap, provider_mode=mode)
        say(f"[DRY RUN] Would run Triumvirate for {proposal.id} ({entry.name}) with cap ${cap:.2f}, "
            f"mode {label}.")
        return RunResult(dry_run=True, returncode=0)

    run_key = f"evolve:{proposal.id}"
    if limits is not None:
        limits.start_job(entry.name, run_key, cap)
    proposal.set_status("building", f"Triumvirate build, cap ${cap:.2f}, {label}")
    if store is not None:
        store.save(proposal)
    say(f"Building {proposal.id} for {entry.name} with Triumvirate (cap ${cap:.2f}, mode {label}).")

    def on_line(line: str) -> None:
        if _PROGRESS_RE.search(line):
            say(f"[{proposal.id}] {redact(line[:300])}")

    result = RunResult(error="Triumvirate run did not complete.")
    try:
        try:
            result = _call_runner(runner, spec_path, cap, on_line, mode)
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

    record_build_spend(ctx, proposal.id, mode, result)
    proposal.run_id = result.run_id
    if result.ok:
        proposal.version_folder = str(result.version_folder)
        proposal.set_status("built", f"cost ${result.final_cost:.2f}, {label}")
        if store is not None:
            store.save(proposal)
        say(f"Built {proposal.id}: {result.version_folder} (cost ${result.final_cost:.2f}, mode {label}).")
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
        try:
            from claudia import escalation
            escalation.open_escalation(proposal, result, ctx)
        except Exception:
            log.exception("could not open the escalation thread for %s", proposal.id)
            why = result.error
            if result.escalated:
                why = "Triumvirate needs you" + (
                    f" ({result.escalation_reason})" if result.escalation_reason else "")
            say(f"{proposal.id} stopped: {why}. Run id: {result.run_id or 'unknown'} ({label}). "
                f"The run is kept; reply !topup {proposal.id} <usd>, !package {proposal.id} or "
                f"!resume {proposal.id}. Nothing is retried automatically.")
    return result


_ = utcnow  # re-exported for callers that build timestamps alongside RunResult
