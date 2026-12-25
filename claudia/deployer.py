"""Deployer: backup, CURRENT repoint, restart, heartbeat watch and automatic rollback. No model."""

from __future__ import annotations

import json
import logging
import os
import re
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from claudia import config, files, moved, one, restarts
from claudia.proposals import parse_ts
from claudia.safety import redact

log = logging.getLogger(__name__)

HEARTBEAT_WINDOW = timedelta(minutes=15)
POLL_SECONDS = 10.0
KEEP_BACKUPS = 10


def _minutes(d: timedelta) -> str:
    s = round(d.total_seconds())
    return f"{s // 60} minutes" if s >= 120 else f"{s} seconds"


def patience(settings: Any = None) -> timedelta:
    """How long a new version has to give a sign of life: [deploy] heartbeat_timeout_s (4.20.0: until then it had no effect)."""
    try:
        return timedelta(seconds=min(900.0, max(10.0, float(settings.heartbeat_timeout_s))))
    except (AttributeError, TypeError, ValueError):
        return HEARTBEAT_WINDOW


def keep(settings: Any = None) -> int:
    """How many backups stay for each agent: [deploy] backups_keep."""
    try:
        return min(100, max(1, int(settings.backups_keep)))
    except (AttributeError, TypeError, ValueError):
        return KEEP_BACKUPS
BACKTEST_TIMEOUT = 1800.0
ALWAYS_GATED = frozenset({"zapp"})     # cannot be lowered from Discord or config
_SEMVER_RE = re.compile(r"(\d+\.\d+\.\d+)")
_ZIP_VERSION_RE = re.compile(r"_v(\d+\.\d+\.\d+)_", re.IGNORECASE)


class DeployError(Exception):
    """A deploy or rollback was refused before anything changed."""


@dataclass
class DeployResult:
    agent: str
    ok: bool = False
    rolled_back: bool = False
    urgent: bool = False
    dry_run: bool = False
    old_version: str = ""
    new_version: str = ""
    old_current: str | None = None
    new_current: str | None = None
    backup: str | None = None
    started_at: datetime | None = None
    restarted_at: datetime | None = None
    heartbeat_at: datetime | None = None
    finished_at: datetime | None = None
    message: str = ""
    events: list[str] = field(default_factory=list)
    provider_mode: str | None = None
    backtest: str | None = None


def _utc(dt: datetime) -> datetime:
    return dt.replace(tzinfo=timezone.utc) if dt.tzinfo is None else dt.astimezone(timezone.utc)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def heartbeat_time(path: Path) -> datetime | None:
    path = Path(path)
    if not path.is_file():
        return None
    try:
        raw = files.text(path).strip()
    except (OSError, ValueError):
        return None
    ts = None
    try:
        data = json.loads(raw) if raw else None
    except ValueError:
        data = raw
    if isinstance(data, dict):
        for key in ("ts", "timestamp", "time", "last_beat", "heartbeat", "updated"):
            if data.get(key):
                ts = data[key]
                break
    elif isinstance(data, str):
        ts = data
    parsed = None
    if ts is not None:
        try:
            parsed = parse_ts(ts)
        except Exception:
            parsed = None
    if parsed is None:
        try:
            parsed = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc)
        except OSError:
            return None
    return _utc(parsed)


def heartbeat_sign(path: Path) -> restarts.Sign:
    """Who gave the last sign of life, and when."""
    try:
        data = json.loads(files.text(path))
    except (OSError, ValueError):
        data = None
    data = data if isinstance(data, dict) else {}
    pid = data.get("pid")
    return restarts.Sign(heartbeat_time(path), pid if isinstance(pid, int) and not isinstance(pid, bool) else None, str(data.get("version") or ""))


def heartbeat_fresh(path: Path, since: datetime) -> bool:
    beat = heartbeat_time(path)
    return beat is not None and beat > _utc(since)


def _current_file(entry: Any) -> Path:
    cf = getattr(entry, "current_file", None)
    if callable(cf):
        cf = cf()
    return Path(cf) if cf else Path(entry.folder) / "CURRENT"


