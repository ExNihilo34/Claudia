"""`python -m claudia doctor`: plain-language setup checks.

Reports what is missing or stale; never prints a secret's value.
"""

from __future__ import annotations

import importlib.util
import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from . import config
from . import provider_mode as modes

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
CODE_ROOT = Path(__file__).resolve().parent.parent
PROFILE_NAMES = ("anthropic_only", "tri_provider")
_ON = ("1", "true", "yes", "on")
_OFF = ("0", "false", "no", "off")


def _check_env() -> list[str]:
    problems: list[str] = []
    try:
        oracle = config.writer_name() == "oracle"
    except config.ConfigError as exc:
        problems.append(str(exc))
        oracle = False
    if oracle:
        from .oracle import DEFAULT_URL, address_problem
        if not os.environ.get("ORACLE_API_KEY", "").strip():
            problems.append("Oracle writes Claudia's words, but ORACLE_API_KEY is missing in .env. She cannot answer questions.")
        wrong = address_problem(os.environ.get("ORACLE_URL", "").strip() or DEFAULT_URL)
        if wrong:
            problems.append(f"ORACLE_URL in .env: {wrong}")
    for key, required, label in ENV_KEYS:
        if key == "ANTHROPIC_API_KEY" and oracle:
            required = False                            # builds that need it are checked on their own below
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


def _triumvirate_tomls(settings: Any) -> list[Path]:
    """The active builder settings file (Claudia's home) first, then the bundled one."""
    paths: list[Path] = []
    active = getattr(settings, "triumvirate_toml", None) if settings is not None else None
    if active is not None:
        paths.append(Path(active))
    bundled = CODE_ROOT / "config" / "triumvirate.toml"
    if all(p.resolve() != bundled.resolve() for p in paths):
        paths.append(bundled)
    return paths


def _missing_profiles(path: Path) -> list[str] | None:
    """Profile names absent from one triumvirate.toml; None when the file is absent or unreadable."""
    if not path.is_file():
        return None
    try:
        data = config.load_toml(path)
    except Exception as exc:
        log.warning("Could not read %s: %s", path, exc)
        return None
    profiles = data.get("profiles") if isinstance(data, dict) else None
    if not isinstance(profiles, dict):
        return list(PROFILE_NAMES)
    return [name for name in PROFILE_NAMES if not isinstance(profiles.get(name), dict) or not profiles.get(name)]


def _check_bundled_engine(settings: Any) -> list[str]:
    """The bundled engine package beside `claudia`, and both provider profiles in its settings."""
    problems: list[str] = []
    package = CODE_ROOT / "triumvirate" / "__init__.py"
    if not package.is_file():
        problems.append(f"The bundled Triumvirate engine is missing from my code folder ({package.parent}).")
    else:
        try:
            found = importlib.util.find_spec("triumvirate")
        except (ImportError, ValueError) as exc:
            found = None
            log.debug("find_spec(triumvirate) failed: %s", exc)
        if found is None or not found.origin:
            problems.append("The bundled Triumvirate package cannot be imported (run setup_and_test.bat).")
        else:
            try:
                same = Path(found.origin).resolve() == package.resolve()
            except OSError:
                same = False
            if not same:
                problems.append(
                    f"Python imports a different Triumvirate ({found.origin}) instead of the bundled one "
                    f"({package}); start me from my code folder."
                )

    readable: list[tuple[Path, list[str]]] = []
    for path in _triumvirate_tomls(settings):
        missing = _missing_profiles(path)
        if missing is not None:
            readable.append((path, missing))
    if not readable:
        problems.append("No readable config/triumvirate.toml was found, so the builder has no provider profiles.")
    elif not any(not missing for _path, missing in readable):
        path, missing = readable[0]
        names = ", ".join(f"[profiles.{m}]" for m in missing)
        problems.append(f"{path} has no {names}; add both provider profiles (see README).")
    return problems


def _claude_code_plan(settings: Any, environ: Mapping[str, str]) -> bool:
    """True when the builder's Anthropic roles may run on the Claude Code plan instead of the API key."""
    flag = str(environ.get("TRIUMVIRATE_CLAUDE_CODE", "")).strip().lower()
    if flag in _ON:
        return True
    if flag in _OFF:
        return False
    for path in _triumvirate_tomls(settings):
        if not path.is_file():
            continue
        try:
            data = config.load_toml(path)
        except Exception:
            continue
        section = data.get("claude_code") if isinstance(data, dict) else None
        if isinstance(section, dict) and section.get("enabled") is not None:
            value = section.get("enabled")
            if isinstance(value, str):
                return value.strip().lower() in _ON
            return bool(value)
    return False


def _default_mode(settings: Any) -> str:
    """The configured default build mode. Raises ValueError for an unknown configured value."""
    value = getattr(settings, "provider_mode", None) if settings is not None else None
    if value is not None and str(value).strip():
        return modes.normalise_mode(str(value))
    path = getattr(settings, "claudia_toml", None) if settings is not None else None
    if path is None:
        path = config.base_dir() / "config" / "claudia.toml"
    return modes.resolve_provider_mode(Path(path))


