"""4.65.0: a habit is told without being asked, once, with where to look."""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from claudia import month, uptime, watch

NOW = datetime(2026, 12, 25, 20, 0, tzinfo=timezone.utc)
AT = [3.0, 9.0, 12.0, 18.0]                    # days ago, to the hour: the same time of day


def record(logs, downs, versions=()):
    """downs: {agent: [days ago]}, versions: [(agent, days ago, version)]"""
    logs.mkdir(parents=True, exist_ok=True)
    say = lambda back, **k: {"ts": (NOW - timedelta(days=back)).isoformat(), **k}  # noqa: E731
    rows = [say(29, watch="on", last=None)]
    for agent, when in downs.items():
        rows.append(say(29, agent=agent, **{"is": "up"}))
        for back in when:
            rows += [say(back, agent=agent, **{"is": "down"}), say(back - 0.02, agent=agent, **{"is": "up"})]
    rows += [say(back, agent=a, version=v) for a, back, v in versions]
    rows.sort(key=lambda r: r["ts"])
    (logs / uptime.FILE).write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    (logs / uptime.ALIVE).write_text(json.dumps({"ts": NOW.isoformat()}), encoding="utf-8")


def agents(*names):
    return [SimpleNamespace(name=n, state="running", moved=None) for n in names]


def test_agents_that_fall_over_together_point_at_the_computer(tmp_path):
    record(tmp_path, {"NineS": AT, "Zapp": [x - 0.003 for x in AT], "Key": [1.3]})
    got = month.habits(month.look(agents("NineS", "Zapp", "Key"), tmp_path, NOW))
    assert set(got) == {"NineS", "Zapp"} and got["NineS"].key.startswith("hour:")
    assert got["NineS"].hint.startswith("Zapp went down with it, so look at the computer") and got["Zapp"].hint.startswith("NineS went down")


def test_an_agent_that_starts_at_that_hour_is_named(tmp_path):
    record(tmp_path, {"NineS": AT, "Key": []})
    here = (NOW - timedelta(days=3)).astimezone()
    plan = SimpleNamespace(kind="window", days=None, windows=[(here.hour * 60 + here.minute + 5, 30)], runs_at=[])
    schedule = SimpleNamespace(plan_for=lambda name: plan if name == "Key" else None)
    n = month.habits(month.look(agents("NineS", "Key"), tmp_path, NOW, schedule))["NineS"]
    assert n.hint.startswith("Key starts at ") and n.hint.endswith(", and may be in its way.")
    alone = month.habits(month.look(agents("NineS", "Key"), tmp_path, NOW, None))["NineS"]
    assert alone.hint == "Look at what else runs on the computer then." and alone.words().startswith("Goes down at the same time of day: all of its 4 times")


def test_only_the_two_that_nothing_else_says_are_told(tmp_path):
    record(tmp_path, {"NineS": [1.1, 4.4, 6.8, 17.2]})
    m = month.look(agents("NineS"), tmp_path, NOW)
    assert m.notes and month.habits(m) == {}


class Ctx:
    def __init__(self, root):
        self.settings, self.guard, self.said = SimpleNamespace(base_dir=root / "Claudia", agents_toml=None, backups_dir=None), None, []

    def say(self, text, key=None):
        self.said.append(text)


def told(ctx, w, now=NOW):
    out = []
    w._habits(agents("NineS"), ctx.settings.base_dir, now, lambda text, key: out.append(text))
    return out


def test_it_is_told_once_also_after_a_restart(tmp_path):
    ctx, logs = Ctx(tmp_path), tmp_path / "Claudia" / "logs"
    record(logs, {"NineS": AT})

    def fresh():
        w = watch.FleetWatch()
        w.record = uptime.Recorder(logs)
        w.record.note({"NineS": "up"}, NOW)
        return w
    w = fresh()
    (text,) = told(ctx, w)
    assert text.startswith("🟡 NineS goes down at the same time of day: all of its 4 times began between ") and text.endswith("!month shows the days.")
    assert told(ctx, w, NOW + timedelta(hours=7)) == [] and told(ctx, fresh()) == []


@pytest.mark.parametrize("known", [False, True])
def test_a_version_that_was_already_spoken_of_is_not_told_again(tmp_path, known):
    ctx, logs = Ctx(tmp_path), tmp_path / "Claudia" / "logs"
    record(logs, {"NineS": [1.1, 4.4, 6.8]}, [("NineS", 29, "2.9.0"), ("NineS", 8, "2.10.0")])
    w = watch.FleetWatch()
    w.record = uptime.Recorder(logs)
    w.record.note({"NineS": "up"}, NOW)
    if known:
        w.record.tell("NineS", "2.10.0", NOW)
    got = told(ctx, w)
    assert got == [] if known else "was never down before 2.10.0, and 3 times since it was switched on. !month" in got[0]
