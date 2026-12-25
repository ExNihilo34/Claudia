"""4.28.0: a log is read once and then only what was added, and says exactly what reading all of it says."""
from __future__ import annotations

import os
import random
from datetime import datetime, timedelta, timezone

import pytest

from claudia import logbook, outages, problems, safety

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def fresh():
    logbook._books.clear()


def lines(rnd, t, n):
    out = []
    for _ in range(n):
        t += timedelta(minutes=rnd.randrange(1, 50))
        at = t.astimezone().strftime("%Y-%m-%d %H:%M:%S")
        k = rnd.randrange(9)
        if k < 4:
            out.append(f"{at} INFO main: fine {k}")
        elif k == 4:
            out.append(f"{at},123 WARNING net: slow answer after {rnd.randrange(99)} s")
        elif k == 5:
            out += [f"{at} ERROR main: could not save '{rnd.randrange(9)}' (attempt {k})", "Traceback (most recent call last):", '  File "x.py", line 3, in y', f"ValueError: bad number {rnd.randrange(9)}"]
        elif k == 6:
            out += [f"{at} INFO main: a note", "KeyError: belongs to nothing", ""]
        elif k == 7:
            out.append("a line without a time")
        else:
            out.append(f"2026-99-99 10:00:00 ERROR no such day {at}")
    return out, t


def whole(f):
    """The way it was: everything, every time."""
    return problems.events(outages._read([f.parent], NOW - timedelta(days=14)))


@pytest.mark.parametrize("seed", range(12))
def test_the_same_as_reading_everything(tmp_path, seed):
    rnd, f = random.Random(seed), tmp_path / "a.log"
    t, text = NOW - timedelta(days=16), ""
    since = NOW - timedelta(days=14)
    for step in range(25):
        if rnd.random() < .1:
            text = ""                                                       # rotated
        new, t = lines(rnd, t, rnd.randrange(1, 30))
        text += "\n".join(new) + ("\n" if rnd.random() < .8 else "")
        f.write_bytes(text.encode())
        os.utime(f, (NOW.timestamp(), NOW.timestamp()))
        got = [e for e in logbook.read(f).events if e[0] >= since]
        want = whole(f)
        assert got == want, step
        if not text.endswith("\n"):
            text += "\n"


def test_only_what_was_added_is_read(tmp_path, monkeypatch):
    f = tmp_path / "a.log"
    f.write_text("2026-12-24 10:00:00 INFO x\n" * 1000)
    logbook.read(f)
    seen = []
    real = logbook.Book.add
    monkeypatch.setattr(logbook.Book, "add", lambda self, text: (seen.append(len(text)), real(self, text))[1])
    logbook.read(f)
    assert seen == []
    with open(f, "a") as fh:
        fh.write("2026-12-24 10:01:00 ERROR y\n")
    assert len(logbook.read(f).events) == 1 and seen == [28 + (os.linesep == "\r\n")]


def test_gone_cut_and_strange_logs(tmp_path):
    f = tmp_path / "a.log"
    assert logbook.read(f).events == [] and logbook.read(tmp_path).events == []
    f.write_bytes(b"2026-12-24 10:00:00 ERROR one\n" + bytes(range(256)) + b"\n")
    assert len(logbook.read(f).events) == 1
    f.write_bytes(b"2026-12-24 10:00:00 ERROR one")
    assert len(logbook.read(f).events) == 1
    f.write_bytes(b"")
    assert logbook.read(f).events == [] and logbook.read(f).newest() is None


def test_a_key_that_enters_the_environment_is_hidden_at_once(monkeypatch):
    monkeypatch.delenv("SOME_API_KEY", raising=False)
    assert "plainwords123456" in safety.redact("x plainwords123456")
    monkeypatch.setenv("SOME_API_KEY", "plainwords123456")
    assert "plainwords" not in safety.redact("x plainwords123456")
    monkeypatch.setenv("SOME_API_KEY", "otherwords123456")
    assert "otherwords" not in safety.redact("x otherwords123456") and "plainwords123456" in safety.redact("x plainwords123456")


def test_any_moment_of_a_long_log_is_found(tmp_path):
    f, t0 = tmp_path / "a.log", NOW - timedelta(days=3)
    rnd = random.Random(5)
    times, out = [], []
    for i in range(20_000):
        t = t0 + timedelta(seconds=13 * i)
        times.append(t)
        out.append(f"{t.astimezone():%Y-%m-%d %H:%M:%S} INFO line {i}")
        out += ["  no time here"] * (rnd.random() < .2) * rnd.randrange(1, 9)
    f.write_text("\n".join(out) + "\n")
    for _ in range(60):
        i = rnd.randrange(20_000)
        got = logbook.lines_from(f, times[i], limit=50)
        assert got[min(6, len(got) - 1)].endswith(f"line {i}") or i < 6 and got[-50].endswith(f"line {i}"), i
        assert len(got) <= 56
    assert logbook.offset_at(f, t0 - timedelta(days=1)) == 0 and logbook.offset_at(f, NOW + timedelta(days=9)) == f.stat().st_size
    assert logbook.lines_from(tmp_path / "none.log", NOW) == []