def _read_current(entry: Any) -> str | None:
    path = _current_file(entry)
    if path.is_file():
        from claudia.fleet import no_name
        try:
            value = files.text(path).strip()
        except (OSError, ValueError) as exc:
            raise DeployError(f"{path} cannot be read ({exc.__class__.__name__}). Nothing was changed.") from exc
        if no_name(value):
            raise DeployError(f"{path} is damaged: it holds no folder name. Nothing was changed.")
        return value or None
    return None


def _default_guard(registry: Any, settings: Any) -> Any:
    from claudia.safety import FileGuard
    base = Path(getattr(settings, "base_dir", None) or config.base_dir())
    backups = Path(getattr(settings, "backups_dir", None) or base.parent / "backups")
    specs_dir = Path(getattr(settings, "triumvirate_runs_dir", None) or base.parent / "Triumvirate_runs") / "specs"
    return FileGuard(base, backups, registry, extra_dirs=[specs_dir], dry_run=config.is_dry_run())


def _backups_dir(guard: Any, settings: Any) -> Path:
    for obj in (settings, guard):
        d = getattr(obj, "backups_dir", None) if obj is not None else None
        if d:
            return Path(d)
    return config.base_dir().parent / "backups"


def _history_path(guard: Any, settings: Any) -> Path:
    d = getattr(settings, "evolve_dir", None) if settings is not None else None
    if d:
        return Path(d) / "deploys.json"
    base = getattr(guard, "base", None) or config.base_dir()
    return Path(base) / "evolve" / "deploys.json"


def read_history(path: Path) -> dict:
    try:
        data = json.loads(files.text(path))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: [i for i in v if isinstance(i, dict)] for k, v in data.items() if isinstance(v, list)}


def find_deploy(history_path: Path, proposal_id: str) -> dict | None:
    for items in read_history(history_path).values():
        for item in reversed(items):
            if item.get("proposal_id") == proposal_id and item.get("ok"):
                return item
    return None


def _break_room_id(settings: Any) -> int | None:
    value = getattr(settings, "break_room_channel_id", None) if settings is not None else None
    value = value or os.environ.get("BREAK_ROOM_CHANNEL_ID")
    try:
        return int(value) if value else None
    except (TypeError, ValueError):
        return None


def _agent_config(entry: Any, settings: Any) -> dict:
    """The agent's own table from agents.toml (case-insensitive), plus gate attributes on the entry."""
    path = getattr(settings, "agents_toml", None) if settings is not None else None
    if path is None:
        path = config.base_dir() / "config" / "agents.toml"
    try:
        data = config.load_toml(Path(path))
    except Exception as exc:  # noqa: BLE001 - fail closed: an unreadable gate is never skipped
        raise DeployError(f"config/agents.toml cannot be read ({exc}); the backtest gate cannot be checked.") from exc
    info: dict = {}
    agents = data.get("agents") if isinstance(data, dict) else None
    if isinstance(agents, dict):
        for name, value in agents.items():
            if str(name).lower() == str(entry.name).lower() and isinstance(value, dict):
                info.update(value)
    for attr in ("backtest", "backtest_gate", "backtest_command"):
        value = getattr(entry, attr, None)
        if value is not None and not callable(value) and attr not in info:
            info[attr] = value
    return info


def backtest_gate(entry: Any, settings: Any = None) -> tuple[bool, str | None]:
    """(gate required, command) for an agent. Zapp's gate is always on; config can only switch gates on."""
    info = _agent_config(entry, settings)
    required = str(entry.name).lower() in ALWAYS_GATED
    command: str | None = None
    for key in ("backtest_gate", "backtest", "backtest_required"):
        value = info.get(key)
        if isinstance(value, bool):
            required = required or value
        elif isinstance(value, str) and value.strip():
            required = True
            command = command or value.strip()
        elif isinstance(value, dict):
            if value.get("enabled", value.get("required", True)) is not False:
                required = True
            cmd = value.get("command")
            if isinstance(cmd, str) and cmd.strip():
                command = command or cmd.strip()
    cmd = info.get("backtest_command")
    if isinstance(cmd, str) and cmd.strip():
        command = cmd.strip()
        required = True
    return required, command


