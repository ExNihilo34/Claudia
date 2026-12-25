"""4.24.0: damaged settings are named, and the last copy that works can be put back from the Settings page."""
from __future__ import annotations

import pytest

from claudia_desktop.pages import settings as page
from claudia_desktop.pages.tools import health
from claudia_desktop.settings_files import SettingsError, SettingsFiles

from .conftest import settle


@pytest.mark.parametrize("raw,words", [(b"", "empty"), (bytes(range(128, 256)), "not text"), (b"[limits\nx=", "mistake"), (b"\0" * 300, "mistake")])
def test_put_back_from_the_page(window, home, monkeypatch, raw, words):
    pg = window.go("settings") or window.pages["settings"]
    assert pg.files.save({"limits.job_cap_usd": 7.0}) and pg.files.save({"limits.job_cap_usd": 3.0})
    pg.load()
    settle()
    assert pg.older.isHidden() and pg.problem.isHidden()
    pg.files.toml.write_bytes(raw)
    pg.load()
    settle()
    assert words in pg.problem.text.text() and not pg.older.isHidden()
    assert "One build $7.00" in pg.older.text.text()                  # the copy from before the last change, said openly
    asked = []
    monkeypatch.setattr(page, "confirm", lambda *a, **k: asked.append(a) or False)
    pg._put_back()
    assert pg.files.toml.read_bytes() == raw and "One build" in asked[0][2] and "Check that again" in asked[0][2]
    monkeypatch.setattr(page, "confirm", lambda *a, **k: True)
    pg._put_back()
    settle()
    assert pg.files.values()["limits.job_cap_usd"] == 7.0 and pg.problem.isHidden() and pg.older.isHidden()
    kept = list(pg.files.toml.parent.glob("claudia.toml.damaged-*"))
    assert len(kept) == 1 and kept[0].read_bytes() == raw
    assert pg.inputs["limits.job_cap_usd"].isEnabled()


def test_a_copy_that_does_not_work_is_passed_over(home, tmp_path):
    f = SettingsFiles(home, tmp_path / "b")
    assert f.last_good() is None
    f.save({"limits.job_cap_usd": 5.0})
    good = f.last_good()
    bad = good.path.with_name("claudia_settings_2099-01-01_000000.zip")
    bad.write_bytes(b"not a zip")
    assert f.last_good().path == good.path


def test_nothing_is_lost_when_it_cannot_be_written(home, tmp_path, monkeypatch):
    f = SettingsFiles(home, tmp_path / "b")
    f.save({"limits.job_cap_usd": 5.0})
    good = f.last_good()
    f.toml.write_bytes(b"\0\0")
    monkeypatch.setattr("claudia_desktop.settings_files._write", lambda *a: (_ for _ in ()).throw(PermissionError()))
    with pytest.raises(SettingsError, match="as it was"):
        f.put_back(good)
    assert f.toml.read_bytes() == b"\0\0"


def test_her_files_line_on_tools(window):
    s = window.snap
    assert health(s)["Her files"] == ("good", "All of them can be read.")
    s.problems += ["Could not read claudia.toml (ConfigError).", "x", "y"]
    tone, words = health(s)["Her files"]
    assert tone == "warn" and words.startswith("Could not read claudia.toml") and "2 more" in words
