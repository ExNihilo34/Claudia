"""3.3.0: provider-mode rules and the build commands that carry the mode (all offline)."""

from __future__ import annotations

import inspect
import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from claudia import evolve, provider_mode

KEYS = ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY")


def _config(path: Path, body: str) -> Path:
    path.write_text(body, encoding="utf-8")
    return path


# ------------------------------------------------------------------ normalisation and resolution
@pytest.mark.parametrize(
    "spelling, expected",
    [
        ("anthropic_only", "anthropic_only"),
        ("--anthropic-only", "anthropic_only"),
        ("Anthropic-Only", "anthropic_only"),
        ("tri_provider", "tri_provider"),
        ("--tri-provider", "tri_provider"),
        ("Tri-Provider", "tri_provider"),
    ],
)
def test_normalise_accepts_flag_and_case_spellings(spelling, expected):
    assert provider_mode.normalise_mode(spelling) == expected


@pytest.mark.parametrize("bad", ["", "openai_only", "all", "tri", "anthropic only please"])
def test_normalise_rejects_unknown_modes(bad):
    with pytest.raises(ValueError, match="provider"):
        provider_mode.normalise_mode(bad)


def test_modes_and_default_are_the_contracts():
    assert set(provider_mode.PROVIDER_MODES) == {"anthropic_only", "tri_provider"}
    assert provider_mode.DEFAULT_MODE == "anthropic_only"


def test_missing_config_file_defaults_to_anthropic_only(tmp_path):
    assert provider_mode.resolve_provider_mode(tmp_path / "absent.toml") == "anthropic_only"


def test_section_without_the_key_defaults_to_anthropic_only(tmp_path):
    cfg = _config(tmp_path / "claudia.toml", "[evolve]\nper_job_cap = 5.0\n")
    assert provider_mode.resolve_provider_mode(cfg) == "anthropic_only"


def test_configured_mode_is_used_and_override_wins(tmp_path):
    cfg = _config(tmp_path / "claudia.toml", '[evolve]\nprovider_mode = "tri_provider"\n')
    assert provider_mode.resolve_provider_mode(cfg) == "tri_provider"
    assert provider_mode.resolve_provider_mode(cfg, override="anthropic_only") == "anthropic_only"
    assert provider_mode.resolve_provider_mode(cfg, override="--anthropic-only") == "anthropic_only"


def test_invalid_configured_mode_raises_instead_of_falling_back(tmp_path):
    cfg = _config(tmp_path / "claudia.toml", '[evolve]\nprovider_mode = "every_vendor"\n')
    with pytest.raises(ValueError):
        provider_mode.resolve_provider_mode(cfg)


def test_evolve_reexports_the_same_resolver(tmp_path):
    cfg = _config(tmp_path / "claudia.toml", '[evolve]\nprovider_mode = "tri_provider"\n')
    assert evolve.resolve_provider_mode(cfg) == provider_mode.resolve_provider_mode(cfg)


# ------------------------------------------------------------------ keys and readiness
def test_required_keys_per_mode():
    assert set(provider_mode.required_keys("tri_provider")) == set(KEYS)
    anthropic = provider_mode.required_keys("anthropic_only")
    assert "OPENAI_API_KEY" not in anthropic and "GEMINI_API_KEY" not in anthropic


def test_blank_keys_count_as_missing_and_values_are_never_returned():
    env = {"ANTHROPIC_API_KEY": "sk-ant-secret-value", "OPENAI_API_KEY": "   "}
    missing = provider_mode.missing_keys("tri_provider", env)
    assert set(missing) == {"OPENAI_API_KEY", "GEMINI_API_KEY"}
    assert "sk-ant-secret-value" not in json.dumps(missing)
    assert provider_mode.missing_keys("tri_provider", {k: "x" for k in KEYS}) == []


def test_key_check_refuses_tri_provider_only():
    with pytest.raises(Exception) as err:
        provider_mode.check_keys_before_spend("tri_provider", {"ANTHROPIC_API_KEY": "a"})
    assert "OPENAI_API_KEY" in str(err.value) and "GEMINI_API_KEY" in str(err.value)
    assert provider_mode.check_keys_before_spend("anthropic_only", {"ANTHROPIC_API_KEY": "a"}) is None
    assert provider_mode.check_keys_before_spend("tri_provider", {k: "x" for k in KEYS}) is None


