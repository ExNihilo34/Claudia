import json

from triumvirate.cli import main
from triumvirate.guides import keys_text, required_keys, scan_env_vars, setup_bat, startup_instructions, user_guide
from triumvirate.improve import Overrides, RoutingStats, benchmark_score, improve_auto
from triumvirate.lessons import LessonStore
from triumvirate.providers.mock import SPEC
from triumvirate.spec import AgentSpec
from triumvirate.ui import ScriptedUI


def test_env_scan_and_required_keys(tmp_path):
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "a.py").write_text(
        'import os\nk = os.environ["OPENAI_API_KEY"]\nh = os.getenv("DISCORD_WEBHOOK_URL")\n'
        'p = os.environ.get("PATH")\n')
    (tmp_path / ".env.example").write_text("BROKER_TOKEN=\n# comment\n")
    assert scan_env_vars(tmp_path) == {"OPENAI_API_KEY", "DISCORD_WEBHOOK_URL", "BROKER_TOKEN"}
    spec = AgentSpec.from_dict({**SPEC, "credentials": [{"name": "OPENAI_API_KEY", "purpose": "LLM", "kind": "api_key"}]})
    keys = required_keys(spec, tmp_path)
    by = {k.name: k for k in keys}
    assert by["OPENAI_API_KEY"].required and by["OPENAI_API_KEY"].where_to_get.startswith("https://platform.openai")
    assert by["DISCORD_WEBHOOK_URL"].kind == "webhook"
    text = keys_text(keys)
    assert "Webhook" in text and "REQUIRED" in text
    assert "no API keys" in keys_text([])


def test_startup_dry_run_for_side_effects(tmp_path):
    spec = AgentSpec.from_dict({**SPEC, "side_effect_tier": 2, "backtest": {"enabled": True}})
    steps = startup_instructions(spec, tmp_path)
    assert "--dry-run" in steps and "STOP" in steps and "backtest" in steps
    assert "\r\n" in setup_bat(spec)
    guide = user_guide(spec, tmp_path, [], guide_path=tmp_path / "g.txt", run_id="r", cost_line="Total $1")
    assert "BACKTESTING" in guide and "IMPROVING THIS AGENT LATER" in guide and "Total $1" in guide


def test_lessons_dedupe_and_ranking(tmp_path):
    store = LessonStore(tmp_path / "l.json")
    assert store.add(["Always add timeouts to HTTP calls.", "Validate inputs at boundaries."]) == 2
    assert store.add(["Always add timeouts to http calls"]) == 0
    assert store.load()[0]["count"] == 2
    assert store.top(1, "http timeout") == ["Always add timeouts to HTTP calls."]
    assert store.render(0) == "(none yet)"


def test_routing_stats_overrides_and_score(tmp_path):
    rs = RoutingStats(tmp_path / "rs.json")
    for i in range(3):
        rs.record_run({"builder": "m-b", "remediator": "m-r"}, {"first_pass_ok": True, "remediation_rounds": 2},
                      cost=1.0, success=True, run_id=f"r{i}")
    data = rs.load()
    assert data["by_role"]["builder"]["m-b"]["first_pass"] == 3
    assert any("Remediation often" in s for s in rs.suggestions())
    ov = Overrides(tmp_path / "ov.json")
    ov.adopt("debugger.model=gpt-5.6-sol", evidence={})
    ov.adopt("debugger.model=gpt-5.6-terra", evidence={})
    assert ov.load()["active"] == ["debugger.model=gpt-5.6-terra"]
    assert ov.rollback() == "debugger.model=gpt-5.6-terra" and ov.rollback() is None
    assert benchmark_score({"success": False}) == 0
    assert benchmark_score({"success": True, "metrics": {"debug_hypotheses": 1}, "cost": 1}) == 94


def test_improve_auto_in_mock_mode(cfg, app):
    cfg.raw["self_improvement"]["candidates"] = ["debugger.model=gpt-5.6-sol"]
    out = improve_auto(cfg, app, mock=True, ui=ScriptedUI([]))
    assert "Current setup: score" in out and "debugger.model=gpt-5.6-sol" in out


def test_cli_commands(app, tmp_path, capsys):
    assert main(["--mock", "--config", str(app), "usage"]) == 0
    assert "WEEKLY USAGE BY MODEL" in capsys.readouterr().out
    assert main(["--mock", "--config", str(app), "status"]) == 0
    spec_file = tmp_path / "spec.json"
    spec_file.write_text(json.dumps({"spec": SPEC, "attachments": {}}))
    assert main(["--mock", "--config", str(app), "estimate", "--spec", str(spec_file)]) == 0
    assert "Expected build cost" in capsys.readouterr().out
    assert main(["--mock", "--config", str(app), "build", "--spec", str(spec_file), "--yes"]) == 0
    out = capsys.readouterr().out
    assert "AGENT READY: WordCount" in out
    assert main(["--mock", "--config", str(app), "status"]) == 0
    assert "done" in capsys.readouterr().out
    assert main(["--mock", "--config", str(app), "backtest", str(tmp_path / "WordCount")]) == 0
    assert "RESULT: PASS" in capsys.readouterr().out
    assert main(["--mock", "--config", str(app), "improve", "report"]) == 0
    assert main(["--mock", "--config", str(app), "improve", "lessons"]) == 0
    assert main(["--config", str(app), "build", "--spec", str(tmp_path / "missing.json")]) == 2


def test_default_command_is_chat(app, tmp_path, monkeypatch, capsys):
    answers = iter(["I want a word counter", "/done", "none", "y"])
    monkeypatch.setattr("builtins.input", lambda prompt="": next(answers))
    assert main(["--mock", "--config", str(app)]) == 0
    out = capsys.readouterr().out
    assert "Begin building" not in out or "AGENT READY: WordCount" in out
    assert (tmp_path / "WordCount" / "USER_GUIDE.txt").exists()
    assert list((tmp_path / "Guides").glob("WordCount_v1.0.0_User_Guide.txt"))