def _check_provider_modes(
    settings: Any, environ: Mapping[str, str] | None = None
) -> tuple[list[str], list[str]]:
    """(problems, readiness lines). anthropic_only and tri_provider readiness are reported separately."""
    env: Mapping[str, str] = os.environ if environ is None else environ
    problems: list[str] = []
    lines: list[str] = []

    plan = _claude_code_plan(settings, env)
    anthropic_missing = modes.missing_keys("anthropic_only", env)
    anthropic_ready = not anthropic_missing or plan
    if not anthropic_missing:
        lines.append("anthropic_only readiness: ready - the Anthropic key is set.")
    elif plan:
        lines.append("anthropic_only readiness: ready - the Claude Code plan is on (ANTHROPIC_API_KEY is not set).")
    else:
        lines.append(
            "anthropic_only readiness: NOT ready - ANTHROPIC_API_KEY is missing and the Claude Code plan is off."
        )

    tri_missing = modes.missing_keys("tri_provider", env)
    if not tri_missing:
        lines.append("tri_provider readiness: ready - the Anthropic, OpenAI and Gemini keys are all set.")
    else:
        lines.append(f"tri_provider readiness: NOT ready - missing {', '.join(tri_missing)}.")

    try:
        default = _default_mode(settings)
    except Exception as exc:
        problems.append(f"[evolve].provider_mode in config/claudia.toml is not valid: {exc}.")
        return problems, lines

    if default == "tri_provider":
        lines.append("Default build mode: tri_provider (needs the Anthropic, OpenAI and Gemini keys).")
        if tri_missing:
            problems.append(
                f"The default build mode tri_provider is not ready: missing {', '.join(tri_missing)}. "
                "Those builds will be refused (add the keys, or run !settings evolve.provider_mode anthropic_only)."
            )
    else:
        lines.append("Default build mode: anthropic_only (needs the Anthropic key or the Claude Code plan).")
        if not anthropic_ready:
            problems.append(
                "The default build mode anthropic_only is not ready: set ANTHROPIC_API_KEY in .env "
                "or switch on the Claude Code plan."
            )
    return problems, lines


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


def _check_agent(entry: Any, now: datetime, schedule: Any = None, info: list[str] | None = None) -> list[str]:
    problems: list[str] = []
    name = getattr(entry, "name", "?")
    away = _live(entry, now, schedule)
    if away is not None and away.state == "elsewhere":
        if info is not None:
            info.append(f"{name}: {away.schedule_words[:1].lower()}{away.schedule_words[1:]} (not a problem).")
        return problems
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
    # 3.3.1: the heartbeat and the state come from claudia.fleet (same files and keys as the panel and the watch,
    # including Morpheus's data\health.json and last_check) and follow the agent's schedule, if it has one.
    live = _live(entry, now, schedule)
    if live is None or live.health_path is None:     # nothing fleet could read: the 3.3.0 check, unchanged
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
    if live.calm:
        if info is not None:
            info.append(f"{name}: {live.schedule_words[:1].lower()}{live.schedule_words[1:]}; last heartbeat "
                        f"{_age(live.heartbeat_age_s)} (not a problem).")
    elif live.state == "missed":
        problems.append(f"{name}: {_fleet().missed_text(live, now)}")
    elif not live.running:
        minutes = int((live.heartbeat_age_s or 0) // 60)
        problems.append(f"{name}: last heartbeat is {minutes} minutes old - the agent may not be running.")
    return problems


def _fleet():
    from . import fleet
    return fleet


def _age(seconds: float | None) -> str:
    return _fleet().age_text(seconds)


def _live(entry: Any, now: datetime, schedule: Any) -> Any:
    """The agent as claudia.fleet sees it, or None if that could not be read (then the 3.3.0 check runs)."""
    try:
        return _fleet().inspect(Path(entry.folder), now=now, heartbeat_path=getattr(entry, "heartbeat_path", None),
                                registered=True, name=getattr(entry, "name", None), schedule=schedule)
    except Exception as exc:  # noqa: BLE001 - a doctor line must never crash the doctor
        log.debug("fleet.inspect failed for %s: %s", getattr(entry, "name", "?"), exc)
        return None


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
    problems.extend(_check_bundled_engine(settings))
    mode_problems, mode_lines = _check_provider_modes(settings)
    problems.extend(mode_problems)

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

    info: list[str] = []
    schedule = _schedule(settings)
    problems.extend(_fleet().schedule_problem_lines(schedule))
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
            problems.extend(_check_agent(entry, now, schedule, info))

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

    return (problems or [ALL_GOOD]) + info + mode_lines


def _schedule(settings: Any) -> Any:
    """The fleet's schedule file (3.3.1): <fleet folder>\\_schedules\\agent_schedule.toml, None if unreadable."""
    try:
        base = getattr(settings, "base_dir", None) if settings is not None else None
        root = Path(base).parent if base else config.base_dir().parent
        return _fleet().load_schedule(root)
    except Exception as exc:  # noqa: BLE001
        log.debug("schedule not read: %s", exc)
        return None
