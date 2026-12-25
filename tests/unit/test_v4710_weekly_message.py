"""4.71.0: the week in one message, by itself, when the owner chose a time."""

import time
from datetime import datetime, timedelta
from types import SimpleNamespace

import pytest

from claudia import commands, uptime, watch, week
from claudia_desktop.settings_files import FIELDS, SettingsFiles

SUNDAY = datetime(2026, 12, 20, 18, 0)                     # by the clock on the wall


def _home(tmp_path, when):
    home = tmp_path / "Claudia"
    (home / "config").mkdir(parents=True, exist_ok=True)
    (home / "config" / "claudia.toml").write_text(f'[schedule]\nweek_message = "{when}"\n')
    return home


def _due(home, wall):
    return week.due(home, wall.astimezone())


def test_when_it_is_due(tmp_path):
    home = _home(tmp_path, "6 18")
    assert _due(home, SUNDAY - timedelta(minutes=1)) == "" and _due(home, SUNDAY) == "week:2026-12-20"
    assert _due(home, SUNDAY + timedelta(hours=35)) == "week:2026-12-20", "the computer was off on Sunday"
    assert _due(home, SUNDAY + timedelta(hours=37)) == "" and _due(home, SUNDAY + timedelta(days=7)) == "week:2026-12-27"
    home = _home(tmp_path, "0 8")
    assert _due(home, SUNDAY) == "" and _due(home, datetime(2026, 12, 21, 8, 5)) == "week:2026-12-21"


@pytest.mark.parametrize("when", ["", "7 18", "6 99", "x", "6"])
def test_never_or_nonsense_is_never(tmp_path, when):
    home = _home(tmp_path, when)
    assert week.weekly(home) == "" and _due(home, SUNDAY) == ""
    (home / "config" / "claudia.toml").write_text("[schedule")
    assert week.weekly(home) == "" and week.weekly(tmp_path / "nowhere") == ""


@pytest.mark.skipif(not hasattr(time, "tzset"), reason="only where the time zone can be changed")
def test_the_week_summer_time_ends(tmp_path, monkeypatch):
    monkeypatch.setenv("TZ", "America/Los_Angeles")
    time.tzset()
    try:
        home = _home(tmp_path, "6 18")                       # the clocks went back on Sunday, November 1st
        assert _due(home, datetime(2026, 11, 1, 17, 59)) == "" and _due(home, datetime(2026, 11, 1, 18, 0)) == "week:2026-11-01"
        assert _due(home, datetime(2026, 11, 2, 7, 0)) == "week:2026-11-01"
    finally:
        monkeypatch.undo()
        time.tzset()


def test_it_goes_out_once_also_after_a_restart_and_again_when_it_failed(tmp_path, monkeypatch):
    home, said, tries = _home(tmp_path, "6 18"), [], []

    def page(ctx, args):
        tries.append(1)
        if len(tries) == 1:
            raise OSError("a log is locked")
        return "**The week**"
    monkeypatch.setattr(commands, "_cmd_week", page)
    now = SUNDAY.astimezone()

    def once():
        w = watch.FleetWatch()
        w.record = uptime.Recorder(home / "logs")
        w.record.note({"Key": "up"}, now)
        w._week(SimpleNamespace(), home, now, lambda text, key: said.append((text, key)))
    with pytest.raises(OSError):
        once()
    for _ in range(3):
        once()
    assert said == [("**The week**", "week:2026-12-20")] and len(tries) == 2


def test_the_setting_is_a_choice_that_can_be_saved_into_older_settings(tmp_path):
    home = tmp_path / "Claudia"
    (home / "config").mkdir(parents=True)
    source = (commands.Path(commands.__file__).parents[1] / "config" / "claudia.toml").read_text(encoding="utf-8")
    (home / "config" / "claudia.toml").write_text("\n".join(x for x in source.splitlines() if "week_message" not in x) + "\n", encoding="utf-8")
    f = SettingsFiles(home, tmp_path / "backups")
    assert f.values()["schedule.week_message"] == ""
    f.save({"schedule.week_message": "5 9"})
    assert week.weekly(home) == "5 9" and {v for v, _ in FIELDS["schedule.week_message"].choices} == {"", *week.TIMES}
