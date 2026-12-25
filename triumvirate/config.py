"""Configuration loading, path resolution, overrides, and independence rules."""

from __future__ import annotations

import copy
import json
import os
import re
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


# ---- provider modes (Claudia 3.3.0) -------------------------------------------------------------------
PROVIDER_MODES: tuple[str, str] = ("anthropic_only", "tri_provider")
ANTHROPIC_ONLY, TRI_PROVIDER = PROVIDER_MODES
KNOWN_VENDORS = ("anthropic", "openai", "gemini")

# A profile may route a whole pipeline stage at once; a role named explicitly in the profile wins.
STAGE_ROLES: dict[str, tuple[str, ...]] = {
    "council": ("council_claude", "council_gemini", "council_openai", "attachment_analyst"),
    "contract": ("synthesizer", "spec_writer", "spec_checker", "feasibility_checker", "acceptance_author",
                 "coverage_checker"),
    "build": ("planner", "builder"),
    "review": ("reviewer", "final_reviewer"),
    "remediate": ("remediator", "debugger"),
    "verify": ("resolution_verifier",),
    "lessons": ("lesson_distiller",),
    "utility": ("turn_triager", "json_repairer"),
}
_PROFILE_META_KEYS = {"description", "label", "notes", "summary", "title"}
_PROFILE_ENTRY_KEYS = {"model", "provider", "escalation_model", "escalate_model", "max_output_tokens", "effort"}


def normalise_provider_mode(value: Any) -> str:
    """'anthropic_only', '--anthropic-only', 'Tri-Provider' ... -> the canonical name. Raises ConfigError."""
    text = str(value if value is not None else "").strip().lower().lstrip("-")
    text = re.sub(r"[\s\-]+", "_", text)
    if text not in PROVIDER_MODES:
        raise ConfigError(f"Unknown provider mode '{value}': expected one of {', '.join(PROVIDER_MODES)}.")
    return text


def configured_provider_mode(raw: dict) -> str | None:
    """The mode named in a settings file ([provider].mode, [provider].provider_mode, [evolve].provider_mode or a
    top-level provider_mode), normalised; None when none is set. An unknown value raises ConfigError."""
    candidates: list[Any] = []
    if isinstance(raw, dict):
        prov = raw.get("provider")
        if isinstance(prov, dict):
            candidates += [prov.get("mode"), prov.get("provider_mode")]
        evo = raw.get("evolve")
        if isinstance(evo, dict):
            candidates.append(evo.get("provider_mode"))
        candidates.append(raw.get("provider_mode"))
    for value in candidates:
        if value is not None and str(value).strip():
            return normalise_provider_mode(value)
    return None


def model_vendor(model: str | None) -> str:
    """'anthropic', 'openai' or 'gemini' from a model name; '' when the name does not say."""
    m = str(model or "").strip().lower()
    if not m:
        return ""
    if "/" in m:
        m = m.rsplit("/", 1)[-1]
    if m.startswith(("claude", "anthropic")) or any(w in m for w in ("opus", "sonnet", "haiku")):
        return "anthropic"
    if m.startswith("gemini"):
        return "gemini"
    if m.startswith(("gpt", "chatgpt", "openai", "davinci")) or re.match(r"o\d", m):
        return "openai"
    return ""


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
    overrides: list[str] = field(default_factory=list)   # adopted or asked for; they outrank a profile
    provider_mode: str = ""   # "" = no mode applied (the [roles] table as written); else one of PROVIDER_MODES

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
    try:
        with path.open("rb") as fh:
            raw = tomllib.load(fh)
    except ValueError as exc:          # a slip in the file, or a file that is not text at all
        raise ConfigError(f"{path.name} cannot be read: {exc}") from exc

    # The folder above config/ holds .env, memory and runs. A settings file kept anywhere else keeps them beside itself,
    # instead of quietly moving them one folder up.
    folder = path.resolve().parent
    app_root = folder.parent if folder.name.lower() == "config" else folder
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
                cfg.overrides = list(adopted.get("active", []))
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
        cfg.overrides.append(item)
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


def _bundled_raw() -> dict:
    """The settings file shipped with the code (source of fallback profiles, prices and weekly caps)."""
    try:
        with DEFAULT_CONFIG.open("rb") as fh:
            return tomllib.load(fh)
    except (OSError, ValueError):
        return {}