def run_backtest(entry: Any, version_folder: Path, command: str, *, timeout: float = BACKTEST_TIMEOUT,
                 run: Callable[..., Any] | None = None) -> tuple[bool, str]:
    """Run an agent's backtest in the new version folder. (passed, short detail). Never raises."""
    version_folder = Path(version_folder)
    args = [a.strip('"') for a in shlex.split(command, posix=False)]
    if not args:
        return False, "empty backtest command"
    if args[0].lower() in ("python", "python.exe", "python3"):
        venv = version_folder / ".venv" / "Scripts" / "python.exe"
        args[0] = str(venv) if venv.is_file() else sys.executable
    runner = run or subprocess.run
    try:
        proc = runner(args, cwd=str(version_folder), capture_output=True, text=True, encoding="utf-8",
                      errors="replace", timeout=timeout, env=config.agent_env())
    except subprocess.TimeoutExpired:
        return False, f"timed out after {timeout:.0f} s"
    except OSError as exc:
        return False, f"could not start ({exc})"
    if proc.returncode == 0:
        return True, "passed"
    tail = " ".join(redact(((proc.stdout or "") + (proc.stderr or ""))[-400:]).split())
    return False, f"exit code {proc.returncode}: {tail}"


def _check_backtest(entry: Any, version_folder: Path, settings: Any, dry_run: bool,
                    backtest: Callable[[Any, Path], tuple[bool, str]] | None) -> str | None:
    """Apply the backtest gate. Returns a detail line when gated, None when no gate; raises DeployError."""
    required, command = backtest_gate(entry, settings)
    if not required:
        return None
    if backtest is not None:
        ok, detail = backtest(entry, version_folder)
    elif command is None:
        raise DeployError(f"{entry.name} has a backtest gate but no backtest command is registered in "
                          "config/agents.toml; deploy refused.")
    elif dry_run:
        log.info("DRY-RUN intended backtest for %s in %s: %s", entry.name, version_folder, command)
        return "dry run: backtest not run"
    else:
        ok, detail = run_backtest(entry, version_folder, command)
    if not ok:
        raise DeployError(f"{entry.name} failed its backtest gate ({detail}); deploy refused.")
    log.info("Backtest gate for %s: %s", entry.name, detail)
    return detail


