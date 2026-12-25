"""4.76.0: what Claudia started with, beside what the files say now."""

import json
import os
from types import SimpleNamespace

import pytest

from claudia import inuse


@pytest.fixture
def home(tmp_path):
    (tmp_path / "logs").mkdir()
    (tmp_path / "health.json").write_text(json.dumps({"pid": 7}), encoding="utf-8")
    (tmp_path / ".env").write_text("DISCORD_BOT_TOKEN=pretend-secret-value\n", encoding="utf-8")
    return tmp_path


def _settings(**sections):
    return SimpleNamespace(extra=sections)


def test_only_known_names_are_written_and_nothing_of_the_env_file(home):
    inuse.write(home, _settings(limits={"job_cap_usd": 8.0, "note": "x"}, paths={"backups_dir": "C:/somewhere"}, evolve="broken"), pid=7)
    text = (home / "logs" / inuse.FILE).read_text(encoding="utf-8")
    assert json.loads(text)["toml"] == {"limits": {"job_cap_usd": 8.0}}
    assert "pretend-secret" not in text and "TOKEN" not in text and "somewhere" not in text
    assert inuse.read(home).toml == {"limits": {"job_cap_usd": 8.0}}


def test_the_note_of_another_claudia_and_a_damaged_one_are_not_used(home):
    inuse.write(home, _settings(limits={"job_cap_usd": 8.0}), pid=8)
    assert inuse.read(home) is None
    for bad in ("", "[]", "{", '{"pid": 7}', '{"pid": 7, "toml": [], "env": 0}', '{"pid": 7, "toml": {"limits": 3}, "env": 0}', '{"pid": 7, "toml": {}, "env": "x"}'):
        (home / "logs" / inuse.FILE).write_text(bad, encoding="utf-8")
        assert inuse.read(home) is None, bad
    (home / "logs" / inuse.FILE).unlink()
    assert inuse.read(home) is None


def test_a_change_of_the_env_file_is_seen(home):
    inuse.write(home, _settings(), pid=7)
    assert not inuse.env_changed(home, inuse.read(home))
    os.utime(home / ".env", ns=(1, 1))
    assert inuse.env_changed(home, inuse.read(home))


def test_a_folder_that_cannot_be_written_stops_nothing(home):
    (home / "logs" / inuse.FILE).mkdir()
    inuse.write(home, _settings(), pid=7)


def test_the_real_settings_carry_what_was_read(tmp_path):
    from claudia.config import load_settings
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "claudia.toml").write_text("[limits]\njob_cap_usd = 3.5\n", encoding="utf-8")
    inuse.write(tmp_path, load_settings(tmp_path), pid=1)
    assert json.loads((tmp_path / "logs" / inuse.FILE).read_text(encoding="utf-8"))["toml"]["limits"] == {"job_cap_usd": 3.5}
