"""4.10.0: a reading taken while somebody else's server was down does not judge a change."""
import math
import random
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from claudia import measure, outside

NOW = datetime(2026, 12, 20, 12, tzinfo=timezone.utc)
DAY = timedelta(days=1)


def rows(start, values, step=timedelta(hours=4)):
    return [(start + step * i, float(v)) for i, v in enumerate(values)]


def test_only_minutes_around_a_failure_are_left_out():
    m = [NOW]
    at = lambda **k: (NOW + timedelta(**k), 1.0)            # noqa: E731
    kept, out = outside.split([at(minutes=-1), at(seconds=-20), at(minutes=0), at(minutes=5), at(minutes=6)], m)
    assert [r[0] for r in out] == [at(seconds=-20)[0], NOW, at(minutes=5)[0]] and len(kept) == 2


def test_a_short_outage_is_left_out_and_said():
    before, after = rows(NOW - 7 * DAY, [5] * 42), rows(NOW, [5] * 42)
    got = outside.fair(before, after, [after[3][0], after[4][0]])
    assert len(got["after"]) == 40 and len(got["left_after"]) == 2 and "2 readings were left out (0 before, 2 after)" in got["note"]
    out = measure.judge({**got, "lower_better": True, "min_samples": 5})
    assert out["left_out"] == 2 and out["reason"].endswith("in those minutes.")


def test_a_change_that_causes_the_failures_is_not_excused():
    before, after = rows(NOW - 7 * DAY, [5] * 42), rows(NOW, [5] * 42)
    got = outside.fair(before, after, [after[i][0] for i in range(0, 42, 6)])
    assert len(got["after"]) == 42 and "may be the cause" in got["note"]
    got = outside.fair(before, after, [before[i][0] for i in range(0, 42, 6)])
    assert len(got["before"]) == 42 and "may have cured" in got["note"]
    got = outside.fair(before, after, [r[0] for r in after[:12] + before[:20]])
    assert len(got["after"]) == 42 and "too many" in got["note"]


@pytest.mark.parametrize("line, hit", [
    ("2026-12-20 04:00:00,123 WARNING ReadTimeout from tiles", True), ("[2026-12-20T12:00:00Z] HTTP 503", True), ("2026-12-20T12:00:00+00:00 getaddrinfo failed", True),
    ("2026-12-20 12:00:00 INFO reply sent in 503 ms", False), ("2026-12-20 12:00:00 ERROR KeyError: 'x'", False), ("ReadTimeout with no time", False)])
def test_what_counts_as_an_outside_failure(tmp_path, line, hit):
    (tmp_path / "logs").mkdir()
    (tmp_path / "logs" / "a.log").write_text(line + "\n", encoding="utf-8")
    assert bool(outside.failures([tmp_path], NOW - 3 * DAY, NOW + 3 * DAY)) is hit


def test_a_source_can_name_its_own_pattern_or_switch_it_off(tmp_path):
    (tmp_path / "a.log").write_text("2026-12-20T12:00:00Z the kettle is off\n", encoding="utf-8")
    entry = SimpleNamespace(name="A", folder=str(tmp_path), current_folder=lambda: 1 / 0)
    before, after = rows(NOW - 7 * DAY, [5] * 42), rows(NOW, [5] * 42)
    left = lambda want: len(outside.for_source(entry, {"outside": want}, before, after, NOW - 7 * DAY, NOW + 7 * DAY)["left_after"])  # noqa: E731
    assert (left("kettle"), left(False), left(True), left("(bad")) == (1, 0, 0, 0)


def test_an_outage_no_longer_blames_a_change_and_a_bad_change_is_still_caught():
    rnd = random.Random(4)

    def week(start, typical):
        return [(start + timedelta(minutes=rnd.randrange(10080)), typical * math.exp(rnd.gauss(0, .35))) for _ in range(70)]
    wrong = {"old": 0, "new": 0}
    for _ in range(150):                                    # the change does nothing, but a server is down for 20 hours on two days
        before, after = week(NOW - 7 * DAY, 5), week(NOW, 5)
        down = [(NOW + timedelta(days=d, hours=h), 0) for d, h in ((1, 2), (4, 3))]
        slow = [(t, v * 4 if any(s <= t <= s + timedelta(hours=20) for s, _ in down) else v) for t, v in after]
        moments = [t - timedelta(minutes=1) for (t, v), (_, w) in zip(slow, after) if v != w]
        args = {"lower_better": True, "min_samples": 5}
        wrong["old"] += measure.compare(before, slow, **args)["worse"]
        wrong["new"] += measure.judge({**outside.fair(before, slow, sorted(moments)), **args})["worse"]

    assert wrong["new"] <= 12 and wrong["old"] >= 3 * max(1, wrong["new"]), wrong
    caught = 0
    for _ in range(100):                                    # the change makes the agent wait for a server far too often, all week
        before, after = week(NOW - 7 * DAY, 5), [(t, v * 3 if rnd.random() < .5 else v) for t, v in week(NOW, 5)]
        moments = sorted(t for t, v in after if v > 12)
        caught += measure.judge({**outside.fair(before, after, moments), "lower_better": True, "min_samples": 5})["worse"]
    assert caught >= 90, caught
