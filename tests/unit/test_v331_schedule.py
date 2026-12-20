"""3.3.1: Claudia follows the agents' schedule (<fleet>\\_schedules\\agent_schedule.toml).

Every test builds a made-up fleet in a temp folder; times are the PC's own clock (as in the schedule file), turned
into the aware UTC times the bot passes to the watch. Nothing here reads a real agent folder.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from claudia import commands, fleet, meeting, telemetry
from claudia.watch import FleetWatch

SCHEDULE = """
version = 1

[Key]
on = ["09:00-09:30", "21:00-21:30"]

["Smith Rooms"]
on = ["09:00-09:30", "21:00-21:30"]

[Morpheus]
every_minutes = 10
allow_minutes = 20
"""
KEY_PLAN = "runs 9:00 AM to 9:30 AM and 9:00 PM to 9:30 PM"


def L(h: int, m: int = 0, day: int = 7, s: int = 0) -> datetime:
    """A PC-local wall-clock time on Dec <day> 2026, as the aware UTC time Claudia's bot works with."""
    return datetime(2026, 12, day, h, m, s).astimezone().astimezone(timezone.utc)


YESTERDAY_2129 = L(21, 29, day=6)


def beat(path: Path, when: datetime, version: str, **extra) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"ts": when.isoformat(), "timestamp": when.isoformat(), "version": version, "pid": 4242}
    data.update(extra)
    path.write_text(json.dumps(data), encoding="utf-8")


class Fleet:
    """Zapp (always on), Key (windows; its home is Key_v1.0.0 and its code Key_v2.2.1, as on the PC), Morpheus
    (every 10 minutes, heartbeat in data\\health.json with last_check, not registered) and Claudia's home."""

    def __init__(self, root: Path, schedule: str | None = SCHEDULE):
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
        if schedule is not None:
            (root / "_schedules").mkdir()
            (root / "_schedules" / "agent_schedule.toml").write_text(schedule, encoding="utf-8")
        self.said: list[tuple[str, str]] = []
        self.ctx = SimpleNamespace(settings=SimpleNamespace(base_dir=self.home, agents_toml=self.home / "config" / "agents.toml"),
                                   say=lambda text, key=None: self.said.append((text, key)), now=lambda: L(14))

    def key_beat(self, when: datetime) -> None:
        beat(self.root / "Key_v2.2.1" / "health.json", when, "2.2.1")

    def zapp_beat(self, when: datetime) -> None:
        beat(self.zapp / "Zapp_v6.1.0" / "health.json", when, "6.1.0")

    def morpheus_check(self, when: datetime) -> None:
        """Morpheus writes no ts/timestamp/pid: only last_check, in local time with an offset."""
        path = self.morpheus / "data" / "health.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"version": "1.2.1", "last_check": when.astimezone(timezone(timedelta(hours=-5))).isoformat(),
                                    "messages": 3}), encoding="utf-8")

    def agents(self, now: datetime) -> dict[str, fleet.AgentLive]:
        return {a.name: a for a in fleet.discover(self.root, self.home / "config" / "agents.toml", now=now)}


@pytest.fixture()
def world(tmp_path: Path) -> Fleet:
    f = Fleet(tmp_path / "AI Agent")
    f.zapp_beat(L(13, 59))
    f.key_beat(YESTERDAY_2129)
    f.morpheus_check(L(13, 56))
    return f


def heartbeat_news(watch: FleetWatch, f: Fleet, now: datetime) -> list[str]:
    """One pass of the watch; only the heartbeat messages (reds and greens) it posted."""
    return [m for m in watch.tick(f.ctx, now) if m.startswith(("🔴", "🟢"))]


def run(watch: FleetWatch, f: Fleet, start: datetime, end: datetime, step_min: int = 1, key_beats=None) -> list[str]:
    """Passes every step_min minutes from start to end (inclusive); Zapp and Morpheus beat all the time, Key when
    key_beats(now)."""
    out, now = [], start
    while now <= end:
        f.zapp_beat(now)
        f.morpheus_check(now)
        if key_beats is not None and key_beats(now):
            f.key_beat(now)
        out += heartbeat_news(watch, f, now)
        now += timedelta(minutes=step_min)
    return out


