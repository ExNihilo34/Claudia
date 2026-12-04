"""Wires configuration, providers, spend tracking, and prompts into a Router."""

from __future__ import annotations

from pathlib import Path

from triumvirate.config import Config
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
    import os

    raw = dict(cfg.raw.get("claude_code", {}) or {})
    enabled = bool(raw.get("enabled", False))
    env = os.environ.get("TRIUMVIRATE_CLAUDE_CODE", "").strip().lower()
    if env in ("1", "true", "yes", "on"):
        enabled = True
    elif env in ("0", "false", "no", "off"):
        enabled = False
    return {"enabled": enabled, "executable": str(raw.get("executable", "") or ""),
            "timeout_seconds": int(raw.get("timeout_seconds", 0) or 0)}


def load_keys(cfg: Config) -> None:
    load_env_file(cfg.app_root / ".env")


def make_router(cfg: Config, *, mock: bool = False, run_dir: Path | None = None, run_id: str = "",
                budget: Budget | None = None, use_cache: bool = True) -> Router:
    providers_needed = {r.provider for r in cfg.roles.values()}
    cc = claude_code_settings(cfg)
    if not mock:
        load_keys(cfg)
        # With Claude Code switched on the Anthropic seat uses the Claude plan, so no Anthropic key is needed.
        need_keys = providers_needed - ({"anthropic"} if cc["enabled"] else set())
        missing = missing_keys(need_keys)
        if missing:
            raise SetupError(
                "Missing API key(s): " + ", ".join(missing) + f".\nAdd them to {cfg.app_root / '.env'} "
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
