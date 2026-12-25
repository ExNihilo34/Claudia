"""4.52.0: an answer leads to the page, agent or proposal it is about, and the whole conversation can be searched."""

import json

import pytest

from claudia import inbox, saying

CARDS = [{"name": n, "tone": t, "state": s} for n, t, s in (("Zapp", "bad", "not responding"), ("Meowth", "good", "running"), ("Key", "good", "running"),
                                                            ("NineS", "bad", "not responding"), ("Kelevra", "bad", "elsewhere"), ("Claudia", "good", "running"))]
PROPOSALS = [{"id": "P20261224-a2051f", "target_agent": "NineS", "change": "Shorten the summary"}]
OWN = ("zapp", "meowth")


def leads(asked, answer):
    return saying.leads(asked, answer, CARDS, PROPOSALS, own_app=OWN)


def test_an_overview_leads_to_its_page_only():
    assert leads("!queue", "Two wait: NineS and Zapp") == [("page:proposals", "", "Open Proposals")]
    assert leads("!week", "…") == [("page:history", "week", "Open History")]
    assert leads("!help", "Everything I can do") == []


@pytest.mark.parametrize("command", sorted(saying.PAGES))
def test_every_overview_has_words_for_its_button(command):
    assert leads("!" + command, "x")[0][2].startswith("Open ")


def test_an_agent_in_trouble_can_be_restarted_from_the_answer():
    assert leads("Why is NineS quiet?", "Its heartbeat stopped.") == [("restart", "NineS", "Restart NineS…"), ("page:fleet", "NineS", "Open NineS")]


def test_the_trading_agents_and_one_on_another_computer_are_never_restarted_from_here():
    assert [w for w, _k, _t in leads("", "Zapp and Kelevra are quiet")] == ["page:fleet", "page:fleet"]


def test_a_proposal_that_is_named_and_an_unknown_one():
    got = leads("", "P20261224-a2051f waits for you. P20200101-ffffff is gone.")
    assert got == [("page:proposals", "P20261224-a2051f", "Open the proposal for NineS")]


def test_part_of_a_word_is_no_agent_and_many_names_lead_to_the_fleet():
    assert leads("", "The Keyboard is fine; monkeys too. NineStar.") == []
    assert leads("", "Zapp, Meowth, Key and NineS are named") == [("page:fleet", "", "Open the Fleet page")]


def test_searching_the_conversation(tmp_path):
    for i in range(300):
        inbox.record(tmp_path, "owner" if i % 2 else "claudia", f"message {i} about {'Rain' if i % 3 else 'snow'}")
    inbox.record(tmp_path, "system", "rain in the system's own words")
    with inbox.said_path(tmp_path).open("a", encoding="utf-8") as fh:
        fh.write("{damaged\n" + json.dumps(["not", "a", "row"]) + "\n")
    rows, total = inbox.search(tmp_path, "RAIN message")
    assert total == 200 and len(rows) == 120 and rows[-1]["text"] == "message 299 about Rain"
    assert inbox.search(tmp_path, "rain snow") == ([], 0) == inbox.search(tmp_path, "  ") and inbox.search(tmp_path / "none", "rain") == ([], 0)
    assert inbox.search(tmp_path, "approve", shown=lambda r: "Approve this" if r["text"].startswith("message 7 ") else "")[1] == 1