# ------------------------------------------------------------------ fleet: heartbeat files and states
def test_parse_ts_keeps_the_instant_of_an_offset_time():
    got = fleet.parse_ts("2026-12-06T15:01:13-05:00")
    assert got.tzinfo is not None and got == datetime(2026, 12, 6, 20, 1, 13, tzinfo=timezone.utc)


def test_morpheus_last_check_in_data_health_json_is_its_heartbeat(world):
    m = world.agents(L(14))["Morpheus"]
    assert m.health_path == world.morpheus / "data" / "health.json"
    assert m.heartbeat == L(13, 56) and m.heartbeat_age_s == pytest.approx(240.0)
    assert m.state == "running" and m.version == "1.2.1" and m.pid is None     # no pid: never counted as down


def test_morpheus_every_10_minutes_may_be_quiet_for_30(world):
    world.morpheus_check(L(13, 35))
    m = world.agents(L(14))["Morpheus"]
    assert m.limit_s == 1800 and m.state == "running"                           # 25 minutes: fine
    assert m.schedule_words == "Starts every 10 minutes (may be quiet for up to 30 minutes)"
    world.morpheus_check(L(13, 29))
    assert world.agents(L(14))["Morpheus"].state == "not responding"           # 31 minutes: gone quiet


def test_key_off_by_schedule_in_the_afternoon(world):
    world.key_beat(L(9, 29))
    k = world.agents(L(14))["Key"]
    assert k.state == "off" and k.calm and not k.bad and k.planned
    assert k.schedule_words == f"Off by schedule until 9:00 PM ({KEY_PLAN})"
    assert k.next_start == datetime(2026, 12, 7, 21, 0) and k.missed_window_start is None


def test_key_states_through_a_morning(world):
    seen = []
    for h, m, beats in ((8, 59, False), (9, 2, False), (9, 3, True), (9, 20, True), (9, 29, True), (9, 33, False),
                        (9, 40, False)):
        if beats:
            world.key_beat(L(h, m))
        seen.append(world.agents(L(h, m))["Key"].state)
    assert seen == ["off", "starting", "running", "running", "running", "running", "off"]


def test_key_missed_its_window(world):
    k = world.agents(L(9, 40))["Key"]
    assert k.state == "missed" and k.bad and k.missed_window_start == datetime(2026, 12, 7, 9, 0)
    assert k.schedule_words == ("Missed its 9:00 AM to 9:30 AM window: no heartbeat since 9:29 PM yesterday. "
                                "Windows starts it at 9:00 AM and 9:00 PM (task 'Key'). If the PC was off then, nothing is wrong.")
    assert world.agents(L(21, 2))["Key"].state == "missed"                      # also while the next window starts
    assert world.agents(L(9, 10))["Key"].state == "not responding"             # inside its window


def state_330(a: fleet.AgentLive, now: datetime) -> str:
    """Claudia 3.3.0's own rule, written out: `ts` or `timestamp` in <code>\\health.json or <home>\\health.json (the
    freshest wins), "running" when it is at most 5 minutes old."""
    best = None
    for path in (Path(a.code) / "health.json", Path(a.home) / "health.json"):
        data = fleet.read_json(path)
        if isinstance(data, dict):
            ts = fleet.parse_ts(data.get("ts") or data.get("timestamp"))
            if ts is not None and (best is None or ts > best):
                best = ts
    if best is None:
        return "no heartbeat"
    return "running" if (now - best).total_seconds() <= 300 else "not responding"


def test_without_a_schedule_file_the_states_are_those_of_3_3_0(tmp_path):
    f = Fleet(tmp_path / "AI Agent", schedule=None)
    f.zapp_beat(L(13, 59))
    f.key_beat(L(9, 29))
    f.morpheus_check(L(13, 40))
    now = L(14)
    got = f.agents(now)
    for name, a in got.items():
        if name in ("Claudia", "Morpheus"):
            continue
        assert a.state == state_330(a, now) and a.limit_s == 300 and not a.planned and a.schedule_words == ""
    assert got["Key"].state == "not responding" and got["Zapp"].state == "running"
    # The one intended difference: Morpheus writes only last_check (in data\health.json), once per 10-minute run.
    # 3.3.0 could not read it ("no heartbeat"); 3.3.1 reads it and, with no plan, allows 30 minutes between runs,
    # so 20 minutes old is "running".
    m = got["Morpheus"]
    assert state_330(m, now) == "no heartbeat"
    assert m.state == "running" and m.limit_s == fleet.PER_RUN_MAX_AGE_S == 1800 and not m.planned
    f.morpheus_check(L(13, 29))
    assert f.agents(now)["Morpheus"].state == "not responding"                   # 31 minutes: gone quiet


