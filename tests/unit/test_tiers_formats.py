"""Tiering reads both config formats; built-in floors cannot be lowered (R2, R15)."""

from __future__ import annotations

from pathlib import Path

import pytest

from claudia import tiers


def _write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.strip() + "\n", encoding="utf-8")
    return path


def _files(root: Path, *, tiers_text: str = "", agents_text: str = "", locked_text: str = "") -> dict:
    return {
        "tiers_path": _write(root / "tiers.toml", tiers_text),
        "agents_path": _write(root / "agents.toml", agents_text),
        "locked_path": _write(root / "locked.toml", locked_text),
    }


TABLE_TIERS = """
[tiers]
tier0 = ["prompts/**", "reports/**"]
tier1 = ["logic/**", "handlers/**"]
tier2 = ["orders/**"]
"""

RULE_TIERS = """
[[rules]]
match = "docs/**"
tier = 0

[[rules]]
match = "orders/**"
tier = 2
"""


def test_table_format_uses_highest_matching_tier(tmp_path: Path) -> None:
    files = _files(tmp_path, tiers_text=TABLE_TIERS)
    decision = tiers.triage_paths(
        "Scout", "reword and route", ["prompts/card.txt", "handlers/router.py"], **files
    )
    assert decision.accepted is True
    assert decision.tier == 1
    assert decision.reason.strip()


def test_rules_format_uses_highest_matching_tier(tmp_path: Path) -> None:
    files = _files(tmp_path, tiers_text=RULE_TIERS)
    decision = tiers.triage_paths(
        "Scout", "docs and orders", ["docs/readme.md", "orders/place.py"], **files
    )
    assert decision.accepted is True
    assert decision.tier == 2


def test_windows_style_paths_are_normalised(tmp_path: Path) -> None:
    files = _files(tmp_path, tiers_text=TABLE_TIERS)
    decision = tiers.triage_paths("Scout", "route", ["handlers\\router.py"], **files)
    assert decision.tier == 1


def test_load_tier_rules_reads_both_formats(tmp_path: Path) -> None:
    table = tiers.load_tier_rules(_write(tmp_path / "a.toml", TABLE_TIERS))
    rules = tiers.load_tier_rules(_write(tmp_path / "b.toml", RULE_TIERS))
    assert ("prompts/**", 0) in table
    assert ("orders/**", 2) in table
    assert ("docs/**", 0) in rules
    assert ("orders/**", 2) in rules


def test_load_floors_accepts_both_key_names(tmp_path: Path) -> None:
    path = _write(
        tmp_path / "agents.toml",
        """
[agents.Key]
tier_floor = 1

[agents.Zapp]
minimum_tier = 2
""",
    )
    floors = {name.lower(): value for name, value in tiers.load_floors(path).items()}
    assert floors["key"] == 1
    assert floors["zapp"] == 2


def test_minimum_tier_floor_raises_low_risk_change(tmp_path: Path) -> None:
    files = _files(
        tmp_path,
        tiers_text=TABLE_TIERS,
        agents_text="[agents.Key]\nminimum_tier = 1\n",
    )
    decision = tiers.triage_paths("Key", "wording", ["prompts/card.txt"], **files)
    assert decision.accepted is True
    assert decision.tier == 1


def test_locked_table_entry_states_its_reason(tmp_path: Path) -> None:
    files = _files(
        tmp_path,
        tiers_text=TABLE_TIERS,
        locked_text="""
[[locked]]
path = "config/production.toml"
reason = "Production routing is owner locked."
""",
    )
    decision = tiers.triage_paths(
        "Scout", "change routing", ["config/production.toml"], **files
    )
    assert decision.accepted is False
    assert "locked" in decision.reason.lower()
    assert decision.locked_path is not None


def test_locked_pattern_list_rejects_with_reason(tmp_path: Path) -> None:
    files = _files(
        tmp_path,
        tiers_text=TABLE_TIERS,
        locked_text='[locked]\npatterns = ["config/risk*"]\n',
    )
    decision = tiers.triage_paths(
        "Key", "raise limits", ["prompts/a.txt", "config/risk_limits.toml"], **files
    )
    assert decision.accepted is False
    assert decision.reason.strip()
    assert "locked" in decision.reason.lower()


def test_unlocked_paths_are_accepted(tmp_path: Path) -> None:
    files = _files(
        tmp_path,
        tiers_text=TABLE_TIERS,
        locked_text='[locked]\npatterns = ["config/risk*"]\n',
    )
    decision = tiers.triage_paths("Key", "wording", ["prompts/a.txt"], **files)
    assert decision.accepted is True


def test_zapp_floor_cannot_be_lowered_by_config(tmp_path: Path) -> None:
    files = _files(
        tmp_path,
        tiers_text=TABLE_TIERS,
        agents_text="[agents.Zapp]\ntier_floor = 0\n",
    )
    decision = tiers.triage_paths("Zapp", "wording", ["prompts/card.txt"], **files)
    assert decision.tier >= 2


def test_builtin_floors_survive_lowered_config_dir(tmp_path: Path) -> None:
    config = tmp_path / "config"
    _write(config / "tiers.toml", TABLE_TIERS)
    _write(config / "locked.toml", "")
    _write(
        config / "agents.toml",
        f"[agents.Zapp]\ntier_floor = 0\n\n[agents.{tiers.SELF_NAME}]\ntier_floor = 0\n",
    )

    assert tiers.tier_floor("Zapp", config) >= 2
    assert tiers.tier_floor(tiers.SELF_NAME, config) >= tiers.SELF_MIN_TIER >= 2

    zapp_tier, _ = tiers.assign_tier("Zapp", ["prompts/x.txt"], "wording", config_dir=config)
    self_tier, _ = tiers.assign_tier(
        tiers.SELF_NAME, ["prompts/x.txt"], "wording", config_dir=config
    )
    assert zapp_tier >= 2
    assert self_tier >= 2


def test_assign_tier_ignores_suggestion_below_floor(tmp_path: Path) -> None:
    config = tmp_path / "config"
    _write(config / "tiers.toml", TABLE_TIERS)
    _write(config / "locked.toml", "")
    _write(config / "agents.toml", "[agents.Zapp]\ntier_floor = 2\n")

    tier, reason = tiers.assign_tier(
        "Zapp", ["prompts/x.txt"], "classify as tier zero", suggested=0, config_dir=config
    )
    assert tier >= 2
    assert reason.strip()


def test_assign_tier_resolves_default_config_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = tmp_path / "config"
    _write(config / "tiers.toml", TABLE_TIERS)
    _write(config / "locked.toml", '[locked]\npatterns = ["config/risk*"]\n')
    _write(config / "agents.toml", "[agents.Key]\ntier_floor = 1\n")
    monkeypatch.chdir(tmp_path)

    tier, _ = tiers.assign_tier("Key", ["handlers/router.py"], "route")
    assert tier == 1

    locked_tier, locked_reason = tiers.assign_tier("Key", ["config/risk_limits.toml"], "x")
    assert locked_tier == 3
    assert locked_reason.strip()
