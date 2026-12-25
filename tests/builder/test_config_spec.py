import json

import pytest

from triumvirate.config import ConfigError, load_config
from triumvirate.providers.mock import SPEC
from triumvirate.spec import AgentSpec, SpecError, to_package


def test_default_config_loads_and_paths_resolve(app, cfg):
    assert cfg.output_root == app.parent.parent.parent.resolve()
    assert cfg.guides_dir.name == "Guides"
    assert cfg.role("builder").provider == "anthropic"
    assert "gemini-4-argon" in cfg.models_in_use()


def test_independence_rule_enforced(app):
    with pytest.raises(ConfigError, match="independence"):
        load_config(app, extra_overrides=["reviewer.provider=anthropic", "reviewer.model=claude-opus-5-5"])


def test_unknown_model_needs_price(app):
    with pytest.raises(ConfigError, match="pricing"):
        load_config(app, extra_overrides=["reviewer.model=gemini-9-ultra"])


def test_memory_overrides_applied(app, cfg):
    cfg.memory_dir.mkdir(parents=True, exist_ok=True)
    (cfg.memory_dir / "overrides.json").write_text(json.dumps({"active": ["debugger.model=gpt-5.6-sol"]}))
    assert load_config(app).role("debugger").model == "gpt-5.6-sol"
    assert load_config(app, use_memory_overrides=False).role("debugger").model == "gpt-5.6-terra"


def test_spec_from_dict_validates_and_sanitises():
    s = AgentSpec.from_dict({**SPEC, "package": "Word Count!", "requirements": ["counts words", "handles empty"]})
    assert s.package == "word_count" and [r.id for r in s.requirements] == ["R1", "R2"]
    with pytest.raises(SpecError):
        AgentSpec.from_dict({"name": "X", "summary": "y", "requirements": []})
    with pytest.raises(SpecError):
        AgentSpec.from_dict({"name": "", "summary": "y", "requirements": ["a"]})
    assert to_package("123 class") == "agent_123_class"
    assert to_package("class") == "class_agent"


def test_safety_requirements_by_tier():
    t0 = AgentSpec.from_dict(SPEC)
    assert t0.apply_safety_requirements() == ["R-SAFE-1", "R-SAFE-2"]
    t2 = AgentSpec.from_dict({**SPEC, "side_effect_tier": 2,
                              "backtest": {"enabled": True, "metrics": {"win_rate": ">=0.5"}}})
    added = t2.apply_safety_requirements()
    for rid in ("R-SAFE-3", "R-SAFE-4", "R-SAFE-5", "R-SAFE-6", "R-SAFE-7", "R-BT-1"):
        assert rid in added
    assert t2.apply_safety_requirements() == []  # idempotent
    assert t2.backtest_command() == "python -m wordcount_agent.backtest"


def test_description_and_contract_render():
    s = AgentSpec.from_dict({**SPEC, "credentials": [{"name": "OPENAI_API_KEY", "purpose": "LLM calls"}]})
    d = s.render_description()
    for heading in ("FUNCTIONS", "CAPABILITIES", "SPECIFICATIONS", "REQUIREMENTS", "CONDITIONS OF USE",
                    "KEYS, WEBHOOKS AND CONNECTORS"):
        assert heading in d
    assert "OPENAI_API_KEY" in d
    assert "## Requirements" in s.to_contract_md()
    assert json.loads(s.to_json(compact=True))["name"] == "WordCount"


def test_config_outside_a_config_folder_keeps_its_files_beside_it(app, tmp_path):
    # --config my_settings.toml must not quietly move .env, memory and runs one folder up.
    loose = tmp_path / "elsewhere" / "my_settings.toml"
    loose.parent.mkdir()
    loose.write_text(app.read_text(encoding="utf-8"), encoding="utf-8")
    assert load_config(loose, use_memory_overrides=False).app_root == loose.parent.resolve()
    assert load_config(app, use_memory_overrides=False).app_root == app.parent.parent.resolve()

def test_spec_from_dict_validates_and_sanitises():
    s = AgentSpec.from_dict({**SPEC, "package": "Word Count!", "requirements": ["counts words", "handles empty"]})
    assert s.package == "word_count" and [r.id for r in s.requirements] == ["R1", "R2"]
    with pytest.raises(SpecError):
        AgentSpec.from_dict({"name": "X", "summary": "y", "requirements": []})
    with pytest.raises(SpecError):
        AgentSpec.from_dict({"name": "", "summary": "y", "requirements": ["a"]})
    assert to_package("123 class") == "agent_123_class"
    assert to_package("class") == "class_agent"
