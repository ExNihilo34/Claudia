"""4.76.0: a setting that is saved but does not hold yet is said until Claudia was restarted, and only then."""

import json

from .conftest import settle, until


def _page(window):
    window.go("settings")
    settle()
    return window.pages["settings"]


def _said(p):
    return "" if p.restart.isHidden() else p.restart.text.text()


def test_the_change_is_named_and_stays_until_she_was_restarted(window, engine):
    p = _page(window)
    assert _said(p) == ""
    p.files.save({"limits.job_cap_usd": 5.0})                 # and the window is closed and opened again
    p.load()
    p._not_yet()
    assert _said(p) == "Claudia still works with the old settings until she is restarted. One build: $8.00, not $5.00."
    p.files.save({"limits.job_cap_usd": 8.0})
    p._not_yet()
    assert _said(p) == ""


def test_after_the_restart_it_is_gone(window, engine):
    p = _page(window)
    p.files.save({"deploy.backups_keep": 4})
    p._not_yet()
    assert "Backups kept per agent: 10, not 4" in _said(p)
    engine.step_s = 0.01
    window.send("!restart Claudia", "Restart Claudia")
    engine.tick()
    assert until(lambda: "Claudia" in engine.back)
    engine.tick()
    window.refresh()
    assert until(lambda: _said(p) == "")


def test_quiet_hours_hold_at_once_and_ask_for_no_restart(window):
    p = _page(window)
    w = p.inputs["schedule.quiet_from"]
    w.setCurrentIndex(w.findData("22"))
    assert p.save() and _said(p) == ""
    assert "Claudia uses it at once" in window.toast_box.text.text()


def test_the_env_file_is_said_without_its_values(window, home):
    p = _page(window)
    p.files.save({"env:OWNER_DISCORD_ID": "123456789012345678"})
    p._not_yet()
    assert ".env" in _said(p) and "1234567" not in _said(p)


def test_an_older_claudia_who_says_nothing_is_asked_to_restart_as_before(window, home):
    (home / "logs" / "in_use.json").unlink()
    p = _page(window)
    p.inputs["deploy.backups_keep"].setValue(6)
    assert p.save() and _said(p) == "Claudia uses the new settings after a restart."


def test_while_she_does_not_run_nothing_is_said(window, engine, home):
    p = _page(window)
    p.files.save({"deploy.backups_keep": 4})
    engine.listening = False
    (home / "health.json").write_text(json.dumps({"ts": 0, "timestamp": 0, "version": "4.76.0", "pid": 4242}), encoding="utf-8")
    window.refresh()
    until(lambda: not window.snap.claudia.ready)
    p._not_yet()
    assert _said(p) == ""
