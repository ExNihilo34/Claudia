"""Fleet, with no agents yet: a checklist instead of an empty page."""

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
