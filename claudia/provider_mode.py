"""Provider-mode rules for Evolve builds (pure: no I/O beyond reading a TOML file).

A build runs in exactly one provider mode:

* ``anthropic_only``: every Triumvirate stage and council step uses Claude models only.
* ``tri_provider``: stages are routed across Anthropic, OpenAI and Gemini.

The mode is never switched silently. Unknown values raise ``ValueError`` and a
tri_provider build with missing keys raises ``RuntimeError`` before any spend.
"""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Mapping

PROVIDER_MODES: tuple[str, str] = ("anthropic_only", "tri_provider")
DEFAULT_MODE: str = "anthropic_only"
MODE_LABELS: dict[str, str] = {
    "anthropic_only": "Anthropic-only",
    "tri_provider": "Tri-provider (Anthropic, OpenAI, Gemini)",
}

_ALIASES: dict[str, str] = {
    "anthropic_only": "anthropic_only",
    "anthropiconly": "anthropic_only",
    "tri_provider": "tri_provider",
    "triprovider": "tri_provider",
}

_KEYS_BY_MODE: dict[str, tuple[str, ...]] = {
    "anthropic_only": ("ANTHROPIC_API_KEY",),
    "tri_provider": ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"),
}


def normalise_mode(value: str) -> str:
    """Return the canonical mode name for a spelling such as '--anthropic-only' or 'Tri-Provider'.

    Raises ValueError('unknown provider mode ...') for anything that is not one of the two modes.
    """
    if not isinstance(value, str):
        raise ValueError(f"unknown provider mode {value!r}; use one of: {', '.join(PROVIDER_MODES)}")
    text = value.strip().lower().lstrip("-").replace("-", "_").replace(" ", "_")
    mode = _ALIASES.get(text)
    if mode is None:
        raise ValueError(f"unknown provider mode {value!r}; use one of: {', '.join(PROVIDER_MODES)}")
    return mode


def _default_config_path() -> Path:
    from claudia.config import base_dir

    return base_dir() / "config" / "claudia.toml"


def _configured_mode(config_path: Path) -> str | None:
    """The raw [evolve].provider_mode value, or None when the file, section or key is absent or blank."""
    path = Path(config_path)
    if not path.is_file():
        return None
    try:
        with path.open("rb") as fh:
            data = tomllib.load(fh)
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"cannot read the provider mode from {path.name}: {exc}") from exc
    evolve = data.get("evolve")
    if not isinstance(evolve, dict):
        return None
    value = evolve.get("provider_mode")
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError(f"unknown provider mode {value!r} in {path.name}; use one of: {', '.join(PROVIDER_MODES)}")
    if not value.strip():
        return None
    return value


def resolve_provider_mode(config_path: Path | None = None, override: str | None = None) -> str:
    """Pick the mode for one build: an explicit override, else [evolve].provider_mode, else anthropic_only.

    An invalid override or configured value raises ValueError; it is never replaced by the default.
    """
    if override is not None:
        return normalise_mode(override)
    path = Path(config_path) if config_path is not None else _default_config_path()
    configured = _configured_mode(path)
    if configured is None:
        return DEFAULT_MODE
    return normalise_mode(configured)


def required_keys(mode: str) -> list[str]:
    """Environment variable names a mode needs for API access."""
    return list(_KEYS_BY_MODE[normalise_mode(mode)])


def missing_keys(mode: str, environ: Mapping[str, str] | None = None) -> list[str]:
    """Required keys that are unset or blank, in a stable order. Values are never returned."""
    env = os.environ if environ is None else environ
    return [name for name in required_keys(mode) if not str(env.get(name, "") or "").strip()]


def check_keys_before_spend(mode: str, environ: Mapping[str, str] | None = None) -> None:
    """Refuse a tri_provider build with missing keys, naming each one. Never downgrades the mode.

    anthropic_only is not refused here: the bundled engine may run Claude stages on the owner's
    Claude Code plan without ANTHROPIC_API_KEY. `claudia doctor` reports that readiness separately.
    """
    canonical = normalise_mode(mode)
    if canonical != "tri_provider":
        return
    missing = missing_keys(canonical, environ)
    if missing:
        raise RuntimeError(
            "tri_provider build refused before any spend: missing "
            + ", ".join(missing)
            + ". Add the key(s) to Claudia's .env or choose anthropic_only explicitly."
        )


def readiness(environ: Mapping[str, str] | None = None) -> dict[str, dict]:
    """Readiness of each mode: {mode: {ready, required, missing, detail}}. Only key names are reported."""
    result: dict[str, dict] = {}
    for mode in PROVIDER_MODES:
        required = required_keys(mode)
        missing = missing_keys(mode, environ)
        if mode == "anthropic_only":
            detail = (
                "ready (ANTHROPIC_API_KEY set)" if not missing
                else "ANTHROPIC_API_KEY not set; builds can still run on a Claude Code plan if the builder has one"
            )
        else:
            detail = "ready (all three keys set)" if not missing else "missing " + ", ".join(missing)
        result[mode] = {
            "ready": not missing,
            "required": required,
            "missing": missing,
            "detail": detail,
        }
    return result
