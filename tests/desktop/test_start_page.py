"""4.51.0: the Builder's first page asks what to build and shows what is lying there, instead of saying "nothing"."""

import json
import time

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QLabel, QPushButton

from claudia_desktop.pages.start import Line, alive, sort_out

from .conftest import settle, until


def _run(rid, name, version, status, **kw):
    return {"run_id": rid, "name": name, "version": version, "status": status, "mock": False, "cost": 1.0, "created": "2026-12-20T10:00:00", "touched": time.time(), **kw}


def test_only_the_latest_try_of_a_version_counts():
    runs = [_run("20261201-a", "Key", "2.4.0", "escalated"), _run("20261202-a", "Key", "2.4.0", "done"), _run("20261203-b", "NineS", "2.11.0", "escalated"),
            _run("20261130-b", "NineS", "2.11.0", "interrupted"), _run("20261204-c", "WordCount", "0.1.0", "escalated", mock=True)]
    specs = [{"name": "key", "version": "2.4.0", "path": "a"}, {"name": "RainWatch", "version": "1.0.0", "path": "b"}]
    w = sort_out(runs, specs)
    assert [r["run_id"] for r in w["stopped"]] == ["20261203-b"] and [r["run_id"] for r in w["finished"]] == ["20261202-a"]
    assert [s["path"] for s in w["planned"]] == ["b"] and not w["running"]
    assert [r["name"] for r in sort_out(runs, specs, practice=True)["stopped"]] == ["WordCount", "NineS"]


def test_a_build_that_died_with_the_computer_is_not_called_running():
    assert alive(_run("1", "Key", "2.4.0", "running")) and not alive(_run("1", "Key", "2.4.0", "done"))
    old = _run("1", "Key", "2.4.0", "running", touched=time.time() - 3 * 3600)
    assert not alive(old) and sort_out([old], [])["stopped"] == [old]


def test_what_is_lying_there_is_shown_with_what_to_do_next(window):
    window.go("builder")
    page = window.pages["builder"]
    s = page.idle
    until(lambda: s.finished.isVisible() and s.finished.foot.text())
    words = lambda box: " ".join(x.text() for x in box.findChildren(QLabel))                    # noqa: E731
    assert "Morpheus 1.3.0" in words(s.stopped) and "$2.40 so far" in words(s.stopped) and "RainWatch 1.0.0" in words(s.planned)
    assert "Key 2.4.0" in words(s.finished) and "2 finished versions for $4.25" in s.finished.foot.text() and not s.running.isVisible()
    assert not page.b_plan.isVisible() and not s.b_go.isEnabled()                               # the page itself asks
    first = s.findChildren(Line)[0]
    page.reload()
    settle()
    assert s.findChildren(Line)[0] is first                                                      # a refresh leaves the buttons where they are
    next(b for b in s.findChildren(QPushButton) if b.accessibleName() == "Look at Key 2.4.0").click()
    until(lambda: page.run_name.text() == "Key 2.4.0")
    assert page.tabs.currentIndex() == 2 and page.b_plan.isVisible()
    page.tabs.setCurrentIndex(0)
    next(b for b in s.findChildren(QPushButton) if b.accessibleName() == "Look at the plan for RainWatch 1.0.0").click()
    until(lambda: page.plan_name.text() == "RainWatch 1.0.0")


def test_a_build_claudia_runs_by_herself_is_shown(window):
    folder = window.root / "Triumvirate_runs" / "20261224-230000-zapp"
    folder.mkdir()
    (folder / "state.json").write_text(json.dumps({"run_id": folder.name, "status": "running", "stage": "build", "spec": {"name": "Zapp", "version": "6.4.0"}}), encoding="utf-8")
    window.go("builder")
    s = window.pages["builder"].idle
    until(lambda: s.running.isVisible())
    assert any("Zapp 6.4.0" in x.text() for x in s.running.findChildren(QLabel))


def test_what_was_written_opens_the_conversation(window):
    window.go("builder")
    page = window.pages["builder"]
    s = page.idle
    until(lambda: s.who.count() > 3)
    s.text.setPlainText("I need a word counter")
    s.who.setCurrentIndex(s.who.findText("A better Key", Qt.MatchFlag.MatchStartsWith))
    assert "new version beside the old one" in s.hint.text() and s.b_go.isEnabled()
    s.who.setCurrentIndex(0)
    window.set_look(theme="light")                                                               # a new look keeps what was written
    until(lambda: window.pages["builder"] is not page)
    page = window.pages["builder"]
    s = page.idle
    assert s.text.toPlainText() == "I need a word counter"
    window.activateWindow()
    s.text.setFocus()
    QTest.keyClick(s.text, Qt.Key.Key_Return, Qt.KeyboardModifier.ControlModifier)
    session = until(lambda: page.view.session)
    assert session.mock and page.now.currentIndex() == 1 and page.b_plan.isVisible() and not s.text.toPlainText()
    until(lambda: any("I need a word counter" in x.text() for x in page.view.findChildren(QLabel)), 30)
    until(lambda: session.pending, 30)                                                           # she has read it and asks on
    assert page.view.first == "" and page.view.typed == ""
    page.home()                                                                                  # it goes on, and is one click away
    until(lambda: s.running.isVisible())
    next(b for b in s.findChildren(QPushButton) if b.text() == "Back to it").click()
    assert page.view.session is session and page.now.currentIndex() == 1
    session.cancel()


def test_a_finished_build_is_read_once_and_a_changed_one_again(window, monkeypatch):
    s = window.pages["builder"].service
    read = []
    real = s._run_row
    monkeypatch.setattr(s, "_run_row", lambda f: (read.append(f.parent.name), real(f))[1])
    assert len(s.runs()["runs"]) == 3
    n = len(read)
    s.runs()
    assert len(read) == n
    f = window.root / "Triumvirate_runs" / "20261223-184200-morpheus" / "state.json"
    d = json.loads(f.read_text(encoding="utf-8"))
    f.write_text(json.dumps({**d, "status": "done", "stage": "done"}), encoding="utf-8")
    assert next(r for r in s.runs()["runs"] if r["name"] == "Morpheus")["status"] == "done" and len(read) == n + 1
