"""Claudia 4.12.0: what self-improvement adopted must survive a provider mode, which every build has."""

from __future__ import annotations

import json
import shutil

import pytest

from triumvirate import config as tconfig


@pytest.fixture
def adopted(tmp_path):
    def make(*active):
        (tmp_path / "config").mkdir(exist_ok=True)
        (tmp_path / "memory").mkdir(exist_ok=True)
        shutil.copy(tconfig.DEFAULT_CONFIG, tmp_path / "config" / "triumvirate.toml")
        (tmp_path / "memory" / "overrides.json").write_text(json.dumps({"active": list(active)}))
        return tconfig.load_config(tmp_path / "config" / "triumvirate.toml")
    return make


def test_an_adopted_model_is_used_in_the_mode_it_fits(adopted):
    cfg = tconfig.apply_provider_mode(adopted("debugger.model=gpt-5.6-sol"), "tri_provider")
    assert cfg.role("debugger").model == "gpt-5.6-sol"
    assert cfg.role("reviewer").model == "gemini-4-argon"


def test_an_adopted_model_never_brings_another_vendor_into_a_claude_only_build(adopted):
    cfg = tconfig.apply_provider_mode(adopted("debugger.model=gpt-5.6-sol", "remediator.model=claude-opus-5-5"), "anthropic_only")
    assert cfg.role("debugger").model == "claude-sonnet-5-5" and cfg.role("remediator").model == "claude-opus-5-5"
    assert all(r.provider == "anthropic" for r in cfg.roles.values())
    assert any("debugger.model=gpt-5.6-sol is not used in anthropic_only builds" in w for w in cfg.warnings)


def test_a_model_of_the_wrong_vendor_is_left_out(adopted):
    cfg = tconfig.apply_provider_mode(adopted("remediator.model=claude-opus-5-5"), "tri_provider")
    assert cfg.role("remediator").model == "claude-opus-5-5"
    cfg.overrides = ["reviewer.model=claude-opus-5-5", "nonsense", "builder.effort=sometimes"]
    tconfig.apply_provider_mode(cfg, "tri_provider")
    assert cfg.role("reviewer").model == "gemini-4-argon" and cfg.role("builder").effort == "medium"
    assert sum("is not used in tri_provider builds" in w for w in cfg.warnings) == 3
