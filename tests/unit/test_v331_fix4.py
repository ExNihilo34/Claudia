"""3.3.1 fix round 4 (CL-3, CL-4): Morpheus on market hours (MorpheusSchedule v1.1.0).

The v1.1.0 schedule says Morpheus is on 6:30 AM to 1:00 PM, Monday to Friday, and Windows starts it every 10
minutes (allow 20). Its runs are short and it writes data\\health.json (last_check) about 10 seconds after each start
while the PC is on; after a sleep or a boot Windows starts ONE missed run about 10 minutes after the PC is back.
Claudia's watch passes once a minute (here at :05). Fixed PC-local times in the week of Monday 7 December 2026,
turned into the aware UTC times the bot passes to the watch; every test builds its own made-up fleet in a temp folder.
Self-contained: the test run uses --import-mode=importlib, so the helpers of test_v331_schedule.py are copied.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from claudia import agent_schedule as S
from claudia import fleet
from claudia import watch
from claudia.watch import FleetWatch

V110_SHA256 = "58831baabe2007c665a911ea9247427b598b0c123e5674ba474f51f1e117edd2"
V110_TOML = """# When each agent is MEANT to be running.
#
# Smith and Claudia both read this file (Smith 1.1.2 and later, Claudia 3.3.1
# and later). They use it to stay quiet while an agent is off on purpose, and
# to speak up when an agent should be on but is not.
#
# Times are the PC's own clock, 24-hour style: "21:00" is 9 PM.
# An agent that is NOT listed here is expected to run all the time.
# If this file goes missing or has a mistake, the watchers simply go back to
# expecting every agent all the time (and Smith says which line it ignored).
#
# Changing this file does NOT change when Windows starts the agents. Those
# start times live in Task Scheduler. If you change one, change both.
#
# What you can write in a section:
#   on = ["09:00-09:30", "21:00-21:30"]  runs only inside these windows
#   start_minutes = 5                    minutes it may take to start (default 5;
#                                        only together with on or runs_at)
#   days = ["mon","tue","wed","thu","fri"]  only on these days (optional;
#                                        only together with on or runs_at)
#   every_minutes = 10                   Windows starts it every 10 minutes
#   allow_minutes = 20                   extra minutes before "gone quiet" (default 10;
#                                        only together with every_minutes)
#   runs_at = ["09:00", "21:00"]         a quick one-off run at these times

version = 1

# Key, the kitchen bot: Windows starts it at 9:00 AM and 9:00 PM and the task
# "Stop Key and Smith Rooms" stops it at 9:30.
[Key]
on = ["09:00-09:30", "21:00-21:30"]

# Smith's chat seat in Discord (#break_room / #meeting_room). Smith's own
# 2-minute security look is NOT listed: it runs all the time.
["Smith Rooms"]
on = ["09:00-09:30", "21:00-21:30"]

# Morpheus, the practice options bot: on weekdays Windows starts a quick look
# every 10 minutes from 6:30 AM to 12:50 PM (9:30 AM to 3:50 PM New York; the
# market is open 9:30 AM to 4:00 PM). Inside that time, 10 + 20 = 30 minutes
# without a heartbeat counts as "gone quiet". Outside it Morpheus is off on
# purpose. On Fridays it also runs at 2:15, 5:15 and 8:15 PM for its weekly
# scorecard; the watchers do not count on those extra runs.
[Morpheus]
on = ["06:30-13:00"]
days = ["mon", "tue", "wed", "thu", "fri"]
every_minutes = 10
allow_minutes = 20
"""

SHIPPED = """
version = 1

[Key]
on = ["09:00-09:30", "21:00-21:30"]

["Smith Rooms"]
on = ["09:00-09:30", "21:00-21:30"]

[Morpheus]
every_minutes = 10
allow_minutes = 20
"""
MON, TUE, WED = 7, 8, 9


def L(h: int, m: int = 0, day: int = TUE, s: int = 0) -> datetime:
    """A PC-local wall-clock time on Dec <day> 2026, as the aware UTC time Claudia's bot works with."""
    return datetime(2026, 12, day, h, m, s).astimezone().astimezone(timezone.utc)


