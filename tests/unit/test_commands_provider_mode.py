"""Owner-facing provider-mode controls: !evolve flags, !settings, card selector (R8, R16)."""

from __future__ import annotations

import dataclasses
import tomllib
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import MagicMock, Mock

import pytest

from claudia import commands, evolve, limits, triage
from claudia.proposals import Proposal, new_id
from claudia.settings_edit import SetError, set_claudia_setting
from claudia.state import State

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
ID_FIELDS = ("id", "pid", "proposal_id")
OWNER = "123456789012345678"
STRANGER = "987654321098765432"


def _placeholder(name: str, annotation: object):
    lowered = name.lower()
    if lowered in ID_FIELDS:
        return new_id(T0)
    if "target" in lowered or "agent" in lowered:
        return "Scout"
    text = str(annotation).lower()
    if "datetime" in text:
        return T0
    if "list" in text:
        return []
    if "dict" in text:
        return {}
    if "bool" in text:
        return False
    if "float" in text:
        return 0.0
    if "int" in text:
        return 0
    if "none" in text:
        return None
    return "Add a bounded status command."


def make_proposal(**overrides: object) -> Proposal:
    values = {}
    for field in dataclasses.fields(Proposal):
        if field.default is dataclasses.MISSING and field.default_factory is dataclasses.MISSING:
            values[field.name] = _placeholder(field.name, field.type)
    proposal = Proposal(**values)
    for key, value in overrides.items():
        setattr(proposal, key, value)
    return proposal


# --- !evolve parsing ----------------------------------------------------------


def test_evolve_without_flag_leaves_mode_to_default() -> None:
    agent, request, mode = commands.parse_evolve_command("!evolve Scout: add a status command")
    assert agent == "Scout"
    assert request == "add a status command"
    assert mode is None


@pytest.mark.parametrize(
    ("flag", "expected"),
    [("--anthropic-only", "anthropic_only"), ("--tri-provider", "tri_provider")],
)
def test_evolve_flags_select_mode(flag: str, expected: str) -> None:
    agent, request, mode = commands.parse_evolve_command(
        f"!evolve Scout: add a status command {flag}"
    )
    assert agent == "Scout"
    assert request == "add a status command"
    assert mode == expected


# --- !settings evolve.provider_mode -------------------------------------------


class FakeGuard:
    def __init__(self) -> None:
        self.writes: list[Path] = []

    def check(self, path: Path) -> Path:
        return Path(path)

    def write_text(self, path: Path, text: str) -> None:
        self.writes.append(Path(path))
        Path(path).write_text(text, encoding="utf-8")

    def append(self, path: Path, text: str) -> None:
        with Path(path).open("a", encoding="utf-8") as handle:
            handle.write(text)

    def unlink(self, path: Path) -> None:
        Path(path).unlink()


CLAUDIA_TOML = """# Claudia settings (owner comment kept)
[discord]
claudia_channel = 1

[evolve]
provider_mode = "anthropic_only"
per_job_cap = 5.0
"""


def _config(tmp_path: Path) -> Path:
    path = tmp_path / "config" / "claudia.toml"
    path.parent.mkdir(parents=True)
    path.write_text(CLAUDIA_TOML, encoding="utf-8")
    return path


def test_settings_changes_only_the_provider_mode(tmp_path: Path) -> None:
    path = _config(tmp_path)
    guard = FakeGuard()

    old, new = set_claudia_setting("evolve.provider_mode", "tri_provider", path, guard)

    assert old == "anthropic_only"
    assert new == "tri_provider"
    text = path.read_text(encoding="utf-8")
    assert "# Claudia settings (owner comment kept)" in text
    data = tomllib.loads(text)
    assert data["evolve"]["provider_mode"] == "tri_provider"
    assert data["evolve"]["per_job_cap"] == 5.0
    assert data["discord"]["claudia_channel"] == 1
    assert evolve.resolve_provider_mode(path) == "tri_provider"


def test_settings_rejects_unknown_mode(tmp_path: Path) -> None:
    path = _config(tmp_path)
    with pytest.raises((SetError, ValueError)):
        set_claudia_setting("evolve.provider_mode", "every_provider", path, FakeGuard())
    assert path.read_text(encoding="utf-8") == CLAUDIA_TOML


@pytest.mark.parametrize(
    "key", ["evolve.per_job_cap", "agents.Zapp.tier_floor", "agents.Zapp.backtest", "discord.claudia_channel"]
)
def test_settings_refuses_keys_outside_allowlist(tmp_path: Path, key: str) -> None:
    path = _config(tmp_path)
    with pytest.raises(SetError):
        set_claudia_setting(key, "0", path, FakeGuard())
    assert path.read_text(encoding="utf-8") == CLAUDIA_TOML


def test_settings_command_is_owner_only(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OWNER_DISCORD_ID", OWNER)
    path = _config(tmp_path)
    ctx = MagicMock()
    ctx.settings.claudia_toml = path

    reply = commands.handle_command("!settings evolve.provider_mode tri_provider", STRANGER, ctx)

    assert isinstance(reply, str) and reply.strip()
    assert path.read_text(encoding="utf-8") == CLAUDIA_TOML
    ctx.guard.write_text.assert_not_called()


# --- card mode selector --------------------------------------------------------


@pytest.mark.parametrize("mode", ["anthropic_only", "tri_provider"])
def test_card_mode_selector_is_owner_only(monkeypatch: pytest.MonkeyPatch, mode: str) -> None:
    monkeypatch.setenv("OWNER_DISCORD_ID", OWNER)
    ctx = MagicMock()

    reply = commands.handle_button(new_id(T0), mode, STRANGER, ctx)

    assert isinstance(reply, str) and reply.strip()
    ctx.store.save.assert_not_called()
    ctx.messenger.update_card.assert_not_called()


@pytest.mark.parametrize("mode", ["anthropic_only", "tri_provider"])
def test_card_shows_selected_mode(mode: str) -> None:
    proposal = make_proposal(provider_mode=mode, tier=1)
    text = triage.render_card(proposal)
    assert evolve.mode_label(mode) in text or mode in text


def test_mode_labels_are_distinct_for_reports() -> None:
    anthropic = evolve.mode_label("anthropic_only")
    tri = evolve.mode_label("tri_provider")
    assert anthropic.strip() and tri.strip()
    assert anthropic != tri


# --- owner controls keep working at the model cap ---------------------------


def _limits(tmp_path: Path) -> limits.Limits:
    state = State.load(tmp_path / "state.json")
    return limits.Limits(state, tmp_path / "STOP")


def test_status_freeze_and_rollback_work_at_model_cap(tmp_path: Path) -> None:
    gate = _limits(tmp_path)
    ledger = Mock()
    ledger.cap_reached.return_value = True
    ledger.remaining.return_value = 0.0

    for action in ("status", "freeze", "unfreeze", "rollback"):
        assert action not in limits.MODEL_ACTIONS
        gate.check_model_budget(action, ledger)
    for action in limits.MODEL_CAP_EXEMPT:
        gate.check_model_budget(action, ledger)


def test_chat_scribe_and_triage_pause_at_model_cap(tmp_path: Path) -> None:
    gate = _limits(tmp_path)
    ledger = Mock()
    ledger.cap_reached.return_value = True
    ledger.remaining.return_value = 0.0

    assert limits.MODEL_ACTIONS
    for action in limits.MODEL_ACTIONS:
        with pytest.raises(Exception):
            gate.check_model_budget(action, ledger)