@pytest.mark.parametrize("schedule", [None, '[Key\non = "nonsense"\n', '[Key]\non = ["09:00-09:30", "21:00-21:30"]\n',
                                      SCHEDULE.replace("every_minutes = 10", 'every_minutes = "10"')],
                         ids=["no file", "toml syntax error", "no Morpheus section", "every_minutes as text"])
def test_morpheus_every_10_minutes_is_never_reported_without_a_usable_plan(tmp_path, schedule):
    f = Fleet(tmp_path / "AI Agent", schedule=schedule)
    f.key_beat(L(9, 29))
    watch = FleetWatch()
    news, now, minute = [], L(12), 0
    while now <= L(14):                                  # a pass every minute for 2 hours
        f.zapp_beat(now)
        if minute % 10 == 0:
            f.morpheus_check(now)                         # Morpheus runs every 10 minutes
        news += [m for m in heartbeat_news(watch, f, now) if "Morpheus" in m]
        now += timedelta(minutes=1)
        minute += 1
    m = f.agents(L(14, 9))["Morpheus"]
    assert not m.planned and m.limit_s == 1800 and m.state == "running"
    assert news == []


def test_a_broken_schedule_file_watches_everyone_all_the_time_and_says_why(tmp_path):
    f = Fleet(tmp_path / "AI Agent", schedule='[Key]\non = ["9 to 9:30"]\n')
    f.key_beat(L(9, 29))
    assert f.agents(L(14))["Key"].state == "not responding"
    lines = fleet.schedule_problem_lines(fleet.last_schedule)
    assert len(lines) == 1 and str(f.root / "_schedules" / "agent_schedule.toml") in lines[0] and "[Key]" in lines[0]


# ------------------------------------------------------------------ the watch
def test_first_pass_is_silent_for_an_agent_that_is_off(world):
    watch = FleetWatch()
    assert heartbeat_news(watch, world, L(14)) == []
    assert run(watch, world, L(14, 1), L(14, 20)) == []                         # also after the quiet time


def test_the_scheduled_start_and_stop_are_silent(world):
    watch = FleetWatch()
    news = run(watch, world, L(8, 50), L(9, 45), key_beats=lambda now: L(9, 1) <= now <= L(9, 29))
    assert news == []
    assert run(watch, world, L(9, 50), L(21, 45), step_min=5,
               key_beats=lambda now: L(21, 1) <= now <= L(21, 29)) == []        # 9 PM too, same version: no news


def test_key_not_started_one_red_then_nothing_until_it_runs_then_one_green(world):
    watch = FleetWatch()
    news = run(watch, world, L(8, 50), L(9, 6))
    assert len(news) == 1 and news[0].startswith("🔴 Key is not responding: last heartbeat ")
    assert news[0].endswith(" It should be on until 9:30 AM.")
    assert run(watch, world, L(9, 7), L(20, 57), step_min=5) == []              # missed all day: no second red
    assert run(watch, world, L(21, 0), L(21, 2)) == []                          # 9:02 PM, next start grace: no green
    green = run(watch, world, L(21, 3), L(21, 10), key_beats=lambda now: now >= L(21, 3))
    assert green == ["🟢 Key 2.2.1 is back (heartbeat 0 s ago)."]


def test_a_window_missed_before_she_was_watching_is_not_her_news(world):
    watch = FleetWatch()                                                         # Claudia starts at 2 PM
    assert run(watch, world, L(14), L(14, 30)) == []
    assert run(watch, world, L(14, 35), L(21, 20), step_min=5,
               key_beats=lambda now: now >= L(21, 1)) == []                     # and no green when it runs


def test_after_the_pc_slept_through_a_window_nothing_is_said(world):
    watch = FleetWatch()
    assert run(watch, world, L(8, 40), L(8, 58)) == []
    assert run(watch, world, L(9, 40), L(10, 30)) == []                         # 42 minutes asleep: starts over


