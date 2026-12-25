"""4.8.0: choosing Oracle in Settings, trying it, and seeing that it is free."""
import json
from datetime import datetime, timezone

import pytest

from claudia_desktop.core import Reader
from claudia_desktop.settings_files import SettingsError, SettingsFiles


@pytest.fixture
def files(tmp_path):
    home = tmp_path / "Claudia"
    (home / "config").mkdir(parents=True)
    (home / "config" / "claudia.toml").write_text("[limits]\njob_cap_usd = 8.0\n", encoding="utf-8")
    (home / ".env").write_text("DRY_RUN=0\n", encoding="utf-8")
    return SettingsFiles(home, tmp_path / "backups")


def test_oracle_needs_its_key_and_a_safe_address(files):
    assert files.values()["env:CLAUDIA_WRITER"] == "claude"
    with pytest.raises(SettingsError, match="needs a key"):
        files.save({"env:CLAUDIA_WRITER": "oracle"})
    with pytest.raises(SettingsError, match="not encrypted"):
        files.save({"env:ORACLE_URL": "http://example.com/v1"})
    assert files.env.read_text() == "DRY_RUN=0\n"
    files.save({"env:CLAUDIA_WRITER": "oracle", "env:ORACLE_API_KEY": "made-up-1", "env:ORACLE_URL": "https://mac.tail.ts.net/v1"})
    v = files.values()
    assert v["env:CLAUDIA_WRITER"] == "oracle" and v["env:ORACLE_API_KEY"] is True
    assert files.oracle().url == "https://mac.tail.ts.net/v1" and "made-up" not in repr(files.oracle())
    files.save({"env:ORACLE_URL": ""})
    assert files.oracle().url.startswith("http://127.0.0.1")


def test_free_answers_are_counted_apart_from_paid_ones(files):
    now = datetime.now(timezone.utc)
    (files.home / "logs").mkdir()
    rows = [{"ts": now.isoformat(), "model": m, "stage": "chat", "cost": c} for m, c in (("claude-x", .5), ("oracle/gemma", 0), ("oracle/gemma", 0))]
    (files.home / "logs" / "usage.jsonl").write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    s = Reader(files.home).read(now)
    assert (s.month_usd, s.free_calls, s.purposes, s.writer) == (.5, 2, [("chat", .5)], "claude")


def test_trying_oracle_from_the_window(window):
    page = window.pages["settings"]
    window.go("settings")
    page.try_it.click()
    assert "demo" in page.tried.text() and page.try_it.isEnabled()
    page.inputs["env:ORACLE_URL"].setText("https://mac.tail.ts.net/v1")
    page.try_it.click()
    assert "Save the address" in page.tried.text()
    page.load()
