"""4.70.0: a build's steps in plain words, with a bar for each."""

from PySide6.QtGui import QImage

from .conftest import until


def _open(window, rid):
    window.go("builder")
    p = window.pages["builder"]
    p.tabs.setCurrentIndex(next(i for i in range(p.tabs.count()) if p.tabs.tabText(i) == "Builds"))
    until(lambda: p._runs)
    p.run_list.pick(next(r["run_id"] for r in p._runs if rid in r["run_id"]))
    until(lambda: rid in p.run_name.text().lower())
    return p


def test_a_finished_and_a_stopped_build(window):
    p = _open(window, "key")
    assert [n for n, _ in p.run_course.rows] == ["Writing the plan and its tests", "Writing the code", "Looking for mistakes", "Fixing what was found", "Testing", "The last look", "Packing it up"]
    assert p.run_course.said[1].endswith("15 min") and p.run_course.said[-1] == "no AI, 1 min"
    assert "Writing the code: $" in p.run_course.accessibleName() and p.run_found.text().startswith("The second model found")
    assert not p.run_course.grab().toImage().convertToFormat(QImage.Format.Format_RGB32).isNull()
    p = _open(window, "morpheus")
    assert [n for n, _ in p.run_course.rows][-1] == "Fixing what was found" and p.run_course_head.isVisible()


def test_a_build_with_nothing_yet_has_no_empty_chart(window, monkeypatch):
    p = _open(window, "key")
    real = p.service.run
    monkeypatch.setattr(p.service, "run", lambda rid: {**real(rid), "by_stage": {}, "state": {"status": "running", "spec": {"name": "Morpheus"}}})
    p = _open(window, "morpheus")
    assert not p.run_course.isVisible() and not p.run_course_head.isVisible() and not p.run_found.isVisible()
