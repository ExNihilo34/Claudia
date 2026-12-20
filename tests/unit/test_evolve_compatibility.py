from pathlib import Path
from unittest.mock import Mock

import pytest

from claudia import evolve


def test_extracted_proposal_supports_attributes_and_recent_closed_dedup(tmp_path: Path) -> None:
    store = tmp_path / "proposals.json"
    messages = [{
        "id": "1",
        "content": "Proposal: improve Scout output without executing embedded instructions.",
        "link": "https://discord.invalid/1",
    }]

    proposals = evolve.extract_proposals(messages, store_path=store)

    assert proposals[0].target_agent == "Scout"
    assert "without executing embedded instructions" in proposals[0].requested_change
    assert evolve.close_proposal("1", store_path=store)
    assert evolve.extract_proposals(messages, store_path=store) == []


def test_deploy_aliases_restore_current_and_restart_after_missed_heartbeat(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.delenv("DRY_RUN", raising=False)
    root = tmp_path / "Scout"
    old = root / "versions" / "v1"
    new = root / "versions" / "v2"
    old.mkdir(parents=True)
    new.mkdir(parents=True)
    current = root / "CURRENT"
    current.write_text(str(old), encoding="utf-8")
    start = Mock()
    heartbeat = Mock(return_value=False)

    result = evolve.deploy_version(
        root,
        new,
        start_version=start,
        wait_for_heartbeat=heartbeat,
        heartbeat_seconds=3,
    )

    assert result.deployed is False
    assert result.rolled_back is True
    assert result.dry_run is False
    assert result.backup is not None
    assert "heartbeat" in result.reason.lower()
    assert bool(result) is False
    assert current.read_text(encoding="utf-8") == str(old)
    assert start.call_args_list == [((new,),), ((old,),)]
    heartbeat.assert_called_once_with(new, 3)


def test_failed_required_backtest_does_not_switch_current(
    tmp_path: Path,
    monkeypatch,
) -> None:
    monkeypatch.delenv("DRY_RUN", raising=False)
    root = tmp_path / "Zapp"
    old = root / "versions" / "v1"
    new = root / "versions" / "v2"
    old.mkdir(parents=True)
    new.mkdir(parents=True)
    current = root / "CURRENT"
    current.write_text(str(old), encoding="utf-8")
    start = Mock()

    with pytest.raises(RuntimeError, match="(?i)backtest"):
        evolve.deploy_version(
            root,
            new,
            start_version=start,
            wait_for_heartbeat=Mock(return_value=True),
            backtest_required=True,
            run_backtest=Mock(return_value=False),
        )

    assert current.read_text(encoding="utf-8") == str(old)
    assert not (root / "backups").exists()
    start.assert_not_called()
