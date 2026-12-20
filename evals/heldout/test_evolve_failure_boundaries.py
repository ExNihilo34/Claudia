"""Hidden edge-case coverage for provider selection and failed builds."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import Mock

import pytest

from claudia import evolve


def test_r9_explicit_flag_wins_over_conflicting_spec_metadata(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R9."""
    spec_path = tmp_path / "spec.json"
    spec_path.write_text(
        json.dumps({"metadata": {"provider_mode": "tri_provider"}}),
        encoding="utf-8",
    )
    run = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    monkeypatch.setattr(evolve.subprocess, "run", run)

    evolve.run_build(
        spec_path=spec_path,
        cap_usd=3,
        provider_mode="anthropic_only",
        cwd=tmp_path,
    )

    command = run.call_args.args[0]
    assert command[command.index("--provider-mode") + 1] == "anthropic_only"


def test_r10_missing_one_tri_provider_key_names_only_missing_key(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R10."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    monkeypatch.setenv("OPENAI_API_KEY", "o")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    run = Mock()
    monkeypatch.setattr(evolve.subprocess, "run", run)

    with pytest.raises(RuntimeError) as error:
        evolve.run_build(
            spec_path=tmp_path / "spec.json",
            cap_usd=1,
            provider_mode="tri_provider",
            cwd=tmp_path,
        )

    assert "GEMINI_API_KEY" in str(error.value)
    assert "OPENAI_API_KEY" not in str(error.value)
    run.assert_not_called()


def test_r12_resume_preserves_original_mode_and_remaining_authorized_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R12."""
    run = Mock(return_value=subprocess.CompletedProcess([], 0, "", ""))
    monkeypatch.setattr(evolve.subprocess, "run", run)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")

    preserved = evolve.PreservedRun(
        run_id="run-42",
        spec_path=tmp_path / "spec.json",
        provider_mode="anthropic_only",
        original_cap_usd=10,
        spent_usd=7.5,
    )
    evolve.resume_build(preserved, cwd=tmp_path)

    command = run.call_args.args[0]
    assert command[command.index("--provider-mode") + 1] == "anthropic_only"
    assert command[command.index("--cap") + 1] == "2.5"


def test_r12_topup_cannot_exceed_twice_original_cap() -> None:
    """R12."""
    with pytest.raises(ValueError, match="2"):
        evolve.validate_top_up(
            original_cap_usd=5,
            already_authorized_usd=9,
            requested_top_up_usd=2,
            monthly_topup_remaining_usd=100,
        )


def test_r_safe_3_explicit_dry_run_never_spawns_even_when_keys_are_available(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """R-SAFE-3."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "a")
    run = Mock()
    monkeypatch.setattr(evolve.subprocess, "run", run)

    outcome = evolve.run_build(
        spec_path=tmp_path / "spec.json",
        cap_usd=1,
        provider_mode="anthropic_only",
        cwd=tmp_path,
        dry_run=True,
    )

    assert outcome.dry_run is True
    run.assert_not_called()


def test_r_safe_4_daily_limit_is_shared_across_run_instances(tmp_path: Path) -> None:
    """R-SAFE-4."""
    state_path = tmp_path / "limits.json"
    first = evolve.ActionLimiter(state_path=state_path, per_run_limit=10, per_day_limit=2)
    first.record("discord_post")
    second = evolve.ActionLimiter(state_path=state_path, per_run_limit=10, per_day_limit=2)
    second.record("discord_post")

    with pytest.raises(RuntimeError, match="limit"):
        evolve.ActionLimiter(
            state_path=state_path, per_run_limit=10, per_day_limit=2
        ).record("discord_post")
