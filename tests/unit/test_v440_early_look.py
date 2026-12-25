"""New in 4.4.0: a daily look before the 7 days are over. It warns early, says it once, and never decides anything."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from claudia import measure as m
from claudia.proposals import Proposal, ProposalStore

T0 = datetime(2026, 11, 20, 12, tzinfo=timezone.utc)


class Says:
    def __init__(self):
        self.said = []

    def send(self, _channel, text, key=None):
        self.said.append(text)
        return True


@pytest.fixture
def world(tmp_path):
    def make(after: float, tier: int = 0, metric: str = "reply_seconds"):
        rows = [{"ts": (T0 + timedelta(hours=2 * i + 1)).isoformat(), "metric": "reply_seconds", "value": (4 if i < 0 else after) + i % 5 / 5}
                for i in range(-84, 84)]
        (tmp_path / "m.jsonl").write_text("\n".join(map(json.dumps, rows)), encoding="utf-8")
        entry = SimpleNamespace(name="NineS", folder=str(tmp_path), current_folder=lambda: tmp_path,
                                metric_sources={"reply_seconds": {"path": "m.jsonl", "direction": "lower"}})
        store = ProposalStore(tmp_path / "queue")
        p = Proposal.from_dict({"id": "P20261120-000001", "created_at": T0.isoformat(), "target_agent": "NineS", "metric": metric,
                                "tier": tier, "status": "shipped", "history": [{"ts": T0.isoformat(), "to": "shipped"}]})
        store.save(p)
        ctx = SimpleNamespace(registry=SimpleNamespace(get=lambda _n: entry), store=store, messenger=Says(), guard=None, state=None,
                              settings=SimpleNamespace(home=tmp_path, base_dir=tmp_path))
        return p, ctx
    return make


@pytest.fixture(autouse=True)
def _no_deploy_file(monkeypatch):
    monkeypatch.setattr(m.deployer, "find_deploy", lambda *_: None)
    monkeypatch.setattr(m.deployer, "_history_path", lambda *_: None)
    monkeypatch.setattr(m.deployer, "rollback", lambda *a, **k: pytest.fail("an early look must never go back by itself"))


def test_a_clearly_worse_change_is_said_once_and_left_alone(world):
    p, ctx = world(after=9)
    assert m.early_look(p, ctx, T0 + timedelta(days=1, hours=23)) is None            # too early for any word
    seen = m.early_look(p, ctx, T0 + timedelta(days=2, hours=1))
    assert seen["worse"] and seen["day"] == 2
    m.early_look(p, ctx, T0 + timedelta(days=3, hours=1))
    assert len(ctx.messenger.said) == 1 and "I changed nothing" in ctx.messenger.said[0]
    kept = ctx.store.load(p.id)
    assert kept.status == "shipped" and kept.measurement is None and kept.early["day"] == 3 and kept.early["told"]


def test_better_or_unclear_stays_quiet(world):
    for after in (4, 1):
        p, ctx = world(after=after)
        assert not m.early_look(p, ctx, T0 + timedelta(days=4))["worse"]
        assert ctx.messenger.said == []


def test_few_readings_say_nothing_early_even_when_the_final_rule_would(world):
    before = [(T0 - timedelta(days=d, hours=h), 4 + h / 10) for d in range(1, 5) for h in (1, 2)]
    after = [(T0 + timedelta(days=d, hours=h), 9 + h / 10) for d in range(0, 3) for h in (1, 2)]
    assert m.compare(before, after, lower_better=True)["verdict"] == "worse"
    assert m.compare(before, after, lower_better=True, min_samples=10, alpha=m.EARLY_ALPHA)["verdict"] == m.INSUFFICIENT


def test_no_source_and_after_the_week_there_is_no_early_look(world):
    p, ctx = world(after=9, metric="owner mood")
    assert m.early_look(p, ctx, T0 + timedelta(days=3)) is None
    p, ctx = world(after=9)
    assert m.early_look(p, ctx, T0 + timedelta(days=7)) is None


def test_once_a_day(world):
    p, ctx = world(after=4)
    now = T0 + timedelta(days=3)
    assert m.early_due(p, now)
    m.early_look(p, ctx, now)
    assert not m.early_due(p, now + timedelta(hours=23)) and m.early_due(p, now + timedelta(hours=24))


def test_asking_before_the_week_is_over_does_not_close_the_measurement(world):
    from claudia.commands import _cmd_measure
    p, ctx = world(after=9, tier=0)
    ctx.now = lambda: T0 + timedelta(days=3)
    text = _cmd_measure(ctx, p.id)
    assert "day 3 of 7" in text and "worse" in text and "7-day result comes on" in text
    assert ctx.store.load(p.id).status == "shipped"
    ctx.now = lambda: T0 + timedelta(hours=5)
    assert "too early" in _cmd_measure(ctx, p.id)


def test_an_older_claudia_and_a_damaged_record_can_read_the_file():
    p = Proposal.from_dict({"id": "x", "early": "broken", "something_newer": 1})
    assert p.early is None