def beat(path: Path, when: datetime, version: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"ts": when.isoformat(), "timestamp": when.isoformat(), "version": version,
                                "pid": 4242}), encoding="utf-8")


class Fleet:
    """As test_v331_schedule.Fleet: Zapp (always on), Key (home Key_v1.0.0, code Key_v2.2.1), Morpheus (heartbeat in
    data\\health.json with last_check, not registered) and Claudia's home, with the given schedule file."""

    def __init__(self, root: Path, schedule: str):
        self.root = root
        self.home = root / "Claudia"
        (self.home / "config").mkdir(parents=True)
        (self.home / "evolve").mkdir()
        self.zapp = root / "Zapp"
        (self.zapp / "Zapp_v6.1.0").mkdir(parents=True)
        (self.zapp / "CURRENT").write_text("Zapp_v6.1.0", encoding="utf-8")
        self.key = root / "Key_v1.0.0"
        self.key.mkdir()
        (root / "Key_v2.2.1").mkdir()
        (self.key / "CURRENT").write_text("Key_v2.2.1", encoding="utf-8")
        self.morpheus = root / "Morpheus"
        (self.morpheus / "Morpheus_v1.2.1").mkdir(parents=True)
        (self.morpheus / "CURRENT").write_text("Morpheus_v1.2.1", encoding="utf-8")
        (self.home / "config" / "agents.toml").write_text("\n".join(
            f"[agents.{n}]\nfolder = '{p}'\n" for n, p in (("Zapp", self.zapp), ("Key", self.key), ("Claudia", self.home))),
            encoding="utf-8")
        (root / "_schedules").mkdir()
        (root / "_schedules" / "agent_schedule.toml").write_text(schedule, encoding="utf-8")
        self.ctx = SimpleNamespace(settings=SimpleNamespace(base_dir=self.home, agents_toml=self.home / "config" / "agents.toml"),
                                   say=lambda text, key=None: None, now=lambda: L(14))
        self.written = None

    def key_beat(self, when: datetime) -> None:
        beat(self.root / "Key_v2.2.1" / "health.json", when, "2.2.1")

    def zapp_beat(self, when: datetime) -> None:
        beat(self.zapp / "Zapp_v6.1.0" / "health.json", when, "6.1.0")

    def morpheus_check(self, when: datetime) -> None:
        """Morpheus writes no ts/timestamp/pid: only last_check, in local time with an offset."""
        if when == self.written:
            return
        path = self.morpheus / "data" / "health.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"version": "1.2.1", "last_check": when.astimezone(timezone(timedelta(hours=-5))).isoformat(),
                                    "messages": 3}), encoding="utf-8")
        self.written = when

    def agents(self, now: datetime) -> dict[str, fleet.AgentLive]:
        return {a.name: a for a in fleet.discover(self.root, self.home / "config" / "agents.toml", now=now)}


@pytest.fixture()
def hours(tmp_path: Path) -> Fleet:
    """The v1.1.0 schedule; Zapp fresh, Key's last run yesterday evening, Morpheus's last run Monday 12:50."""
    f = Fleet(tmp_path / "hours" / "AI Agent", V110_TOML)
    f.zapp_beat(L(13, 59, MON))
    f.key_beat(L(21, 29, MON))
    f.morpheus_check(L(12, 50, MON, 10))
    return f


@pytest.fixture()
def shipped(tmp_path: Path) -> Fleet:
    f = Fleet(tmp_path / "shipped" / "AI Agent", SHIPPED)
    f.zapp_beat(L(13, 59, MON))
    f.key_beat(L(21, 29, MON))
    f.morpheus_check(L(13, 56, MON))
    return f


