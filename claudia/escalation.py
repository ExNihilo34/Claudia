"""R12: what happens when a build fails, escalates or runs out of budget.

The run is preserved and never retried or deployed automatically. The proposal is marked
'escalated' and a thread offers the owner three options:
  * top up: at most 2x the original cap in total, and within the monthly top-up allowance;
  * package: a redacted folder under escalations/<id>/ that the owner takes to Claude by hand.
    Claudia never transmits it;
  * resume: the preserved run, in its ORIGINAL provider mode, within the remaining authorized budget.
Unanswered escalations get one reminder per reminder interval (deduplicated by window key).
"""

from __future__ import annotations

import json
import logging
import math
import re
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from claudia import config, evolve, spend
from claudia.proposals import Proposal, parse_ts, utcnow
from claudia.safety import is_secret_file, redact

log = logging.getLogger(__name__)

DEFAULT_MONTHLY_TOPUP_ALLOWANCE = 20.0
DEFAULT_PER_JOB_CAP = 8.0
TOPUP_FACTOR = 2.0  # cap + top-ups never exceed 2x the original cap
PACKAGE_FILE_MAX_BYTES = 200_000
PACKAGE_MAX_FILES = 40
PACKAGE_SUFFIXES = frozenset({".md", ".json", ".jsonl", ".txt", ".log", ".toml", ".csv"})
_TAIL_SUFFIXES = frozenset({".jsonl", ".log"})
_SAFE_RUN_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,120}$")
_EPS = 1e-9


class EscalationError(Exception):
    """A top-up, package or resume request was refused. The message is meant for the owner."""


def _log_event(kind: str, **fields: Any) -> None:
    try:
        from claudia.logjson import log_event
        log_event(kind, **fields)
    except Exception:
        log.info("event %s %s", kind, fields)


def _set(obj: Any, name: str, value: Any) -> None:
    try:
        setattr(obj, name, value)
    except (AttributeError, TypeError):
        log.debug("could not set %s", name)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _now(ctx: Any) -> datetime:
    clock = getattr(ctx, "now", None)
    if callable(clock):
        try:
            value = clock()
            if isinstance(value, datetime):
                return _aware(value)
        except Exception:
            pass
    return _aware(utcnow())


def _save(ctx: Any, proposal: Proposal) -> None:
    store = getattr(ctx, "store", None)
    if store is not None:
        store.save(proposal)


def _finite(value: Any, what: str) -> float:
    if isinstance(value, bool):
        raise EscalationError(f"The {what} must be a number of US dollars.")
    try:
        number = float(value)
    except (TypeError, ValueError):
        raise EscalationError(f"The {what} must be a number of US dollars, not {value!r}.") from None
    if not math.isfinite(number):
        raise EscalationError(f"The {what} must be a finite number.")
    return number


def _mode(proposal: Any) -> str | None:
    value = getattr(proposal, "provider_mode", None)
    return str(value) if value is not None and str(value).strip() else None


def _reason(result: Any) -> str:
    error = str(getattr(result, "error", "") or "")
    if getattr(result, "escalated", False):
        detail = str(getattr(result, "escalation_reason", "") or "")
        return "Triumvirate needs you" + (f" ({detail})" if detail else "")
    if "budget" in error.lower():
        return f"the build ran out of its budget ({error})"
    return error or "the build stopped"


def _thread_key(proposal: Any, run_id: str | None) -> str:
    history = getattr(proposal, "history", None)
    count = len(history) if isinstance(history, (list, tuple)) else 0
    return f"escalation:{proposal.id}:{run_id or 'norun'}:{count}"


def _open_thread(ctx: Any, title: str, text: str, key: str) -> str:
    messenger = getattr(ctx, "messenger", None)
    if messenger is None:
        log.info("no messenger; escalation %s not posted", key)
        return key
    opener = getattr(messenger, "open_thread", None)
    try:
        if callable(opener):
            ref = opener(title, text, key=key)
            if isinstance(ref, (str, int)) and not isinstance(ref, bool):
                return str(ref)
            return key
        messenger.send(None, text, key=key)
    except Exception:
        log.exception("could not post the escalation thread %s", key)
    return key


