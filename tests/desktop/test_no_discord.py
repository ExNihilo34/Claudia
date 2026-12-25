"""4.16.0: the window says that Discord is away, and that nothing here depends on it."""

from __future__ import annotations

import json
from types import SimpleNamespace

from claudia_desktop.pages.tools import health
from triumvirate.service import BuilderService as Service

from .conftest import until


def test_the_window_says_discord_is_away(window, home):
    (home / "logs" / "discord.json").write_text(json.dumps({"ok": False, "why": "Discord cannot be reached."}))
    window.refresh()
    until(lambda: window.snap.claudia.discord)
    until(lambda: window.foot_text.text() == "Running, no Discord")
    assert window.snap.claudia.ready
    row = next(i for i in window.pages["fleet"].needs.items.rows if "no line to Discord" in i.title)
    assert "Everything in this window works." in row.data.detail


def test_tools_shows_what_works_and_what_does_not(window):
    window.go("tools")
    page = window.pages["tools"]
    s = window.reader.read()
    window.show_snapshot(s)
    assert page.lines["Discord"][1].text() == "Connected." and "every minute" in page.lines["The agents"][1].text()
    s.claudia.discord, s.month_usd, s.month_cap = "Discord cannot be reached.", 9.0, 10.0
    assert health(s)["Discord"] == ("warn", "Discord cannot be reached.") and health(s)["Her answers"][0] == "warn"
    s.month_usd = 10.0
    assert health(s)["Her answers"][0] == "bad"
    s.claudia.discord, s.claudia.linked = "", False            # an older Claudia writes no such note: claim nothing
    assert health(s)["Discord"][0] == "muted"
    s.claudia.ready = False
    assert {tone for name, (tone, _) in health(s).items() if name != "Her files"} == {"muted"}   # files can be read whether she runs or not


def test_one_damaged_build_does_not_hide_the_others(tmp_path):
    good = {"run_id": "b", "status": "done", "spec": {"name": "Key"}}
    for name, state in (("a", {"status": "done", "spec": ["x"]}), ("b", good), ("c", {"stage": [], "escalation": 5, "status": "escalated"})):
        (tmp_path / name).mkdir()
        (tmp_path / name / "state.json").write_text(json.dumps(state))
    rows = Service._runs(SimpleNamespace(_run_row=Service._run_row, _rows={}), SimpleNamespace(runs_dir=tmp_path))
    assert "b" in [r["run_id"] for r in rows]
