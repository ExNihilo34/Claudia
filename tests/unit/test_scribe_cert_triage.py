"""R2, R5, R6 pieces testable without Discord or the model."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from claudia.proposals import ProposalStore, normalise_change, utcnow
from claudia.scribe import is_measurable, make_proposal, parse_items
from claudia.state import State
from claudia.triage import apply_decision, render_card, reminder_text


def _proposal(pid: str, change: str = "Shorten the daily report", status: str = "new"):
    p = make_proposal(
        id=pid,
        created_at=utcnow().isoformat(),
        author="NineS",
        target_agent="Key",
        problem="Report too long",
        change=change,
        expected_gain="Faster reading",
        metric="report length in lines",
        source_message_ids=[],
    )
    p.status = status
    return p


def test_normalise_change_ignores_case_and_spacing() -> None:
    assert normalise_change("  Shorten THE   report. ") == normalise_change("shorten the report")


def test_store_round_trip_and_dedup(tmp_path: Path) -> None:
    store = ProposalStore(tmp_path / "queue")
    p = _proposal("p-0001")
    store.save(p)
    back = store.load(p.id)
    assert back.change == p.change and back.target_agent == "Key"
    assert store.is_duplicate("Key", "shorten the daily   REPORT", utcnow())
    assert not store.is_duplicate("Key", "something else entirely", utcnow())
    assert not store.is_duplicate("Key", p.change, utcnow() + timedelta(days=31))


def test_vague_metrics_dropped() -> None:
    assert not is_measurable("")
    assert is_measurable("number of failed orders per day")


def test_parse_items_handles_garbage() -> None:
    assert parse_items("not json at all") == []
    items = parse_items('Here: [{"target_agent": "Key", "change": "x", "metric": "count"}]')
    assert items and items[0]["target_agent"] == "Key"


def test_owner_decision_and_reminder(tmp_path: Path) -> None:
    store = ProposalStore(tmp_path / "queue")
    p = _proposal("p-0002", status="awaiting_approval")
    p.tier = 1
    store.save(p)
    text = reminder_text(store)
    assert text and "p-0002" in text
    assert "p-0002" in render_card(p)
    apply_decision(p, True, store)
    assert store.load("p-0002").status == "approved"
    # idempotent: a second decision leaves it alone
    apply_decision(store.load("p-0002"), False, store)
    assert store.load("p-0002").status == "approved"


def test_graduation_counter_and_reset(tmp_path: Path) -> None:
    state = State(tmp_path / "state.json")
    for _ in range(9):
        state.record_graduation_event("Key", True)
    assert not state.graduated("Key")
    state.record_graduation_event("Key", True)
    assert state.graduated("Key")
    state.record_graduation_event("Key", False)
    assert not state.graduated("Key")
    reloaded = State.load(tmp_path / "state.json")
    assert not reloaded.graduated("Key")
