"""Escalation handling: top-up limits, redacted packages, resume mode, reminders (R12)."""

from __future__ import annotations

import dataclasses
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from claudia import escalation, evolve
from claudia.escalation import EscalationError
from claudia.proposals import Proposal, ProposalStore, new_id
from claudia.safety import redact
from claudia.state import State

T0 = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)
ID_FIELDS = ("id", "pid", "proposal_id")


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


def pid_of(proposal: Proposal) -> str:
    for name in ID_FIELDS:
        value = getattr(proposal, name, None)
        if isinstance(value, str) and value:
            return value
    raise AssertionError("proposal has no id field")


# --- top-up -----------------------------------------------------------------


def test_topup_within_limits_is_allowed() -> None:
    assert escalation.check_topup(5.0, 0.0, 1.0, 100.0) == pytest.approx(1.0)


def test_topup_over_twice_the_cap_is_refused_and_shows_maximum() -> None:
    with pytest.raises(EscalationError) as error:
        escalation.check_topup(4.0, 0.0, 20.0, 100.0)
    message = str(error.value)
    # Either reading of "up to 2x the original cap" gives a maximum of 4 or 8.
    assert "4" in message or "8" in message


def test_topup_over_monthly_allowance_is_refused_and_shows_maximum() -> None:
    with pytest.raises(EscalationError) as error:
        escalation.check_topup(5.0, 0.0, 4.0, 2.5)
    assert "2.5" in str(error.value)


def test_topup_with_no_allowance_left_is_refused() -> None:
    with pytest.raises(EscalationError):
        escalation.check_topup(5.0, 0.0, 1.0, 0.0)


# --- escalation package -----------------------------------------------------


def test_package_is_redacted_and_stays_under_its_folder(tmp_path: Path) -> None:
    secret = "sk-ant-api03-" + "Q" * 48
    assert redact(secret) != secret, "test premise: the secret must be recognisable"

    run_id = "20261130-210335-scout"
    runs_dir = tmp_path / "runs"
    run_dir = runs_dir / run_id
    run_dir.mkdir(parents=True)
    (run_dir / "state.json").write_text(
        '{"stage": "review", "note": "key ' + secret + '"}', encoding="utf-8"
    )
    (run_dir / "report.md").write_text(f"# Report\nleaked {secret}\n", encoding="utf-8")
    (run_dir / ".env").write_text(f"ANTHROPIC_API_KEY={secret}\n", encoding="utf-8")

    proposal = make_proposal(run_id=run_id, provider_mode="anthropic_only")
    pid = pid_of(proposal)
    out_root = tmp_path / "escalations"

    folder = escalation.make_package(proposal, runs_dir, out_root)

    assert Path(folder).resolve() == (out_root / pid).resolve()
    files = [p for p in Path(folder).rglob("*") if p.is_file()]
    assert files, "the package must contain at least one file"
    root = (out_root / pid).resolve()
    for path in files:
        assert path.resolve().is_relative_to(root)
        assert path.name != ".env"
        assert secret not in path.read_text(encoding="utf-8", errors="replace")


# --- resume keeps the original mode ----------------------------------------


def _fake_builder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    builder = tmp_path / "Triumvirate"
    interpreter = builder / ".venv" / "Scripts" / "python.exe"
    interpreter.parent.mkdir(parents=True)
    interpreter.write_text("", encoding="utf-8")
    monkeypatch.setenv("CLAUDIA_BUILDER_DIR", str(builder))
    monkeypatch.delenv("DRY_RUN", raising=False)

    commands: list[list[str]] = []

    class FakeProcess:
        returncode = 0
        stdout = iter(["run id: 20261130-210335-scout\n"])

        def wait(self, timeout: float | None = None) -> int:
            return 0

        def poll(self) -> int:
            return 0

    def fake_popen(command: list[str], **_kwargs: object) -> FakeProcess:
        commands.append(list(command))
        return FakeProcess()

    monkeypatch.setattr(evolve.subprocess, "Popen", fake_popen)
    monkeypatch.setattr(evolve.subprocess, "run", lambda *a, **k: pytest.fail("no run()"))
    return commands


@pytest.mark.parametrize("mode", ["anthropic_only", "tri_provider"])
def test_resume_passes_original_mode_and_remaining_cap(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str
) -> None:
    for name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(name, "test-key")
    commands = _fake_builder(tmp_path, monkeypatch)

    evolve.resume_triumvirate("20261130-210335-scout", 2.5, mode, lambda _line: None)

    assert len(commands) == 1
    command = commands[0]
    assert "resume" in command
    assert "20261130-210335-scout" in command
    assert command[command.index("--provider-mode") + 1] == mode
    assert "--cap" in command
    assert float(command[command.index("--cap") + 1]) == pytest.approx(2.5)
    assert sys.executable or command[0]


def test_resume_tri_provider_with_missing_key_is_refused(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    commands = _fake_builder(tmp_path, monkeypatch)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")

    with pytest.raises(RuntimeError) as error:
        evolve.resume_triumvirate("20261130-210335-scout", 1.0, "tri_provider", lambda _l: None)

    assert "OPENAI_API_KEY" in str(error.value)
    assert commands == []


# --- reminders --------------------------------------------------------------


def _escalated_store(tmp_path: Path) -> tuple[ProposalStore, State, str]:
    store = ProposalStore(tmp_path / "queue")
    state = State.load(tmp_path / "state.json")
    proposal = make_proposal(run_id="20261130-210335-scout", provider_mode="anthropic_only")
    proposal.set_status("escalated", note="build escalated", now=T0)
    store.save(proposal)
    quiet = make_proposal(run_id="", provider_mode="anthropic_only")
    setattr(quiet, next(n for n in ID_FIELDS if hasattr(quiet, n)), new_id(T0 + timedelta(seconds=1)))
    quiet.set_status("approved", note="approved", now=T0)
    store.save(quiet)
    return store, state, pid_of(proposal)


def _mentions(items: list[tuple[str, str]], pid: str) -> list[tuple[str, str]]:
    return [(key, text) for key, text in items if pid in key or pid in text]


def test_no_reminder_before_the_interval(tmp_path: Path) -> None:
    store, state, pid = _escalated_store(tmp_path)
    items = escalation.due_reminders(store, state, T0 + timedelta(hours=1), 24)
    assert _mentions(items, pid) == []


def test_reminders_are_deduplicated_per_interval(tmp_path: Path) -> None:
    store, state, pid = _escalated_store(tmp_path)

    first = _mentions(escalation.due_reminders(store, state, T0 + timedelta(hours=25), 24), pid)
    assert len(first) == 1

    again = _mentions(escalation.due_reminders(store, state, T0 + timedelta(hours=25), 24), pid)
    assert {key for key, _ in again} <= {key for key, _ in first}

    later = _mentions(escalation.due_reminders(store, state, T0 + timedelta(hours=50), 24), pid)
    assert len(later) == 1
    assert later[0][0] != first[0][0]


def test_only_escalated_proposals_get_reminders(tmp_path: Path) -> None:
    store, state, pid = _escalated_store(tmp_path)
    items = escalation.due_reminders(store, state, T0 + timedelta(hours=25), 24)
    for key, text in items:
        assert pid in key or pid in text