def _profile_entry(where: str, value: Any) -> dict[str, Any]:
    """One routing line of a profile as {provider, model, escalation_model?, max_output_tokens?, effort?}."""
    if isinstance(value, str):
        value = {"model": value}
    if not isinstance(value, dict):
        raise ConfigError(f"[{where}] must be a model name or a table with a model")
    model = str(value.get("model") or "").strip()
    if not model:
        raise ConfigError(f"[{where}] has no model")
    provider = str(value.get("provider") or "").strip().lower() or model_vendor(model)
    if provider not in KNOWN_VENDORS:
        raise ConfigError(f"[{where}]: cannot tell the vendor of model '{model}'; add provider = \"...\"")
    entry: dict[str, Any] = {"provider": provider, "model": model}
    esc = value.get("escalation_model")
    if esc is None:
        esc = value.get("escalate_model")
    if esc is not None and str(esc).strip():
        entry["escalation_model"] = str(esc).strip()
    if value.get("max_output_tokens") is not None:
        try:
            entry["max_output_tokens"] = int(value["max_output_tokens"])
        except (TypeError, ValueError) as exc:
            raise ConfigError(f"[{where}] max_output_tokens must be a whole number") from exc
    if value.get("effort") is not None:
        entry["effort"] = str(value["effort"])
    return entry


def _is_entry(value: Any) -> bool:
    return isinstance(value, str) or (isinstance(value, dict) and "model" in value)


def _expand_profile(mode: str, table: dict) -> dict[str, dict]:
    known_roles = set(REQUIRED_ROLES) | set(OPTIONAL_ROLES)
    entries: dict[str, Any] = {k: v for k, v in table.items() if k not in ("roles", "stages")}
    stages = table.get("stages")
    if isinstance(stages, dict):
        for k, v in stages.items():
            entries.setdefault(k, v)
    roles_table = table.get("roles")
    explicit: dict[str, Any] = {}
    if isinstance(roles_table, dict):
        explicit.update(roles_table)
    out: dict[str, dict] = {}
    # stage lines first; a stage given as a table of roles (no model) is a nested role map
    for stage, members in STAGE_ROLES.items():
        if stage not in entries:
            continue
        value = entries[stage]
        if _is_entry(value):
            entry = _profile_entry(f"profiles.{mode}.{stage}", value)
            for role in members:
                out[role] = dict(entry)
        elif isinstance(value, dict):
            for role, sub in value.items():
                explicit.setdefault(role, sub)
        else:
            raise ConfigError(f"[profiles.{mode}.{stage}] must be a model name or a table")
    for key, value in entries.items():
        if key in STAGE_ROLES or key in _PROFILE_META_KEYS:
            continue
        if isinstance(value, dict) or key in known_roles:
            explicit[key] = value
    for role, value in explicit.items():
        if role in _PROFILE_META_KEYS:
            continue
        out[role] = _profile_entry(f"profiles.{mode}.{role}", value)
    return out


def provider_profiles(raw: dict) -> dict[str, dict]:
    """{mode: {role: routing}} from a settings file's [profiles.*] tables. Modes it lacks are absent.
    Table names that are not provider modes are ignored; a malformed profile raises ConfigError."""
    section = raw.get("profiles") if isinstance(raw, dict) else None
    out: dict[str, dict] = {}
    if not isinstance(section, dict):
        return out
    for name, table in section.items():
        try:
            mode = normalise_provider_mode(name)
        except ConfigError:
            continue
        if not isinstance(table, dict):
            raise ConfigError(f"[profiles.{name}] must be a table")
        out[mode] = _expand_profile(mode, table)
    return out


def _fill_prices(raw: dict, models: list[str]) -> list[str]:
    """Copy missing prices and weekly caps for a profile's models from the shipped settings (never override)."""
    pricing = raw.get("pricing") if isinstance(raw.get("pricing"), dict) else {}
    weekly = raw.get("weekly_limits_usd") if isinstance(raw.get("weekly_limits_usd"), dict) else {}
    if all(m in pricing and m in weekly for m in models):
        return []
    bundled = _bundled_raw()
    b_pricing = bundled.get("pricing", {}) if isinstance(bundled.get("pricing"), dict) else {}
    b_weekly = (bundled.get("weekly_limits_usd", {})
                if isinstance(bundled.get("weekly_limits_usd"), dict) else {})
    added: list[str] = []
    for m in models:
        if m not in pricing and m in b_pricing:
            pricing[m] = copy.deepcopy(b_pricing[m])
            added.append(m)
        if m not in weekly and m in b_weekly:
            weekly[m] = copy.deepcopy(b_weekly[m])
            added.append(m)
    raw["pricing"] = pricing
    raw["weekly_limits_usd"] = weekly
    return sorted(set(added))


