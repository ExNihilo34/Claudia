"""Configuration loading, path resolution, overrides, and independence rules."""

from __future__ import annotations

import copy
import json
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

APP_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_CONFIG = APP_ROOT / "config" / "triumvirate.toml"


def claudia_home() -> Path | None:
    """Claudia's home folder when the builder runs as part of Claudia (from Claudia 3.0.0).

    The home folder holds the owner's settings, keys, spending history and lessons, so they survive a new
    version of the code. It is CLAUDIA_HOME when that is set, else a folder named "Claudia" next to the code
    folder. Inside a test run (pytest or the build sandbox) only an explicit CLAUDIA_HOME counts, so tests never
    read or write the owner's real files."""
    explicit = os.environ.get("CLAUDIA_HOME", "").strip()
    if explicit:
        return Path(explicit)
    if os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("TRIUMVIRATE_SANDBOX", "").strip().lower() in (
            "1", "true", "yes", "on"):
        return None
    sibling = APP_ROOT.parent / "Claudia"
    if (APP_ROOT / "claudia" / "__init__.py").is_file() and sibling.is_dir() and sibling != APP_ROOT:
        return sibling
    return None


def default_config() -> Path:
    """The settings file in use: <Claudia home>\\config\\triumvirate.toml when it exists (one set of caps,
    weekly limits, spending history and keys however the builder is started), else the copy shipped with the
    code."""
    home = claudia_home()
    if home is not None:
        candidate = home / "config" / "triumvirate.toml"
        if candidate.is_file():
            return candidate
    return DEFAULT_CONFIG

# Pairs (author_role, checker_role) whose providers must differ.
INDEPENDENCE_RULES: list[tuple[str, str]] = [
    ("builder", "reviewer"),
    ("builder", "resolution_verifier"),
    ("remediator", "resolution_verifier"),
    ("builder", "acceptance_author"),
    ("debugger", "final_reviewer"),
    ("builder", "debugger"),
]

REQUIRED_ROLES = [
    "council_claude", "council_gemini", "council_openai", "attachment_analyst", "synthesizer", "spec_writer",
    "spec_checker", "feasibility_checker", "acceptance_author", "coverage_checker",
    "planner", "builder", "reviewer", "remediator", "resolution_verifier", "debugger",
    "final_reviewer", "lesson_distiller",
]
# Roles added in v1.2; when one is missing from an older settings file Triumvirate falls back (no triage =
# the advisors are always convened; no repairer = the expensive call is simply repeated) instead of refusing.
OPTIONAL_ROLES = ["turn_triager", "json_repairer"]


class ConfigError(Exception):
    """Raised when the configuration is invalid."""


@dataclass
class RoleConfig:
    name: str
    provider: str
    model: str
    max_output_tokens: int = 4000
    escalation_model: str | None = None
    effort: str | None = None


@dataclass
class Config:
    raw: dict[str, Any]
    app_root: Path
    roles: dict[str, RoleConfig] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)   # non-fatal problems to show once at start-up

    # ---- paths -------------------------------------------------------------
    def _path(self, key: str, default: str) -> Path:
        value = self.raw.get("paths", {}).get(key, default)
        p = Path(value)
        return (p if p.is_absolute() else (self.app_root / p)).resolve()

    @property
    def output_root(self) -> Path:
        return self._path("output_root", "..")

    @property
    def guides_dir(self) -> Path:
        return self._path("guides_dir", "../Guides")

    @property
    def runs_dir(self) -> Path:
        return self._path("runs_dir", "runs")

    @property
    def memory_dir(self) -> Path:
        return self._path("memory_dir", "memory")

    # ---- sections ----------------------------------------------------------
    def section(self, name: str) -> dict[str, Any]:
        return self.raw.get(name, {})

    def get(self, section: str, key: str, default: Any = None) -> Any:
        return self.raw.get(section, {}).get(key, default)

    @property
    def pricing(self) -> dict[str, Any]:
        return self.raw.get("pricing", {})

    @property
    def weekly_limits(self) -> dict[str, float]:
        return {k: float(v) for k, v in self.raw.get("weekly_limits_usd", {}).items()}

    def role(self, name: str) -> RoleConfig:
        if name not in self.roles:
            raise ConfigError(f"Role '{name}' is not configured.")
        return self.roles[name]

    def has_role(self, name: str) -> bool:
        return name in self.roles

    def models_in_use(self) -> list[str]:
        models: list[str] = []
        for r in self.roles.values():
            for m in (r.model, r.escalation_model):
                if m and m not in models:
                    models.append(m)
        return models


