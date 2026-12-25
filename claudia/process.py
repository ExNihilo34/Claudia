"""Windows process control for registered agents and Task Scheduler registration."""

from __future__ import annotations

import logging
import os
import shlex
import subprocess
from pathlib import Path
from typing import Any, Callable

from claudia import config, moved

log = logging.getLogger(__name__)

TASK_NAME = "Claudia"
CMD_TIMEOUT = 30.0


class ProcessError(Exception):
    """Starting or stopping an agent failed."""


def _split_command(command: str | list[str] | tuple[str, ...]) -> list[str]:
    # The registry hands over a list (already split); older callers and tests pass one string.
    if isinstance(command, (list, tuple)):
        parts = [str(p).strip('"') for p in command if str(p).strip()]
    else:
        parts = [p.strip('"') for p in shlex.split(str(command or ""), posix=False)]
    if not parts:
        raise ProcessError("The registered start command is empty.")
    if parts[0].lower().endswith((".bat", ".cmd")):
        return ["cmd.exe", "/c", *parts]
    return parts


class ProcessControl:
    def __init__(self, *, dry_run: bool | None = None, popen: Callable[..., Any] = None,
                 run: Callable[..., Any] = None) -> None:
        self.dry_run = config.actions_blocked() if dry_run is None else dry_run
        self._popen = popen or subprocess.Popen
        self._run = run or subprocess.run
        self._pids: dict[str, int] = {}
        self.leave: Callable[[], None] | None = None          # set while Claudia's bot runs: she ends and is started again

    def stop(self, agent: Any) -> None:
        pid = self._pids.pop(agent.name, None)
        if self.dry_run:
            log.info("DRY RUN: would stop %s (pid %s)", agent.name, pid)
            return
        if pid is None:
            log.info("No tracked process for %s; it will be started fresh.", agent.name)
            return
        try:
            self._run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                      text=True, timeout=CMD_TIMEOUT)
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.warning("Could not stop %s: %s", agent.name, exc)

    def start(self, agent: Any) -> None:
        moved.refuse(agent.name, getattr(agent, "folder", None), "start it")            # 4.23.0: the last gate, whoever asks
        args = _split_command(agent.start_command)
        try:
            cwd = agent.current_folder()
        except Exception:
            cwd = Path(agent.folder)
        if not Path(cwd).is_dir():
            cwd = Path(agent.folder)
        if self.dry_run:
            log.info("DRY RUN: would start %s with %s in %s", agent.name, args, cwd)
            return
        flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) if os.name == "nt" else 0
        try:
            # hotfix 11: not Claudia's own .env values (her Discord token, API key, channel ids, DRY_RUN)
            proc = self._popen(args, cwd=str(cwd), creationflags=flags, env=config.agent_env())
        except OSError as exc:
            raise ProcessError(f"Could not start {agent.name}: {exc}") from exc
        pid = getattr(proc, "pid", None)
        if isinstance(pid, int):
            self._pids[agent.name] = pid
        log.info("Started %s", agent.name)

    def restart(self, agent: Any) -> None:
        moved.refuse(agent.name, getattr(agent, "folder", None), "restart it")
        if getattr(agent, "is_self", False) and not self.dry_run:          # 4.45.0: this started a second Claudia next to the first
            from claudia import one
            try:
                one.hold(Path(agent.folder), wait_s=0).close()
            except one.Already as exc:
                raise ProcessError(f"{exc} She restarts with !restart Claudia, or close her first.") from exc
        self.stop(agent)
        self.start(agent)


def _schtasks(args: list[str], run: Callable[..., Any] | None = None) -> tuple[int, str]:
    run = run or subprocess.run
    try:
        cp = run(["schtasks", *args], capture_output=True, text=True, timeout=CMD_TIMEOUT)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return cp.returncode, ((cp.stdout or "") + (cp.stderr or "")).strip()


def _powershell(script: str, run: Callable[..., Any] | None = None) -> tuple[int, str]:
    run = run or subprocess.run
    try:
        cp = run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
                 capture_output=True, text=True, timeout=CMD_TIMEOUT * 2)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, str(exc)
    return cp.returncode, ((cp.stdout or "") + (cp.stderr or "")).strip()


def install_startup(bat: Path, run: Callable[..., Any] | None = None) -> str:
    bat = Path(bat)
    if config.actions_blocked():
        return f"DRY RUN: would register logon task '{TASK_NAME}' running {bat} hidden."
    # schtasks /Create gives tasks a 72-hour execution limit, after which Windows kills them: a bot that must run
    # for weeks needs the limit off, which only the PowerShell cmdlets can set at creation time.
    import ntpath
    bat_text = str(bat).replace("'", "''")
    workdir = (ntpath.dirname(str(bat)) or ".").replace("'", "''")
    script = (
        f"$a = New-ScheduledTaskAction -Execute 'conhost.exe' -Argument ('--headless \"' + '{bat_text}' + '\"') "
        f"-WorkingDirectory '{workdir}'; "
        "$t = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME; "
        "$s = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable "
        "-ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) "
        "-MultipleInstances IgnoreNew; "
        "$p = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited; "
        f"Register-ScheduledTask -TaskName '{TASK_NAME}' -Action $a -Trigger $t -Settings $s -Principal $p -Force "
        "| Out-Null; 'ok'"
    )
    code, out = _powershell(script, run)
    if code == 0 and "ok" in out:
        return (f"Registered logon task '{TASK_NAME}': it starts {bat.name} hidden when you log on, "
                "with no run-time limit and automatic restart if it stops.")
    return f"Could not register the logon task: {out or 'PowerShell failed'}"


def uninstall_startup(run: Callable[..., Any] | None = None) -> str:
    if config.actions_blocked():
        return f"DRY RUN: would remove logon task '{TASK_NAME}'."
    code, out = _schtasks(["/Delete", "/TN", TASK_NAME, "/F"], run)
    if code == 0:
        return f"Removed logon task '{TASK_NAME}'."
    return f"Could not remove the logon task (maybe it was not there): {out or 'schtasks failed'}"


def startup_task_exists(run: Callable[..., Any] | None = None) -> bool:
    code, _ = _schtasks(["/Query", "/TN", TASK_NAME], run)
    return code == 0