def _say(ctx: Any, text: str, key: str | None = None) -> None:
    messenger = getattr(ctx, "messenger", None)
    if messenger is None:
        return
    try:
        messenger.send(None, text, key=key)
    except Exception:
        log.exception("could not post escalation message")


def _original_cap(proposal: Any, ctx: Any) -> float:
    value = getattr(proposal, "original_cap", None)
    if value is None:
        limits = getattr(ctx, "limits", None)
        value = getattr(limits, "per_job_cap", None) if limits is not None else None
    if value is None:
        settings = getattr(ctx, "settings", None)
        value = getattr(settings, "per_job_cap", None) if settings is not None else None
    if value is None:
        value = DEFAULT_PER_JOB_CAP
    cap = _finite(value, "original cap")
    if cap < 0:
        raise EscalationError("The original cap cannot be negative.")
    return cap


def _already(proposal: Any) -> float:
    value = getattr(proposal, "topped_up", None)
    if value is None:
        return 0.0
    return max(0.0, _finite(value, "amount already topped up"))


def _allowance_left(ctx: Any) -> float:
    settings = getattr(ctx, "settings", None)
    allowance = getattr(settings, "monthly_topup_allowance", None) if settings is not None else None
    if allowance is None:
        allowance = DEFAULT_MONTHLY_TOPUP_ALLOWANCE
    total = max(0.0, _finite(allowance, "monthly top-up allowance"))
    book = spend.book_for(ctx)
    used = book.topups_this_month() if book is not None else 0.0
    return max(0.0, total - used)


def check_topup(original_cap: float, already_topped: float, requested: float,
                monthly_allowance_left: float) -> float:
    """Return the requested amount when allowed; otherwise raise EscalationError naming the maximum."""
    original = _finite(original_cap, "original cap")
    already = _finite(already_topped, "amount already topped up")
    amount = _finite(requested, "top-up")
    left = _finite(monthly_allowance_left, "monthly top-up allowance left")
    if original < 0 or already < 0 or left < 0:
        raise EscalationError("Caps, top-ups and allowances cannot be negative.")
    if amount <= 0:
        raise EscalationError("A top-up must be more than $0.00.")
    by_cap = max(0.0, original * TOPUP_FACTOR - original - already)
    allowed = max(0.0, min(by_cap, left))
    if amount > allowed + _EPS:
        raise EscalationError(
            f"Top-up of ${amount:.2f} refused: the allowed maximum is ${allowed:.2f}. "
            f"The 2x limit on the original ${original:.2f} cap leaves ${by_cap:.2f}, and the monthly "
            f"top-up allowance has ${left:.2f} left."
        )
    return amount


def _max_topup(proposal: Any, ctx: Any) -> float | None:
    try:
        original = _original_cap(proposal, ctx)
        by_cap = max(0.0, original * TOPUP_FACTOR - original - _already(proposal))
        return max(0.0, min(by_cap, _allowance_left(ctx)))
    except Exception:
        log.exception("could not work out the top-up maximum")
        return None


def open_escalation(proposal: Proposal, result: Any, ctx: Any) -> None:
    """Preserve the run, mark the proposal escalated and open the owner's options thread. No retry."""
    run_id = getattr(result, "run_id", None) or getattr(proposal, "run_id", None)
    if run_id:
        proposal.run_id = run_id
    reason = _reason(result)
    if proposal.status != "escalated":
        proposal.set_status("escalated", reason)
    mode = _mode(proposal)
    label = evolve.mode_label(mode)
    cost_known = bool(getattr(result, "cost_known", False))
    cost = float(getattr(result, "final_cost", 0.0) or 0.0)
    maximum = _max_topup(proposal, ctx)
    cost_text = f"${cost:.2f}" if cost_known else "unknown"
    max_text = f"up to ${maximum:.2f}" if maximum is not None else "within the 2x cap and monthly allowance"
    text = redact(
        f"{proposal.id} ({proposal.target_agent}) stopped: {reason}.\n"
        f"Run {run_id or 'unknown'} is preserved (mode {label}, spent {cost_text}). Nothing is retried "
        f"or deployed automatically. Choose one:\n"
        f"1. !topup {proposal.id} <usd> - add budget ({max_text}).\n"
        f"2. !package {proposal.id} - write escalations/{proposal.id}/ to take to Claude yourself.\n"
        f"3. !resume {proposal.id} - continue run {run_id or 'unknown'} in {label} mode with the "
        f"remaining authorized budget."
    )
    key = _thread_key(proposal, run_id)
    ref = _open_thread(ctx, f"{proposal.id} needs you", text, key)
    _set(proposal, "escalation_thread", ref)
    _set(proposal, "last_reminder", _now(ctx).isoformat())
    _save(ctx, proposal)
    _log_event("escalation_opened", proposal=proposal.id, run_id=run_id or "", provider_mode=mode or "",
               reason=reason)