def retained_backups(agent: str, *, settings: Any = None, guard: Any = None) -> list[Path]:
    """An agent's backup zips, newest first."""
    bdir = _backups_dir(guard, settings) / agent
    if not bdir.is_dir():
        return []
    return sorted(bdir.glob("*.zip"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)


def backup_version(path: Path) -> str | None:
    m = _ZIP_VERSION_RE.search(Path(path).name)
    return m.group(1) if m else None


def backup_target(entry: Any, version: str, *, settings: Any = None, guard: Any = None) -> str:
    """The CURRENT value for rolling back to a retained backup's version. Raises DeployError."""
    m = _SEMVER_RE.search(str(version or ""))
    if not m:
        raise DeployError(f"'{version}' is not a version like 1.2.0; use !rollback {entry.name} list.")
    want = m.group(1)
    zips = retained_backups(entry.name, settings=settings, guard=guard)
    matching = [z for z in zips if backup_version(z) == want]
    if not matching:
        from claudia.fleet import version_key
        have = sorted({v for v in (backup_version(z) for z in zips) if v}, key=version_key)
        raise DeployError(f"No retained backup of {entry.name} v{want}. Retained versions: "
                          f"{', '.join(have) or 'none'}.")
    home = Path(entry.folder)
    try:
        folders = sorted(home.parent.iterdir())
    except OSError as exc:
        raise DeployError(f"Cannot list {home.parent} ({exc}).") from exc
    for folder in folders:
        if folder == home or not folder.is_dir() or not folder.name.lower().startswith(str(entry.name).lower()):
            continue
        fm = _SEMVER_RE.search(folder.name)
        if fm and fm.group(1) == want:
            return folder.name
    raise DeployError(f"The v{want} folder of {entry.name} is no longer on disk; restore it from "
                      f"{matching[0].name} by hand first.")


class _Ops:
    """Shared helpers for deploy and rollback."""

    def __init__(self, agent: str, registry: Any, kw: dict) -> None:
        self.registry = registry
        self.entry = registry.get(agent)
        self.settings = kw.get("settings")
        self.guard = kw.get("guard") or _default_guard(registry, self.settings)
        if kw.get("proc") is None:
            from claudia.process import ProcessControl
            self.proc = ProcessControl()
        else:
            self.proc = kw["proc"]
        self.messenger = kw.get("messenger")
        self.store = kw.get("store")
        self.state = kw.get("state")
        self.limits = kw.get("limits")
        self.clock: Callable[[], datetime] = kw.get("clock") or _now
        self.sleep: Callable[[float], None] = kw.get("sleep") or time.sleep
        self.claudia_channel = kw.get("claudia_channel_id")
        self.dry_run = config.is_dry_run() or bool(getattr(self.guard, "dry_run", False))
        self.first: restarts.Sign | None = None
        self.old_reports = self.handed = False
        self.leaves = bool(getattr(self.entry, "is_self", False)) and not self.dry_run and getattr(self.proc, "leave", None) is not None

    def say(self, channel: int | None, text: str, key: str | None = None) -> None:
        if self.messenger is None:
            log.info("notice: %s", text)
            return
        try:
            self.messenger.send(channel, text, key=key)
        except Exception:
            log.exception("could not post notice")

    def save_state(self) -> None:
        if self.state is not None and hasattr(self.state, "save"):
            try:
                self.state.save()
            except Exception:
                log.exception("state save failed")

    def preflight(self) -> None:
        self.history()                                  # before anything is touched, not after the switch
        moved.refuse(self.entry.name, self.entry.folder, "switch versions of it")
        missing = self.entry.missing_fields()
        if missing:
            raise DeployError(f"{self.entry.name}'s registry entry is missing: {', '.join(missing)}.")
        if self.state is not None and self.state.is_blocked(self.entry.name):
            raise DeployError(f"{self.entry.name} is on hold after a failed rollback; the owner must act first.")
        if self.limits is not None:
            self.limits.check_deploy(self.entry.name)
        self.alone()

    def set_current(self, value: str | None, target: Path | None) -> None:
        path = _current_file(self.entry)
        if value is None:
            if path.exists():
                self.guard.unlink(path)
            return
        self.guard.write_text(path, value + "\n")
        if self.dry_run or target is None:
            return
        try:
            ok = self.entry.current_folder().resolve() == target.resolve()
        except OSError:
            ok = False
        if not ok and value != str(target):
            self.guard.write_text(path, str(target) + "\n")

    def alone(self) -> None:
        """Before Claudia changes her own version: nothing that this would cut off, and no second one."""
        if not getattr(self.entry, "is_self", False) or self.dry_run:
            return
        job = self.limits.in_flight() if self.leaves and self.limits is not None else None
        if job:
            raise DeployError(f"a build for {job.get('agent', 'an agent')} is running, and going to another version would cut it off. Ask me again when it is done")
        if not self.leaves:
            try:
                one.hold(Path(self.entry.folder), wait_s=0).close()
            except one.Already as exc:
                raise DeployError(f"{exc} Close her first, or let her do it: !deploy and !rollback in her window or in Discord.") from exc

    def go(self) -> None:
        if self.handed:
            self.proc.leave()

    def sign(self) -> restarts.Sign:
        try:
            return heartbeat_sign(self.entry.health_file())
        except Exception:  # noqa: BLE001 - nothing is known about it then
            return restarts.Sign()

    def wait_heartbeat(self, since: datetime, before: restarts.Sign | None = None) -> datetime | None:
        """The first heartbeat after `since` of another process than `before`. 4.45.0: the version that was replaced, still running
        because nothing had stopped it, could vouch for the new one."""
        deadline = since + patience(self.settings)
        self.old_reports = False
        while True:
            s = heartbeat_sign(self.entry.health_file())
            if s.beat is not None and s.beat > _utc(since):
                if before is None or restarts.is_new(before.pid, before.version, s):
                    return s.beat
                self.old_reports = True
            if self.clock() >= deadline:
                return None
            self.sleep(POLL_SECONDS)

    def hand_over(self, folder: Path, new: str, old: str) -> str:
        """Claudia herself: the other version shows that it can start, and only then does this one end. "" or why not."""
        wrong = one.trial(Path(self.entry.folder), folder)
        if not wrong:
            s = self.sign()
            restarts.write(Path(self.entry.folder), restarts.Restart(self.entry.name, self.clock().isoformat(), restarts.LIMIT_S,
                                                                     s.pid, old, True), self.guard)
            self.say(self.claudia_channel, f"I go from {old} to {new} now. I tell you when I am back.", key=f"handover:{new}:{self.clock().isoformat()}")
        return wrong

    def history(self) -> tuple[Path, dict]:
        """The record of every switch. 4.24.0: one that cannot be read used to count as empty and was then written over, and
        with it went the way back to every older version."""
        path = _history_path(self.guard, self.settings)
        if not path.is_file():
            return path, {}
        try:
            got = json.loads(files.read(path))
        except (OSError, ValueError) as exc:
            raise DeployError(f"The record of what was switched on cannot be read ({path}: {exc.__class__.__name__}). Nothing was changed. "
                              "Repair it, or move it away to start a new one.") from exc
        return path, got if isinstance(got, dict) else {}

    def save_history(self, path: Path, data: dict) -> None:
        self.guard.write_text(path, json.dumps(data, indent=2, default=str))

    def keep_history(self, path: Path, data: dict, result: DeployResult) -> None:
        """Like save_history, after the fact: what has happened has happened, and is reported as it is."""
        try:
            self.save_history(path, data)
        except Exception as exc:  # noqa: BLE001
            log.exception("could not write %s", path)
            result.events.append(f"The record of this could not be written ({path}: {exc.__class__.__name__}), so going back later has to be done by hand.")

    def mark_proposal(self, proposal: Any, status: str, note: str) -> None:
        if proposal is None:
            return
        proposal.set_status(status, note)
        if self.store is not None:
            self.store.save(proposal)

    def went_back(self, result: DeployResult, to: str) -> str:
        name = self.entry.name
        said = (f"{name} takes over as {to} now." if self.handed else f"{name} rolled back to {to}." if not result.urgent else
                f"{name} is set to {to} again, but it gives no sign of life. Look at it now." if result.rolled_back else f"{name} could NOT be set back to {to}. Look at it now.")
        return " ".join([said, *(e for e in result.events if e.startswith("The record "))])

    def restore(self, result: DeployResult, previous: str | None, why: str, proposal: Any) -> DeployResult:
        """Put the previous CURRENT back and restart; urgent notice if that fails too."""
        name, failed = self.entry.name, self.sign()
        if self.leaves:
            now_is = _read_current(self.entry)
            self.set_current(previous, None)
            wrong = self.hand_over(self.entry.current_folder(), previous or "the code in my own folder", now_is or "the code in my own folder")
            if wrong:
                self.set_current(now_is, None)
                raise DeployError(f"I stay on {now_is or 'this version'}, because {previous or 'the other one'} cannot start: {wrong}")
            result.rolled_back = self.handed = True
            self.mark_proposal(proposal, "rolled_back", why)
            return result
        try:
            self.set_current(previous, None)
        except Exception as exc:  # noqa: BLE001 - 4.45.0: this ended the switch without a word, with a version that does not start
            result.urgent = True
            if self.state is not None:
                self.state.block_agent(name)
            self.mark_proposal(proposal, "escalated", f"{why}; and CURRENT could not be put back")
            self.say(self.claudia_channel, f"URGENT: {name} does not run on {result.new_version or 'the new version'} ({why}), and I could not go back: its CURRENT file cannot be "
                     f"written ({exc.__class__.__name__}). Put {previous or 'the old folder name'} into {_current_file(self.entry)} and start {name}. "
                     f"I will not touch {name} until you act.", key=f"urgent:{name}:{self.clock().isoformat()}")
            self.save_state()
            return result
        result.rolled_back = True
        result.events.append(f"restored CURRENT to {previous or '(registered folder)'}")
        if self.state is not None:
            self.state.record_graduation_event(name, clean=False)
        self.mark_proposal(proposal, "rolled_back", why)
        first = getattr(self, "first", None)          # the version that ran before all this may simply never have stopped
        before = None if first is not None and first.pid is not None and first.pid == failed.pid else failed
        try:
            restart_at = self.clock()
            self.proc.restart(self.entry)
            beat = None if self.dry_run else self.wait_heartbeat(restart_at, before)
            if beat is None and not self.dry_run:
                raise RuntimeError("no heartbeat after the rollback restart")
        except Exception as exc:
            result.urgent = True
            if self.state is not None:
                self.state.block_agent(name)
            self.say(self.claudia_channel, f"URGENT: {name} rolled back but did not come back up ({exc}). "
                     f"I will not touch {name} until you act.", key=f"urgent:{name}:{restart_at.isoformat()}")
        else:
            self.say(self.claudia_channel, f"Rollback: {name} is back on {previous or 'its registered folder'} "
                     f"({why}).", key=f"rollback:{name}:{self.clock().isoformat()}")
        self.save_state()
        return result


def deploy(agent: str, version_folder: Path, registry: Any, *, guard: Any = None, proc: Any = None,
           messenger: Any = None, proposal: Any = None, clock: Callable[[], datetime] | None = None,
           sleep: Callable[[float], None] | None = None, store: Any = None, state: Any = None,
           settings: Any = None, limits: Any = None, claudia_channel_id: int | None = None,
           backtest: Callable[[Any, Path], tuple[bool, str]] | None = None) -> DeployResult:
    """Deploy a built version folder: backtest gate, backup, repoint CURRENT, restart, heartbeat watch,
    rollback on miss. The gate runs here so no caller can bypass it."""
    ops = _Ops(agent, registry, dict(guard=guard, proc=proc, messenger=messenger, clock=clock, sleep=sleep,
                                     store=store, state=state, settings=settings, limits=limits,
                                     claudia_channel_id=claudia_channel_id))
    ops.preflight()
    entry = ops.entry
    version_folder = Path(version_folder)
    if not version_folder.is_dir():
        raise DeployError(f"Version folder not found: {version_folder}")
    gate_detail = _check_backtest(entry, version_folder, ops.settings, ops.dry_run, backtest)

    from claudia.evolve import _VERSION_RE  # local import to avoid a cycle
    m = _VERSION_RE.search(version_folder.name)
    result = DeployResult(agent=entry.name, started_at=ops.clock(), dry_run=ops.dry_run)
    result.backtest = gate_detail
    mode = getattr(proposal, "provider_mode", None) if proposal is not None else None
    result.provider_mode = mode
    mode_note = ""
    if mode:
        try:
            from claudia.evolve import mode_label
            mode_note = f" [built in {mode_label(mode)} mode]"
        except Exception:  # noqa: BLE001
            mode_note = f" [built in {mode} mode]"
    result.old_version = entry.current_version() or "0.0.0"
    result.new_version = m.group(0) if m else version_folder.name
    previous = _read_current(entry)
    result.old_current = previous
    old_folder = entry.current_folder()
    new_value = (version_folder.name if version_folder.parent.resolve() == Path(entry.folder).parent.resolve()
                 else str(version_folder))
    result.new_current = new_value

    if ops.state is not None:
        ops.state.start_deploy(entry.name)
        ops.save_state()
    try:
        # 1. backup before any change
        bdir = _backups_dir(ops.guard, ops.settings) / entry.name
        stamp = _utc(result.started_at).strftime("%Y-%m-%d")
        zip_path = bdir / f"{entry.name}_v{result.old_version}_{_utc(result.started_at):%Y-%m-%d_%H%M%S}.zip"
        ops.guard.zip_folder(old_folder, zip_path)
        if zip_path.is_file() and old_folder.is_dir():          # 4.21.0: never switch on the strength of a backup that does not open
            from claudia import vault
            wrong, held = vault.test(zip_path)
            if wrong and (held or any(old_folder.iterdir())):
                raise DeployError(f"The backup of {entry.name} v{result.old_version} is no good. {wrong} Nothing was switched.")
        result.backup = str(zip_path)
        result.events.append(f"backup {zip_path.name}")
        if bdir.is_dir():
            zips = sorted(bdir.glob("*.zip"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)
            for old in zips[keep(ops.settings):]:
                try:
                    ops.guard.unlink(old)
                except OSError as exc:                      # open in another program: it goes next time
                    log.warning("could not remove the old backup %s: %s", old.name, exc)

        # 2. repoint CURRENT and restart. The record comes first: without it there is no way back.
        ops.first = ops.sign()
        hist_path, hist = ops.history()
        record = {"from": previous, "to": new_value, "old_version": result.old_version,
                  "new_version": result.new_version, "backup": result.backup,
                  "proposal_id": getattr(proposal, "id", None),
                  "tier": getattr(proposal, "tier", None), "ts": _utc(result.started_at).isoformat(),
                  "provider_mode": mode, "backtest": gate_detail,
                  "ok": False}
        hist.setdefault(entry.name, []).append(record)
        ops.save_history(hist_path, hist)
        try:
            ops.set_current(new_value, version_folder)
        except Exception as exc:  # noqa: BLE001
            hist[entry.name].remove(record)
            ops.keep_history(hist_path, hist, result)
            try:
                same = _read_current(entry) == previous
            except DeployError:
                same = False
            raise DeployError(f"CURRENT of {entry.name} could not be written ({exc.__class__.__name__}). "
                              + ("Nothing was switched." if same else f"Look at {_current_file(entry)}: it should say {previous or 'nothing'}.")) from exc

        if ops.dry_run:
            ops.proc.restart(entry)
            result.ok = True
            result.message = f"[DRY RUN] Would deploy {entry.name} v{result.new_version}; nothing was changed."
            result.finished_at = ops.clock()
            return result

        result.restarted_at = ops.clock()
        if ops.leaves:
            wrong = ops.hand_over(version_folder, result.new_version, result.old_version)
            if wrong:
                ops.set_current(previous, None)
                record["rolled_back"], result.rolled_back = True, True
                ops.keep_history(hist_path, hist, result)
                ops.mark_proposal(proposal, "rolled_back", f"it cannot start: {wrong}")
                result.message = f"I stay on {result.old_version}, because {result.new_version} cannot start: {wrong}.{mode_note}"
            else:
                result.message = f"{entry.name} v{result.new_version} takes over now.{mode_note}"       # the new one writes down that it runs
            result.ok, result.finished_at, ops.handed = not wrong, ops.clock(), not wrong
            return result
        restart_error = ""
        try:
            ops.proc.restart(entry)
            beat = ops.wait_heartbeat(result.restarted_at, ops.first)
        except Exception as exc:
            restart_error = str(exc)
            beat = None
        if beat is None:
            why = (f"restart failed: {restart_error}" if restart_error
                   else f"the old {entry.name} (process {ops.first.pid}) was never stopped" if ops.old_reports
                   else f"no heartbeat within {_minutes(patience(ops.settings))}")
            ops.restore(result, previous, why, proposal)
            record["rolled_back"] = True
            ops.keep_history(hist_path, hist, result)
            result.message = (f"{entry.name} v{result.new_version} rolled back: {why}.{mode_note}" if result.rolled_back else
                              f"{entry.name} v{result.new_version} does not run ({why}), and the way back failed. Look at it now.{mode_note}")
            result.finished_at = ops.clock()
            return result

        # 3. success
        result.heartbeat_at = beat
        result.ok = True
        record["ok"] = True
        record["deployed_at"] = _utc(result.restarted_at).isoformat()
        ops.keep_history(hist_path, hist, result)
        pid = getattr(proposal, "id", None) or "manual"
        summary = (getattr(proposal, "change", "") or "manual deploy").replace("\n", " ")[:200]
        line = f"- v{result.new_version} | {stamp} | {pid} | {summary}"
        try:
            ops.guard.append(Path(entry.folder) / "CHANGELOG.md", line + "\n")
        except OSError as exc:                                  # it runs; a line in a file does not change that
            log.warning("could not add to the changelog of %s: %s", entry.name, exc)
        if proposal is not None:   # the measurement scheduler and !rollback read these
            proposal.deployed_at = _utc(result.restarted_at).isoformat()
            proposal.previous_folder = previous
            proposal.version_folder = str(version_folder)
        ops.mark_proposal(proposal, "shipped", f"v{result.new_version} deployed")
        text = f"Shipped {entry.name} v{result.new_version} ({pid}): {summary}{mode_note}"
        ops.say(_break_room_id(ops.settings), text, key=f"ship:br:{entry.name}:{result.new_version}")
        ops.say(int(entry.channel_id) if entry.channel_id else None, text,
                key=f"ship:ch:{entry.name}:{result.new_version}")
        result.message = " ".join([text, *(e for e in result.events if e.startswith("The record "))])
        result.finished_at = ops.clock()
        return result
    finally:
        if ops.state is not None:
            ops.state.finish_deploy(entry.name)
            ops.save_state()
        ops.go()


def _rollback_to(ops: _Ops, version: str, reason: str | None) -> DeployResult:
    """Point CURRENT at a retained backup's version folder and restart (heartbeat-checked)."""
    entry = ops.entry
    value = backup_target(entry, version, settings=ops.settings, guard=ops.guard)
    previous = _read_current(entry)
    result = DeployResult(agent=entry.name, started_at=ops.clock(), dry_run=ops.dry_run,
                          old_current=previous, new_current=value)
    if ops.state is not None:
        ops.state.start_deploy(entry.name)
    try:
        ops.restore(result, value, reason or f"rollback to {value} requested", None)
        if not ops.dry_run:
            hist_path, hist = ops.history()
            hist.setdefault(entry.name, []).append({
                "from": previous, "to": value, "manual_rollback": True, "ok": False,
                "ts": _utc(result.started_at).isoformat(),
            })
            ops.keep_history(hist_path, hist, result)
        result.ok = not result.urgent
        result.message = ops.went_back(result, value)
        result.finished_at = ops.clock()
        return result
    finally:
        if ops.state is not None:
            ops.state.finish_deploy(entry.name)
            ops.save_state()
        ops.go()


def rollback(agent: str, registry: Any, **kw: Any) -> DeployResult:
    """Restore the CURRENT value from before the last deploy and restart the agent.

    With target=<version>, roll back to any retained backup's version instead.
    """
    ops = _Ops(agent, registry, kw)
    missing = ops.entry.missing_fields()
    if missing:
        raise DeployError(f"{ops.entry.name}'s registry entry is missing: {', '.join(missing)}.")
    moved.refuse(ops.entry.name, ops.entry.folder, "switch versions of it")
    if ops.limits is not None:
        ops.limits.check_deploy(ops.entry.name)
    ops.alone()
    if kw.get("target"):
        return _rollback_to(ops, str(kw["target"]), kw.get("reason"))
    hist_path, hist = ops.history()
    items = hist.get(ops.entry.name) or []
    # only deploys that actually went live can be undone; failed or already-restored ones are skipped
    live = [i for i in items if i.get("ok") and not i.get("rolled_back")]
    if not live:
        raise DeployError(f"No previous version of {ops.entry.name} is recorded, so there is nothing to roll back to.")
    last = live[-1]
    result = DeployResult(agent=ops.entry.name, started_at=ops.clock(), dry_run=ops.dry_run,
                          old_current=_read_current(ops.entry), new_current=last.get("from"))
    proposal = kw.get("proposal")
    if proposal is None and last.get("proposal_id") and ops.store is not None:
        try:
            proposal = ops.store.load(last["proposal_id"])
        except Exception:
            proposal = None
    if ops.state is not None:
        ops.state.start_deploy(ops.entry.name)
    try:
        ops.restore(result, last.get("from"), kw.get("reason", "rollback requested"), proposal)
        if not ops.dry_run:
            last["rolled_back"] = True
            last["rolled_back_at"] = _utc(ops.clock()).isoformat()
            ops.keep_history(hist_path, hist, result)
        result.ok = not result.urgent
        result.message = ops.went_back(result, last.get("from") or "its registered folder")
        result.finished_at = ops.clock()
        return result
    finally:
        if ops.state is not None:
            ops.state.finish_deploy(ops.entry.name)
            ops.save_state()
        ops.go()