def test_stopped_early_and_seen_only_after_the_window_is_one_red_with_the_schedule_words(world):
    watch = FleetWatch()
    news = run(watch, world, L(8, 50), L(9, 26), key_beats=lambda now: L(9, 1) <= now <= L(9, 22))
    assert news == []
    world.zapp_beat(L(9, 33))
    news = heartbeat_news(watch, world, L(9, 33))                               # a 7-minute gap (the bot was busy)
    assert news == ["🔴 Key stopped early in its 9:00 AM to 9:30 AM window: no heartbeat since 9:22 AM. "
                    "Windows starts it at 9:00 AM and 9:00 PM (task 'Key'). If the PC was off then, nothing is wrong."]


def _clock_change_in_2027() -> bool:
    a = datetime(2027, 11, 7, 1, 30, fold=0).astimezone().utcoffset()
    b = datetime(2027, 11, 7, 1, 30, fold=1).astimezone().utcoffset()
    return a != b


@pytest.mark.skipif(not _clock_change_in_2027(), reason="this PC's time zone does not set the clocks back on 7 Nov 2027")
def test_the_night_the_clocks_go_back_does_not_make_her_quiet_for_an_hour(world):
    """Fix round 1 (C2): she starts at 1:40 AM daylight time; at 2:00 the clocks go back to 1:00 standard time;
    Zapp stops at 1:05 AM standard time. The red comes 6 minutes later, not after an hour."""
    def at(h, m, fold):
        return datetime(2027, 11, 7, h, m, fold=fold).astimezone().astimezone(timezone.utc)
    start, stop, by = at(1, 40, 0), at(1, 5, 1), at(1, 11, 1)
    watch = FleetWatch()
    news, now = [], start
    while now <= by:
        if now <= stop:
            world.zapp_beat(now)
        world.morpheus_check(now)
        news += [(now, m) for m in heartbeat_news(watch, world, now) if "Zapp" in m]
        now += timedelta(minutes=1)
    assert [when for when, _ in news] == [by]
    assert news[0][1].startswith("🔴 Zapp is not responding: last heartbeat 6 min ago.")


def morning_after_a_long_sleep(world, morpheus_from=None) -> list:
    """Passes from midnight to 0:10, the PC asleep for 8 hours, passes again from 8:10 to 8:30 (Zapp beating, Key
    off by schedule). Morpheus runs every 10 minutes from morpheus_from (None: never after the sleep)."""
    watch = FleetWatch()
    assert run(watch, world, L(0), L(0, 10)) == []
    news, now = [], L(8, 10)
    while now <= L(8, 30):
        world.zapp_beat(now)
        if morpheus_from is not None and now >= morpheus_from and (now - morpheus_from) % timedelta(minutes=10) == timedelta(0):
            world.morpheus_check(now)
        news += [(now, m) for m in heartbeat_news(watch, world, now) if "Morpheus" in m]
        now += timedelta(minutes=1)
    return news


def test_after_a_long_sleep_morpheus_first_running_9_minutes_later_is_not_reported(world):
    assert morning_after_a_long_sleep(world, morpheus_from=L(8, 19)) == []     # fix round 1 (C3)


def test_after_a_long_sleep_morpheus_that_never_runs_is_one_red_at_minute_12(world):
    news = morning_after_a_long_sleep(world)
    assert [when for when, _ in news] == [L(8, 22)]
    assert news[0][1].startswith("🔴 Morpheus has not checked in for 8 h. Windows should start it every 10 minutes. "
                                 "I only watch.")     # fix round 4 (CL-4)
    assert "start_morpheus" not in news[0][1]


def no_file_morning_after_a_long_sleep(tmp_path: Path, morpheus_from=None, zapp_dead=False) -> dict[str, list]:
    """Fix round 2 (CL-1): as morning_after_a_long_sleep, but with no schedule file. Zapp and Morpheus beat before
    the 8-hour sleep; after the wake at 8:10 Zapp beats unless zapp_dead, Morpheus runs every 10 minutes from
    morpheus_from (None: never). {agent: [(time, red or green)]}"""
    f = Fleet(tmp_path / "AI Agent", schedule=None)
    f.key_beat(YESTERDAY_2129)
    watch = FleetWatch()
    assert [m for m in run(watch, f, L(0), L(0, 10)) if "Key" not in m] == []
    news: dict[str, list] = {"Zapp": [], "Morpheus": []}
    now = L(8, 10)
    while now <= L(8, 40):
        if not zapp_dead:
            f.zapp_beat(now)
        if morpheus_from is not None and now >= morpheus_from and (now - morpheus_from) % timedelta(minutes=10) == timedelta(0):
            f.morpheus_check(now)
        for m in heartbeat_news(watch, f, now):
            for name in news:
                if m.startswith((f"🔴 {name} ", f"🟢 {name} ")):
                    news[name].append((now, m))
        now += timedelta(minutes=1)
    m = f.agents(L(8, 40))["Morpheus"]
    assert not m.planned and m.plan is None
    return news


