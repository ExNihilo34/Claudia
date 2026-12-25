"""4.53.0: is this computer ready for her? Every line in plain words, and nothing is changed by looking."""

import os
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import pytest

from claudia import computer, one, phone

CODE = Path(__file__).resolve().parents[2]


def test_what_is_missing_or_too_old_is_named(tmp_path):
    (tmp_path / "r.txt").write_text("# parts\ndiscord.py>=2.3\nopenai>=1.30\nanthropic>=0.30\n\npytest>=8.0\n", encoding="utf-8")

    def version(name):
        if name == "openai":
            raise metadata.PackageNotFoundError(name)
        assert name != "pytest"                                   # only the tests need it
        return {"discord.py": "2.10.1", "anthropic": "0.9"}[name]
    tone, words = computer.parts(tmp_path, tmp_path / "r.txt", version)
    assert tone == computer.BAD and words == "Missing: openai; Too old: anthropic 0.9 (needs 0.30). Run setup_and_test.bat once."
    assert computer.parts(tmp_path, tmp_path / "r.txt", lambda n: "99.1") == (computer.GOOD, "All 3 of them are here.")


def test_writing_leaves_nothing_behind_and_says_when_it_cannot(tmp_path, monkeypatch):
    assert computer.folder(tmp_path)[0] == computer.GOOD and list(tmp_path.iterdir()) == []
    assert "cannot write" in computer.folder(tmp_path / "gone")[1]
    monkeypatch.setattr(computer, "SLOW_MS", -1.0)
    assert computer.folder(tmp_path)[0] == computer.WARN


def test_one_of_her(tmp_path):
    assert computer.one_of_her(tmp_path) == (computer.OFF, "She is not running now.")
    held = one.hold(tmp_path, "4.53.0", 0)
    try:
        tone, words = computer.one_of_her(tmp_path)
        assert tone == computer.GOOD and "started 0 s ago" in words and str(os.getpid()) in words
    finally:
        held.close()
    assert computer.one_of_her(tmp_path)[0] == computer.OFF


def test_tailscale_matters_only_when_the_iphone_is_on(tmp_path, monkeypatch):
    monkeypatch.setattr(phone, "tailscale_address", lambda: None)
    assert computer.tailscale(tmp_path)[0] == computer.OFF
    phone.switch(tmp_path, True)
    assert computer.tailscale(tmp_path)[0] == computer.BAD
    monkeypatch.setattr(phone, "tailscale_address", lambda: "100.64.0.7")
    assert computer.tailscale(tmp_path) == (computer.GOOD, "Running. This computer is 100.64.0.7 there.")


def test_a_check_that_breaks_does_not_hide_the_others(tmp_path):
    def broken(_home):
        raise RuntimeError("no such thing")
    rows = computer.look(tmp_path, [("First", broken), ("Second", lambda h: (computer.GOOD, "Fine."))])
    assert [r.tone for r in rows] == ["warn", "good"] and "RuntimeError: no such thing" in rows[0].words
    assert computer.verdict(rows) == (computer.WARN, "She works. 1 thing could be better.")
    assert computer.verdict(rows[1:])[0] == computer.GOOD and computer.verdict([computer.Finding("a", computer.BAD, "x")] * 2)[1] == "2 things must be repaired."
    assert computer.text(rows).splitlines()[1] == "ok    Second  Fine."


@pytest.mark.parametrize("name,check", computer.CHECKS)
def test_every_check_answers_in_a_sentence(tmp_path, name, check):
    tone, words = check(tmp_path)
    assert tone in (computer.GOOD, computer.WARN, computer.BAD, computer.OFF) and words.endswith(".") and "\n" not in words


def test_from_the_command_line(tmp_path):
    got = subprocess.run([sys.executable, "-m", "claudia", "computer"], cwd=CODE, env={**os.environ, "CLAUDIA_HOME": str(tmp_path), "PYTHONUTF8": "1"}, capture_output=True, text=True, timeout=60)
    assert "Python" in got.stdout and got.returncode in (0, 1) and "Traceback" not in got.stderr