def apply_topup(proposal: Proposal, amount: float, ctx: Any) -> str:
    """Authorize more budget for an escalated build. Refuses over 2x the cap or the monthly allowance."""
    if proposal.status != "escalated":
        raise EscalationError(f"{proposal.id} is '{proposal.status}', not escalated; only a stopped build "
                              f"can be topped up.")
    original = _original_cap(proposal, ctx)
    already = _already(proposal)
    value = check_topup(original, already, amount, _allowance_left(ctx))
    book = spend.book_for(ctx)
    if book is not None:
        book.record_topup(proposal.id, value)
    if getattr(proposal, "original_cap", None) is None:
        _set(proposal, "original_cap", original)
    _set(proposal, "topped_up", round(already + value, 6))
    _save(ctx, proposal)
    total = original + already + value
    label = evolve.mode_label(_mode(proposal))
    _log_event("topup", proposal=proposal.id, amount=value, authorized=total)
    return (f"Topped up {proposal.id} by ${value:.2f}. Its authorized budget is now ${total:.2f}. "
            f"Reply !resume {proposal.id} to continue run {proposal.run_id or 'unknown'} ({label}).")


def _safe_name(pid: str) -> str:
    name = re.sub(r"[^A-Za-z0-9_.\-]", "_", str(pid or "")).strip("._")
    if not name:
        raise EscalationError(f"Proposal id {pid!r} cannot name a package folder.")
    return name


def _read_limited(path: Path) -> str:
    size = path.stat().st_size
    with path.open("rb") as fh:
        if size > PACKAGE_FILE_MAX_BYTES:
            if path.suffix.lower() in _TAIL_SUFFIXES:
                fh.seek(size - PACKAGE_FILE_MAX_BYTES)
                data = fh.read()
                note = f"[... first {size - PACKAGE_FILE_MAX_BYTES} bytes left out ...]\n"
                return note + data.decode("utf-8", errors="replace")
            data = fh.read(PACKAGE_FILE_MAX_BYTES)
            return data.decode("utf-8", errors="replace") + "\n[... cut at the package size limit ...]\n"
        return fh.read().decode("utf-8", errors="replace")


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def make_package(proposal: Proposal, runs_dir: Path, out_root: Path) -> Path:
    """Write a redacted escalation package under <out_root>/<proposal id>/ and return its folder.

    It is never sent anywhere; the owner takes it to Claude manually.
    """
    out_root = Path(out_root)
    dest = out_root / _safe_name(proposal.id)
    if dest.resolve().parent != out_root.resolve():
        raise EscalationError("The package folder would leave the escalations folder.")
    dest.mkdir(parents=True, exist_ok=True)
    run_id = str(getattr(proposal, "run_id", "") or "")
    mode = _mode(proposal)
    copied: list[str] = []
    if run_id and _SAFE_RUN_ID_RE.match(run_id):
        run_dir = Path(runs_dir) / run_id
        if run_dir.is_dir():
            for src in sorted(run_dir.iterdir()):
                if len(copied) >= PACKAGE_MAX_FILES:
                    break
                if (not src.is_file() or src.suffix.lower() not in PACKAGE_SUFFIXES
                        or src.name.lower().startswith(".env") or is_secret_file(src)):
                    continue
                try:
                    _write(dest / "run" / src.name, redact(_read_limited(src)))
                    copied.append(src.name)
                except OSError:
                    log.warning("could not copy %s into the package", src.name)
    _write(dest / "proposal.md", redact(proposal.to_markdown()))
    label = evolve.mode_label(mode)
    readme = (
        f"# Escalation package for {proposal.id}\n\n"
        f"- Agent: {proposal.target_agent}\n"
        f"- Run id: {run_id or 'unknown'}\n"
        f"- Provider mode: {label}\n"
        f"- Files from the run: {len(copied)} (secrets redacted)\n\n"
        f"Claudia never sends this folder anywhere. To get help, open the Claude app yourself and give "
        f"it `proposal.md` and the files in `run/`. Ask what the build needs in order to finish.\n\n"
        f"When you know what to do, either reply `!topup {proposal.id} <usd>` and then "
        f"`!resume {proposal.id}` in #claudia, or resume the run yourself from Claudia's code folder:\n\n"
        f"    python -m triumvirate resume {run_id or '<RUN_ID>'} --provider-mode {mode or '<mode>'}\n\n"
        f"The run keeps its original provider mode.\n"
    )
    _write(dest / "README.md", redact(readme))
    manifest = {"proposal_id": proposal.id, "run_id": run_id, "provider_mode": mode or "",
                "files": copied, "created": utcnow().isoformat(),
                "note": "Local only. Never transmitted by Claudia."}
    _write(dest / "manifest.json", json.dumps(manifest, indent=2, ensure_ascii=False))
    _set(proposal, "escalation_package", str(dest))
    _log_event("escalation_package", proposal=proposal.id, run_id=run_id, files=len(copied), path=str(dest))
    return dest


