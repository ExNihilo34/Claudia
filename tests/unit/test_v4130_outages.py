"""4.13.0: what came before an outage."""

from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from claudia import outages, uptime
from claudia.uptime import DOWN, UP, Span

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
START = NOW - timedelta(days=7)


def _spans(*downs, minutes=30):
    out, at = [], START
    for d in sorted(downs):
        out += [Span(at, d, UP), Span(d, d + timedelta(minutes=minutes), DOWN)]
        at = d + timedelta(minutes=minutes)
    return [*out, Span(at, NOW, UP)]


def _log(folder, *rows):
    (folder / "logs").mkdir(parents=True, exist_ok=True)
    f = folder / "logs" / "key.log"
    f.write_text("".join(f"{t.astimezone():%Y-%m-%d %H:%M:%S},000 {line}\n" if t else line + "\n" for t, line in rows))
    os.utime(f, (NOW.timestamp(),) * 2)
    return [folder]


D1, D2, D3 = NOW - timedelta(days=5, hours=1), NOW - timedelta(days=3, hours=4), NOW - timedelta(days=1, hours=9)


def test_the_last_line_of_a_traceback_is_the_reason_and_keys_are_blanked(tmp_path):
    m = timedelta(minutes=1)
    where = _log(tmp_path, (D1 - 90 * m, "ERROR key.main: long ago"), (D1 - 5 * m, "INFO key.main: planning"), (D1 - 3 * m, "ERROR key.main: crashed"),
                 (None, "Traceback (most recent call last):"), (None, '  File "x.py", line 3, in plan'), (None, "KeyError: 'eggs'"),
                 (D1 - 2 * m, "INFO key.main: api_key=sk-ant-REDACTED"), (D1 + 9 * m, "ERROR key.main: after it"))
    o = outages.look("Key", {"Key": _spans(D1)}, where)[0]
    assert o.trouble == "KeyError: 'eggs'" and o.cause == "The last problem in its log: \"KeyError: 'eggs'\""
    assert not o.going and not any("long ago" in x or "after it" in x or "abcdefghij" in x for x in o.lines)


def test_an_outside_failure_is_called_one(tmp_path):
    o = outages.look("Key", {"Key": _spans(D1)}, _log(tmp_path, (D1 - timedelta(minutes=2), "WARNING key.shop: ReadTimeout from the store")))[0]
    assert o.outside and o.cause.startswith("Something outside failed just before")


def test_several_agents_at_once_point_to_the_pc(tmp_path):
    near = D1 + timedelta(minutes=2)
    spans = {"Key": _spans(D1), "NineS": _spans(near), "Zapp": _spans(near), "Meowth": _spans(D2)}
    o = outages.look("Key", spans, _log(tmp_path, (D1 - timedelta(minutes=2), "ERROR key.shop: broken")))[0]
    assert o.cause.startswith("NineS and Zapp went down at the same moment") and "PC" in o.cause


def test_a_new_version_is_the_first_suspect(tmp_path):
    def c(kind, when):
        return SimpleNamespace(agent="Key", kind=kind, version="2.4.0", when=when)
    where = _log(tmp_path, (D1 - timedelta(minutes=2), "INFO key: fine"))
    look = lambda *cs: outages.look("Key", {"Key": _spans(D1)}, where, cs)[0].cause  # noqa: E731
    assert look(c("deploy", D1 - timedelta(hours=3))).startswith("2.4.0 had been switched on less than a day before")
    assert "nothing wrong" in look(c("deploy", D1 + timedelta(hours=1)), c("deploy", D1 - timedelta(days=3)), c("release", D1 - timedelta(hours=3)))


def test_without_a_log_it_says_so(tmp_path):
    assert outages.look("Key", {"Key": _spans(D1)}, [tmp_path])[0].cause == "No log from those minutes was found."
    assert outages.look("Key", {"Key": _spans()}, [tmp_path]) == [] and outages.look("Nobody", {}, [tmp_path]) == []


def test_the_same_problem_with_other_numbers_is_the_same(tmp_path):
    m = timedelta(minutes=1)
    where = _log(tmp_path, (D1 - m, "ERROR key: store 'A' did not answer in 10 s"), (D2 - m, "ERROR key: store 'B' did not answer in 12.5 s"), (D3 - m, "ERROR key: disk"))
    found = outages.look("Key", {"Key": _spans(D1, D2, D3)}, where)
    assert [o.start for o in found] == [D3, D2, D1]
    assert outages.pattern(found).startswith("The same problem came before 2 of the 3 outages:")
    text = outages.fix_text(found)
    assert text.startswith("It went down 3 times in the last 7 days. The same problem") and text.endswith("keeps running when this happens.")


def test_the_same_time_of_day_is_noticed_also_around_midnight(tmp_path):
    base = datetime(2026, 12, 14, 0, 10).astimezone()
    downs = [base, base + timedelta(days=1, minutes=-25), base + timedelta(days=3, minutes=5)]
    found = outages.look("Key", {"Key": _spans(*downs)}, [tmp_path])
    assert "near 11:45 PM" in outages.pattern(found)
    assert outages.pattern(outages.look("Key", {"Key": _spans(D1, D2, D3)}, [tmp_path])) == ""


def test_discord_says_it_too(tmp_path):
    from claudia import commands, watch
    from claudia_desktop import demo
    home = demo.build(tmp_path / "fleet")
    ctx = demo.Engine(home).ctx
    said = commands.handle_command("!fleet nines", "1", ctx)
    assert "Last outage:" in said and "still down. The same problem came before all 3 outages" in said
    ctx.say = lambda *_a, **_k: None
    w, now = watch.FleetWatch(), datetime.now(timezone.utc)
    w.tick(ctx, now)
    for i in range(1, 9):
        out = w.tick(ctx, now + timedelta(minutes=i))
        if any("NineS" in x for x in out):
            break
    red = next(x for x in out if "NineS" in x)
    assert "The last problem in its log: nines.main: map server did not answer in 10 s" in red


def test_an_unreadable_log_never_breaks_it(tmp_path, monkeypatch):
    monkeypatch.setattr(outages, "log_files", lambda *_a: (_ for _ in ()).throw(OSError("no")))
    assert outages.look("Key", {"Key": _spans(D1)}, [tmp_path])[0].cause == "No log from those minutes was found."
    assert uptime.words(_spans(D1))
