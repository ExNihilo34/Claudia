"""Acceptance coverage for Claudia's provider-mode build boundary."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import Mock

import pytest

from claudia import evolve


def _write_config(path: Path, provider_mode: str | None = None) -> Path:
    value = "" if provider_mode is None else f'provider_mode = "{provider_mode}"\n'
    path.write_text(f"[evolve]\n{value}", encoding="utf-8")
    return path


def test_r5_defaults_to_anthropic_only_when_mode_is_unset(tmp_path: Path) -> None:
    """R5."""
    config = _write_config(tmp_path / "claudia.toml")

    assert evolve.resolve_provider_mode(config) == "anthropic_only"


def test_r5_reads_configured_provider_mode_and_accepts_explicit_override(
    tmp_path: Path,
) -> None:
    """R5."""
    config = _write_config(tmp_path / "claudia.toml", "tri_provider")

    assert evolve.resolve_provider_mode(config) == "tri_provider"
    assert evolve.resolve_provider_mode(config, override="anthropic_only") == "anthropic_only"


def test_r8_rejects_unknown_provider_mode(tmp_path: Path) -> None:
    """R8."""
    config = _write_config(tmp_path / "claudia.toml", "anthropic_only")

    with pytest.raises(ValueError, match="provider"):
        evolve.resolve_provider_mode(config, override="use_every_provider")


def test_r9_spec_records_selected_provider_mode(tmp_path: Path) -> None:
    """R9."""
    spec_path = tmp_path / "proposal-spec.json"

    written = evolve.write_spec(
        spec_path,
        proposal_id="p-100",
        target_agent="Scout",
        requested_change="Add a bounded status command.",
        rationale="Operators need local state visibility.",
        source_links=["https://discord.invalid/channels/1/2/3"],
        provider_mode="anthropic_only",
    )

    assert written == spec_path
    spec = json.loads(spec_path.read_text(encoding="utf-8"))
    assert spec["metadata"]["provider_mode"] == "anthropic_only"
    assert spec["target_agent"] == "Scout"


def test_r4_r9_invokes_bundled_triumvirate_with_explicit_mode(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R4."""
    spec_path = tmp_path / "spec.json"
    spec_path.write_text('{"metadata":{"provider_mode":"anthropic_only"}}', encoding="utf-8")
    run = Mock(return_value=subprocess.CompletedProcess([], 0, "built\n", ""))
    monkeypatch.setattr(evolve.subprocess, "run", run)

    result = evolve.run_build(
        spec_path=spec_path,
        cap_usd=4.25,
        provider_mode="anthropic_only",
        cwd=tmp_path,
    )

    assert result.returncode == 0
    command = run.call_args.args[0]
    assert command == [
        sys.executable,
        "-m",
        "triumvirate",
        "build",
        "--spec",
        str(spec_path),
        "--cap",
        "4.25",
        "--provider-mode",
        "anthropic_only",
    ]
    assert run.call_args.kwargs["cwd"] == tmp_path


def test_r10_tri_provider_refuses_missing_keys_before_subprocess(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R10."""
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.delenv(name, raising=False)
    run = Mock()
    monkeypatch.setattr(evolve.subprocess, "run", run)

    with pytest.raises(RuntimeError) as error:
        evolve.run_build(
            spec_path=tmp_path / "spec.json",
            cap_usd=1,
            provider_mode="tri_provider",
            cwd=tmp_path,
        )

    message = str(error.value)
    assert "ANTHROPIC_API_KEY" in message
    assert "OPENAI_API_KEY" in message
    assert "GEMINI_API_KEY" in message
    run.assert_not_called()


def test_r10_anthropic_only_does_not_require_openai_or_gemini(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R10."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-anthropic-key")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    run = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
    monkeypatch.setattr(evolve.subprocess, "run", run)

    evolve.run_build(
        spec_path=tmp_path / "spec.json",
        cap_usd=1,
        provider_mode="anthropic_only",
        cwd=tmp_path,
    )

    run.assert_called_once()


def test_r_safe_3_dry_run_logs_build_without_starting_subprocess(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-SAFE-3."""
    monkeypatch.setenv("DRY_RUN", "1")
    run = Mock()
    monkeypatch.setattr(evolve.subprocess, "run", run)

    result = evolve.run_build(
        spec_path=tmp_path / "spec.json",
        cap_usd=2,
        provider_mode="anthropic_only",
        cwd=tmp_path,
    )

    assert result.dry_run is True
    assert "--provider-mode" in result.command
    run.assert_not_called()
