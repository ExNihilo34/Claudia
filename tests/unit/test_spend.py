"""Build spend per provider and per mode; each run counted once (R11)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from claudia.spend import BuildSpend, SpendLedgerError, provider_of


@pytest.mark.parametrize(
    ("model", "provider"),
    [
        ("claude-opus-4-5", "anthropic"),
        ("claude-sonnet-4-5", "anthropic"),
        ("claude-3-5-haiku-latest", "anthropic"),
        ("gpt-5", "openai"),
        ("o3-mini", "openai"),
        ("gemini-2.5-pro", "gemini"),
        ("mystery-model", "unknown"),
    ],
)
def test_provider_of_maps_model_prefixes(model: str, provider: str) -> None:
    assert provider_of(model) == provider


class Clock:
    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


def _call(model: str, cost: float, stage: str = "build") -> dict:
    return {
        "model": model,
        "cost_usd": cost,
        "cost": cost,
        "stage": stage,
        "role": "builder",
        "input_tokens": 100,
        "output_tokens": 50,
    }


def _book(tmp_path: Path) -> tuple[BuildSpend, Clock]:
    clock = Clock(datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc))
    return BuildSpend(tmp_path / "build_spend.json", clock=clock), clock


def test_totals_per_provider_and_mode(tmp_path: Path) -> None:
    book, _ = _book(tmp_path)
    book.record_run("run-a", "p-1", "anthropic_only", [_call("claude-sonnet-4-5", 1.0)])
    book.record_run(
        "run-b",
        "p-2",
        "tri_provider",
        [_call("claude-opus-4-5", 2.0), _call("gpt-5", 0.5), _call("gemini-2.5-pro", 0.25)],
    )

    providers = book.by_provider()
    assert providers.get("anthropic", 0.0) == pytest.approx(3.0)
    assert providers.get("openai", 0.0) == pytest.approx(0.5)
    assert providers.get("gemini", 0.0) == pytest.approx(0.25)

    modes = book.by_mode()
    assert modes.get("anthropic_only", 0.0) == pytest.approx(1.0)
    assert modes.get("tri_provider", 0.0) == pytest.approx(2.75)


def test_same_run_is_counted_only_once(tmp_path: Path) -> None:
    book, _ = _book(tmp_path)
    calls = [_call("claude-sonnet-4-5", 1.0)]
    book.record_run("run-a", "p-1", "anthropic_only", calls)
    book.record_run("run-a", "p-1", "anthropic_only", calls)
    assert book.by_provider().get("anthropic", 0.0) == pytest.approx(1.0)

    grown = calls + [_call("claude-haiku-4-5", 0.25, stage="review")]
    book.record_run("run-a", "p-1", "anthropic_only", grown)
    assert book.by_provider().get("anthropic", 0.0) == pytest.approx(1.25)
    assert book.by_mode().get("anthropic_only", 0.0) == pytest.approx(1.25)


def test_since_filters_older_spend(tmp_path: Path) -> None:
    book, clock = _book(tmp_path)
    book.record_run("run-a", "p-1", "anthropic_only", [_call("claude-sonnet-4-5", 1.0)])
    later = clock.now + timedelta(days=8)
    clock.now = later
    book.record_run("run-b", "p-2", "anthropic_only", [_call("claude-sonnet-4-5", 0.5)])

    recent = book.by_provider(since=later - timedelta(days=1))
    assert recent.get("anthropic", 0.0) == pytest.approx(0.5)
    assert book.by_mode(since=later + timedelta(days=1)).get("anthropic_only", 0.0) == pytest.approx(0.0)


def test_topups_are_counted_per_month(tmp_path: Path) -> None:
    book, clock = _book(tmp_path)
    book.record_topup("p-1", 2.5)
    book.record_topup("p-2", 0.0)
    assert book.topups_this_month() == pytest.approx(2.5)

    clock.now = datetime(2027, 1, 2, 9, 0, tzinfo=timezone.utc)
    assert book.topups_this_month() == pytest.approx(0.0)


def test_spend_persists_across_instances(tmp_path: Path) -> None:
    book, clock = _book(tmp_path)
    book.record_run("run-a", "p-1", "tri_provider", [_call("gpt-5", 0.75)])
    book.record_topup("p-1", 1.0)

    again = BuildSpend(tmp_path / "build_spend.json", clock=clock)
    assert again.by_provider().get("openai", 0.0) == pytest.approx(0.75)
    assert again.topups_this_month() == pytest.approx(1.0)
    again.record_run("run-a", "p-1", "tri_provider", [_call("gpt-5", 0.75)])
    assert again.by_mode().get("tri_provider", 0.0) == pytest.approx(0.75)


def test_unreadable_book_is_never_silently_reset(tmp_path: Path) -> None:
    path = tmp_path / "build_spend.json"
    path.write_text("{ not json", encoding="utf-8")
    with pytest.raises(SpendLedgerError):
        book = BuildSpend(path, clock=Clock(datetime(2026, 12, 1, tzinfo=timezone.utc)))
        book.by_provider()
    assert path.read_text(encoding="utf-8") == "{ not json"
