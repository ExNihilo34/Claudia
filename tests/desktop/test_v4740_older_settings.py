"""4.74.0: older settings go into the form, where they can be read before anything changes."""

import os
from datetime import datetime, timedelta

import pytest

from claudia_desktop.settings_files import SettingsFiles
from claudia_desktop.widgets import RowList

from .conftest import settle


def _save(files, days_ago, **changes):
    b = files.save({k.replace("__", "."): v for k, v in changes.items()})
    t = (datetime.now() - timedelta(days=days_ago)).timestamp()
    os.utime(b, (t, t))
    return b


@pytest.fixture
def files(home, tmp_path):
    return SettingsFiles(home, tmp_path / "backups")


def test_the_copies_newest_first_without_keys_and_without_damaged_ones(files):
    _save(files, 9, limits__job_cap_usd=6.0)
    bad = _save(files, 6, limits__job_cap_usd=5.0)
    files.save({"env:OPENAI_API_KEY": "pretend-value-1"})
    bad.write_bytes(bad.read_bytes()[:60])
    got = files.older()
    assert [o.values["limits.job_cap_usd"] for o in got] == [5.0, 8.0]
    assert not any("API_KEY" in w or "TOKEN" in w for o in got for w in o.values)
    assert SettingsFiles(files.home, files.home / "nowhere").older() == []


def test_two_copies_that_are_the_same_are_one(files):
    for i in range(3):
        files.save({"env:OPENAI_API_KEY": f"pretend-value-{i}"})
    assert len(files.older()) == 1 and len(list(files.backups.glob("*.zip"))) == 3


def test_from_the_list_into_the_form_and_only_then_into_the_file(window, answer):
    window.go("settings")
    p = window.pages["settings"]
    _save(p.files, 9, limits__job_cap_usd=6.0)
    _save(p.files, 5, schedule__quiet_from="22")
    _save(p.files, 1, limits__weekly_evolve_budget_usd=12.0)
    p.load()
    before = p.files.toml.read_text(encoding="utf-8")
    rows = []

    def fill(s):
        lst = s.findChild(RowList)
        rows.extend(lst.items.rows)
        lst.pick(lst.items.rows[1].key)
    answer(yes=True, fill=fill)
    p.before.click()
    settle()
    assert len(rows) == 3 and all(r.title.startswith("Before ") for r in rows)
    assert rows[0].detail == "All builds in a week $15.00 instead of $12.00" and rows[1].detail.endswith("Quiet from Never quiet instead of 10 PM") and "One build $8.00 instead of $6.00" in rows[2].detail
    assert set(p.changes()) == {"limits.weekly_evolve_budget_usd", "schedule.quiet_from"} and p.files.toml.read_text(encoding="utf-8") == before, "nothing is saved yet"
    assert "Claudia may then spend more" in p.changed.text()
    assert p.save() and p.files.values()["limits.weekly_evolve_budget_usd"] == 15.0 and p.files.values()["limits.job_cap_usd"] == 6.0


def test_nothing_older_says_so_and_a_damaged_file_offers_no_list(window):
    window.go("settings")
    p = window.pages["settings"]
    p.before.click()
    assert "no older settings that differ" in window.toast_box.text.text()
    p.files.toml.write_text("[limits", encoding="utf-8")
    p.load()
    assert not p.before.isEnabled()


def test_the_demo_cannot_call_a_model(engine):
    from claudia.llm import LLMError
    with pytest.raises(LLMError, match="This is the demo"):
        engine.ctx.ledger.adapter.complete("s", "p", 5)