def _reapply(cfg: Config) -> None:
    """A profile names a model for every role, so it used to wipe out what self-improvement had adopted. Put each
    override back on top, one at a time; one that does not fit this mode is left out and said so."""
    for item in cfg.overrides:
        before, roles, warnings = cfg.raw, dict(cfg.roles), list(cfg.warnings)
        try:
            key, value = parse_override(item)
            raw = apply_override(cfg.raw, key, value)
            role = raw["roles"][key.partition(".")[0]]
            vendor = model_vendor(role.get("model"))
            if vendor and vendor != str(role.get("provider")).lower():
                raise ConfigError(f"{role.get('model')} is not a model of {role.get('provider')}")
            _finish(cfg, raw)
        except (ConfigError, KeyError, TypeError, ValueError, AttributeError) as exc:
            cfg.raw = before
            cfg.roles.clear()
            cfg.roles.update(roles)
            why = str(exc).replace("Invalid configuration:\n  - ", "").splitlines()[0]
            cfg.warnings[:] = warnings + [f"{item} is not used in {cfg.provider_mode} builds: {why}"]


def apply_provider_mode(cfg: Config, mode: str) -> Config:
    """Route every role per [profiles.<mode>] and validate for that mode. Profiles come from the active settings
    file, else from the shipped config/triumvirate.toml. tri_provider without any profile keeps [roles] as
    written (the standard routing); anthropic_only without a profile is refused. On failure cfg is unchanged."""
    mode = normalise_provider_mode(mode)
    raw = copy.deepcopy(cfg.raw)
    profiles = provider_profiles(raw)
    profile = profiles.get(mode)
    from_bundle = False
    if profile is None:
        bundled_profiles = provider_profiles(_bundled_raw())
        profile = bundled_profiles.get(mode)
        from_bundle = profile is not None
    if profile is None:
        if mode == TRI_PROVIDER:
            profile = {}
        else:
            raise ConfigError("No [profiles.anthropic_only] routing table in the settings file or in the shipped "
                              f"{DEFAULT_CONFIG}; add one before building in anthropic_only mode.")
    roles = raw.setdefault("roles", {})
    models: list[str] = []
    for name, entry in profile.items():
        current = dict(roles.get(name) or {})
        current["provider"] = entry["provider"]
        current["model"] = entry["model"]
        if entry.get("escalation_model"):
            current["escalation_model"] = entry["escalation_model"]
        else:
            current.pop("escalation_model", None)
        for k in ("max_output_tokens", "effort"):
            if k in entry:
                current[k] = entry[k]
        roles[name] = current
        for m in (entry["model"], entry.get("escalation_model")):
            if m and m not in models:
                models.append(m)
    added = _fill_prices(raw, models)
    saved_raw, saved_roles, saved_mode = cfg.raw, dict(cfg.roles), cfg.provider_mode
    saved_warnings = list(cfg.warnings)
    cfg.provider_mode = mode
    try:
        _finish(cfg, raw)
    except ConfigError:
        cfg.raw, cfg.provider_mode = saved_raw, saved_mode
        cfg.roles.clear()
        cfg.roles.update(saved_roles)
        cfg.warnings[:] = saved_warnings
        raise
    _reapply(cfg)
    if from_bundle:
        note = (f"Provider mode {mode}: the settings file has no [profiles.{mode}], so the routing shipped with "
                f"the code ({DEFAULT_CONFIG}) is used.")
        if note not in cfg.warnings:
            cfg.warnings.append(note)
    if added:
        note = ("Prices and weekly caps for " + ", ".join(added) + " are missing from the settings file; the "
                "shipped values are used. Add them to your triumvirate.toml to set your own.")
        if note not in cfg.warnings:
            cfg.warnings.append(note)
    return cfg


def validate(cfg: Config) -> None:
    problems: list[str] = []
    mode = getattr(cfg, "provider_mode", "") or ""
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
        if mode == ANTHROPIC_ONLY:
            if role.provider != "anthropic":
                problems.append(f"role {name}: provider mode anthropic_only routes every role to Anthropic Claude, "
                                f"but this role uses '{role.provider}'")
            for m in (role.model, role.escalation_model):
                vendor = model_vendor(m) if m else ""
                if vendor and vendor != "anthropic":
                    problems.append(f"role {name}: model '{m}' is not a Claude model (provider mode anthropic_only)")
    for author, checker in INDEPENDENCE_RULES:
        a, c = cfg.roles.get(author), cfg.roles.get(checker)
        if not a or not c:
            continue
        if mode == ANTHROPIC_ONLY:
            # One vendor by design: independence comes from a distinct Claude model or a distinct prompt.
            if a.model == c.model:
                note = (f"anthropic_only: '{checker}' and '{author}' use the same model ({a.model}); they stay "
                        "independent through their distinct prompts only.")
                if note not in cfg.warnings:
                    cfg.warnings.append(note)
        elif a.provider == c.provider:
            problems.append(
                f"independence rule broken: '{checker}' ({c.provider}) must not be the same "
                f"vendor as '{author}' ({a.provider})"
            )
    if problems:
        raise ConfigError("Invalid configuration:\n  - " + "\n  - ".join(problems))
