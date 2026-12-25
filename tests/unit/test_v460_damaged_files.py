"""New in 4.6.0: a damaged record shows what can be read, is named, and never looks less risky than it was."""

from __future__ import annotations

import json
import random

import pytest

from claudia.proposals import Proposal, ProposalStore, tidy

GOOD = {"id": "P20261224-000001", "created_at": "2026-12-24T10:00:00+00:00", "author": "Key", "target_agent": "Key", "problem": "p", "change": "c",
        "expected_gain": "g", "metric": "m", "tier": 1, "status": "built", "history": [{"ts": "2026-12-24", "to": "built", "note": ""}],
        "touched_paths": ["a.py"], "original_cap": 8.0, "topped_up": 0.0, "certifications": {"Key": True}, "run_id": None, "measurement": None}


def test_a_sound_file_is_left_exactly_as_it_is():
    assert tidy(GOOD) == (GOOD, False)


@pytest.mark.parametrize("tier", ["0", -1, 9, [], {}, 0.5, "x"])
def test_an_unreadable_risk_level_counts_as_a_careful_one(tier):
    assert Proposal.from_dict({**GOOD, "tier": tier}).tier == 2


def test_no_risk_level_yet_stays_none():
    assert Proposal.from_dict({**GOOD, "tier": None}).tier is None


def test_any_damage_still_gives_a_usable_proposal():
    rnd = random.Random(3)
    junk = [None, [], {}, "", -1, 1e308, float("nan"), True, [None], {"a": 1}, "9" * 300]
    for _ in range(500):
        row = {k: rnd.choice(junk) if rnd.random() < .3 else v for k, v in GOOD.items()}
        p = Proposal.from_dict(row)
        p.to_markdown()
        assert isinstance(p.change, str) and all(isinstance(h, dict) for h in p.history) and p.tier in (None, 0, 1, 2, 3)
        assert p.id.lower() + p.target_agent.lower() is not None


def test_one_damaged_file_does_not_hide_the_others(tmp_path):
    store = ProposalStore(tmp_path)
    store.save(Proposal.from_dict(GOOD))
    (tmp_path / "P20261224-000002.json").write_text('{"id": "P2', encoding="utf-8")
    (tmp_path / "P20261224-000003.json").write_text("[1, 2]", encoding="utf-8")
    assert [p.id for p in store.all()] == [GOOD["id"]]


def test_the_builder_lists_the_other_builds(tmp_path):
    from triumvirate.service import _state
    with pytest.raises(ValueError):
        _state([1])
    st = _state({"run_id": 5, "status": ["x"], "spec": {"name": None, "version": 3}, "escalation": "x", "run_cap": True})
    assert st == {"spec": {"name": "", "version": "3"}, "escalation": {}, "estimate": {}, "run_cap": None}


def test_the_window_names_the_damaged_file(tmp_path):
    pytest.importorskip("PySide6")
    from claudia_desktop import core, demo
    home = demo.build(tmp_path / "Fleet")
    folder = home / "proposals" / "queue"
    one, two = sorted(folder.glob("*.json"))[:2]
    keep = one.read_text(encoding="utf-8")
    one.write_text("{cut", encoding="utf-8")
    two.write_text(json.dumps({**json.loads(two.read_text(encoding="utf-8")), "history": "x"}), encoding="utf-8")
    reader = core.Reader(home)
    s = reader.read()
    said = " ".join(a.detail for a in core.attention(s) if a.kind == "file")
    assert one.name in said and "cannot be shown" in said and two.name in said and "what can be read" in said
    assert len(s.proposals) == 6
    one.write_text(keep, encoding="utf-8")
    assert len(reader.read().proposals) == 7