def test_readiness_reports_both_modes_separately_without_values():
    env = {"ANTHROPIC_API_KEY": "sk-ant-not-shown-123"}
    ready = provider_mode.readiness(env)
    assert set(ready) >= {"anthropic_only", "tri_provider"}
    assert ready["anthropic_only"]["ready"] is True
    assert ready["tri_provider"]["ready"] is False
    assert set(ready["tri_provider"]["missing"]) == {"OPENAI_API_KEY", "GEMINI_API_KEY"}
    assert "sk-ant-not-shown-123" not in json.dumps(ready, default=str)
    full = provider_mode.readiness({k: "x" for k in KEYS})
    assert full["tri_provider"]["ready"] is True and full["tri_provider"]["missing"] == []


# ------------------------------------------------------------------ build_command / run_build
def test_build_command_shapes(tmp_path):
    spec = tmp_path / "spec.json"
    assert evolve.build_command(spec, 3.5, "tri_provider", python="py") == [
        "py", "-m", "triumvirate", "build", "--spec", str(spec), "--cap", "3.5",
        "--provider-mode", "tri_provider",
    ]
    assert evolve.build_command(spec, 3.5, "anthropic_only", python="py", yes=True) == [
        "py", "-m", "triumvirate", "build", "--spec", str(spec), "--yes", "--cap", "3.5",
        "--provider-mode", "anthropic_only",
    ]
    legacy = evolve.build_command(spec, 3.5, None, python="py")
    assert "--provider-mode" not in legacy and legacy[-2:] == ["--cap", "3.5"]


def test_zero_cap_is_a_valid_cap_in_the_command(tmp_path):
    command = evolve.build_command(tmp_path / "s.json", 0.0, "anthropic_only", python="py")
    cap = command[command.index("--cap") + 1]
    assert float(cap) == 0.0


def test_run_build_rejects_unknown_mode_before_anything(tmp_path, monkeypatch):
    monkeypatch.delenv("DRY_RUN", raising=False)
    run = Mock()
    monkeypatch.setattr(evolve.subprocess, "run", run)
    with pytest.raises(ValueError):
        evolve.run_build(spec_path=tmp_path / "s.json", cap_usd=1.5, provider_mode="everyone", cwd=tmp_path)
    run.assert_not_called()


def test_run_build_tri_provider_with_all_keys_passes_the_mode(tmp_path, monkeypatch):
    monkeypatch.delenv("DRY_RUN", raising=False)
    for name in KEYS:
        monkeypatch.setenv(name, f"test-{name.lower()}")
    run = Mock(return_value=subprocess.CompletedProcess([], 0, "ok\n", ""))
    monkeypatch.setattr(evolve.subprocess, "run", run)
    spec = tmp_path / "s.json"
    result = evolve.run_build(spec_path=spec, cap_usd=2.5, provider_mode="tri_provider", cwd=tmp_path)
    command = run.call_args.args[0]
    assert command[0] == sys.executable and command[1:4] == ["-m", "triumvirate", "build"]
    assert command[-2:] == ["--provider-mode", "tri_provider"]
    assert result.provider_mode == "tri_provider" and result.dry_run is False
    assert run.call_args.kwargs.get("timeout") is not None
    for name in KEYS:
        assert f"test-{name.lower()}" not in " ".join(command)


