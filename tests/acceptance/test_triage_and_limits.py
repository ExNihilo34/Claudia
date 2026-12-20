"""Acceptance coverage for proposal triage and non-model safety controls."""

from __future__ import annotations

from pathlib import Path

import pytest

from claudia import evolve


def test_r2_zapp_has_tier_two_floor_even_for_low_risk_change(tmp_path: Path) -> None:
    """R2."""
    tiers = tmp_path / "tiers.toml"
    agents = tmp_path / "agents.toml"
    locked = tmp_path / "locked.toml"
    tiers.write_text(
        """
[[rules]]
match = "documentation"
tier = 0
""",
        encoding="utf-8",
    )
    agents.write_text(
        """
[agents.Zapp]
minimum_tier = 2
""",
        encoding="utf-8",
    )
    locked.write_text("", encoding="utf-8")

    decision = evolve.triage_proposal(
        target_agent="Zapp",
        requested_change="Update documentation",
        touched_paths=["docs/readme.md"],
        tiers_path=tiers,
        agents_path=agents,
        locked_path=locked,
    )

    assert decision.accepted is True
    assert decision.tier == 2


def test_r2_locked_path_is_rejected_with_stated_reason(tmp_path: Path) -> None:
    """R2."""
    tiers = tmp_path / "tiers.toml"
    agents = tmp_path / "agents.toml"
    locked = tmp_path / "locked.toml"
    tiers.write_text("", encoding="utf-8")
    agents.write_text("", encoding="utf-8")
    locked.write_text(
        """
[[locked]]
path = "config/production.toml"
reason = "Production routing is owner locked."
""",
        encoding="utf-8",
    )

    decision = evolve.triage_proposal(
        target_agent="Scout",
        requested_change="Change production routing",
        touched_paths=["config/production.toml"],
        tiers_path=tiers,
        agents_path=agents,
        locked_path=locked,
    )

    assert decision.accepted is False
    assert decision.reason
    assert "locked" in decision.reason.lower()


def test_r3_tier_one_build_requires_recorded_approval(tmp_path: Path) -> None:
    """R3."""
    with pytest.raises(PermissionError, match="approval"):
        evolve.authorize_build(
            proposal_id="p-approval",
            tier=1,
            approval=None,
            config_path=tmp_path / "claudia.toml",
        )


def test_r3_tier_zero_only_auto_approves_when_owner_enabled(tmp_path: Path) -> None:
    """R3."""
    disabled = tmp_path / "disabled.toml"
    disabled.write_text("[evolve]\nauto_approve_tier0 = false\n", encoding="utf-8")
    enabled = tmp_path / "enabled.toml"
    enabled.write_text("[evolve]\nauto_approve_tier0 = true\n", encoding="utf-8")

    assert evolve.authorize_build(
        proposal_id="p-zero-disabled",
        tier=0,
        approval=None,
        config_path=disabled,
    ) is False
    assert evolve.authorize_build(
        proposal_id="p-zero-enabled",
        tier=0,
        approval=None,
        config_path=enabled,
    ) is True


def test_r_safe_4_action_limit_stops_before_limit_is_exceeded(tmp_path: Path) -> None:
    """R-SAFE-4."""
    limiter = evolve.ActionLimiter(
        state_path=tmp_path / "action-limits.json",
        per_run_limit=2,
        per_day_limit=3,
    )

    limiter.record("build")
    limiter.record("build")
    with pytest.raises(RuntimeError, match="limit"):
        limiter.record("build")
