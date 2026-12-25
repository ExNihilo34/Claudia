"""Picking up what a restart cut off. 4.19.0.

When the computer restarts, or Claudia does, in the middle of a build, the proposal used to say "Building" for ever: it
could not be continued and its money was missing from the week's budget. When it happened in the middle of a switch, the
new version ran and nothing recorded that, so there was no way back and no measurement.

Nothing here starts a build, spends money or switches a version. It looks at what is on the disk, writes down how it
stands and hands the choice to the owner.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import evolve, fleet
from .fleet import parse_ts, read_json

log = logging.getLogger(__name__)

WAIT = timedelta(minutes=15)             # as long as the deployer itself waits for a heartbeat
OVER = timedelta(minutes=20)             # by then a switch made from the command line has ended by itself


def _last_change(p: Any) -> datetime | None:
    rows = [h for h in p.history or [] if isinstance(h, dict)]
    return parse_ts(rows[-1].get("ts") or rows[-1].get("at")) if rows else None


def still_running(run_dir: Path) -> bool:
    """A build can outlive the Claudia that started it. It holds a lock on its folder for as long as it runs."""
    from triumvirate.pipeline import RunLock
    path = Path(run_dir) / ".lock"
    if not path.is_file():
        return False
    try:
        with open(path, "a+", encoding="utf-8") as fh:
            if not RunLock._try_lock(fh):
                return True
            RunLock._unlock(fh)
    except OSError:
        return True                      # cannot be opened: somebody has it
    return False


def _run_dir(p: Any, since: datetime, runs: Path) -> Path | None:
    if p.run_id and evolve.read_run_state(runs / str(p.run_id)) is not None:
        return runs / str(p.run_id)
    return evolve.find_run_dir(runs, Path(f"{p.id}_x.json"), since.timestamp())


def _booked(state: Any, pid: str) -> float:
    """What the week's budget already knows about this proposal."""
    total = 0.0
    for e in (getattr(state, "data", {}) or {}).get("evolve_history") or []:
        if isinstance(e, dict) and pid in str(e.get("key") or ""):
            try:
                total += float(e.get("cost") or 0)
            except (TypeError, ValueError):
                pass
    return total


def builds(ctx: Any, boot: datetime, runs: Path | None = None) -> list[str]:
    """Settle every build that an earlier Claudia started. Returns the ids that are still being built."""
    runs, going = Path(runs) if runs else evolve._runs_dir(), []
    for p in ctx.store.by_status("building"):
        since = _last_change(p)
        if since is None or since >= boot:            # this Claudia's own
            continue
        folder = _run_dir(p, since, runs)
        if folder is not None and still_running(folder):
            going.append(p.id)
            if not ctx.limits.in_flight():            # nothing else is built next to it
                ctx.limits.start_job(p.target_agent, f"evolve:{p.id}", None)
                ctx.say(f"{p.id} is still being built by the process an earlier Claudia started. I take it over when it is done.", key=f"recover:{p.id}:going")
            continue
        _settle(p, ctx, folder)
    return going


def _settle(p: Any, ctx: Any, folder: Path | None) -> None:
    mode = str(p.provider_mode or "")
    result = evolve.RunResult(run_id=folder.name if folder else None, returncode=0)
    state = evolve.read_run_state(folder) if folder else None
    if state:
        evolve.apply_run_state(result, state, folder)
    booked = _booked(ctx.state, p.id)
    spent = max(0.0, result.final_cost - booked) if result.cost_known else 0.0 if folder is None else None
    other = ctx.limits.in_flight()
    if other and p.id not in str(other.get("key")):    # leave the job that runs now alone
        ctx.state.record_evolve(p.target_agent, spent if spent is not None else float(p.original_cap or 0), when=ctx.now(), key=f"evolve:{p.id}")
    else:
        if not other:
            ctx.limits.start_job(p.target_agent, f"evolve:{p.id}", p.original_cap or None)
        ctx.limits.finish_job(p.target_agent, spent)
    evolve.record_build_spend(ctx, p.id, mode, result)
    if folder is None:                                # it never got as far as a folder, so there is nothing to continue
        p.approval = None
        p.set_status("awaiting_approval", "cut off before the build began; nothing was spent")
        ctx.store.save(p)
        ctx.say(f"{p.id} was cut off before its build began. Nothing was spent. It waits for you again: !approve {p.id}", key=f"recover:{p.id}:none")
        return
    p.run_id = folder.name
    if result.ok:
        p.version_folder = str(result.version_folder)
        p.set_status("built", f"finished while Claudia was away, cost ${result.final_cost:.2f}")
        ctx.store.save(p)
        ctx.say(f"{p.id} was finished while I was away: {Path(result.version_folder).name} (${result.final_cost:.2f}). It is not switched on: !deploy {p.id}",
                key=f"recover:{p.id}:built")
        return
    from . import escalation
    if not result.escalated:
        step = str((state or {}).get("stage") or "").replace("_", " ")
        result.error = "it was cut off when Claudia or the computer stopped" + (f", at the step \"{step}\"" if step else "") + "; what was done is kept"
    escalation.open_escalation(p, result, ctx)