def grid(day: int, first=(6, 30), last=(12, 50)) -> list[datetime]:
    """Morpheus's heartbeats on one weekday with the PC on: hh:m0:10 for every run from 6:30 to 12:50."""
    out, t = [], L(first[0], first[1], day, 10)
    while t <= L(last[0], last[1], day, 10):
        out.append(t)
        t += timedelta(minutes=10)
    return out


def replay(f: Fleet, watch: FleetWatch, start: datetime, end: datetime, beats: list[datetime],
           key: bool = True) -> list[tuple]:
    """Passes every minute from start to end; Zapp beats at each pass, Key while 9:01-9:29 (unless key is False),
    Morpheus's heartbeat is its latest beat at or before the pass. [(time, red or green message)]."""
    beats = sorted(beats)
    out, now = [], start
    while now <= end:
        f.zapp_beat(now)
        local = S.to_local_naive(now)
        if key and local.hour in (9, 21) and 1 <= local.minute <= 29:
            f.key_beat(now)
        seen = [b for b in beats if b <= now]
        if seen:
            f.morpheus_check(seen[-1])
        out += [(now, m) for m in watch.tick(f.ctx, now) if m.startswith(("🔴", "🟢"))]
        now += timedelta(minutes=1)
    return out


def morpheus(news) -> list[tuple]:
    return [(when, m) for when, m in news if "Morpheus" in m]


# ------------------------------------------------------------------ the plan and the quiet times (CL-3a)
def test_the_embedded_toml_is_the_v110_file():
    assert hashlib.sha256(V110_TOML.encode("utf-8")).hexdigest() == V110_SHA256
    sched = S.parse_text(V110_TOML)
    assert sched.problems == []
    plan = sched.plan_for("Morpheus")
    assert (plan.kind, plan.windows, plan.days, plan.every_s) == ("window", [(390, 390)], (0, 1, 2, 3, 4), 600.0)


def test_quiet_for_is_12_minutes_for_morpheus_on_market_hours_and_unchanged_for_the_rest(hours, shipped):
    watch = FleetWatch()
    got = hours.agents(L(10))
    assert watch._quiet_for(got["Morpheus"]) == timedelta(minutes=12)          # was 6 before fix round 4
    assert watch._quiet_for(got["Key"]) == timedelta(minutes=6)
    assert watch._quiet_for(got["Zapp"]) == timedelta(minutes=6)
    old = shipped.agents(L(14, day=MON))
    assert watch._quiet_for(old["Morpheus"]) == timedelta(minutes=12)          # every-only plan: as before
    assert watch._quiet_for(old["Key"]) == timedelta(minutes=6)


# ------------------------------------------------------------------ no false red after a start or a wake (C1-C4)
def test_c1_claudia_starts_at_sign_in_10_07_and_the_10_10_run_comes(hours):
    beats = grid(MON) + [b for b in grid(TUE) if b >= L(10, 10, TUE)]
    assert morpheus(replay(hours, FleetWatch(), L(10, 7, s=5), L(11, s=5), beats)) == []


def test_c2_claudia_starts_at_10_07_the_10_10_run_is_skipped_only_the_catch_up_at_10_17(hours):
    beats = grid(MON) + [L(10, 17, s=10)] + [b for b in grid(TUE) if b >= L(10, 20, TUE)]
    assert morpheus(replay(hours, FleetWatch(), L(10, 7, s=5), L(11, s=5), beats)) == []


def test_c3_asleep_9_05_to_10_30_and_the_catch_up_at_10_40(hours):
    watch = FleetWatch()
    beats = grid(MON) + [b for b in grid(TUE) if b <= L(9, 0, s=10) or b >= L(10, 50)] + [L(10, 40, s=10)]
    news = replay(hours, watch, L(8, 30, s=5), L(9, 4, s=5), beats)
    news += replay(hours, watch, L(10, 30, s=5), L(11, 30, s=5), beats)
    assert news == []


