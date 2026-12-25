"""The Fleet banner that says what changed since the version the owner last used."""
from PySide6.QtWidgets import QAbstractScrollArea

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


def _dialogs(monkeypatch):
    """Dialogs are really laid out, looked at, and closed."""
    from PySide6.QtWidgets import QApplication, QDialog
    from claudia_desktop.tour_view import TourSheet
    from claudia_desktop.widgets import Fold
    seen = []

    def fake(self):
        self.show()
        QApplication.processEvents()
        folds = self.findChildren(Fold)
        button_top = self.ok.mapTo(self, self.ok.rect().topLeft()).y()
        lowest = max(a.mapTo(self, a.rect().bottomLeft()).y() for a in self.findChildren(QAbstractScrollArea))
        if isinstance(self, TourSheet):                    # 4.50.0: what is worth seeing comes first, the list one click behind
            assert lowest <= button_top, "the welcome runs under the buttons at large text"
            self._all()
            return QDialog.DialogCode.Accepted
        seen.append(([f.title for f in folds], [f.arrow.isChecked() for f in folds], lowest <= button_top, self))
        folds[1].arrow.click()
        seen.append(folds[1].inside.isVisible())
        self.hide()
        return QDialog.DialogCode.Accepted
    monkeypatch.setattr(QDialog, "exec", fake)
    return seen


def test_the_first_window_on_an_older_fleet_is_announced_until_it_was_read(qapp, home, monkeypatch):
    from claudia import __version__
    from claudia_desktop import theme
    theme.apply(qapp, "dark", 130, motion=False)
    core.save_ui_state(home, {"theme": "dark", "size": 130, "motion": False})
    seen = _dialogs(monkeypatch)
    for _ in range(2):                                    # closing the window without reading it changes nothing
        w = Window(home)
        w.show()
        fleet = w.pages["fleet"]
        assert fleet.updated.isVisible() and "window of her own" in fleet.updated.text.text()
        assert not w.ui.get("version_seen")
        w.close()
    w = Window(home)
    w.show()
    w.pages["fleet"].show_whats_new()
    titles, opened, clear_of_buttons, _ = seen[0]
    assert titles[0] == "Claudia has a window of her own." and len(titles) > 40
    assert opened[0] and not any(opened[1:]) and seen[1] is True
    assert clear_of_buttons, "the list runs under the buttons at large text"
    assert w.ui["version_seen"] == __version__ and not w.pages["fleet"].updated.isVisible()
    w.close()
    theme.apply(qapp, "dark", 100, motion=False)
