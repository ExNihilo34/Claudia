"""The Fleet banner that says what changed since the version the owner last used."""
from claudia_desktop import core
from claudia_desktop.window import Window


def test_a_first_start_says_nothing_and_remembers_the_version(qapp, home):
    from claudia_desktop import theme
    theme.apply(qapp, "dark", 100, motion=False)
    w = Window(home, demo=True)
    w.show()
    assert w.pages["fleet"].updated.isVisible() is False
    assert w.ui["version_seen"]
    w.close()


def test_an_update_shows_a_banner_with_the_newest_entry(qapp, home, monkeypatch):
    from claudia_desktop import theme
    theme.apply(qapp, "dark", 100, motion=False)
    core.save_ui_state(home, {"theme": "dark", "size": 100, "motion": False, "version_seen": "4.0.0"})
    w = Window(home, demo=True)
    w.show()
    fleet = w.pages["fleet"]
    assert fleet.updated.isVisible()
    assert fleet.updated.text.text().startswith("Claudia is now")
    w.close()


def test_already_caught_up_shows_nothing(qapp, home):
    from claudia_desktop import theme
    from claudia import __version__
    theme.apply(qapp, "dark", 100, motion=False)
    core.save_ui_state(home, {"theme": "dark", "size": 100, "motion": False, "version_seen": __version__})
    w = Window(home, demo=True)
    w.show()
    assert w.pages["fleet"].updated.isVisible() is False
    w.close()


def test_opening_whats_new_marks_it_seen(qapp, home, answer):
    from claudia_desktop import theme
    from claudia import __version__
    theme.apply(qapp, "dark", 100, motion=False)
    core.save_ui_state(home, {"theme": "dark", "size": 100, "motion": False, "version_seen": "4.0.0"})
    w = Window(home, demo=True)
    w.show()
    answer(yes=True)
    w.pages["fleet"].show_whats_new()
    assert w.ui["version_seen"] == __version__
    assert w.pages["fleet"].updated.isVisible() is False
    w.close()


def test_not_now_hides_the_banner_without_marking_it_seen(qapp, home):
    from claudia_desktop import theme
    theme.apply(qapp, "dark", 100, motion=False)
    core.save_ui_state(home, {"theme": "dark", "size": 100, "motion": False, "version_seen": "4.0.0"})
    w = Window(home, demo=True)
    w.show()
    w.pages["fleet"].not_now.click()
    assert w.pages["fleet"].updated.isVisible() is False
    assert w.ui["version_seen"] == "4.0.0"
    w.close()