def test_c4_asleep_6_27_to_6_35_across_the_start_and_only_the_catch_up_at_6_45(hours):
    """8 minutes asleep: she records a gap (over 5 minutes) but does not start over (under 10). Without CL-3b the
    red comes at 6:45:05, 10 minutes after the wake."""
    watch = FleetWatch()
    beats = grid(MON) + [L(6, 45, s=10)] + [b for b in grid(TUE) if b >= L(6, 50)]
    news = replay(hours, watch, L(6, 0, s=5), L(6, 26, s=5), beats)
    news += replay(hours, watch, L(6, 35, s=5), L(7, 30, s=5), beats)
    assert watch.gap is not None and watch.started_at == L(6, 0, s=5)
    assert news == []


# ------------------------------------------------------------------ a dead Morpheus is still red, in new words (C5)
RED_HOURS = ("Windows should start it every 10 minutes from 6:30 AM to 1:00 PM on weekdays. I only watch. If the PC "
             "was just asleep or off, give it 15 minutes. If it stays like this, tell Claude. Do not run "
             "start_morpheus.bat: that puts it back to running all day.")


def test_c5_dead_from_10_23_with_the_pc_on_is_one_red_then_one_green(hours):
    beats = grid(MON) + [b for b in grid(TUE) if b <= L(10, 20, s=10) or b >= L(11, 30)]
    news = replay(hours, FleetWatch(), L(9, 30, s=5), L(12, s=5), beats)
    assert [when for when, _ in news] == [L(10, 51, s=5), L(11, 31, s=5)]
    assert news[0][1] == "🔴 Morpheus has not checked in for 30 min. " + RED_HOURS
    assert news[1][1].startswith("🟢 Morpheus 1.2.1 is back (heartbeat ")


def test_c5_never_checked_in_says_at_all(hours):
    (hours.morpheus / "data" / "health.json").unlink()
    a = hours.agents(L(10))["Morpheus"]
    assert a.state == "not responding"
    assert FleetWatch()._red(a, L(10)) == "🔴 Morpheus has not checked in at all. " + RED_HOURS


# ------------------------------------------------------------------ the other reds stay as they were (C6, C7)
def test_c6_keys_red_is_byte_identical(hours, shipped):
    news = replay(hours, FleetWatch(), L(8, 40, s=5), L(9, 15, s=5), grid(MON) + grid(TUE), key=False)
    assert news == [(L(9, 5, s=5), "🔴 Key is not responding: last heartbeat 11 h ago. I only watch; open the Key app "
                                   "(or its window) to check it. It should be on until 9:30 AM.")]   # Key never starts
    a_new, a_old = hours.agents(L(9, 10))["Key"], shipped.agents(L(9, 10))["Key"]
    assert FleetWatch()._red(a_new, L(9, 10)) == FleetWatch()._red(a_old, L(9, 10))


def test_c7_shipped_every_only_plan_new_words_without_span_or_start_morpheus(shipped):
    a = shipped.agents(L(22, day=MON))["Morpheus"]
    assert a.state == "not responding"
    assert FleetWatch()._red(a, L(22, day=MON)) == (
        "🔴 Morpheus has not checked in for 8 h. Windows should start it every 10 minutes. I only watch. If the PC "
        "was just asleep or off, give it 15 minutes. If it stays like this, tell Claude.")


def test_span_words_match_smiths():
    plan = S.parse_text(V110_TOML).plan_for
    assert watch.span_words(plan("Morpheus")) == "from 6:30 AM to 1:00 PM on weekdays"
    assert watch.span_words(plan("Key")) == "from 9:00 AM to 9:30 AM and from 9:00 PM to 9:30 PM"
    other = S.parse_text('[X]\non = ["08:00-09:00"]\ndays = ["sat", "mon"]\n').plan_for("X")
    assert watch.span_words(other) == "from 8:00 AM to 9:00 AM on Mon, Sat"
    assert watch.span_words(S.parse_text(SHIPPED).plan_for("Morpheus")) == ""
    assert watch.span_words(None) == ""
