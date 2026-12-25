"""4.27.0: the window shows whether the emergency stop worked."""
from __future__ import annotations

import json
import time

from claudia import emergency

from .conftest import settle, until


def test_both_agents_are_followed_until_they_have_stopped(window, engine, home, answer):
    engine.step_s = 0.3
    answer(yes=True)
    window.go("fleet")
    window.estop(["Zapp", "Meowth"])
    s = window.stop_view
    settle()
    assert s.lines["Meowth"][1].text() == "Meowth is halted" and (home.parent / "Meowth" / "HALT").exists()
    until(lambda: s.states["Zapp"] == emergency.STOPPED)
    assert s.lines["Zapp"][1].text() == "Zapp has stopped" and not s.timer.isActive()
    assert [json.loads(x)["agent"] for x in (home / "logs" / emergency.RECORD).read_text().splitlines()] == ["zapp", "meowth"]
    s.accept()
    window.refresh()
    until(lambda: window.snap.card("Zapp")["state"] == "off" if hasattr(window.snap, "card") else next(c for c in window.snap.cards if c["name"] == "Zapp")["state"] == "off")


def test_one_that_goes_on_is_red_and_one_that_failed_is_said(window, engine, home, monkeypatch):
    engine.listening = False
    from claudia_desktop.stop_view import StopSheet
    from datetime import datetime, timedelta, timezone
    data = home.parent / "Zapp" / "data"
    data.mkdir(parents=True, exist_ok=True)
    now = time.time()
    (data / "supervisor.json").write_text(json.dumps({"state": "running", "heartbeat": now, "since": now - 9999, "pid": 11, "child_pid": 12}))
    s = StopSheet(window, [("Zapp", True, "sent"), ("Meowth", False, "I could NOT set Meowth's stop switch.")],
                  {"Zapp": home.parent / "Zapp", "Meowth": home.parent / "Meowth"}, datetime.now(timezone.utc) - timedelta(seconds=200))
    assert s.lines["Zapp"][1].text() == "Zapp has NOT stopped" and "11, then 12" in s.lines["Zapp"][2].text() and s.timer.isActive()
    assert "NOT set" in s.lines["Meowth"][1].text() and "could NOT" in s.lines["Meowth"][2].text()
    assert all(b.isVisibleTo(s) for b in s.by_hand.values()), "what to do by hand is offered for both"
    s.close()


def test_a_record_that_cannot_be_read_says_look_yourself(window, engine, home):
    engine.listening = False
    from datetime import datetime, timedelta, timezone

    from claudia_desktop.stop_view import StopSheet
    zapp = home.parent / "Zapp"
    for f in zapp.rglob("health.json"):
        f.write_text("")
    (zapp / "data").mkdir(parents=True, exist_ok=True)
    (zapp / "data" / "supervisor.json").write_text("")
    sent = datetime.now(timezone.utc)
    s = StopSheet(window, [("Zapp", True, "sent")], {"Zapp": zapp}, sent)
    assert s.lines["Zapp"][1].text() == "Zapp is stopping" and not s.by_hand["Zapp"].isVisibleTo(s)
    s.look(sent + timedelta(seconds=200))
    assert s.lines["Zapp"][1].text() == "Zapp: look yourself" and s.by_hand["Zapp"].isVisibleTo(s) and s.timer.isActive()
    s.close()


def test_the_words_always_fit(window, home, engine):
    engine.listening = False
    from datetime import datetime, timedelta, timezone

    from claudia_desktop.stop_view import StopSheet
    (home.parent / "Meowth" / "HALT").write_text("x")
    sent = datetime.now(timezone.utc)
    s = StopSheet(window, [("Zapp", True, ""), ("Meowth", True, "")], {n: home.parent / n for n in ("Zapp", "Meowth")}, sent)
    s.open()
    settle()
    data = home.parent / "Zapp" / "data"
    data.mkdir(parents=True, exist_ok=True)
    (data / "supervisor.json").write_text(json.dumps({"state": "running", "heartbeat": time.time() + 200, "since": 1, "pid": 11111, "child_pid": 22222}))
    s.look(sent + timedelta(seconds=201))
    settle()
    for _, _, text in s.lines.values():
        assert text.height() >= text.heightForWidth(text.width()), text.text()
    s.close()