def test_cl1_no_schedule_file_morpheus_first_running_9_minutes_after_a_long_sleep_is_not_reported(tmp_path):
    assert no_file_morning_after_a_long_sleep(tmp_path, morpheus_from=L(8, 19)) == {"Zapp": [], "Morpheus": []}


def test_cl1_no_schedule_file_morpheus_that_never_runs_is_one_red_at_minute_12(tmp_path):
    news = no_file_morning_after_a_long_sleep(tmp_path)
    assert [when for when, _ in news["Morpheus"]] == [L(8, 22)]
    assert news["Morpheus"][0][1].startswith("🔴 Morpheus is not responding: last heartbeat 8 h ago.")
    assert news["Zapp"] == []


def test_cl1_no_schedule_file_zapp_dead_across_the_wake_is_still_red_at_minute_6(tmp_path):
    news = no_file_morning_after_a_long_sleep(tmp_path, morpheus_from=L(8, 19), zapp_dead=True)
    assert [when for when, _ in news["Zapp"]] == [L(8, 16)]
    assert news["Zapp"][0][1].startswith("🔴 Zapp is not responding: last heartbeat 8 h ago.")
    assert news["Morpheus"] == []


def test_cl1_quiet_times_without_a_plan(tmp_path):
    f = Fleet(tmp_path / "AI Agent", schedule=None)
    f.zapp_beat(L(13, 59))
    f.morpheus_check(L(13, 56))
    got, watch = f.agents(L(14)), FleetWatch()
    assert watch._quiet_for(got["Morpheus"]) == timedelta(minutes=12)            # per-run heartbeat, no plan
    assert watch._quiet_for(got["Zapp"]) == timedelta(minutes=6)                 # ts heartbeat: as before
    assert watch._quiet_for(got["Key"]) == timedelta(minutes=6)                  # no heartbeat at all: as before


def test_passes_stopped_over_the_window_start_and_key_starts_at_9_19_is_silent(world):
    watch = FleetWatch()                                                         # fix round 1 (C4)
    assert run(watch, world, L(8, 40), L(8, 50)) == []
    assert run(watch, world, L(9, 12), L(9, 45), key_beats=lambda now: L(9, 19) <= now <= L(9, 29)) == []


def test_a_9_minute_gap_over_the_window_start_and_key_starts_at_9_12_is_silent(world):
    watch = FleetWatch()
    assert run(watch, world, L(8, 50), L(8, 58)) == []
    assert run(watch, world, L(9, 7), L(9, 45), key_beats=lambda now: L(9, 12) <= now <= L(9, 29)) == []


def test_passes_stopped_over_the_window_start_and_key_never_starts_is_one_red_at_9_22(world):
    watch = FleetWatch()
    assert run(watch, world, L(8, 40), L(8, 50)) == []
    news, now = [], L(9, 12)
    while now <= L(9, 45):
        news += [(now, m) for m in run(watch, world, now, now) if "Key" in m]
        now += timedelta(minutes=1)
    assert [when for when, _ in news] == [L(9, 22)]
    assert news[0][1].startswith("🔴 Key is not responding: last heartbeat ")


def test_red_wording_for_a_missed_window(world):
    a = world.agents(L(9, 40))["Key"]
    assert FleetWatch()._red(a, L(9, 40)) == (
        "🔴 Key missed its 9:00 AM to 9:30 AM window: no heartbeat since 9:29 PM yesterday. Windows starts it at "
        "9:00 AM and 9:00 PM (task 'Key'). If the PC was off then, nothing is wrong.")


def test_quiet_time_an_agent_that_comes_up_within_6_minutes_is_not_reported(world):
    world.zapp_beat(L(13, 40))                                                   # stale when Claudia starts
    watch = FleetWatch()
    assert heartbeat_news(watch, world, L(14)) == []
    assert heartbeat_news(watch, world, L(14, 3)) == []
    news = run(watch, world, L(14, 4), L(14, 30))                               # Zapp beats again from 2:04 PM
    assert news == []


