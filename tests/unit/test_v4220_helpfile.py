"""4.22.0: the help file says what is known and nothing that must stay here."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from claudia import helpfile
from claudia.uptime import DOWN, UP, Span

NOW = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)


@pytest.mark.parametrize("text, gone", [
    ("api_key = abcdef1234567890abcd", "abcdef1234567890abcd"), ("sent to jo.doe+x@mail.example.org", "jo.doe"), ("user 123456789012345678 wrote", "123456789012345678"),
    (r'File "C:\Users\Josephine\AI Agent\key.py", line 3', "Josephine"), ("/home/josephine/x and /Users/josephine/y", "josephine"), ("call +1 415-555-0133 now", "555"),
    ("connected to 192.168.1.20:8080", "192.168.1.20"), ("equity: 12,345.67", "12,345"), ('{"cash": 99.5, "x": 1}', "99.5"), ("bought 0.25 BTC", "0.25"),
    ("today +$4.20 on 2 buys", "4.20"), ("balance is 812", "812"), ("$ 1,200", "1,200"), ("made $5k", "5k")])
def test_taken_out(text, gone):
    assert gone not in helpfile.clean(text)


@pytest.mark.parametrize("text", ["2026-12-20 14:03:22,123 ERROR key.plan: line 1234 of 7 failed in 10 s", "prices read for 6 coins", "Dec 20  6.2.0  calmer entries after a losing day",
                                  "http://127.0.0.1:8484/v1 did not answer", "total time 3.5 s", "cooldown_minutes 30 -> 45", "state 200 OK"])
def test_left_alone(text):
    assert helpfile.clean(text) == text


def test_money_stays_when_asked_for_and_keys_never_do():
    got = helpfile.clean("cash: 99.50, token=abcdefghijklmnop1234, to a@b.org", money=True)
    assert "99.50" in got and "abcdefghijklmnop1234" not in got and "a@b.org" not in got


@pytest.fixture
def card(tmp_path):
    home = tmp_path / "Users" / "josephine" / "Key"
    for v, extra in (("1.0.0", ""), ("1.1.0", "retry = 3\n")):
        d = home.parent / f"Key_v{v}"
        d.mkdir(parents=True)
        (d / "key.py").write_text("print(1)\n" + extra)
        (d / ".env").write_text("KEY=1")
        (d / "settings.json").write_text('{"broker_token": "abcdefghijklmnop1234", "hour": %s}' % (1 if extra else 2))
    (home / "logs").mkdir(parents=True)
    (home / "CURRENT").write_text("Key_v1.1.0\n")
    rows = [f"{(NOW - timedelta(hours=60 - i)).astimezone():%Y-%m-%d %H:%M:%S} ERROR key.plan: recipe server said 500 to josephine@mail.example" for i in range(60)]
    (home / "logs" / "key.log").write_text("\n".join(rows + ["```", "a line of its own"]) + "\n")
    return {"name": "Key", "version": "1.1.0", "home": str(home), "code": str(home.parent / "Key_v1.1.0"), "state": "running", "headline": "cash: $12.00", "alerts": ["look here"]}


def test_the_page(card):
    spans = {"Key": [Span(NOW - timedelta(days=3), NOW - timedelta(hours=5), UP), Span(NOW - timedelta(hours=5), NOW - timedelta(hours=4), DOWN), Span(NOW - timedelta(hours=4), NOW, UP)]}
    text = helpfile.make(card, spans, [], NOW, question="Why?")
    names = [n for n, _ in helpfile.sections(text)]
    assert names == ["", "How it is now", "What keeps going wrong", "When it was down", "What the running version changed", "Its files", "The end of its log"]
    assert "".join(t for _, t in helpfile.sections(text)) == text and text.count("```") == 4
    assert "Why?" in text and "- key.py" in text and "- Needs a look: look here" in text and "(this line 60 times)" in text and "a line of its own" in text
    assert not any(x in text for x in ("josephine", ".env", "abcdefghijklmnop1234", "$12"))


def test_a_long_log_loses_its_oldest_lines(card, monkeypatch):
    monkeypatch.setattr(helpfile, "MOST", 1200)
    text = helpfile.make(card, {}, [], NOW)
    assert "a line of its own" in text and "How it is now" in text and text.count("```") % 2 == 0


def test_an_agent_with_nothing(tmp_path):
    text = helpfile.make({"name": "New", "home": str(tmp_path / "gone")}, {}, [], NOW)
    assert [n for n, _ in helpfile.sections(text)] == ["", "How it is now"]


def test_an_unknown_name(tmp_path):
    (tmp_path / "Claudia").mkdir()
    with pytest.raises(ValueError, match="No agent named"):
        helpfile.of_agent("Nobody", tmp_path / "Claudia", NOW)
