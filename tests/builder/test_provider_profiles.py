"""Builder-side checks for the anthropic_only / tri_provider routing profiles.

These tests exercise the bundled ``triumvirate`` engine in place (beside the
``claudia`` package). They never touch the network, never read a .env file
and never construct a real provider client.
"""

from __future__ import annotations

import json
import tomllib
from pathlib import Path
from typing import Any

import pytest

from triumvirate import cli as tcli
from triumvirate import config as tconfig
from triumvirate import llm as tllm
from triumvirate import runtime as truntime

CODE_ROOT = Path(__file__).resolve().parents[2]
SHIPPED_CONFIG = CODE_ROOT / "config" / "triumvirate.toml"
BENCHMARKS = CODE_ROOT / "benchmarks"
MODES = ("anthropic_only", "tri_provider")
KEY_NAMES = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY")


def _value(obj: Any) -> Any:
    """Read a settings member that may be a property or a zero-argument method."""
    return obj() if callable(obj) else obj


def _raw_config() -> dict:
    with SHIPPED_CONFIG.open("rb") as handle:
        return tomllib.load(handle)


def _routing_models(routing: Any) -> list[str]:
    """Every model name in one role's routing entry (a string or a table)."""
    if isinstance(routing, str):
        return [routing] if routing.strip() else []
    if isinstance(routing, dict):
        return [
            value
            for key, value in routing.items()
            if "model" in str(key) and isinstance(value, str) and value.strip()
        ]
    return []


def _profile_models(profile: dict) -> list[str]:
    models: list[str] = []
    for routing in profile.values():
        models.extend(_routing_models(routing))
    return models


def _load_shipped(mode: str):
    cfg = tconfig.load_config(SHIPPED_CONFIG, use_memory_overrides=False)
    return tconfig.apply_provider_mode(cfg, mode)


@pytest.fixture()
def no_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in KEY_NAMES:
        monkeypatch.delenv(name, raising=False)


# --- shipped profiles -------------------------------------------------------


def test_shipped_config_defines_both_profiles() -> None:
    raw = _raw_config()
    assert "profiles" in raw
    for mode in MODES:
        assert mode in raw["profiles"], f"[profiles.{mode}] missing"
    profiles = tconfig.provider_profiles(raw)
    for mode in MODES:
        assert mode in profiles
        assert profiles[mode], f"[profiles.{mode}] routes nothing"


def test_every_required_role_is_routed_in_both_profiles() -> None:
    profiles = tconfig.provider_profiles(_raw_config())
    required = set(tconfig.REQUIRED_ROLES)
    assert required
    for mode in MODES:
        missing = required - set(profiles[mode])
        assert not missing, f"{mode} does not route roles: {sorted(missing)}"
        for role in required:
            assert _routing_models(profiles[mode][role]), f"{mode}.{role} has no model"


def test_anthropic_only_profile_uses_only_claude_models() -> None:
    profile = tconfig.provider_profiles(_raw_config())["anthropic_only"]
    models = _profile_models(profile)
    assert models
    for model in models:
        assert tconfig.model_vendor(model) == "anthropic", model


def test_anthropic_only_profile_uses_more_than_one_claude_model() -> None:
    """Consensus without other vendors relies on distinct Claude models or prompts."""
    profile = tconfig.provider_profiles(_raw_config())["anthropic_only"]
    assert len(set(_profile_models(profile))) >= 2


def test_tri_provider_profile_spans_all_three_vendors() -> None:
    profile = tconfig.provider_profiles(_raw_config())["tri_provider"]
    vendors = {tconfig.model_vendor(m) for m in _profile_models(profile)}
    assert {"anthropic", "openai", "gemini"} <= vendors


def test_every_profile_model_has_a_weekly_limit() -> None:
    cfg = tconfig.load_config(SHIPPED_CONFIG, use_memory_overrides=False)
    limits = _value(cfg.weekly_limits)
    profiles = tconfig.provider_profiles(_raw_config())
    for mode in MODES:
        for model in _profile_models(profiles[mode]):
            assert model in limits, f"{mode}: {model} has no weekly limit"


# --- applying a mode --------------------------------------------------------


def test_applied_anthropic_only_routes_every_role_to_claude() -> None:
    cfg = _load_shipped("anthropic_only")
    models = cfg.models_in_use()
    assert models
    for model in models:
        assert tconfig.model_vendor(model) == "anthropic", model


