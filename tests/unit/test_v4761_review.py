"""4.76.1: what the last read-through found."""

import json
from pathlib import Path

from claudia import inbox
from claudia.safety import FileGuard


def test_she_does_not_remember_every_file_she_ever_wrote(tmp_path):
    guard = FileGuard(tmp_path, tmp_path / "backups")
    for n in range(1000):
        guard.write_text(tmp_path / "logs" / f"{n % 7}.txt", "x")
    assert len(guard.touched) <= 200
    assert guard.touched[-1].name == f"{999 % 7}.txt"


def test_the_owner_is_the_owner_whatever_the_record_calls_them(tmp_path, monkeypatch):
    monkeypatch.setattr(inbox, "OWNER", "sam")
    inbox.record(tmp_path, "owner", "!fleet", via="app")
    inbox.record(tmp_path, "claudia", "All five agents run.", via="app")
    with inbox.said_path(tmp_path).open("a", encoding="utf-8") as fh:
        fh.write('{"who": "sam"}\n[]\nnot json\n')
    written = json.loads(inbox.said_path(tmp_path).read_text(encoding="utf-8").splitlines()[0])
    assert written["who"] == "sam"
    assert [r["who"] for r in inbox.said(tmp_path)] == ["sam", "claudia"]           # what the older app in Fleet Apps reads
    assert [r["who"] for r in inbox.lately(tmp_path)] == ["owner", "claudia"] == [r["who"] for r in inbox.everything(tmp_path)]
    assert inbox.search(tmp_path, "fleet")[1] == 1


def test_a_shell_file_with_an_impossible_name_does_not_empty_the_workshop(tmp_path):
    from claudia import workshop
    home, code = tmp_path / "Scout", tmp_path / "Scout" / "Scout_v0.1.0"
    code.mkdir(parents=True)
    (code / "status.json").write_text("{}", encoding="utf-8")
    assert workshop.inside(home, code, "9" * 400) is None and workshop.inside(home, code, "bad\0name") is None
    assert workshop.inside(home, code, "status.json") == code / "status.json"
    assert workshop.inside(home, code, "later.json") == home / "later.json"


def test_a_damaged_note_of_what_is_in_use_keeps_only_plain_values(tmp_path):
    from claudia import inuse
    (tmp_path / "logs").mkdir()
    (tmp_path / "health.json").write_text('{"pid": 7}', encoding="utf-8")
    (tmp_path / "logs" / inuse.FILE).write_text('{"pid": 7, "env": 0, "toml": {"limits": {"job_cap_usd": {"a": 1}, "monthly_model_cap_usd": [2], "weekly_evolve_budget_usd": 9}}}', encoding="utf-8")
    assert inuse.read(tmp_path).toml == {"limits": {"weekly_evolve_budget_usd": 9}}


def test_settings_with_windows_line_ends_can_be_saved(tmp_path, monkeypatch):
    """On Windows every save failed: the trial copy got a second carriage return on each line."""
    import io
    import tomllib

    from claudia_desktop import settings_files as sf
    real = io.open
    monkeypatch.setattr(io, "open", lambda f, mode="r", buffering=-1, encoding=None, errors=None, newline=None, *a, **k:
                        real(f, mode, buffering, encoding, errors, "\r\n" if newline is None and "b" not in mode and set(mode) & set("wa") else newline, *a, **k))
    home = tmp_path / "Claudia"
    (home / "config").mkdir(parents=True)
    (home / "config" / "claudia.toml").write_bytes(b"# mine\r\n[limits]\r\njob_cap_usd = 8.0\r\n")
    sf.SettingsFiles(home, tmp_path / "backups").save({"limits.job_cap_usd": 5.0})
    now = (home / "config" / "claudia.toml").read_bytes()
    assert now == b"# mine\r\n[limits]\r\njob_cap_usd = 5.0\r\n" and tomllib.loads(now.decode())


def test_the_demo_never_uses_the_real_folders_that_the_settings_name(tmp_path, monkeypatch):
    """The demo copies the settings beside the code. With a backups folder named there, its backups went between the real ones."""
    import shutil

    from claudia import config
    from claudia_desktop import demo
    mine, real = tmp_path / "mine", tmp_path / "real"
    shutil.copytree(demo.PACKAGE_ROOT / "config", mine / "config")
    for name, old, new in (("claudia.toml", "\n[paths]", f"\n[paths]\nbackups_dir = '{real / 'backups'}'\ntriumvirate_runs_dir = '{real / 'runs'}'"),
                           ("triumvirate.toml", 'memory_dir = "memory"', f"memory_dir = '{real / 'memory'}'")):
        text = (mine / "config" / name).read_text(encoding="utf-8")
        assert old in text
        (mine / "config" / name).write_text(text.replace(old, new, 1), encoding="utf-8")
    monkeypatch.setattr(demo, "PACKAGE_ROOT", mine)
    home = demo.build(tmp_path / "demo")
    assert str(real) not in "".join(p.read_text(encoding="utf-8") for p in (home / "config").glob("*.toml"))
    settings = config.load_settings(home)
    assert (tmp_path / "demo") in Path(settings.backups_dir).parents and not real.exists()


def test_a_start_file_runs_in_a_window_of_its_own(tmp_path):
    """`start Claudia "..."` looked for a program named Claudia on Windows, so "Start Claudia" did nothing."""
    import os
    import subprocess
    import time

    from claudia import one
    home = tmp_path / "AI Agent & more (new)"
    home.mkdir()
    bat = home / "start it.bat"
    bat.write_text("@echo off\necho %MARK%> ran.txt\n", encoding="utf-8")
    seen = []
    one.own_window(bat, {"MARK": "x"}, popen=lambda *a, **k: seen.append((a, k)))
    (command,), how = seen[0]
    assert command == r'cmd /s /c "".\start it.bat""' and how["cwd"] == str(home) and how["env"] == {"MARK": "x"}
    if os.name == "nt":                                              # and for real, without showing the window
        one.own_window(bat, {**os.environ, "MARK": "x"}, popen=lambda c, **k: subprocess.Popen(c, **{**k, "creationflags": subprocess.CREATE_NO_WINDOW}))
        end = time.monotonic() + 20
        while time.monotonic() < end and not (home / "ran.txt").exists():
            time.sleep(0.1)
        assert (home / "ran.txt").exists()


def test_nothing_is_started_with_a_title_that_windows_takes_for_a_program():
    root = Path(inbox.__file__).resolve().parents[1]
    files = [p for d in ("claudia", "claudia_desktop", "triumvirate") for p in (root / d).rglob("*.py")]
    assert len(files) > 60
    assert [p.name for p in files if '"/c", "start"' in p.read_text(encoding="utf-8")] == []


def test_a_pretend_heartbeat_waits_for_a_reader(tmp_path, monkeypatch):
    """Windows refuses to replace a file that the window has open at that moment."""
    import os

    from claudia_desktop import demo
    real, refused = os.replace, []

    def held(a, b):
        if len(refused) < 3:
            refused.append(b)
            raise PermissionError(13, "Access denied")
        real(a, b)
    monkeypatch.setattr(os, "replace", held)
    demo.beat(tmp_path / "health.json", "1.0.0", 0.0)
    assert len(refused) == 3 and json.loads((tmp_path / "health.json").read_text(encoding="utf-8"))["version"] == "1.0.0"
