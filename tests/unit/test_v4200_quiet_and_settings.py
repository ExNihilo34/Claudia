"""4.20.0: quiet hours, and settings that finally do what they say."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from claudia import bot, certification, deployer, followup, measure, quiet
from claudia.state import State

DAY = datetime(2026, 12, 20)


def at(h, m=0, d=0):
    return (DAY + timedelta(days=d, hours=h, minutes=m)).astimezone()


class Inner:
    def __init__(self):
        self.sent, self.cards, self.updates = [], [], []

    def send(self, channel, text, key=None):
        self.sent.append((channel, text))
        return True

    def post_card(self, pid, text, channel=None):
        self.cards.append(pid)
        return True

    def update_card(self, pid, text, final=False):
        self.updates.append(pid)
        return True


@pytest.fixture
def q(tmp_path, monkeypatch):
    monkeypatch.setattr(quiet, "_heard", [])
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "claudia.toml").write_text('[schedule]\nquiet_from = "23"\nquiet_to = "7"\n')
    now = [at(2)]
    out = quiet.Quiet(Inner(), tmp_path, 5, clock=lambda: now[0])
    out.set = lambda t: now.__setitem__(0, t)
    return out


def test_the_night_comes_as_one_message(q, tmp_path):
    q.send(5, "NineS runs 2.11.0", "a")
    q.set(at(4, 30))
    q.send(None, "Built P1", None)
    assert q.send(None, "Built P1", "a") is False and q.inner.sent == [] and q.tick() == 0
    q = quiet.Quiet(q.inner, tmp_path, 5, clock=lambda: at(7))                     # a restart loses nothing
    assert q.tick() == 2 and len(q.inner.sent) == 1
    text = q.inner.sent[0][1]
    assert text.splitlines() == ["**While it was quiet** (2 things, 2:00 AM to 4:30 AM)", "2:00 AM  NineS runs 2.11.0", "4:30 AM  Built P1"]
    assert q.tick() == 0 and json.loads(q.path.read_text()) == []
    q.send(5, "day")
    assert q.inner.sent[-1] == (5, "day")


@pytest.mark.parametrize("text, waits", [("🔴 Zapp 6.2.0 has not answered for 6 min", False), ("[DRY RUN] 🛑 Meowth: HALT", False), ("URGENT: Key rolled back but did not", False),
                                         ("🔴 NineS has not answered", True), ("Shipped Key v2: like Zapp", True), ("🟢 Zapp 6.2.0 is back", False)])
def test_what_cannot_wait_does_not(q, text, waits):
    q.send(5, text)
    assert bool(q.held) is waits and bool(q.inner.sent) is not waits


def test_who_writes_at_night_is_awake(q):
    quiet.heard_owner(at(2))
    q.send(5, "here is your answer")
    assert len(q.inner.sent) == 1
    q.set(at(2, 31))
    q.send(5, "later")
    assert len(q.held) == 1


def test_other_channels_and_off(q, tmp_path):
    q.send(77, "for the break room")
    assert q.inner.sent == [(77, "for the break room")]
    for bad in ("", '[schedule]\nquiet_from = ""\n', '[schedule]\nquiet_from = "7"\nquiet_to = "7"\n', "[broken", '[schedule]\nquiet_from = "25"\n'):
        (tmp_path / "config" / "claudia.toml").write_text(bad)
        assert quiet.hours(tmp_path) is None and not q.now_quiet()


def test_hours_over_midnight_and_by_day():
    night, noon = (23, 7), (12, 14)
    assert [quiet.is_quiet(night, at(h)) for h in (22, 23, 0, 6, 7)] == [False, True, True, True, False]
    assert [quiet.is_quiet(noon, at(h)) for h in (11, 12, 13, 14)] == [False, True, True, False]


def test_a_card_waits_too_unless_it_was_decided_meanwhile(q):
    q.post_card("P1", "one")
    q.post_card("P2", "two")
    q.update_card("P1", "one, approved", final=True)
    q.update_card("P9", "posted by day")
    assert q.inner.updates == ["P9"]
    q.set(at(8))
    q.tick()
    assert q.inner.cards == ["P2"] and q.inner.sent == []


def test_a_long_night_is_split_and_a_flood_is_not_held(q):
    rows = [{"ts": at(2).isoformat(), "text": "x" * 900}] * 5
    got = quiet.digest(rows)
    assert len(got) == 2 and all(len(t) <= 1900 for t in got)
    q.held = [{"ts": at(1).isoformat(), "text": "x"}] * quiet.MOST
    q.send(5, "one more")
    assert len(q.inner.sent) == 1


def test_a_damaged_file_is_an_empty_one(tmp_path):
    (tmp_path / "logs").mkdir()
    for bad in ("{", "{}", '[1, {"text": 4}, {"text": "x", "ts": "never"}]'):
        (tmp_path / "logs" / quiet.FILE).write_text(bad)
        assert quiet.Quiet(Inner(), tmp_path, 5).held == []


# ---------------------------------------------------------------------------- settings that had no effect before
def test_the_break_room_is_read_once_a_day_at_the_chosen_hour():
    def due(last, now, hour=9):
        ctx = SimpleNamespace(settings=SimpleNamespace(scribe_hour=hour), state=SimpleNamespace(data={"last_run": {"scribe": last and last.isoformat()}}))
        return bot.scribe_due(ctx, now)
    assert due(None, at(1))
    assert not due(at(9, d=-1), at(8, 59)) and due(at(9, d=-1), at(9)) and not due(at(9), at(23))
    assert due(at(9, d=-2), at(3))                      # she was off yesterday: made up for at once


def test_days_minutes_and_backups_come_from_the_settings(tmp_path):
    assert measure.window(SimpleNamespace(measure_days=14)) == timedelta(days=14) and measure.window(None) == timedelta(days=7)
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "claudia.toml").write_text("[schedule]\nmeasure_days = 3\n")
    assert measure.window(home=tmp_path) == timedelta(days=3) and measure.window(home=tmp_path / "none") == timedelta(days=7)
    assert deployer.patience(SimpleNamespace(heartbeat_timeout_s=60)) == timedelta(seconds=60)
    assert deployer.patience(SimpleNamespace(heartbeat_timeout_s=99999)) == timedelta(minutes=15) == deployer.patience(None)
    assert deployer.keep(SimpleNamespace(backups_keep=25)) == 25 and deployer.keep(None) == 10
    assert certification.hours(SimpleNamespace(certification_hours=12)) == 12 and certification.hours(None) == 48


def test_a_request_expires_after_the_hours_in_the_settings():
    p = SimpleNamespace(id="P1", created_at=at(0).isoformat(), history=[], status="awaiting_certification")
    p.set_status = lambda s, note, now=None: (setattr(p, "status", s), setattr(p, "note", note))
    store = SimpleNamespace(by_status=lambda *_s: [p], save=lambda _p: None)
    now = at(13).astimezone(timezone.utc)
    assert certification.expire_stale(store, now) == [] and certification.expire_stale(store, now, 12) == [p] and "12 h" in p.note


def test_building_without_asking_can_be_made_stricter_never_looser(tmp_path):
    def clean(limit, n):
        s = State.load(tmp_path / f"{limit}-{n}.json")
        s.graduation_threshold = limit
        for _ in range(n):
            s.record_graduation_event("Key", True)
        return s.graduated("Key")
    assert clean(None, 10) and not clean(20, 10) and clean(20, 20) and not clean(2, 5)


def test_the_words_follow_the_days():
    o = followup.judge("problem", 3, 3, timedelta(days=14), timedelta(days=14), timedelta(days=14), timedelta(days=14))
    assert "in the 14 days before the change" in o.words()
