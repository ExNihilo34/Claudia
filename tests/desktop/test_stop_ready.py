"""4.62.0: the page says that the emergency stop is ready, and the question before a stop says when it is not."""

from claudia_desktop import core
from claudia_desktop.pages import fleet as page_of

from .conftest import settle


def test_it_stands_among_what_is_known_about_zapp(window):
    window.go("fleet", "Zapp")
    settle()
    assert window.snap.card("Zapp")["stop"]["state"] == "ready"
    assert dict(window.snap.card("Zapp")["rows"])["Emergency stop"].startswith("Ready.")
    assert "stop" not in window.snap.card("Key")


def test_the_red_button_says_whether_it_would_work(window):
    window.resize(1300, 900)
    page = window.pages["fleet"]
    window.go("fleet")
    settle()
    assert page.stop_line.isVisible() and page.stop_words.text() == "Stop is ready" and "Meowth looks at its switch" in page.stop_line.accessibleName()
    cards = window.snap.cards
    zapp, meowth = window.snap.card("Zapp")["stop"], window.snap.card("Meowth")["stop"]
    for a, b, tone, words in (("ready", "unsure", "warn", "Stop in doubt"), ("unsure", "broken", "bad", "Stop would not work"), ("set", "off", "muted", "Stopped"), ("off", "away", "muted", "Nothing to stop")):
        zapp["state"], meowth["state"] = a, b
        assert core.stop_state(window.snap)[:2] == (tone, words)
    zapp["state"] = meowth["state"] = "away"
    assert core.stop_state(window.snap) == ("", "", "") and cards
    page.show_snapshot(window.snap)
    assert not page.stop_line.isVisible()


def test_a_doubt_is_said_before_the_stop_and_the_stop_is_still_offered(window, monkeypatch):
    asked = []
    monkeypatch.setattr(page_of, "confirm", lambda parent, title, text, *a, **k: asked.append(text) or False)
    page = window.pages["fleet"]
    page.stop_agents(["Zapp", "Meowth"])
    assert "NOT" not in asked[0] and asked[0].endswith("their own apps.")
    window.snap.card("Zapp")["stop"] = {"state": "broken", "words": "I may not write Zapp's stop switch."}
    page.stop_agents(["Zapp", "Meowth"])
    assert asked[1].endswith("their own apps.\n\nI may not write Zapp's stop switch.")


def test_a_stop_that_would_not_work_comes_before_everything_else(window):
    (window.home.parent / "Zapp" / "data" / "control").mkdir(parents=True, exist_ok=True)
    (window.home.parent / "Zapp" / "data" / "control" / "stop.request").mkdir()
    snap = window.reader.read()
    first = [a for a in core.attention(snap) if a.target == "Zapp"][0]
    assert first.detail.startswith("The emergency stop would NOT work.") and first.tone == "bad"