def test_quiet_time_an_agent_that_stays_down_gets_one_red_after_it(world):
    world.zapp_beat(L(13, 40))
    watch = FleetWatch()
    passes = [heartbeat_news(watch, world, L(14, m)) for m in range(0, 12)]
    assert passes[:6] == [[]] * 6                                                # 2:00 to 2:05 PM: quiet
    assert len(passes[6]) == 1 and passes[6][0].startswith("🔴 Zapp is not responding: last heartbeat 26 min ago.")
    assert passes[6][0].endswith("to check it.") and passes[7:] == [[]] * 5


def test_without_a_schedule_file_messages_are_those_of_3_3_0_after_the_quiet_time(tmp_path):
    f = Fleet(tmp_path / "AI Agent", schedule=None)
    f.key_beat(L(9, 29))
    watch = FleetWatch()
    assert heartbeat_news(watch, f, L(14)) == []
    news = [m for m in run(watch, f, L(14, 1), L(14, 10)) if "Key" in m]
    assert news == ["🔴 Key is not responding: last heartbeat 4 h ago. I only watch; open the Key app (or its window) "
                    "to check it."]


# ------------------------------------------------------------------ cards, !fleet, doctor, !status, the meeting room
def test_cards_off_starting_missed(world):
    root = world.root
    starting = telemetry.card(world.agents(L(9, 2))["Key"], root, now=L(9, 2))
    assert starting["tone"] == telemetry.MUTED and starting["alerts"] == [] and starting["state"] == "starting"
    assert starting["headline"].startswith("Starting (window 9:00 to 9:30 AM)")
    missed = telemetry.card(world.agents(L(9, 40))["Key"], root, now=L(9, 40))
    assert missed["tone"] == "bad" and missed["alerts"][0].startswith("Missed its 9:00 AM to 9:30 AM window")
    world.key_beat(L(9, 29))
    off = telemetry.card(world.agents(L(14))["Key"], root, now=L(14))
    assert off["tone"] == telemetry.MUTED and off["alerts"] == [] and off["state"] == "off"
    assert off["headline"].startswith(f"Off by schedule until 9:00 PM ({KEY_PLAN})")
    assert off["schedule"] == f"Off by schedule until 9:00 PM ({KEY_PLAN})"
    text = telemetry.discord_summary([off])
    assert "⚪ **Key 2.2.1** - off" in text and "Off by schedule until 9:00 PM" in text


def test_smiths_card_at_2_pm_with_a_4_hour_old_desk_shows_no_alert(world):
    smith = world.root / "Smith"
    (smith / "Smith_v1.1.2").mkdir(parents=True)
    (smith / "CURRENT").write_text("Smith_v1.1.2", encoding="utf-8")
    beat(smith / "health.json", L(13, 59), "1.1.2")
    desks = world.root / "fleet" / "partners"
    desks.mkdir(parents=True)
    (desks / "desk_Smith.json").write_text(json.dumps({"agent": "Smith", "time": L(10).timestamp(),
                                                       "desk": {"version": "1.1.2"}}), encoding="utf-8")
    card = telemetry.card(world.agents(L(14))["Smith"], world.root, now=L(14))
    assert card["alerts"] == [] and card["tone"] == "good"


def test_desk_limit_rule():
    off = fleet.AgentLive(name="X", home=Path("."), code=Path("."), state="off")
    assert telemetry.desk_limit(off, 600) is None
    every = fleet.AgentLive(name="X", home=Path("."), code=Path("."), state="running", limit_s=1800,
                            plan=SimpleNamespace(kind="every"))
    assert telemetry.desk_limit(every, 600) == 1800 and telemetry.desk_limit(every, 7200) == 7200
    always = fleet.AgentLive(name="X", home=Path("."), code=Path("."), state="running")
    assert telemetry.desk_limit(always, 600) == 600


def test_fleet_command_notes_a_broken_schedule_file(tmp_path):
    f = Fleet(tmp_path / "AI Agent", schedule='[Key]\nevery_minutes = "ten"\n')
    ctx = commands.Context(settings=SimpleNamespace(base_dir=f.home, agents_toml=f.home / "config" / "agents.toml"),
                           registry=None, store=None, state=None, limits=None, clock=lambda: L(14))
    text = commands._cmd_fleet(ctx, "")
    assert "note: Schedule file " in text and "[Key]" in text


