"""Configuration loading for Claudia.

Secrets come only from environment variables or the ``.env`` file in Claudia's home
folder (v3: the settings folder ``C:\\AI Agent\\Claudia``; the code lives beside it in a
versioned folder such as ``Claudia_v3.0.0``). Parent folders are never searched. Numbers from config files are validated as finite and within bounds.
"""

from __future__ import annotations

import logging
import math
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from claudia import files

log = logging.getLogger(__name__)

HOME_FOLDER_NAME = "Claudia"   # the home (settings, keys, state, logs) beside the versioned code folders
DEFAULT_MODEL = "claude-haiku-4-5"
DEFAULT_PROVIDER_MODE = "anthropic_only"
DEFAULT_MONTHLY_TOPUP_ALLOWANCE = 10.0
DEFAULT_ACTIONS_PER_RUN = 10
DEFAULT_ACTIONS_PER_DAY = 25

_TRUE = {"1", "true", "yes", "on"}

# Names that load_env() put into os.environ from Claudia's own .env (upper case: Windows names are case-blind).
# Every process Claudia starts inherited them, so an agent whose .env loader does not override variables that
# already exist ran with Claudia's values: on 2026-11-12 Key 2.0.1 logged in to Discord with her bot token.
# agent_env() leaves them out (2.0.0 hotfix 11).
_FROM_ENV_FILE: set[str] = set()


class ConfigError(ValueError):
    """Raised when a configuration value is missing, malformed or out of bounds."""


def _package_folder() -> Path:
    """Claudia's own agent folder (parent of the package directory)."""
    return Path(__file__).resolve().parent.parent


def base_dir() -> Path:
    """Claudia's working folder. CLAUDIA_HOME may override it (used by tests and portable setups)."""
    override = os.environ.get("CLAUDIA_HOME", "").strip()
    if override:
        return Path(override)
    pkg = _package_folder()
    # v3 layout: code in C:\AI Agent\Claudia_v3.0.0, home in C:\AI Agent\Claudia. Never guessed in tests.
    if not is_sandbox() and not os.environ.get("PYTEST_CURRENT_TEST"):
        home = pkg.parent / HOME_FOLDER_NAME
        if home != pkg and pkg.name.lower().startswith("claudia_v") and (home / "config").is_dir():
            return home
    return pkg


def is_sandbox() -> bool:
    return os.environ.get("TRIUMVIRATE_SANDBOX", "").strip().lower() in _TRUE


def is_dry_run() -> bool:
    """True when DRY_RUN=1 (or true/yes/on) is set."""
    return os.environ.get("DRY_RUN", "").strip().lower() in _TRUE


def actions_blocked() -> bool:
    """True when adapters must refuse real external actions (dry-run or test sandbox)."""
    return is_dry_run() or is_sandbox()


WRITERS = ("claude", "oracle")


def writer_name() -> str:
    """CLAUDIA_WRITER: who writes Claudia's own words. Blank means Claude, as always."""
    name = os.environ.get("CLAUDIA_WRITER", "").strip().lower() or "claude"
    if name not in WRITERS:
        raise ConfigError(f"CLAUDIA_WRITER in .env must be one of: {', '.join(WRITERS)}.")
    return name


def load_env(base: Path | None = None) -> None:
    """Load KEY=VALUE pairs from <Claudia folder>/.env without overriding existing variables.

    Only the given folder (default: the package's own agent folder) is read; no parent search.
    Skipped entirely inside the Triumvirate test sandbox.
    """
    if is_sandbox():
        log.info("Sandbox mode: not reading any .env file.")
        return
    folder = base if base is not None else base_dir()
    env_path = folder / ".env"
    if not env_path.is_file():
        return
    try:
        text = files.text(env_path)
    except (OSError, ValueError) as exc:
        log.warning("Could not read .env: %s", exc.__class__.__name__)
        return
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
            value = value[1:-1]
        if key and key not in os.environ:
            os.environ[key] = value
            _FROM_ENV_FILE.add(key.upper())