def switches(ctx: Any, boot: datetime, now: datetime) -> int:
    """Settle every switch to a new version that was cut off before the deployer could write how it went."""
    from . import deployer
    path = deployer._history_path(ctx.guard, ctx.settings)
    data = read_json(path, {})
    if not isinstance(data, dict):
        return 0
    base, done, live = Path(ctx.settings.base_dir), 0, None
    for agent, rows in data.items():
        last = rows[-1] if isinstance(rows, list) and rows and isinstance(rows[-1], dict) else {}
        when = parse_ts(last.get("ts"))
        herself = agent.lower() == "claudia"               # 4.45.0: she hands over to the other version, which ends up here at once
        if not when or when >= boot or (now - when < OVER and not herself) or last.get("ok") or last.get("rolled_back") or last.get("manual_rollback") or last.get("cut_off"):
            continue
        try:
            entry = ctx.registry.get(agent)
            current = deployer._read_current(entry)
        except Exception:  # noqa: BLE001 - an agent that is no longer registered
            continue
        if current != last.get("to"):
            last["cut_off"] = "it never took effect"
            done += 1
            continue
        if live is None:
            live = fleet.discover(base.parent, base / "config" / "agents.toml", now=now)
        seen = fleet.find(live, agent)
        new, pid = str(last.get("new_version") or ""), last.get("proposal_id")
        if seen is not None and seen.running and (seen.version == new or not seen.version):
            last.update(ok=True, deployed_at=when.isoformat(), cut_off="it runs")
            _shipped(ctx, pid, last, when)
            if herself:
                ctx.say(f"I run on {new} now. !rollback {agent} takes me back.", key=f"recover:switch:{agent}:{when.isoformat()}")
                done += 1
                continue
            ctx.say(f"I was stopped while switching {agent} to {new}. It runs, so I wrote it down as switched on. !rollback {agent} takes it back.", key=f"recover:switch:{agent}:{when.isoformat()}")
        elif now - boot >= WAIT:
            last["cut_off"] = "it does not run"
            old = str(last.get("old_version") or "")
            ctx.say(f"I was stopped while switching {agent} to {new}, and {agent} gives no sign of life. I changed nothing. To go back: !rollback {agent} {old}".rstrip(),
                    key=f"recover:switch:{agent}:{when.isoformat()}")
        else:
            continue
        done += 1
    if done:
        ctx.guard.write_text(path, json.dumps(data, indent=2, default=str))
    return done


def _shipped(ctx: Any, pid: Any, record: dict, when: datetime) -> None:
    if not pid:
        return
    try:
        p = ctx.store.load(pid)
    except Exception:  # noqa: BLE001
        return
    if p.status not in ("built", "deploying"):
        return
    p.deployed_at, p.previous_folder = when.isoformat(), record.get("from")
    p.set_status("shipped", f"v{record.get('new_version')} deployed; Claudia was restarted meanwhile")
    ctx.store.save(p)


class Recovery:
    """Runs with every pass of the scheduler until there is nothing left to pick up."""

    def __init__(self, boot: datetime | None = None) -> None:
        self.boot, self.done = boot or datetime.now(timezone.utc), False

    def tick(self, ctx: Any, now: datetime) -> None:
        if self.done:
            return
        going = True
        try:
            going = bool(builds(ctx, self.boot))
        except Exception:  # noqa: BLE001
            log.exception("could not settle the builds that were cut off")
        try:
            switches(ctx, self.boot, now)
        except Exception:  # noqa: BLE001
            log.exception("could not settle the switches that were cut off")
        self.done = not going and now - self.boot > 2 * WAIT
