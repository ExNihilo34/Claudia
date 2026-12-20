"""Regression: the 3.3.0 owner-only commands are owner-only in claudia.auth itself (R8, R12)."""

from __future__ import annotations

import pytest

from claudia import auth

OWNER = "111111111111111111"
OTHER = "222222222222222222"
NEW_ACTIONS = ["settings", "mode", "edit", "topup", "package", "resume"]


@pytest.mark.parametrize("action", NEW_ACTIONS)
def test_new_actions_require_owner(monkeypatch: pytest.MonkeyPatch, action: str) -> None:
    monkeypatch.setenv("OWNER_DISCORD_ID", OWNER)
    assert auth.requires_owner(action)
    assert auth.requires_owner("!" + action.upper())
    assert auth.authorize(OWNER, action) is None
    refusal = auth.authorize(OTHER, action)
    assert refusal and action in refusal


@pytest.mark.parametrize("action", NEW_ACTIONS)
def test_new_actions_fail_closed_without_owner(monkeypatch: pytest.MonkeyPatch, action: str) -> None:
    monkeypatch.delenv("OWNER_DISCORD_ID", raising=False)
    assert auth.authorize(OWNER, action)