def agent_env(environ: dict[str, str] | None = None) -> dict[str, str]:
    """The environment for an agent Claudia starts: hers, without the variables her own .env added.

    Variables that were already set before Claudia read her .env (Windows' own, the user's) are kept, so the
    agent gets the same environment as when it is started by hand, and reads its own token from its own .env.
    """
    source = os.environ if environ is None else environ
    return {k: v for k, v in source.items() if k.upper() not in _FROM_ENV_FILE}


def triumvirate_dir() -> Path:
    """Where the builder (the former Triumvirate program) lives. Since v3 it is part of Claudia: the
    ``triumvirate`` package sits beside the ``claudia`` package in her own code folder. CLAUDIA_BUILDER_DIR
    may point elsewhere (tests). The old TRIUMVIRATE_DIR setting is deliberately ignored, so a leftover
    line in .env cannot send builds back to the retired stand-alone program."""
    value = os.environ.get("CLAUDIA_BUILDER_DIR", "").strip()
    return Path(value) if value else _package_folder()


def builder_is_builtin() -> bool:
    return not os.environ.get("CLAUDIA_BUILDER_DIR", "").strip()


def triumvirate_python() -> Path:
    """The Python that runs builds: the code folder's own .venv, else (built-in builder only) this Python."""
    venv = triumvirate_dir() / ".venv" / "Scripts" / "python.exe"
    if not venv.exists() and builder_is_builtin():
        import sys
        return Path(sys.executable)
    return venv


def runs_dir_default() -> Path:
    """Build runs stay where they have always been: the Triumvirate_runs folder beside the agents."""
    if builder_is_builtin():
        return base_dir().parent / "Triumvirate_runs"
    return triumvirate_dir().parent / "Triumvirate_runs"


def load_toml(path: Path) -> dict:
    """Read a TOML file; a missing file gives {}. Malformed files raise ConfigError."""
    path = Path(path)
    if not path.is_file():
        return {}
    try:
        return files.toml(path)
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{path.name} is not a text file any more; it is damaged.") from exc
    except tomllib.TOMLDecodeError as exc:
        raise ConfigError(f"{path.name} is not valid TOML: {exc}") from exc


