"""run_build and DRY_RUN (R4, R9, R10, R-SAFE-3).

The test sandbox sets DRY_RUN=1 for every test, so each test here states the environment it
relies on instead of inheriting it. With no dry run requested the bundled engine is started once
with an explicit --provider-mode. With DRY_RUN set it is never started, even when the subprocess
call is patched, and the intended command is logged instead.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

import claudia.evolve as evolve
from claudia.logjson import read_events, set_log_path


def _spec(tmp_path: Path) -> Path:
    path = tmp_path / "spec.json"
    path.write_text('{"metadata":{"provider_mode":"anthropic_only"}}', encoding="utf-8")
    return path


@pytest.fixture
def log_file(tmp_path: Path):
    path = tmp_path / "log.jsonl"
    set_log_path(path)
    try:
        yield path
    finally:
        set_log_path(None)


def test_without_dry_run_the_engine_starts_once_with_the_explicit_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, log_file: Path
) -> None:
    monkeypatch.delenv("DRY_RUN", raising=False)
    monkeypatch.setenv("CLAUDIA_HOME", str(tmp_path))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic-key")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    spec = _spec(tmp_path)
    run = Mock(return_value=subprocess.CompletedProcess([], 0, "built\n", ""))
    monkeypatch.setattr(evolve.subprocess, "run", run)

    result = evolve.run_build(spec_path=spec, cap_usd=4.25, provider_mode="anthropic_only", cwd=tmp_path)

    assert result.returncode == 0
    assert not result.dry_run
    run.assert_called_once()
    command = run.call_args.args[0]
    assert command[1:4] == ["-m", "triumvirate", "build"]
    assert command[command.index("--spec") + 1] == str(spec)
    assert command[command.index("--cap") + 1] == "4.25"
    assert command[command.index("--provider-mode") + 1] == "anthropic_only"


@pytest.mark.parametrize("value", ["1", "true"])
def test_dry_run_never_starts_the_engine_even_when_subprocess_is_patched(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, log_file: Path, value: str
) -> None:
    monkeypatch.setenv("DRY_RUN", value)
    monkeypatch.setenv("CLAUDIA_HOME", str(tmp_path))
    run = Mock(side_effect=AssertionError("the build must not start in a dry run"))
    monkeypatch.setattr(evolve.subprocess, "run", run)

    result = evolve.run_build(
        spec_path=_spec(tmp_path), cap_usd=1, provider_mode="anthropic_only", cwd=tmp_path
    )

    run.assert_not_called()
    assert result.dry_run
    assert result.returncode == 0
    assert "--provider-mode" in result.command
    intents = [e for e in read_events() if e.get("action") == "triumvirate_build"]
    assert intents, "the intended build must be logged in a dry run"
