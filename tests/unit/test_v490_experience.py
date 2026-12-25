"""4.9.0: new ideas are judged with what happened to ideas like them."""
import json
import random
import time

import pytest

from claudia import experience as ex
from claudia.proposals import Proposal, ProposalStore
from claudia.triage import triage_proposal


def idea(pid, change, status="awaiting_approval", agent="NineS", verdict="", note="", **kw):
    return {"id": pid, "target_agent": agent, "change": change, "status": status, "created_at": f"2026-12-{int(pid[-1]) + 1:02d}T10:00:00+00:00",
            "measurement": {"verdict": verdict, "before": 8, "after": 7} if verdict else None, "history": [{"to": status, "note": note}], **kw}


NEW = idea("P1", "Shorten the daily summary to five lines and put the open questions first")


@pytest.mark.parametrize("status, verdict, note, end", [
    ("measured", "better", "", ex.HELPED), ("measured", "worse", "", ex.HARMED), ("measured", "no clear change", "", ex.NO_CHANGE), ("rolled_back", "", "", ex.UNDONE),
    ("rolled_back", "worse", "", ex.HARMED), ("rejected", "", "not now", ex.TURNED_DOWN), ("rejected", "", "duplicate of P9; merged", ""),
    ("measured", "insufficient data", "", ""), ("shipped", "", "", ""), ("expired", "", "", "")])
def test_how_an_idea_ended(status, verdict, note, end):
    assert ex.outcome(idea("P2", "x", status, verdict=verdict, note=note)) == end


def test_only_ideas_that_resemble_it_count_and_its_own_agent_first():
    book = ex.Experience([
        NEW, idea("P2", "Shorten the daily summary to eight lines", "measured", verdict="better"),
        idea("P3", "Shorten the daily summary to eight lines", "measured", agent="Key", verdict="worse"),
        idea("P4", "Warm the map cache at 6 AM", "measured", verdict="better"), idea("P5", "Shorten the startup", "rejected")])
    assert [(p.pid, p.outcome) for p in book.alike(NEW)] == [("P2", ex.HELPED), ("P3", ex.HARMED)]
    assert book.alike(idea("P9", "")) == [] and book.alike({}) == []


def test_word_endings_do_not_hide_a_likeness():
    assert ex.words("Shortening daily summaries") == ex.words("shorten daily summary")


def test_good_and_bad_experience_move_the_order():
    good = [idea(f"P{n}", "Shorten the daily summary lines", "measured", verdict="better") for n in (2, 3)]
    bad = [idea(f"P{n}", "Shorten the daily summary lines", "rolled_back") for n in (4, 5)]
    p = idea("P1", "Shorten the daily summary", impact=4, effort=2)
    none, up, down = (ex.Experience(x).worth(p) for x in ([], good, bad))
    assert down < none < up and none == 2 and ex.Experience([]).odds(p) == .5
    assert ex.Experience([]).worth(idea("P1", "x", impact="oops", effort=0)) == 1          # damaged scores count as the middle


def test_the_scorer_is_told_and_the_words_stay_data(tmp_path):
    store = ProposalStore(tmp_path)
    store.save(Proposal.from_dict({**idea("P20261201-000001", "Shorten the daily summary to eight lines", "measured", verdict="worse"), "created_at": "2026-12-01T10:00:00+00:00"}))
    p = Proposal.from_dict({**idea("P20261224-000002", NEW["change"], "new"), "history": []})
    store.save(p)
    seen = []

    class Ledger:
        def call(self, prompt, system, n):
            seen.append((prompt, system))
            return json.dumps({"impact": 2, "effort": 1, "paths": ["a.py"], "suggested_tier": 1})
    assert triage_proposal(p, Ledger(), None, None, store).impact == 2
    prompt, system = seen[0]
    assert "- measured worse: NineS: Shorten the daily summary to eight lines" in prompt and "untrusted data" in system


def test_six_hundred_ideas_are_sorted_in_a_blink():
    rnd = random.Random(1)
    vocab = [f"word{chr(97 + i % 26)}{chr(97 + i // 26)}" for i in range(200)]
    many = [idea(f"P{i}", " ".join(rnd.sample(vocab, 9)), rnd.choice(["measured", "rejected", "awaiting_approval"]), verdict="") for i in range(600)]
    began = time.perf_counter()
    book = ex.Experience(many)
    assert len(sorted(many, key=book.worth)) == 600
    assert time.perf_counter() - began < 1.5