def test_status_words_and_the_meeting_desk_name_the_schedule(world):
    world.key_beat(L(9, 29))
    ctx = commands.Context(settings=SimpleNamespace(base_dir=world.home, agents_toml=world.home / "config" / "agents.toml"),
                           registry=None, store=None, state=None, limits=None, clock=lambda: L(14))
    words = commands._schedule_words(ctx)
    assert words["key"] == f"Off by schedule until 9:00 PM ({KEY_PLAN})" and "zapp" not in words
    assert words["morpheus"].startswith("Starts every 10 minutes")
    desk_ctx = SimpleNamespace(settings=ctx.settings, now=lambda: L(14), ledger=None, limits=None, store=None)
    health = meeting.desk(desk_ctx, None)["fleet_health"]
    for entry in health.values():
        entry.pop("on_this_version_since", None)     # 3.4.1: the day its CURRENT file was written
    assert health["Key"] == {"state": "off", "version": "2.2.1", "schedule": f"Off by schedule until 9:00 PM ({KEY_PLAN})"}
    assert health["Zapp"] == {"state": "running", "version": "6.1.0"}


def _doctor_home(tmp_path: Path, monkeypatch, schedule: str | None) -> Path:
    root = tmp_path / "AI Agent"
    home = root / "Claudia"
    (home / "config").mkdir(parents=True)
    key = root / "Key"
    key.mkdir()
    (key / "start_key.bat").write_text("@echo off\r\n", encoding="utf-8")
    (home / "config" / "agents.toml").write_text(
        f'[agents.Key]\nfolder = "{key.as_posix()}"\nstart_command = "{(key / "start_key.bat").as_posix()}"\n'
        'channel_id = 111111111111111111\nbot_user_id = 222222222222222222\n', encoding="utf-8")
    if schedule is not None:
        (root / "_schedules").mkdir()
        (root / "_schedules" / "agent_schedule.toml").write_text(schedule, encoding="utf-8")
    beat(key / "health.json", L(9, 29), "2.2.1")
    monkeypatch.setenv("CLAUDIA_HOME", str(home))
    monkeypatch.setenv("CLAUDIA_BUILDER_DIR", str(tmp_path / "NoBuilder"))
    return root


def test_doctor_says_key_is_off_by_schedule_as_information(tmp_path, monkeypatch):
    from claudia.doctor import run_doctor
    root = _doctor_home(tmp_path, monkeypatch, SCHEDULE)
    lines = run_doctor(None, task_check=lambda: True, now=L(14))
    assert f"Key: off by schedule until 9:00 PM ({KEY_PLAN}); last heartbeat 4 h ago (not a problem)." in lines
    assert not any(line.startswith("Key: last heartbeat is") for line in lines)
    assert not any("Schedule file" in line for line in lines)
    assert root.is_dir()


def test_doctor_without_a_schedule_reports_the_old_heartbeat_and_names_a_broken_file(tmp_path, monkeypatch):
    from claudia.doctor import run_doctor
    _doctor_home(tmp_path, monkeypatch, None)
    lines = run_doctor(None, task_check=lambda: True, now=L(14))
    assert any(line.startswith("Key: last heartbeat is 271 minutes old") for line in lines)
    root = _doctor_home(tmp_path / "b", monkeypatch, '[Key]\non = ["nine"]\n')
    lines = run_doctor(None, task_check=lambda: True, now=L(14))
    path = str(root / "_schedules" / "agent_schedule.toml")
    assert any(line.startswith(f"Schedule file {path}: [Key]") for line in lines)
    assert any(line.startswith("Key: last heartbeat is 271 minutes old") for line in lines)


def test_doctor_reports_a_missed_window_as_a_problem(tmp_path, monkeypatch):
    from claudia.doctor import run_doctor
    root = _doctor_home(tmp_path, monkeypatch, SCHEDULE)
    beat(root / "Key" / "health.json", YESTERDAY_2129, "2.2.1")
    lines = run_doctor(None, task_check=lambda: True, now=L(14))
    assert "Key: missed its 9:00 AM to 9:30 AM window: no heartbeat since 9:29 PM yesterday. Windows starts it at " \
           "9:00 AM and 9:00 PM (task 'Key'). If the PC was off then, nothing is wrong." in lines
