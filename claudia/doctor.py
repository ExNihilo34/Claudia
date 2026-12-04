"""`python -m claudia doctor`: plain-language setup checks.

Reports what is missing or stale; never prints a secret's value.
"""

from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from . import config

log = logging.getLogger(__name__)

ENV_KEYS: tuple[tuple[str, bool, str], ...] = (
    ("DISCORD_BOT_TOKEN", True, "Claudia's Discord bot token"),
    ("OWNER_DISCORD_ID", True, "your Discord user id"),
    ("CLAUDIA_CHANNEL_ID", True, "the #claudia channel id"),
    ("BREAK_ROOM_CHANNEL_ID", True, "the #break-room channel id"),
    ("ANTHROPIC_API_KEY", True, "the Anthropic API key"),
    ("OPENAI_API_KEY", False, "the OpenAI key (the builder's ChatGPT seat)"),
    ("GEMINI_API_KEY", False, "the Gemini key (the builder's Gemini seat)"),
)
NUMERIC_KEYS = ("OWNER_DISCORD_ID", "CLAUDIA_CHANNEL_ID", "BREAK_ROOM_CHANNEL_ID")
HEALTH_MAX_AGE = timedelta(minutes=5)
ALL_GOOD = "All checks passed: nothing missing or stale."


def _check_env() -> list[str]:
    problems: list[str] = []
    for key, required, label in ENV_KEYS:
        value = os.environ.get(key, "").strip()
        if not value:
            if required:
                problems.append(f"Missing in .env: {key} ({label}).")
            continue
        if key in NUMERIC_KEYS and not value.isdigit():
            problems.append(f"{key} in .env should be a number ({label}); copy it again from Discord.")
    return problems


def _check_triumvirate(settings: Any) -> list[str]:
    problems: list[str] = []
    tdir = getattr(settings, "triumvirate_dir", None) or config.triumvirate_dir()
    tpy = getattr(settings, "triumvirate_python", None) or config.triumvirate_python()
    tdir, tpy = Path(tdir), Path(tpy)
    if not tdir.is_dir():
        problems.append(f"The builder's folder was not found: {tdir}.")
    if tdir.is_dir() and config.builder_is_builtin() and not (tdir / "triumvirate" / "__init__.py").is_file():
        problems.append(f"The builder package is missing from my code folder ({tdir}\\triumvirate).")
    if not tpy.is_file():
        problems.append(
            f"The builder's Python was not found: {tpy} (run setup_and_test.bat in my code folder to create its .venv)."
        )
    return problems


def _command_target(cmd: Any) -> Path | None:
    """The file a start command runs, if it names one."""
    if isinstance(cmd, (list, tuple)):
        first = str(cmd[0]) if cmd else ""
    else:
        text = str(cmd or "").strip()
        if text.startswith('"'):
            end = text.find('"', 1)
            first = text[1:end] if end > 0 else text.strip('"')
        else:
            lowered = text.lower()
            first = text
            for suffix in (".bat", ".cmd", ".exe", ".py", ".ps1"):
                idx = lowered.find(suffix)
                if idx > 0:
                    first = text[: idx + len(suffix)]
                    break
    first = first.strip()
    if not first:
        return None
    p = Path(first)
    if p.suffix.lower() in (".bat", ".cmd", ".exe", ".py", ".ps1") and p.is_absolute():
        return p
    return None


def _check_agent(entry: Any, now: datetime) -> list[str]:
    problems: list[str] = []
    name = getattr(entry, "name", "?")
    try:
        missing = list(entry.missing_fields())
    except Exception as exc:
        missing = []
        problems.append(f"{name}: could not read its registry entry ({exc}).")
    if missing:
        problems.append(f"{name}: config/agents.toml is missing {', '.join(missing)}.")

    folder = getattr(entry, "folder", None)
    if folder and not Path(folder).is_dir():
        problems.append(f"{name}: folder not found: {folder}.")
    try:
        current = entry.current_folder()
        if folder and Path(current) != Path(folder) and not Path(current).is_dir():
            problems.append(f"{name}: its CURRENT file points to a folder that does not exist: {current}.")
    except Exception as exc:
        problems.append(f"{name}: could not read its CURRENT file ({exc}).")

    target = _command_target(getattr(entry, "start_command", None))
    if target is not None and not target.is_file():
        problems.append(f"{name}: start command file not found: {target}.")

    channel = getattr(entry, "channel_id", None)
    try:
        if not channel or int(channel) <= 0:
            problems.append(f"{name}: no Discord channel id set in config/agents.toml.")
    except (TypeError, ValueError):
        problems.append(f"{name}: the channel id in config/agents.toml is not a number.")

    try:
        health = Path(entry.health_file())
    except Exception as exc:
        problems.append(f"{name}: could not work out where its health.json is ({exc}).")
        return problems
    if not health.is_file():
        problems.append(
            f"{name}: no health.json at {health} - apply the heartbeat patch (docs/HEARTBEAT_PATCH.md) "
            "or start the agent."
        )
    else:
        stamp = _heartbeat_time(health)
        if stamp is None:
            problems.append(f"{name}: health.json at {health} has no readable timestamp.")
        elif now - stamp > HEALTH_MAX_AGE:
            minutes = int((now - stamp).total_seconds() // 60)
            problems.append(f"{name}: last heartbeat is {minutes} minutes old - the agent may not be running.")
    return problems


def _heartbeat_time(path: Path) -> datetime | None:
    try:
        from .deployer import heartbeat_time

        return heartbeat_time(path)
    except Exception as exc:
        log.debug("heartbeat_time failed for %s: %s", path, exc)
        return None


def run_doctor(
    ctx: Any = None,
    *,
    task_check: Callable[[], bool] | None = None,
    now: datetime | None = None,
) -> list[str]:
    """Return plain-language lines describing what is missing or stale."""
    now = now or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    problems: list[str] = []

    settings = getattr(ctx, "settings", None) if ctx is not None else None
    if settings is None:
        try:
            settings = config.load_settings()
        except Exception as exc:
            problems.append(f"config/claudia.toml could not be read: {exc}.")
            settings = None

    problems.extend(_check_env())
    problems.extend(_check_triumvirate(settings))

    registry = getattr(ctx, "registry", None) if ctx is not None else None
    if registry is None:
        try:
            from .registry import Registry

            agents_toml = getattr(settings, "agents_toml", None) or (config.base_dir() / "config" / "agents.toml")
            if not Path(agents_toml).is_file():
                problems.append(f"Fleet registry not found: {agents_toml}.")
            registry = Registry.load(Path(agents_toml))
        except Exception as exc:
            problems.append(f"config/agents.toml could not be read: {exc}.")
            registry = None

    if registry is not None:
        try:
            names = registry.fleet()
        except Exception as exc:
            names = []
            problems.append(f"Could not list registered agents: {exc}.")
        if not names:
            problems.append("No agents are registered in config/agents.toml.")
        for name in names:
            try:
                entry = registry.get(name)
            except Exception as exc:
                problems.append(f"{name}: registry entry unreadable ({exc}).")
                continue
            problems.extend(_check_agent(entry, now))

    if task_check is None:
        from .process import startup_task_exists

        task_check = startup_task_exists
    try:
        if not task_check():
            problems.append(
                "The startup task is not installed, so Claudia will not start at logon "
                "(run: python -m claudia install-startup)."
            )
    except Exception as exc:
        problems.append(f"Could not check the startup task: {exc}.")

    return problems or [ALL_GOOD]