def _deep_merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in extra.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def apply_override(raw: dict, dotted: str, value: Any) -> dict:
    """Apply 'role.field=value' style override onto raw config (roles section)."""
    role, _, fld = dotted.partition(".")
    if not role or not fld:
        raise ConfigError(f"Bad override '{dotted}': expected role.field")
    out = copy.deepcopy(raw)
    out.setdefault("roles", {}).setdefault(role, {})[fld] = value
    return out


def parse_override(text: str) -> tuple[str, Any]:
    key, sep, value = text.partition("=")
    if not sep:
        raise ConfigError(f"Bad override '{text}': expected role.field=value")
    value = value.strip()
    parsed: Any = value
    if value.isdigit():
        parsed = int(value)
    return key.strip(), parsed


def load_config(path: Path | None = None, *, extra_overrides: list[str] | None = None,
                use_memory_overrides: bool = True) -> Config:
    path = Path(path) if path else default_config()
    if not path.exists():
        raise ConfigError(f"Config file not found: {path}")
    with path.open("rb") as fh:
        raw = tomllib.load(fh)

    app_root = path.resolve().parent.parent
    cfg = Config(raw=raw, app_root=app_root)

    base_raw = copy.deepcopy(raw)
    if use_memory_overrides:
        ov_file = cfg.memory_dir / "overrides.json"
        if ov_file.exists():
            try:
                adopted = json.loads(ov_file.read_text(encoding="utf-8"))
                for item in adopted.get("active", []):
                    k, v = parse_override(item)
                    raw = apply_override(raw, k, v)
                _finish(cfg, raw)
            except (json.JSONDecodeError, ConfigError, OSError, AttributeError, TypeError) as exc:
                # Self-improvement overrides must never make Triumvirate unable to start (or to roll them back):
                # fall back to the settings file alone and say so once.
                cfg.warnings.append(f"Ignoring the self-improvement overrides in {ov_file} because they do not "
                                    f"load ({exc}). Run 'python -m triumvirate improve rollback' to clear them.")
                raw = base_raw
                cfg.roles.clear()
    for item in extra_overrides or []:
        k, v = parse_override(item)
        raw = apply_override(raw, k, v)
    _finish(cfg, raw)
    return cfg


def _finish(cfg: "Config", raw: dict) -> None:
    """Build the role table from `raw` and validate; raises ConfigError on a bad configuration."""
    cfg.raw = raw
    cfg.roles.clear()
    for name, data in raw.get("roles", {}).items():
        try:
            cfg.roles[name] = RoleConfig(
                name=name,
                provider=str(data["provider"]).lower(),
                model=str(data["model"]),
                max_output_tokens=int(data.get("max_output_tokens", 4000)),
                escalation_model=data.get("escalation_model"),
                effort=data.get("effort"),
            )
        except KeyError as exc:
            raise ConfigError(f"Role '{name}' is missing {exc}") from exc
    validate(cfg)


def validate(cfg: Config) -> None:
    problems: list[str] = []
    for r in REQUIRED_ROLES:
        if r not in cfg.roles:
            problems.append(f"missing role [roles.{r}]")
    enforce_weekly = bool(cfg.get("weekly", "enforce", True))
    for name, role in cfg.roles.items():
        if role.provider not in {"anthropic", "openai", "gemini"}:
            problems.append(f"role {name}: unknown provider '{role.provider}'")
        if role.effort is not None and str(role.effort) not in {"minimal", "low", "medium", "high"}:
            problems.append(f"role {name}: effort must be low, medium or high (got '{role.effort}')")
        for m in (role.model, role.escalation_model):
            if m and m not in cfg.pricing:
                problems.append(f"role {name}: no [pricing.\"{m}\"] entry")
            if m and enforce_weekly and m not in cfg.weekly_limits:
                problems.append(f"role {name}: model '{m}' has no line under [weekly_limits_usd]; add one "
                                "(weekly caps are enforced, so every model needs a cap)")
    for author, checker in INDEPENDENCE_RULES:
        a, c = cfg.roles.get(author), cfg.roles.get(checker)
        if a and c and a.provider == c.provider:
            problems.append(
                f"independence rule broken: '{checker}' ({c.provider}) must not be the same "
                f"vendor as '{author}' ({a.provider})"
            )
    if problems:
        raise ConfigError("Invalid configuration:\n  - " + "\n  - ".join(problems))
