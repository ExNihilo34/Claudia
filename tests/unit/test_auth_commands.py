"""Unit tests for owner-only actions (R1), !set (R13), !evolve gates (R14) and the usage ledger (R16)."""

from __future__ import annotations

import json
import logging
import shutil
from datetime import datetime, timezone
from pathlib import Path

import pytest

from claudia import auth
from claudia.ledger import CapReached, UsageLedger
from claudia.limits import LimitError, Limits
from claudia.llm import LLMAdapter
from claudia.registry import Registry
from claudia.safety import FileGuard
from claudia.settings_edit import SetError, set_value
from claudia.state import State

OWNER = "111111111111111111"
OTHER = "222222222222222222"
SHIPPED_CONFIG = Path(__file__).resolve().parents[2] / "config"
FIXED_NOW = datetime(2026, 11, 10, 12, 0, tzinfo=timezone.utc)

OWNER_ACTIONS = ["approve", "reject", "evolve", "set", "restart", "freeze", "unfreeze", "rollback"]


def _val(obj: object) -> object:
    """Read a value that may be a method or a property."""
    return obj() if callable(obj) else obj


# ---------------------------------------------------------------- auth (R1)


def test_owner_check(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OWNER_DISCORD_ID", OWNER)
    assert auth.is_owner(OWNER) is True
    assert auth.is_owner(int(OWNER)) is True
    assert auth.is_owner(OTHER) is False
    assert auth.is_owner(None) is False


def test_owner_check_fails_closed_without_config(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OWNER_DISCORD_ID", raising=False)
    assert auth.owner_id() is None
    assert auth.is_owner(OWNER) is False
    assert auth.authorize(OWNER, "approve") is not None


@pytest.mark.parametrize("action", OWNER_ACTIONS)
def test_authorize_owner_actions(monkeypatch: pytest.MonkeyPatch, action: str) -> None:
    monkeypatch.setenv("OWNER_DISCORD_ID", OWNER)
    assert auth.requires_owner(action) is True
    assert auth.authorize(OWNER, action) is None
    refusal = auth.authorize(OTHER, action)
    assert isinstance(refusal, str) and refusal.strip()


def test_refusal_is_logged(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:
    monkeypatch.setenv("OWNER_DISCORD_ID", OWNER)
    with caplog.at_level(logging.DEBUG):
        auth.authorize(OTHER, "approve")
    assert caplog.records, "a refused owner action must be logged"


def test_read_only_actions_open_to_everyone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OWNER_DISCORD_ID", OWNER)
    for action in ("queue", "status", "help"):
        assert auth.requires_owner(action) is False
        assert auth.authorize(OTHER, action) is None


# ---------------------------------------------------------------- command context


def _write_agents_toml(config: Path, root: Path) -> Path:
    key_folder = root / "Key"
    key_folder.mkdir(parents=True, exist_ok=True)
    (key_folder / "start.bat").write_text("@echo off\n", encoding="utf-8")
    settings_file = key_folder / "key_options.json"
    settings_file.write_text(json.dumps({"max_items": 10, "ratio": 0.5}), encoding="utf-8")
    (config / "agents.toml").write_text(
        f"""
[agents.Key]
folder = "{key_folder.as_posix()}"
start_command = "{(key_folder / 'start.bat').as_posix()}"
channel_id = 1001
bot_user_id = 2001
tier_floor = 1
side_effect_tier = 1
version = "1.0.0"

[agents.Key.editable.max_items]
file = "{settings_file.as_posix()}"
min = 1
max = 50
type = "int"

[agents.Key.editable.ratio]
file = "{settings_file.as_posix()}"
min = 0.0
max = 1.0
type = "float"
""".strip(),
        encoding="utf-8",
    )
    return settings_file


@pytest.fixture()
def ctx(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    import claudia.evolve as evolve_mod
    from claudia.commands import Context
    from claudia.config import load_settings

    base = tmp_path / "Claudia"
    config = base / "config"
    config.mkdir(parents=True)
    shutil.copy(SHIPPED_CONFIG / "locked.toml", config / "locked.toml")
    shutil.copy(SHIPPED_CONFIG / "tiers.toml", config / "tiers.toml")
    _write_agents_toml(config, tmp_path)

    monkeypatch.setenv("CLAUDIA_HOME", str(base))
    monkeypatch.setenv("OWNER_DISCORD_ID", OWNER)
    monkeypatch.setenv("TRIUMVIRATE_SANDBOX", "1")
    monkeypatch.setenv("CLAUDIA_BUILDER_DIR", str(tmp_path / "Triumvirate"))
    monkeypatch.delenv("DRY_RUN", raising=False)

    def no_popen(*_a: object, **_k: object) -> None:
        raise AssertionError("no subprocess may start in this test")

    monkeypatch.setattr(evolve_mod.subprocess, "Popen", no_popen)

    context = Context.create(load_settings(base))
    spawned: list[str] = []
    monkeypatch.setattr(context, "spawn", lambda fn, name: spawned.append(name))
    context._test_spawned = spawned  # type: ignore[attr-defined]
    return context


def _proposal(ctx, status: str = "awaiting_approval", tier: int = 1):
    from claudia.proposals import Proposal

    pid = ctx.store.new_id()
    p = Proposal.from_dict(
        {
            "id": pid,
            "created_at": FIXED_NOW.isoformat(),
            "author": "NineS",
            "target_agent": "Key",
            "problem": "Lists are too long",
            "change": "Cap list length at 20 items",
            "expected_gain": "Shorter lists",
            "metric": "average items per list",
            "source_message_ids": [],
            "certifications": {},
            "impact": 3,
            "effort": 2,
            "tier": tier,
            "status": status,
            "run_id": None,
            "version_folder": None,
            "measurement": None,
        }
    )
    ctx.store.save(p)
    return p


@pytest.mark.parametrize(
    "text,action",
    [
        ("!approve abc", "approve"),
        ("!reject abc", "reject"),
        ("!evolve Key: shorter lists", "evolve"),
        ("!set Key max_items 20", "set"),
        ("!restart Key", "restart"),
        ("!freeze", "freeze"),
        ("!unfreeze", "unfreeze"),
        ("!rollback Key", "rollback"),
    ],
)
def test_non_owner_commands_are_refused(ctx, text: str, action: str) -> None:
    from claudia.commands import handle_command

    reply = handle_command(text, OTHER, ctx)
    refusal = auth.authorize(OTHER, action)
    assert refusal is not None
    assert refusal in reply
    assert _val(ctx.state.frozen) is False
    assert ctx._test_spawned == []


def test_non_owner_cannot_change_settings_file(ctx, tmp_path: Path) -> None:
    from claudia.commands import handle_command

    settings_file = tmp_path / "Key" / "key_options.json"
    before = settings_file.read_text(encoding="utf-8")
    handle_command("!set Key max_items 20", OTHER, ctx)
    assert settings_file.read_text(encoding="utf-8") == before


def test_owner_freeze_and_unfreeze(ctx) -> None:
    from claudia.commands import handle_command

    handle_command("!freeze", OWNER, ctx)
    assert _val(ctx.state.frozen) is True
    handle_command("!unfreeze", OWNER, ctx)
    assert _val(ctx.state.frozen) is False


def test_button_owner_only(ctx) -> None:
    from claudia.commands import handle_button

    p = _proposal(ctx)
    reply = handle_button(p.id, True, OTHER, ctx)
    assert auth.authorize(OTHER, "approve") in reply
    assert ctx.store.load(p.id).status == "awaiting_approval"

    handle_button(p.id, False, OWNER, ctx)
    assert ctx.store.load(p.id).status == "rejected"


def test_owner_approve_command(ctx) -> None:
    from claudia.commands import handle_command

    p = _proposal(ctx)
    handle_command(f"!approve {p.id}", OWNER, ctx)
    assert ctx.store.load(p.id).status in {"approved", "building"}


def test_model_free_commands_work_and_never_call_model(ctx, monkeypatch: pytest.MonkeyPatch) -> None:
    from claudia.commands import handle_command

    calls: list[str] = []

    def boom_call(self, *a: object, **k: object) -> str:
        calls.append("ledger")
        raise CapReached("cap reached")

    def boom_complete(self, *a: object, **k: object):
        calls.append("llm")
        raise AssertionError("model must not be called")

    monkeypatch.setattr(UsageLedger, "call", boom_call)
    monkeypatch.setattr(LLMAdapter, "complete", boom_complete)

    for text in ("!help", "!queue", "!status", "!usage"):
        reply = handle_command(text, OTHER, ctx)
        assert isinstance(reply, str) and reply.strip(), text

    handle_command("!freeze", OWNER, ctx)
    assert _val(ctx.state.frozen) is True
    assert handle_command("!status", OWNER, ctx).strip()
    handle_command("!unfreeze", OWNER, ctx)
    assert calls == []


def test_unknown_or_broken_command_does_not_raise(ctx) -> None:
    from claudia.commands import handle_command

    assert isinstance(handle_command("!nonsense", OWNER, ctx), str)
    assert isinstance(handle_command("!why does-not-exist", OWNER, ctx), str)
    assert isinstance(handle_command("!set", OWNER, ctx), str)


def test_owner_evolve_refused_while_frozen(ctx) -> None:
    from claudia.commands import handle_command

    handle_command("!freeze", OWNER, ctx)
    reply = handle_command("!evolve Key: shorter lists", OWNER, ctx)
    assert reply.strip()
    assert _val(ctx.state.in_flight) is None
    assert ctx._test_spawned == []


# ---------------------------------------------------------------- R14 Claudia gate


def test_claudia_evolve_refused_during_other_deploy(tmp_path: Path) -> None:
    state = State(tmp_path / "state.json", {})
    limits = Limits(state, tmp_path / "STOP", clock=lambda: FIXED_NOW)
    limits.check_evolve("Claudia", 1.0)  # allowed while nothing is deploying
    state.start_deploy("Key")
    with pytest.raises(LimitError):
        limits.check_evolve("Claudia", 1.0)
    state.finish_deploy("Key")
    limits.check_evolve("Claudia", 1.0)


# ---------------------------------------------------------------- !set (R13)


@pytest.fixture()
def set_env(tmp_path: Path):
    base = tmp_path / "Claudia"
    config = base / "config"
    config.mkdir(parents=True)
    settings_file = _write_agents_toml(config, tmp_path)
    registry = Registry.load(config / "agents.toml")
    guard = FileGuard(base, tmp_path / "backups", registry, config_dir=config, dry_run=False)
    return registry, guard, settings_file


def test_set_editable_key(set_env) -> None:
    registry, guard, settings_file = set_env
    old, new = set_value("Key", "max_items", "20", registry, guard)
    assert old == 10
    assert new == 20
    assert json.loads(settings_file.read_text(encoding="utf-8"))["max_items"] == 20


@pytest.mark.parametrize(
    "key,raw",
    [
        ("max_items", "500"),
        ("max_items", "0"),
        ("max_items", "abc"),
        ("ratio", "nan"),
        ("ratio", "inf"),
        ("ratio", "-0.1"),
        ("ratio", "1.5"),
    ],
)
def test_set_rejects_out_of_bounds(set_env, key: str, raw: str) -> None:
    registry, guard, settings_file = set_env
    before = settings_file.read_text(encoding="utf-8")
    with pytest.raises(SetError):
        set_value("Key", key, raw, registry, guard)
    assert settings_file.read_text(encoding="utf-8") == before


def test_set_refuses_unlisted_key(set_env) -> None:
    registry, guard, settings_file = set_env
    before = settings_file.read_text(encoding="utf-8")
    with pytest.raises(SetError) as info:
        set_value("Key", "budget", "100", registry, guard)
    assert str(info.value).strip()
    assert settings_file.read_text(encoding="utf-8") == before


def test_set_refuses_unknown_agent(set_env) -> None:
    registry, guard, _ = set_env
    with pytest.raises((SetError, KeyError)):
        set_value("Nobody", "max_items", "5", registry, guard)


# ---------------------------------------------------------------- ledger (R16)


class FakeAdapter:
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, system: str, prompt: str, max_tokens: int) -> tuple[str, int, int]:
        self.calls += 1
        return "hello", 1000, 1000


def _ledger(tmp_path: Path, cap: float) -> tuple[UsageLedger, FakeAdapter]:
    logs = tmp_path / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    adapter = FakeAdapter()
    ledger = UsageLedger(
        logs / "usage.jsonl",
        adapter,
        monthly_cap=cap,
        input_price_per_mtok=1000.0,
        output_price_per_mtok=1000.0,
        clock=lambda: FIXED_NOW,
    )
    return ledger, adapter


def test_ledger_records_spend(tmp_path: Path) -> None:
    ledger, adapter = _ledger(tmp_path, 100.0)
    assert ledger.call("hi", "system", 50) == "hello"
    assert adapter.calls == 1
    assert ledger.spent_this_month() == pytest.approx(2.0)
    assert ledger.cost(1000, 1000) == pytest.approx(2.0)


def test_ledger_enforces_monthly_cap(tmp_path: Path) -> None:
    ledger, adapter = _ledger(tmp_path, 3.0)
    reached = False
    for _ in range(5):
        try:
            ledger.call("hi", "system", 50)
        except CapReached:
            reached = True
            break
    assert reached
    assert ledger.cap_reached() is True
    count = adapter.calls
    with pytest.raises(CapReached):
        ledger.call("again", "system", 50)
    assert adapter.calls == count


def test_ledger_survives_reload(tmp_path: Path) -> None:
    ledger, _ = _ledger(tmp_path, 100.0)
    ledger.call("hi", "system", 50)
    again, _ = _ledger(tmp_path, 100.0)
    assert again.spent_this_month() == pytest.approx(2.0)