def _original_mode(proposal: Any, run_dir: Path) -> str:
    mode = _mode(proposal)
    if mode is None:
        state = evolve.read_run_state(run_dir) or {}
        candidate = state.get("provider_mode")
        if not candidate and isinstance(state.get("spec"), dict):
            meta = state["spec"].get("metadata")
            candidate = meta.get("provider_mode") if isinstance(meta, dict) else None
        if not candidate:
            raise EscalationError(f"{proposal.id}'s original provider mode is not recorded, so it is not "
                                  f"resumed (Claudia never guesses a mode).")
        mode = str(candidate)
    return evolve.normalise_mode(mode)


def resume(proposal: Proposal, ctx: Any, *, runner: Callable[..., Any] | None = None) -> Any:
    """Resume the preserved run in its original mode, spending only the remaining authorized budget."""
    if proposal.status != "escalated":
        raise EscalationError(f"{proposal.id} is '{proposal.status}', not escalated; there is nothing to resume.")
    run_id = str(getattr(proposal, "run_id", "") or "")
    if not run_id or not _SAFE_RUN_ID_RE.match(run_id):
        raise EscalationError(f"{proposal.id} has no preserved run id to resume.")
    run_dir = evolve._runs_dir() / run_id
    mode = _original_mode(proposal, run_dir)
    label = evolve.mode_label(mode)
    evolve.refuse_missing_keys(mode)

    original = _original_cap(proposal, ctx)
    authorized = original + _already(proposal)
    spent = evolve._ledger_total(run_dir) or 0.0
    remaining = round(authorized - spent, 6)
    if remaining <= 0.005:
        raise EscalationError(f"{proposal.id} has used ${spent:.2f} of its ${authorized:.2f} authorized budget. "
                              f"Top up first with !topup {proposal.id} <usd>.")

    limits = getattr(ctx, "limits", None)
    agent = proposal.target_agent
    registry = getattr(ctx, "registry", None)
    if registry is not None:
        try:
            agent = registry.get(proposal.target_agent).name
        except Exception:
            agent = proposal.target_agent
    if limits is not None:
        limits.check_action("resume")
        left_fn = getattr(limits, "remaining_budget", None)
        if callable(left_fn):
            week_left = float(left_fn())
            if remaining > week_left + _EPS:
                raise EscalationError(f"Resuming {proposal.id} may cost up to ${remaining:.2f}, but the weekly "
                                      f"Evolve budget has ${week_left:.2f} left.")

    if config.is_dry_run():
        _log_event("dry_run_intent", action="triumvirate_resume", proposal=proposal.id, run_id=run_id,
                   cap=remaining, provider_mode=mode)
        _say(ctx, f"[DRY RUN] Would resume {proposal.id} (run {run_id}) in {label} mode with up to "
                  f"${remaining:.2f}.")
        return evolve.RunResult(dry_run=True, returncode=0, run_id=run_id)

    runner = runner or evolve.resume_triumvirate
    key = f"resume:{proposal.id}:{run_id}:{_now(ctx).isoformat()}"
    if limits is not None:
        limits.start_job(agent, key, remaining)
    proposal.set_status("building", f"resuming run {run_id}, {label}, up to ${remaining:.2f}")
    _save(ctx, proposal)
    _say(ctx, f"Resuming {proposal.id} (run {run_id}) in {label} mode with up to ${remaining:.2f}.")

    def on_line(line: str) -> None:
        if evolve._PROGRESS_RE.search(line):
            _say(ctx, f"[{proposal.id}] {redact(line[:300])}")

    result = evolve.RunResult(run_id=run_id, error="Triumvirate resume did not complete.")
    try:
        try:
            result = runner(run_id, remaining, mode, on_line)
        except subprocess.CalledProcessError as exc:
            parsed = getattr(exc, "run_result", None)
            if isinstance(parsed, evolve.RunResult):
                result = parsed
            else:
                result = evolve.RunResult(run_id=run_id, returncode=exc.returncode,
                                          error=f"Triumvirate exited with code {exc.returncode}.")
    finally:
        if limits is not None:
            delta = max(0.0, result.final_cost - spent) if result.cost_known else None
            limits.finish_job(agent, delta)

    if not result.run_id:
        result.run_id = run_id
    evolve.record_build_spend(ctx, proposal.id, mode, result)
    proposal.run_id = result.run_id
    if result.ok:
        proposal.version_folder = str(result.version_folder)
        proposal.set_status("built", f"resumed, total cost ${result.final_cost:.2f}, {label}")
        _save(ctx, proposal)
        _say(ctx, f"Resumed build {proposal.id} finished: {result.version_folder} (total cost "
                  f"${result.final_cost:.2f}, mode {label}). It is not deployed automatically; to deploy run: "
                  f"python -m claudia deploy {agent} \"{result.version_folder}\" --proposal {proposal.id}")
    else:
        open_escalation(proposal, result, ctx)
    return result


