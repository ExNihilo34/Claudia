"""4.50.0: after a big step up, what is worth seeing instead of fifty versions; and single settings from "Go to"."""

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from claudia import __version__, highlights, whatsnew
from claudia_desktop import core, icons, theme
from claudia_desktop.settings_files import GROUPS
from claudia_desktop.tour_view import TourSheet
from claudia_desktop.widgets import Fold
from claudia_desktop.window import PAGES, Palette, Window

from .conftest import settle


def test_every_highlight_goes_somewhere_that_exists(window):
    pages = {p.key for p in PAGES}
    assert len(highlights.ALL) >= 8
    for h in highlights.ALL:
        assert h.icon in icons.SHAPES and whatsnew.parse_version(h.since) and h.title and len(h.text) < 190
        assert h.page in pages or (h.page == "" and h.item == "shortcuts")
        if h.page == "settings":
            window.go("settings")
            assert h.item in window.pages["settings"].groups


def test_only_what_is_new_since_then():
    assert len(highlights.since("3.4.1")) == len(highlights.ALL) == len(highlights.since(None))
    assert {h.since for h in highlights.since("4.20.0")} == {"4.27.0", "4.46.0", "4.53.0", "4.57.0", "4.58.0", "4.72.0"}
    assert highlights.since(__version__) == []


@pytest.fixture
def old(qapp, home):
    """The first window on a fleet that comes from before she had one."""
    theme.apply(qapp, "dark", 100, motion=False)
    core.save_ui_state(home, {"theme": "dark", "size": 100, "motion": False})
    w = Window(home)
    w.show()
    settle()
    yield w
    w.close()


def test_the_welcome_leads_to_a_page(old, answer):
    def fill(s):
        if isinstance(s, TourSheet):
            assert "Welcome to Claudia" in s.windowTitle() and len(s.findChildren(QPushButton)) >= len(highlights.ALL) + 2
            b = next(b for b in s.findChildren(QPushButton) if b.accessibleName() == "Show me: Claudia on your iPhone")
            QTest.mouseClick(b, Qt.MouseButton.LeftButton)
    seen = answer(yes=True, fill=fill)
    old.pages["fleet"].show_whats_new()
    settle()
    assert len(seen) == 1 and old.current == "settings" and old.ui["version_seen"] == __version__ and not old.pages["fleet"].updated.isVisible()


def test_every_version_is_one_click_away(old, answer):
    seen = answer(yes=True, fill=lambda s: s._all() if isinstance(s, TourSheet) else None)
    old.pages["fleet"].show_whats_new()
    folds = seen[1].findChildren(Fold)
    assert len(folds) > 40 and folds[0].title == "Claudia has a window of her own."


def test_a_few_versions_stay_a_list(qapp, home, answer, monkeypatch):
    theme.apply(qapp, "dark", 100, motion=False)
    newest = whatsnew.read(__import__("claudia_desktop.pages.fleet", fromlist=["CHANGES"]).CHANGES)
    core.save_ui_state(home, {"theme": "dark", "size": 100, "motion": False, "version_seen": newest[2].version_text})
    w = Window(home, demo=True)
    w.show()
    seen = answer(yes=True)
    w.pages["fleet"].show_whats_new()
    assert len(seen) == 1 and not isinstance(seen[0], TourSheet) and len(seen[0].findChildren(Fold)) == 2
    w.close()


def test_go_to_finds_a_single_setting(window):
    box = Palette(window)
    names = {it.title: it for it in box.all}
    assert all(f.label in names for _t, _w, fields in GROUPS for f in fields) and "What Claudia can do" in names and "Connect an iPhone" in names
    names["Quiet from"].data()
    window.activateWindow()
    settle()
    page = window.pages["settings"]
    w = page.inputs["schedule.quiet_from"]
    top = w.mapTo(page.scroll.viewport(), w.rect().topLeft()).y()
    assert window.current == "settings" and 0 <= top < page.scroll.viewport().height()
    box.close()
