"""3.2.0-public.2: a 7-day verdict must be earned, and the every-minute pass must not re-read unchanged files."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from claudia import measure as m
from claudia.ledger import UsageLedger
from claudia.proposals import Proposal, ProposalStore
from claudia.triage import render_card

T0 = datetime(2026, 11, 20, 12, tzinfo=timezone.utc)


def _rows(values_by_day: dict[int, list[float]]) -> list[tuple[datetime, float]]:
    return [(T0 + timedelta(days=d, minutes=i), v) for d, vals in values_by_day.items() for i, v in enumerate(vals)]


def _entry(**sources: dict) -> SimpleNamespace:
    return SimpleNamespace(name="NineS", metric_sources=sources, folder=".")


# ------------------------------------------------------------------ the right metric or none


def test_never_falls_back_to_another_metric() -> None:
    entry = _entry(reply_seconds={"path": "logs/metrics.jsonl", "direction": "lower"})
    assert m.pick_source(entry, "owner judgement after 7 days") is None
    assert m.pick_source(entry, "reply_seconds")["path"] == "logs/metrics.jsonl"
    assert m.pick_source(entry, "median reply seconds per chat")["path"] == "logs/metrics.jsonl"
    assert m.pick_source(entry, "Reply-Seconds") is not None


def test_empty_metric_uses_the_only_source_but_never_guesses_between_two() -> None:
    one = _entry(a={"path": "a.jsonl"})
    two = _entry(a={"path": "a.jsonl"}, b={"path": "b.jsonl"})
    assert m.pick_source(one, "")["path"] == "a.jsonl"
    assert m.pick_source(two, "") is None


# ------------------------------------------------------------------ the verdict


def test_too_few_readings_is_insufficient_data() -> None:
    res = m.compare(_rows({-3: [5, 5], -2: [5, 5]}), _rows({1: [50, 50, 50]}), lower_better=True)
    assert res["verdict"] == m.INSUFFICIENT and not res["worse"]
    assert res["n_before"] == 4 and res["n_after"] == 3


def test_clear_steady_change_is_called() -> None:
    before = _rows({-d: [10, 11, 9] for d in range(1, 6)})
    after = _rows({d: [20, 21, 19] for d in range(0, 5)})
    worse = m.compare(before, after, lower_better=True)
    better = m.compare(before, after, lower_better=False)
    assert worse["verdict"] == "worse" and worse["worse"] and worse["p_value"] < 0.05
    assert better["verdict"] == "better" and not better["worse"]


def test_noise_is_no_clear_change() -> None:
    before = _rows({-d: [10, 12, 8, 11] for d in range(1, 4)})
    after = _rows({d: [11, 9, 12, 10] for d in range(0, 3)})
    res = m.compare(before, after, lower_better=True)
    assert res["verdict"] == m.NO_CLEAR_CHANGE and not res["worse"]


def test_one_bad_day_does_not_make_a_change_worse() -> None:
    """The real case: reply times of 2-7 s, then one holiday when outside servers timed out."""
    before = _rows({-6: [3, 4, 2, 5], -4: [3, 6, 4], -2: [2, 7, 3, 4, 5, 3]})
    after = _rows({0: [4, 3], 1: [54, 44, 47, 13, 40, 51], 3: [5]})
    res = m.compare(before, after, lower_better=True)
    assert res["verdict"] == m.NO_CLEAR_CHANGE and not res["worse"]
    assert "one day" in res["reason"]


def test_a_few_freak_readings_do_not_move_the_typical_value() -> None:
    before = _rows({-d: [4, 5, 4, 5] for d in range(1, 5)})
    after = _rows({0: [4, 5, 300], 1: [5, 4, 4], 2: [4, 5, 5], 3: [5, 4, 250]})
    res = m.compare(before, after, lower_better=True)
    assert not res["worse"]


def test_rank_test_is_symmetric_and_sane() -> None:
    a, b = [1.0, 2, 3, 4, 5, 6, 7], [8.0, 9, 10, 11, 12, 13, 14]
    assert m.rank_test_p(a, b) == m.rank_test_p(b, a) < 0.01
    assert m.rank_test_p(a, a) > 0.9
    assert m.rank_test_p([], a) == 1.0
    assert m.rank_test_p([3.0] * 6, [3.0] * 6) == 1.0


# ------------------------------------------------------------------ told up front


def test_card_warns_when_result_cannot_be_measured() -> None:
    p = Proposal.from_dict({"id": "P20261120-abcdef", "target_agent": "NineS", "change": "x",
                            "metric": "owner judgement", "status": "awaiting_approval", "tier": 1})
    assert "can't be measured" not in render_card(p)
    p.measure_note = "can't be measured after shipping: NineS has no data for this metric"
    assert "can't be measured" in render_card(p)
    assert Proposal.from_dict(p.to_dict()).measure_note == p.measure_note


# ------------------------------------------------------------------ lighter every-minute pass


def _mk(store: ProposalStore, i: int, status: str = "new") -> Proposal:
    p = Proposal.from_dict({"id": f"P20261120-{i:06x}", "created_at": (T0 + timedelta(minutes=i)).isoformat(),
                            "target_agent": "Key", "change": f"c{i}", "metric": "m", "status": status})
    store.save(p)
    return p


def test_store_reads_unchanged_files_once(tmp_path: Path, monkeypatch) -> None:
    store = ProposalStore(tmp_path / "queue")
    for i in range(5):
        _mk(store, i)
    opened: list[str] = []
    real = Path.read_text

    def spy(self: Path, *a, **k):
        opened.append(self.name)
        return real(self, *a, **k)

    monkeypatch.setattr(Path, "read_text", spy)
    assert len(store.all()) == 5 and len(opened) == 5
    assert len(store.all()) == 5 and len(opened) == 5, "unchanged files must not be opened again"


def test_store_sees_saves_outside_edits_and_deletes(tmp_path: Path) -> None:
    store = ProposalStore(tmp_path / "queue")
    a, b = _mk(store, 1), _mk(store, 2)
    assert [p.status for p in store.all()] == ["new", "new"]
    a.set_status("triaged", "t")
    store.save(a)
    assert store.by_status("triaged")[0].id == a.id
    # another program (the CLI, an editor) rewrites a file
    path = store.path_for(b.id)
    data = json.loads(path.read_text(encoding="utf-8"))
    data["status"] = "rejected"
    data["change"] = "edited elsewhere, longer text"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert store.by_status("rejected")[0].change.startswith("edited elsewhere")
    path.unlink()
    assert [p.id for p in store.all()] == [a.id]
    # callers get their own objects: changing one must not leak into the next read
    store.all()[0].history.append({"junk": True})
    assert {"junk": True} not in store.all()[0].history


def test_ledger_total_follows_the_file(tmp_path: Path) -> None:
    now = datetime(2026, 12, 10, tzinfo=timezone.utc)
    adapter = SimpleNamespace(complete=lambda system, prompt, max_tokens: ("ok", 1_000_000, 0))
    led = UsageLedger(tmp_path / "usage.jsonl", adapter, monthly_cap=50.0, input_price_per_mtok=1.0,
                      output_price_per_mtok=1.0, clock=lambda: now)
    assert led.spent_this_month() == 0.0
    led.call("hi", "sys", 10)
    assert led.spent_this_month() == 1.0
    assert led.spent_this_month() == 1.0
    with led.path.open("a", encoding="utf-8") as fh:      # another process records a call
        fh.write(json.dumps({"ts": now.isoformat(), "cost": 2.5}) + "\n")
    assert led.spent_this_month() == 3.5