def _num(section: dict, key: str, default: float, lo: float, hi: float) -> float:
    value = section.get(key, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ConfigError(f"Setting '{key}' must be a number, got {value!r}.")
    value = float(value)
    if not math.isfinite(value):
        raise ConfigError(f"Setting '{key}' must be a finite number.")
    if value < lo or value > hi:
        raise ConfigError(f"Setting '{key}' = {value} is outside the allowed range {lo}..{hi}.")
    return value


def _int(section: dict, key: str, default: int, lo: int, hi: int) -> int:
    value = _num(section, key, default, lo, hi)
    if value != int(value):
        raise ConfigError(f"Setting '{key}' must be a whole number.")
    return int(value)


def _optional_num(section: dict, key: str, lo: float, hi: float) -> float | None:
    """A number when the key is present (zero allowed when lo is 0), None when it is absent."""
    if section.get(key) is None:
        return None
    return _num(section, key, 0.0, lo, hi)


def _bool(section: dict, key: str, default: bool) -> bool:
    value = section.get(key)
    if value is None:
        return default
    if not isinstance(value, bool):
        raise ConfigError(f"Setting '{key}' must be true or false, got {value!r}.")
    return value


def _provider_mode(section: dict) -> str:
    """[evolve].provider_mode, validated; anthropic_only when unset or blank."""
    from .provider_mode import normalise_mode

    raw = section.get("provider_mode")
    if raw is None:
        return DEFAULT_PROVIDER_MODE
    if not isinstance(raw, str):
        raise ConfigError(f"Setting 'provider_mode' must be text, got {raw!r}.")
    if not raw.strip():
        return DEFAULT_PROVIDER_MODE
    try:
        return normalise_mode(raw)
    except ValueError as exc:
        raise ConfigError(f"Setting 'provider_mode': {exc}") from exc


def _env_id(name: str) -> int:
    raw = os.environ.get(name, "").strip()
    if raw.isdigit():
        return int(raw)
    return 0


@dataclass
class Settings:
    """All runtime settings. Path helpers below are properties (no call parentheses)."""

    base_dir: Path
    config_dir: Path
    triumvirate_dir: Path
    triumvirate_python: Path
    triumvirate_runs_dir: Path
    backups_dir: Path
    job_cap_usd: float = 8.0
    weekly_evolve_budget_usd: float = 15.0
    monthly_model_cap_usd: float = 10.0
    evolves_per_agent_per_week: int = 2
    max_jobs_in_flight: int = 1
    model: str = DEFAULT_MODEL
    model_input_usd_per_mtok: float = 1.0
    model_output_usd_per_mtok: float = 5.0
    model_max_tokens: int = 1024
    heartbeat_timeout_s: float = 900.0
    heartbeat_poll_s: float = 10.0
    backups_keep: int = 10
    scribe_hour: int = 6
    scribe_window_hours: float = 24.0
    reminder_hours: float = 24.0
    certification_hours: float = 48.0
    graduation_threshold: int = 10
    graduation_veto_hours: float = 24.0
    measure_days: int = 7
    dedup_days: int = 30
    provider_mode: str = DEFAULT_PROVIDER_MODE
    auto_approve_tier0: bool = False
    monthly_topup_allowance: float = DEFAULT_MONTHLY_TOPUP_ALLOWANCE
    monthly_model_cap: float | None = None
    reminder_interval_hours: float = 24.0
    actions_per_run: int = DEFAULT_ACTIONS_PER_RUN
    actions_per_day: int = DEFAULT_ACTIONS_PER_DAY
    dry_run: bool = False
    owner_id: int = 0
    claudia_channel_id: int = 0
    break_room_channel_id: int = 0
    extra: dict = field(default_factory=dict)

    @property
    def state_path(self) -> Path:
        return self.base_dir / "state.json"

    @property
    def logs_dir(self) -> Path:
        return self.base_dir / "logs"

    @property
    def proposals_dir(self) -> Path:
        return self.base_dir / "proposals"

    @property
    def queue_dir(self) -> Path:
        return self.base_dir / "proposals" / "queue"

    @property
    def evolve_dir(self) -> Path:
        return self.base_dir / "evolve"

    @property
    def evolve_log(self) -> Path:
        return self.base_dir / "evolve" / "log.jsonl"

    @property
    def stop_file(self) -> Path:
        return self.base_dir / "STOP"

    @property
    def agents_toml(self) -> Path:
        return self.config_dir / "agents.toml"

    @property
    def tiers_toml(self) -> Path:
        return self.config_dir / "tiers.toml"

    @property
    def locked_toml(self) -> Path:
        return self.config_dir / "locked.toml"

    @property
    def claudia_toml(self) -> Path:
        return self.config_dir / "claudia.toml"

    @property
    def triumvirate_toml(self) -> Path:
        return self.config_dir / "triumvirate.toml"

    @property
    def escalations_dir(self) -> Path:
        return self.base_dir / "escalations"

    @property
    def action_limits_path(self) -> Path:
        return self.base_dir / "evolve" / "action_limits.json"

    @property
    def build_spend_path(self) -> Path:
        return self.base_dir / "evolve" / "build_spend.json"

    @property
    def specs_dir(self) -> Path:
        return self.triumvirate_runs_dir / "specs"

    @property
    def startup_bat(self) -> Path:
        return self.base_dir / "start_claudia.bat"


def _topup_allowance(evolve: dict) -> float:
    """The shipped claudia.toml names this limit monthly_topup_allowance_usd, but until 4.0.0 only the short name was
    read, so a changed limit was ignored and the default stayed in force. Both names count; with both, the lower one."""
    names = [n for n in ("monthly_topup_allowance_usd", "monthly_topup_allowance") if n in evolve]
    return min((_num(evolve, n, DEFAULT_MONTHLY_TOPUP_ALLOWANCE, 0.0, 10000.0) for n in names),
               default=DEFAULT_MONTHLY_TOPUP_ALLOWANCE)


def load_settings(base: Path | None = None) -> Settings:
    """Build Settings from config/claudia.toml and the environment."""
    root = Path(base) if base is not None else base_dir()
    config_dir = root / "config"
    data = load_toml(config_dir / "claudia.toml")
    limits = data.get("limits", {}) or {}
    model = data.get("model", {}) or {}
    deploy = data.get("deploy", {}) or {}
    paths = data.get("paths", {}) or {}
    sched = data.get("schedule", {}) or {}
    evolve = data.get("evolve", {}) or {}
    if not isinstance(evolve, dict):
        raise ConfigError("[evolve] in claudia.toml must be a table.")

    reminder_hours = _num(sched, "reminder_hours", 24.0, 1.0, 168.0)
    reminder_interval = _optional_num(evolve, "reminder_interval_hours", 0.1, 720.0)

    tdir = triumvirate_dir()
    runs_raw = str(paths.get("triumvirate_runs_dir", "") or "").strip()
    runs_dir = Path(runs_raw) if runs_raw else (root.parent if builder_is_builtin() else tdir.parent) / "Triumvirate_runs"
    backups_raw = str(paths.get("backups_dir", "") or "").strip()
    backups = Path(backups_raw) if backups_raw else root.parent / "backups"

    model_name = os.environ.get("CLAUDIA_MODEL", "").strip() or str(model.get("name", DEFAULT_MODEL)).strip()
    if not model_name:
        model_name = DEFAULT_MODEL

    settings = Settings(
        base_dir=root,
        config_dir=config_dir,
        triumvirate_dir=tdir,
        triumvirate_python=triumvirate_python(),
        triumvirate_runs_dir=runs_dir,
        backups_dir=backups,
        job_cap_usd=_num(limits, "job_cap_usd", 8.0, 0.0, 1000.0),
        weekly_evolve_budget_usd=_num(limits, "weekly_evolve_budget_usd", 15.0, 0.0, 10000.0),
        monthly_model_cap_usd=_num(limits, "monthly_model_cap_usd", 10.0, 0.01, 1000.0),
        evolves_per_agent_per_week=_int(limits, "evolves_per_agent_per_week", 2, 0, 2),
        max_jobs_in_flight=_int(limits, "max_jobs_in_flight", 1, 1, 1),
        model=model_name,
        model_input_usd_per_mtok=_num(model, "input_usd_per_mtok", 1.0, 0.0, 1000.0),
        model_output_usd_per_mtok=_num(model, "output_usd_per_mtok", 5.0, 0.0, 1000.0),
        model_max_tokens=_int(model, "max_tokens", 1024, 16, 8192),
        heartbeat_timeout_s=_num(deploy, "heartbeat_timeout_s", 900.0, 10.0, 900.0),
        heartbeat_poll_s=_num(deploy, "heartbeat_poll_s", 10.0, 1.0, 300.0),
        backups_keep=_int(deploy, "backups_keep", 10, 1, 100),
        scribe_hour=_int(sched, "scribe_hour", 6, 0, 23),
        scribe_window_hours=_num(sched, "scribe_window_hours", 24.0, 1.0, 168.0),
        reminder_hours=reminder_hours,
        certification_hours=_num(sched, "certification_hours", 48.0, 1.0, 720.0),
        graduation_threshold=_int(sched, "graduation_threshold", 10, 1, 1000),
        graduation_veto_hours=_num(sched, "graduation_veto_hours", 24.0, 1.0, 720.0),
        measure_days=_int(sched, "measure_days", 7, 1, 90),
        dedup_days=_int(sched, "dedup_days", 30, 1, 365),
        provider_mode=_provider_mode(evolve),
        auto_approve_tier0=_bool(evolve, "auto_approve_tier0", False),
        monthly_topup_allowance=_topup_allowance(evolve),
        monthly_model_cap=_optional_num(evolve, "monthly_model_cap", 0.0, 100000.0),
        reminder_interval_hours=reminder_interval if reminder_interval is not None else reminder_hours,
        actions_per_run=_int(evolve, "actions_per_run", DEFAULT_ACTIONS_PER_RUN, 0, 10000),
        actions_per_day=_int(evolve, "actions_per_day", DEFAULT_ACTIONS_PER_DAY, 0, 100000),
        dry_run=is_dry_run(),
        owner_id=_env_id("OWNER_DISCORD_ID"),
        claudia_channel_id=_env_id("CLAUDIA_CHANNEL_ID"),
        break_room_channel_id=_env_id("BREAK_ROOM_CHANNEL_ID"),
        extra=data,
    )
    return settings