def test_anthropic_only_builds_no_openai_or_gemini_provider(no_keys: None) -> None:
    cfg = _load_shipped("anthropic_only")
    vendors = set(truntime.providers_for(cfg))
    assert vendors
    assert not vendors & {"openai", "gemini"}


def test_anthropic_only_never_asks_for_openai_or_gemini_keys(no_keys: None) -> None:
    cfg = _load_shipped("anthropic_only")
    missing = truntime.mode_missing_keys(cfg)
    assert "OPENAI_API_KEY" not in missing
    assert "GEMINI_API_KEY" not in missing


def test_tri_provider_names_missing_openai_and_gemini_keys(no_keys: None) -> None:
    cfg = _load_shipped("tri_provider")
    vendors = set(truntime.providers_for(cfg))
    assert {"openai", "gemini"} <= vendors
    missing = truntime.mode_missing_keys(cfg)
    assert "OPENAI_API_KEY" in missing
    assert "GEMINI_API_KEY" in missing


def test_anthropic_only_mock_providers_are_anthropic_only(no_keys: None) -> None:
    from triumvirate.providers import build_providers

    cfg = _load_shipped("anthropic_only")
    built = build_providers(set(truntime.providers_for(cfg)), mock=True)
    assert built
    assert not set(built) & {"openai", "gemini"}


# --- mode names and precedence inputs ----------------------------------------


@pytest.mark.parametrize(
    ("spelling", "expected"),
    [
        ("anthropic_only", "anthropic_only"),
        ("--anthropic-only", "anthropic_only"),
        ("Tri-Provider", "tri_provider"),
        ("--tri-provider", "tri_provider"),
    ],
)
def test_normalise_provider_mode_accepts_flag_spellings(spelling: str, expected: str) -> None:
    assert tconfig.normalise_provider_mode(spelling) == expected


def test_normalise_provider_mode_rejects_unknown_value() -> None:
    with pytest.raises(tconfig.ConfigError):
        tconfig.normalise_provider_mode("use_every_provider")


def test_configured_provider_mode_reads_evolve_section() -> None:
    assert tconfig.configured_provider_mode({"evolve": {"provider_mode": "tri_provider"}}) == "tri_provider"
    assert tconfig.configured_provider_mode({}) is None


def test_model_vendor_mapping() -> None:
    assert tconfig.model_vendor("claude-sonnet-4-5") == "anthropic"
    assert tconfig.model_vendor("gpt-5") == "openai"
    assert tconfig.model_vendor("gemini-2.5-pro") == "gemini"


def test_cli_mode_choices_and_default() -> None:
    assert set(tcli.PROVIDER_MODE_CHOICES) == set(MODES)
    assert tcli.DEFAULT_PROVIDER_MODE == "anthropic_only"


def test_cli_rejects_unknown_provider_mode_before_building(tmp_path: Path) -> None:
    spec = tmp_path / "spec.json"
    spec.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit) as stop:
        tcli.main(["build", "--spec", str(spec), "--provider-mode", "use_every_provider"])
    assert stop.value.code == 2


def _benchmark_spec() -> dict | None:
    for path in sorted(BENCHMARKS.glob("*.json")):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(data, dict) and isinstance(data.get("spec"), dict):
            data = data["spec"]
        if isinstance(data, dict) and data.get("name"):
            return data
    return None


def test_spec_metadata_round_trips_provider_mode() -> None:
    from triumvirate.spec import AgentSpec

    data = _benchmark_spec()
    if data is None:
        pytest.skip("no bundled benchmark spec to round-trip")
    data = dict(data)
    data["metadata"] = {"provider_mode": "tri_provider", "proposal_id": "p-1"}
    spec = AgentSpec.from_dict(data)
    assert _value(spec.provider_mode) == "tri_provider"
    again = spec.to_dict()
    assert again["metadata"]["provider_mode"] == "tri_provider"
    assert AgentSpec.from_dict(again).metadata["provider_mode"] == "tri_provider"


# --- defence in depth --------------------------------------------------------


def test_router_anthropic_only_vendor_set_excludes_other_vendors() -> None:
    vendors = set(tllm.ANTHROPIC_ONLY_VENDORS)
    assert "anthropic" in vendors
    assert not vendors & {"openai", "gemini"}
