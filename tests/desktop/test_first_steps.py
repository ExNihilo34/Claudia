"""Fleet, with no agents yet: a checklist instead of an empty page."""

from PySide6.QtWidgets import QApplication, QPushButton

from tests.desktop.conftest import until


def _open(qapp, home):
    from claudia_desktop import theme
    from claudia_desktop.window import Window
    theme.apply(qapp, "dark", 100, motion=False)
    w = Window(home)
    w.resize(1200, 800)
    w.show()
    return w


def test_an_empty_fleet_shows_the_first_steps(qapp, tmp_path):
    home = tmp_path / "Claudia"
    (home / "logs").mkdir(parents=True)
    w = _open(qapp, home)
    try:
        page = w.pages["fleet"]
        until(lambda: w.snap.at)
        w.go("fleet")
        page.show_snapshot(w.snap)
        assert page.stack.currentIndex() == 2
        w.activateWindow()
        QApplication.processEvents()
        first = page.first.findChildren(QPushButton)[0]
        first.setFocus()
        page.show_snapshot(w.snap)                      # looked again, nothing new
        until(lambda: True)
        assert first in page.first.findChildren(QPushButton) and first.hasFocus()
    finally:
        for p in w.pages.values():
            if hasattr(p, "timer"):
                p.timer.stop()
        w.close()


def test_a_found_agent_leaves_the_first_steps(qapp, tmp_path):
    home = tmp_path / "Claudia"
    (home / "logs").mkdir(parents=True)
    agent = tmp_path / "Zapp"
    agent.mkdir()
    (agent / "CURRENT").write_text("Zapp_v1", encoding="utf-8")
    w = _open(qapp, home)
    try:
        page = w.pages["fleet"]
        until(lambda: w.snap.cards)
        w.go("fleet")
        page.show_snapshot(w.snap)
        assert page.stack.currentIndex() != 2
    finally:
        for p in w.pages.values():
            if hasattr(p, "timer"):
                p.timer.stop()
        w.close()


def test_a_small_window_offers_the_first_steps_and_leaves_them_when_an_agent_is_found(qapp, tmp_path):
    home = tmp_path / "Claudia"
    (home / "logs").mkdir(parents=True)
    w = _open(qapp, home)
    try:
        w.resize(760, 620)
        page = w.pages["fleet"]
        until(lambda: w.snap.at and page.stack.currentIndex() == 2 and page.md.narrow)
        assert not page.first.isVisible() and page.guide.isVisible() and page.none_yet.isVisible()
        page.guide.click()
        assert page.first.isVisible() and page.md.back.isVisible()
        agent = tmp_path / "Zapp"
        agent.mkdir()
        (agent / "CURRENT").write_text("Zapp_v1", encoding="utf-8")
        w.refresh()
        until(lambda: w.snap.cards and page.stack.currentIndex() == 1)
        assert page.agents.isVisible() and not page.guide.isVisible() and not page.none_yet.isVisible()
    finally:
        for p in w.pages.values():
            if hasattr(p, "timer"):
                p.timer.stop()
        w.close()