def test_run_build_names_only_the_missing_key(tmp_path, monkeypatch):
    monkeypatch.delenv("DRY_RUN", raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    monkeypatch.setenv("OPENAI_API_KEY", "b")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    run = Mock()
    monkeypatch.setattr(evolve.subprocess, "run", run)
    with pytest.raises(RuntimeError) as err:
        evolve.run_build(spec_path=tmp_path / "s.json", cap_usd=1.5, provider_mode="tri_provider", cwd=tmp_path)
    assert "GEMINI_API_KEY" in str(err.value)
    run.assert_not_called()


def test_dry_run_still_refuses_missing_tri_provider_keys(tmp_path, monkeypatch):
    monkeypatch.setenv("DRY_RUN", "1")
    for name in KEYS:
        monkeypatch.delenv(name, raising=False)
    run = Mock()
    monkeypatch.setattr(evolve.subprocess, "run", run)
    with pytest.raises(RuntimeError):
        evolve.run_build(spec_path=tmp_path / "s.json", cap_usd=1.5, provider_mode="tri_provider", cwd=tmp_path)
    run.assert_not_called()


def test_dry_run_records_the_mode_in_the_intended_command(tmp_path, monkeypatch):
    monkeypatch.setenv("DRY_RUN", "1")
    run = Mock()
    monkeypatch.setattr(evolve.subprocess, "run", run)
    result = evolve.run_build(spec_path=tmp_path / "s.json", cap_usd=0, provider_mode="anthropic_only", cwd=tmp_path)
    assert result.dry_run is True and result.provider_mode == "anthropic_only"
    i = result.command.index("--provider-mode")
    assert result.command[i + 1] == "anthropic_only"
    run.assert_not_called()


# ------------------------------------------------------------------ run_triumvirate (streamed build)
def _builder(tmp_path: Path, monkeypatch) -> Path:
    folder = tmp_path / "Builder"
    interpreter = folder / ".venv" / "Scripts" / "python.exe"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("", encoding="utf-8")
    monkeypatch.setenv("CLAUDIA_BUILDER_DIR", str(folder))
    monkeypatch.delenv("DRY_RUN", raising=False)
    return interpreter


def _fake_popen(commands: list):
    class FakeProcess:
        returncode = 0

        def __init__(self) -> None:
            self.stdout = iter(["run id: run-7\n", "final cost: $1.00\n"])

        def wait(self, timeout=None):
            return 0

        def poll(self):
            return 0

    def popen(command, **kwargs):
        commands.append(list(command))
        return FakeProcess()

    return popen


def test_run_triumvirate_legacy_shape_without_mode(tmp_path, monkeypatch):
    interpreter = _builder(tmp_path, monkeypatch)
    commands: list = []
    monkeypatch.setattr(evolve.subprocess, "Popen", _fake_popen(commands))
    spec = tmp_path / "spec.json"
    spec.write_text("{}", encoding="utf-8")
    evolve.run_triumvirate(spec, 6.5, lambda _line: None)
    assert commands == [[str(interpreter), "-m", "triumvirate", "build", "--spec", str(spec), "--yes", "--cap", "6.5"]]


def test_run_triumvirate_appends_the_mode_when_given(tmp_path, monkeypatch):
    interpreter = _builder(tmp_path, monkeypatch)
    commands: list = []
    monkeypatch.setattr(evolve.subprocess, "Popen", _fake_popen(commands))
    spec = tmp_path / "spec.json"
    spec.write_text("{}", encoding="utf-8")
    result = evolve.run_triumvirate(spec, 6.5, lambda _line: None, provider_mode="anthropic_only")
    assert commands == [[str(interpreter), "-m", "triumvirate", "build", "--spec", str(spec), "--yes", "--cap", "6.5",
                         "--provider-mode", "anthropic_only"]]
    assert result.run_id == "run-7"


# ------------------------------------------------------------------ every build entry point carries the mode
def test_evolve_job_and_resume_always_pass_the_mode_explicitly():
    job = inspect.getsource(evolve.evolve_job)
    assert "provider_mode=" in job
    resume = inspect.getsource(evolve.resume_triumvirate)
    assert "provider_mode" in resume and "resume" in resume


def test_spec_records_mode_for_each_mode(tmp_path):
    for mode in ("anthropic_only", "tri_provider"):
        path = tmp_path / f"{mode}.json"
        evolve.write_spec(path, proposal_id="P1", target_agent="Key", requested_change="x", rationale="y",
                          source_links=[], provider_mode=mode)
        assert json.loads(path.read_text(encoding="utf-8"))["metadata"]["provider_mode"] == mode
