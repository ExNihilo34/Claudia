"""4.48.0: commands in plain words, "nothing" instead of NaN, and answers to the iPhone that hold what the contract says."""

from __future__ import annotations

import json
import math

import pytest

pytest.importorskip("claudia_desktop.core")

from claudia import files, inbox, phone, saying, telemetry  # noqa: E402
from claudia_desktop import core, demo  # noqa: E402

P = [{"id": "P20261224-a2051f", "target_agent": "NineS", "change": "Shorten the daily\nsummary. " + "word " * 60}]


@pytest.mark.parametrize("typed, words", [
    ("!fleet", "How is the fleet?"), ("!fleet Key", "How is Key?"), ("!restart Claudia", "Restart Claudia"), ("!unfreeze", "Resume work"),
    ("!evolve Key: add a list", "Change to Key: add a list"), ("!rollback Key", "Key back to the version before"), ("!rollback Key 2.3.0", "Key back to 2.3.0"),
    ("!approve P1", "Approve. P1"), ("How is Key?", "How is Key?"), ("!nonsense x", "!nonsense x"), ("!nonsense", "!nonsense"), ("", ""), ("!", "!")])
def test_commands_in_words(typed, words):
    assert saying.in_words(typed, P) == words


def test_a_decision_names_the_agent_and_the_change():
    got = saying.in_words("!approve P20261224-a2051f", P)
    assert got.startswith("Approve. NineS: Shorten the daily summary. word") and got.endswith("word…") and len(got) < 170
    assert saying.in_words("!why P20261224-a2051f", P).startswith("Why this tier? NineS: ")
    assert saying.in_words("!topup P20261224-a2051f 2", P).endswith("(2)")


def test_every_command_of_a_button_has_words():
    """What a button sends never stands in the conversation as a code."""
    for status in core.STATUS_WORDS:
        p = {"id": "P1", "target_agent": "Key", "status": status, "tier": 1, "change": "c", "version_folder": "x"}
        for a in core.actions(p, 5.0):
            got = saying.in_words(a.command.replace("{text}", "2"), [p])
            assert not got.startswith("!") and "P1" not in got and "Key: c" in got, a.command


def test_nan_is_nothing(tmp_path):
    assert files.loads('{"a": NaN, "b": -Infinity, "c": 1.5}') == {"a": None, "b": None, "c": 1.5}
    assert telemetry.money(float("nan")) == telemetry.money(None) == "unknown" == telemetry.pct(float("inf"))
    assert telemetry.money(2) == "$2.00" and telemetry.pct(1) == "+1.0%"


def test_an_agent_that_writes_nan_does_not_spoil_a_page(tmp_path):
    home = demo.build(tmp_path / "Fleet")
    desk = home.parent / "fleet" / "partners" / "desk_Zapp.json"
    data = json.loads(desk.read_text(encoding="utf-8"))
    data["in_positions_usd"] = float("nan")
    desk.write_text(json.dumps(data), encoding="utf-8")
    use = home / "logs" / "usage.jsonl"
    row = json.loads(use.read_text(encoding="utf-8").splitlines()[-1])
    row["cost"] = float("nan")
    with use.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")
    s = core.Reader(home).read()
    assert "nan" not in json.dumps(s.card("Zapp")["rows"]).lower() and math.isfinite(s.month_usd) and all(math.isfinite(v) for _d, v in s.days)
    json.dumps(phone.view(s), allow_nan=False)


def test_the_phone_gets_numbers_even_without_settings(tmp_path):
    home = demo.build(tmp_path / "Fleet")
    (home / "config" / "claudia.toml").write_text("[[[", encoding="utf-8")
    got = phone.view(core.Reader(home).read())
    assert got["spending"]["month_cap"] == 0 and got["spending"]["builds_week_cap"] == 0
    assert any(n["kind"] == "file" and "claudia.toml" in n["title"] + n["detail"] for n in got["needs"])


def test_half_a_smiley_does_not_break_the_line(tmp_path):
    home = demo.build(tmp_path / "Fleet")
    inbox.record(home, "claudia", "ok")
    p = home / "logs" / "said.jsonl"
    p.write_text(p.read_text(encoding="utf-8") + '{"ts": "2026-12-24T10:00:00+00:00", "who": "claudia", "text": "\\ud83d half"}\n', encoding="utf-8")
    rows = phone.view_messages(home, 5)["messages"]
    assert rows[-1]["text"].endswith("half") and rows[-1]["key"]


def test_the_phone_reads_words_too_and_is_named(tmp_path):
    home = demo.build(tmp_path / "Fleet")
    inbox.submit(home, "!approve P20261224-a2051f", source="phone")

    class Ctx:
        def say(self, *a, **k):
            pass
    inbox.process(Ctx(), home, run_command=lambda text, owner, ctx: "done", run_question=lambda t, c: "")
    row = next(r for r in inbox.lately(home, 10) if r.get("who") == "owner" and "approve" in r["text"])
    assert row["device"] == "iPhone" and row["text"].startswith("!approve"), "the record keeps what was sent"
    assert any(m["text"].startswith("Approve. NineS: ") for m in phone.view_messages(home, 10, P)["messages"])


def test_claudia_names_the_proposal_instead_of_its_number():
    pid = P[0]["id"]
    assert saying.with_names(f"{pid} approved; it will build.", P).startswith('NineS ("Shorten the daily summary. word') and pid not in saying.with_names(f"{pid} approved.", P)
    for same in (f"{pid} NineS: Shorten it", f"Type !approve {pid} to go on.", "P20260101-abcdef is unknown.", "No number here.", ""):
        assert saying.with_names(same, P) == same
    two = saying.with_names(f"First line\n{pid}: built", P)
    assert two.startswith("First line\nNineS (") and two.endswith(": built")
