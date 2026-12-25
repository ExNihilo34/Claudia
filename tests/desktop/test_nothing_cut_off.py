"""4.59.0: in the smallest window, with small and with large words, no page needs more width than it has."""

import pytest
from PySide6.QtCore import QSize
from PySide6.QtWidgets import QScrollArea, QTabBar

from claudia import outages, problems
from claudia_desktop import core, theme
from claudia_desktop.window import Window

from .conftest import settle, until


@pytest.fixture(params=[100, 130, 150])
def tight(request, qapp, home):
    core.save_ui_state(home, {"size": request.param, "motion": False})
    theme.apply(qapp, "dark", request.param, motion=False)
    w = Window(home, demo=True)
    w.show()
    until(lambda: w.snap.cards)
    w.resize(w.minimumSize())
    settle()
    yield w
    w.close()
    theme.apply(qapp, "dark", 100, motion=False)


def wrong(page, where):
    out = [] if page.minimumSizeHint().width() <= page.width() else [f"{where}: needs {page.minimumSizeHint().width()}, has {page.width()}"]
    for s in page.findChildren(QScrollArea):
        if s.isVisible() and s.widget() is not None and s.widget().minimumSizeHint().width() > s.viewport().width():
            out.append(f"{where}: {s.widget().minimumSizeHint().width()} in a frame of {s.viewport().width()}")
    return out


def test_every_page_and_tab_fits(tight):
    bad = []
    for key in tight.pages:
        tight.go(key)
        settle()
        page = tight.pages[key]
        bad += wrong(page, key)
        for bar in [b for b in page.findChildren(QTabBar) if b.isVisible()]:
            for i in range(bar.count()):
                bar.setCurrentIndex(i)
                settle()
                bad += wrong(page, f"{key}, {bar.tabText(i)}")
        if hasattr(getattr(page, "md", None), "show_detail"):
            page.md.show_detail()
            settle()
            bad += wrong(page, f"{key}, opened")
    assert bad == []


def test_larger_words_ask_for_a_wider_window(tight, monkeypatch):
    assert tight.minimumSize() == QSize(max(640, min(theme.T.px(520), tight.screen().availableGeometry().width() - 40)), 480)


def test_a_problem_is_said_without_the_name_of_the_part_that_wrote_it():
    assert outages.plain("nines.main: map server did not answer") == "map server did not answer"
    for same in ("Error: no answer", "https://example.com: closed", "map.server did not answer", "", "12:30: late"):
        assert outages.plain(same) == same
    assert problems.Problem.said.fget.__doc__
