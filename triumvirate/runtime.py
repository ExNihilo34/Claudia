"""Wires configuration, providers, spend tracking, and prompts into a Router.

Since Claudia 3.3.0 the providers built follow the run's provider mode: in anthropic_only only the Anthropic
provider is constructed, so no OpenAI or Gemini client is created and their keys are never asked for.
"""

from __future__ import annotations

import os
from pathlib import Path

from triumvirate.config import ANTHROPIC_ONLY, Config
from triumvirate.envfile import load_env_file, missing_keys
from triumvirate.ledger import Ledger
from triumvirate.llm import Router
from triumvirate.pricing import PriceBook
from triumvirate.prompts import PromptLibrary
from triumvirate.providers import ProviderError, build_providers
from triumvirate.usage import Budget, UsageTracker


class SetupError(Exception):
    pass


def usage_tracker(cfg: Config, *, mock: bool = False) -> UsageTracker:
    name = "usage_mock.jsonl" if mock else "usage.jsonl"
    return UsageTracker(cfg.memory_dir / name, cfg.weekly_limits,
                        reset_day=str(cfg.get("weekly", "reset_day", "monday")),
                        enforce=bool(cfg.get("weekly", "enforce", True)))


def claude_code_settings(cfg: Config) -> dict:
    """The [claude_code] section; TRIUMVIRATE_CLAUDE_CODE=1/0 in the environment overrides `enabled`."""
    raw = dict(cfg.raw.get("claude_code", {}) or {})
    enabled = bool(raw.get("enabled", False))
    env = os.environ.get("TRIUMVIRATE_CLAUDE_CODE", "").strip().lower()
    if env in ("1", "true", "yes", "on"):
        enabled = True
    elif env in ("0", "false", "no", "off"):
        enabled = False
    return {"enabled": enabled, "executable": str(raw.get("executable", "") or ""),
            "timeout_seconds": int(raw.get("timeout_seconds", 0) or 0)}


def providers_for(cfg: Config) -> set[str]:
    """The vendors the configured roles use. In anthropic_only any other vendor is a setup error."""
    needed = {r.provider for r in cfg.roles.values()}
    mode = getattr(cfg, "provider_mode", "") or ""
    if mode == ANTHROPIC_ONLY:
        stray = sorted(needed - {"anthropic"})
        if stray:
            raise SetupError("Provider mode anthropic_only routes every role to Anthropic Claude, but the settings "
                             "use " + ", ".join(stray) + ". Fix [profiles.anthropic_only] in triumvirate.toml.")
        needed = {"anthropic"} if needed else set()
    return needed


def mode_missing_keys(cfg: Config, cc: dict | None = None) -> list[str]:
    """Names (never values) of the API keys the run's provider mode needs and that are not set."""
    cc = cc if cc is not None else claude_code_settings(cfg)
    # With Claude Code switched on the Anthropic seat uses the Claude plan, so no Anthropic key is needed.
    need = providers_for(cfg) - ({"anthropic"} if cc["enabled"] else set())
    return list(missing_keys(need))


def load_keys(cfg: Config) -> None:
    """Load the keys file and note (by name) any key the provider mode needs that is still missing."""
    load_env_file(cfg.app_root / ".env")
    mode = getattr(cfg, "provider_mode", "") or ""
    try:
        missing = mode_missing_keys(cfg)
    except SetupError as exc:
        note = str(exc)
    else:
        note = ""
        if missing:
            note = ("Missing API key(s)" + (f" for provider mode {mode}" if mode else "") + ": "
                    + ", ".join(missing) + ".")
    if note and note not in cfg.warnings:
        cfg.warnings.append(note)


def make_router(cfg: Config, *, mock: bool = False, run_dir: Path | None = None, run_id: str = "",
                budget: Budget | None = None, use_cache: bool = True) -> Router:
    providers_needed = providers_for(cfg)
    mode = getattr(cfg, "provider_mode", "") or ""
    if not mock:
        load_keys(cfg)  # first, so TRIUMVIRATE_CLAUDE_CODE in .env counts here as it does in doctor
    cc = claude_code_settings(cfg)
    if not mock:
        missing = mode_missing_keys(cfg, cc)
        if missing:
            raise SetupError(
                "Missing API key(s): " + ", ".join(missing)
                + (f" (needed by provider mode {mode})" if mode else "")
                + f".\nAdd them to {cfg.app_root / '.env'} "
                "(copy .env.example to .env first). Run 'python -m triumvirate doctor' to check your setup, or use "
                "--mock to try Triumvirate offline for free.")
    try:
        providers = build_providers(providers_needed, mock=mock, claude_code=cc)
    except ProviderError as exc:
        raise SetupError(str(exc)) from exc
    return Router(
        cfg, providers, usage=usage_tracker(cfg, mock=mock), prices=PriceBook(cfg.pricing),
        prompts=PromptLibrary(cfg.memory_dir / "prompts"), budget=budget,
        ledger=Ledger(run_dir) if run_dir else None,
        cache_dir=(run_dir / "cache") if (run_dir and use_cache) else None, run_id=run_id, mock=mock,
    )