def _as_ts(value: Any) -> datetime | None:
    if isinstance(value, datetime):
        return _aware(value)
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        ts = parse_ts(value)
    except Exception:
        return None
    return _aware(ts) if ts is not None else None


def _escalated_at(proposal: Any) -> datetime | None:
    """When the proposal became escalated, from its history row (any key layout), else its timestamps."""
    history = getattr(proposal, "history", None)
    if isinstance(history, (list, tuple)):
        for item in reversed(history):
            if isinstance(item, dict):
                values = list(item.values())
            elif isinstance(item, (list, tuple)):
                values = list(item)
            else:
                continue
            if not any(isinstance(v, str) and v.strip().lower() == "escalated" for v in values):
                continue
            for value in values:
                ts = _as_ts(value)
                if ts is not None:
                    return ts
    for attr in ("updated", "updated_at", "status_at", "created_at", "created"):
        ts = _as_ts(getattr(proposal, attr, None))
        if ts is not None:
            return ts
    return None


def due_reminders(store: Any, state: Any, now: datetime, interval_hours: float) -> list[tuple[str, str]]:
    """(idempotency key, text) for each escalation unanswered for an interval; at most one per window.

    An interval of 0 (or less) turns reminders off. ``state`` is accepted for the scheduler's interface.
    """
    _ = state
    try:
        hours = float(interval_hours)
    except (TypeError, ValueError):
        return []
    if not math.isfinite(hours) or hours <= 0:
        return []
    period = timedelta(hours=hours)
    now = _aware(now)
    out: list[tuple[str, str]] = []
    for p in store.by_status("escalated"):
        last_raw = getattr(p, "last_reminder", None)
        last = parse_ts(last_raw) if last_raw else None
        last = _aware(last) if last is not None else _escalated_at(p)
        if last is None:
            _set(p, "last_reminder", now.isoformat())
            store.save(p)
            continue
        if now - last < period:
            continue
        window = int(now.timestamp() // period.total_seconds())
        key = f"escalation-reminder:{p.id}:{window}"
        label = evolve.mode_label(_mode(p))
        text = redact(f"Reminder: {p.id} ({p.target_agent}) is still waiting for you. Run "
                      f"{getattr(p, 'run_id', None) or 'unknown'} is preserved ({label}). Options: "
                      f"!topup {p.id} <usd> · !package {p.id} · !resume {p.id}.")
        _set(p, "last_reminder", now.isoformat())
        store.save(p)
        out.append((key, text))
    return out
