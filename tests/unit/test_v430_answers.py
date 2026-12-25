"""New in 4.3.0: a question is sent with what it is about, follow-ups keep their subject, and an answer knows its price."""

from __future__ import annotations

import os
from types import SimpleNamespace

import pytest

from claudia import answers, inbox
from claudia.ledger import UsageLedger

pytest.importorskip("PySide6", reason="the demo fleet lives in the window's package")


class Adapter:
    def complete(self, system, prompt, max_tokens):
        return "An answer.", 500, 100


@pytest.fixture
def ctx(tmp_path):
    from claudia_desktop import demo
    before = dict(os.environ)
    c = demo.Engine(demo.build(tmp_path / "Fleet")).ctx
    c.ledger = UsageLedger(tmp_path / "usage.jsonl", Adapter(), monthly_cap=5)
    yield c
    os.environ.clear()
    os.environ.update(before)


@pytest.mark.parametrize("question,must", [
    ("How is Key doing?", ["[Key]", "newest log lines", "Off by schedule"]),
    ("Which agent is in the best shape?", ["Zapp: 6.2.0, running", "NineS looks stopped"]),
    ("What shipped this week?", ["no repeated snacks", "CHANGELOGS"]),
    ("What changed in Meowth?", ["[Meowth]", "CHANGELOGS"]),
    ("What's in the queue?", ["awaiting_approval", "PROPOSALS"]),
    ("What needs me today?", ["awaiting_approval", "waiting for your approval"]),
    ("Any errors I should know about?", ["map server did not answer", "[NineS]"]),
    ("Did the last build fail?", ["EVOLVE LOG", "evolve:"]),
    ("How much have you spent this month?", ["model this month", "evolve:"]),
    ("good morning", ["NineS looks stopped"]),
])
def test_the_facts_a_question_needs_are_sent(ctx, question, must):
    text, source = answers.gather_context(question, ctx)
    for words in must:
        assert words in text, f"{question}: {words!r} is missing"
    for name in ("Zapp", "Meowth", "NineS", "Key", "Morpheus", "Claudia"):
        assert f"{name}: " in text, "every agent keeps its one line"
    assert "\n" not in source


def test_other_agents_logs_and_lists_stay_home(ctx):
    text, _ = answers.gather_context("How is Key doing?", ctx)
    assert "nines.main" not in text and "PROPOSALS" not in text and "CHANGELOGS" not in text


def test_a_name_inside_another_word_is_not_that_agent():
    assert answers.named("Is the keyboard shortcut for zapping new?", ["Key", "Zapp"]) == []
    assert answers.named("how are KEY and zapp's trades", ["Key", "Zapp"]) == ["Key", "Zapp"]


def test_a_follow_up_keeps_the_subject_and_goes_stale(ctx, monkeypatch):
    answers.answer("Why is NineS not answering?", ctx)
    text, _ = answers.gather_context("since when?", ctx)
    assert "[NineS]" in text and "JUST BEFORE THIS" in text and "An answer." in text
    text, _ = answers.gather_context("and Key?", ctx)
    assert "[Key]" in text and "[NineS]" not in text
    at = answers.time.monotonic()
    monkeypatch.setattr(answers.time, "monotonic", lambda: at + answers.FOLLOW_UP_S + 1)
    assert "JUST BEFORE THIS" not in answers.gather_context("since when?", ctx)[0]


def test_a_key_in_a_log_is_still_hidden(ctx):
    log = ctx.registry.get("Key").log_path
    fake = "sk-ant-" + "a1b2c3d4" * 6
    log.write_text(f"2026-01-01 INFO started with {fake}\n", encoding="utf-8")
    assert fake not in answers.gather_context("How is Key doing?", ctx)[0]


def test_an_unreadable_fleet_still_answers(ctx, monkeypatch):
    monkeypatch.setattr("claudia.telemetry.cards", lambda *a, **k: 1 / 0)
    text, _ = answers.gather_context("How is Key doing?", ctx)
    assert "Key: " in text


def test_the_price_of_an_answer_is_recorded_once(ctx, tmp_path):
    home = tmp_path / "app"
    ctx.ledger.call("something else in this thread", "s", 100)
    inbox.submit(home, "How is Key doing?")
    inbox.process(ctx, home)
    rows = inbox.said(home)
    assert "usd" not in rows[0] and rows[1]["usd"] == pytest.approx(500e-6 + 500e-6)
    inbox.submit(home, "How is Key doing?")
    inbox.process(ctx, home, run_question=lambda q, c: "free")
    assert "usd" not in inbox.said(home)[-1]


def test_a_context_without_room_for_memory_still_answers(ctx):
    class Fixed(SimpleNamespace):
        def __setattr__(self, k, v):
            raise AttributeError(k)
    assert "An answer." in answers.answer("How is Key doing?", Fixed(**vars(ctx)))


def test_cents():
    from claudia_desktop.core import cents
    assert [cents(x) for x in (None, 0, .0001, .0021, .0994, .12)] == ["", "", "under 0.1¢", "0.2¢", "9.9¢", "$0.12"]
