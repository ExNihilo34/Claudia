"""4.60.0: anything that happened is found by any words in it, on this computer and without a model."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from claudia import auth, commands, find, inbox, limits, ownernote
from claudia.changes import Change

NOW = datetime(2026, 12, 24, 18, 0, tzinfo=timezone.utc)
CHANGES = [Change(NOW - timedelta(days=2), "Key", "release", "no repeated snacks within a week", "Claudia (Evolve)", "2.3.0", "P20261222-aaaaaa", "planner.py and its tests"),
           Change(NOW - timedelta(days=9), "NineS", "own-tweak", "quieter at night", "NineS itself", "2.10.0")]
IDEAS = [{"id": "P20261221-64d1c2", "target_agent": "Key", "change": "Do not suggest the same snack twice.", "problem": "Snack ideas repeat.", "created_at": (NOW - timedelta(days=3)).isoformat(),
          "tier_reason": "changes how the agent behaves", "metric": "repeat_suggestions", "history": [{"note": "owner !evolve"}, None, 5], "measurement": {"reason": "fewer repeats on every day"}},
         {"id": 7, "history": "x", "measurement": [1]}]
SAID = [{"ts": (NOW - timedelta(days=1)).isoformat(), "who": "owner", "text": "!why P20261221-64d1c2"},
        {"ts": (NOW - timedelta(hours=5)).isoformat(), "who": "claudia", "text": "**Key** bought `no` snacks. See P20261221-64d1c2."},
        {"ts": "when?", "who": "owner", "text": 12}]


def all_of_it():
    return find.gather(CHANGES, IDEAS, SAID, {"Key": "Leave the\nshopping list.", "Zapp": "  "})


def test_every_kind_is_found_newest_first_and_notes_before_all():
    past = all_of_it()
    assert [x.kind for x in past] == ["note", "said", "said", "change", "proposal", "change", "proposal", "said"]
    assert [x.kind for x in find.look(past, "SNACK")] == ["said", "said", "change", "proposal"]          # "!why" is looked through as the idea it asks about
    assert [x.key for x in find.look(past, "twice snack")] and find.look(past, "snack zebra") == [] == find.look(past, "  ")
    assert find.look(past, "shopping")[0] == find.Past("note", "Key", "Key", "Your note about Key", "Leave the shopping list.")
    mine = next(x for x in past if x.kind == "said" and x.title == "Claudia")
    assert mine.text.startswith("Key bought no snacks.")


def test_words_that_stand_only_in_the_small_print_are_shown_from_there():
    idea = next(x for x in all_of_it() if x.kind == "proposal")
    assert idea.shown("snack") == "Snack ideas repeat. fewer repeats on every day."
    assert "repeat_suggestions" not in idea.text and "repeat_suggestions" in idea.shown("repeat_suggestions")
    assert find.look(all_of_it(), "evolve planner")[0].shown("evolve planner").startswith("planner.py and its tests. Claudia (Evolve).")


@pytest.mark.parametrize("words", ["needle", "NEEDLE hay", "nowhere", ""])
def test_the_piece_shown_holds_the_words_and_is_cut_between_words(words):
    text = "hay " * 200 + "a needle in it " + "straw " * 200
    piece = find.around(text, words, 80)
    assert len(piece) <= 82 and all(w in text.split() for w in piece.strip("…").split())
    assert words != "needle" or ("needle" in piece and piece[0] == piece[-1] == "…")
    assert find.around("short", words) == "short" and len(find.around("x" * 900, words, 80)) <= 82


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    monkeypatch.setenv("OWNER_DISCORD_ID", "1")
    base = tmp_path / "Claudia"
    (base / "logs").mkdir(parents=True)
    monkeypatch.setattr(commands, "_live_fleet", lambda c: [SimpleNamespace(name="Key", home=tmp_path / "Key", code=tmp_path / "Key")])
    monkeypatch.setattr("claudia.changes.collect", lambda *a, **k: list(CHANGES))
    ideas = [SimpleNamespace(to_dict=lambda d=d: d) for d in IDEAS]
    return SimpleNamespace(settings=SimpleNamespace(base_dir=base, backups_dir=None), store=SimpleNamespace(all=lambda: ideas), now=lambda: NOW,
                           limits=SimpleNamespace(check_action=lambda n: None, self_name="Claudia"))


def test_the_command_counts_and_lists_and_leaves_its_own_question_out(ctx):
    base = ctx.settings.base_dir
    ownernote.save(base, "Key", "Healthy snacks only.")
    inbox.record(base, "claudia", "The snacks are planned.")
    inbox.record(base, "owner", "!find snack")
    out = commands.handle_command("!find snack", "1", ctx)
    assert out.startswith('**4 things with "snack"**: 1 in changes, 1 in ideas and decisions, 1 in said in the conversation, 1 in your notes.'), out
    assert "- kept, **Your note about Key**: Healthy snacks only." in out and "!find" not in out
    assert commands.handle_command("!find", "1", ctx).startswith("Say what to look for") and "Fewer or shorter words" in commands.handle_command("!find zebra", "1", ctx)


def test_only_the_owner_looks_and_it_works_while_paused_and_at_the_limit(ctx):
    assert "find" in auth.OWNER_ACTIONS and "owner" in commands.handle_command("!find snack", "2", ctx)
    for name in ("find", "whatsnew"):
        assert name in limits.FROZEN_ALLOWED and name in limits.MODEL_CAP_EXEMPT


def test_a_long_list_fits_one_message():
    many = [Change(NOW - timedelta(hours=i), "Key", "release", f"snack {i} " + "word " * 60, version=f"2.{i}.0") for i in range(80)]
    out = find.discord_text(find.gather(many), "snack")
    assert "**80 things" in out and "The newest 12:" in out and len(out) <= 1900 and out.count("\n- ") == 12
