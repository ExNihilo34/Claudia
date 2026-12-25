"""4.58.0: the small window: every agent at a glance, always on top."""

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from claudia_desktop import core
from claudia_desktop.window import Window

from .conftest import settle


def test_every_agent_worst_first_and_said_in_words(window):
    window.small_window()
    m = window.mini
    settle()
    assert m.isVisible() and m.windowFlags() & Qt.WindowType.WindowStaysOnTopHint and m.testAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
    assert m.names[:2] == ["NineS", "Meowth"] and m.names[-1] == "Kelevra" and sorted(m.names) == sorted(c["name"] for c in window.snap.cards)
    said = {n: b.accessibleName() for n, b in m.agents.items()}
    assert said["NineS"].startswith("NineS, not responding. No heartbeat") and said["Meowth"].startswith("Meowth, worth a look. 2 orders") and said["Kelevra"] == "Kelevra, on the Mac mini"
    assert m.needs.text() == f"{len(window.needs()[0])} need you"
    m.grab()
    window.small_window()                                                                # the same again takes it away
    assert window.mini is None and window.ui["mini"]["on"] is False


def test_a_click_leads_to_the_big_window(window, monkeypatch):
    window.small_window()
    window.go("settings")
    window.mini.agents["Zapp"].click()
    assert window.current == "fleet" and window.pages["fleet"].agent == "Zapp"
    asked = []
    monkeypatch.setattr(window.pages["fleet"], "stop_all", lambda: asked.append(1))
    window.mini.stop.click()
    assert asked == [1]                                                                  # the question is asked there, as always
    window.go("spending")
    window.mini.needs.click()
    assert window.current in ("fleet", "proposals")


def test_a_strip_for_the_edge_and_its_place_are_kept(window):
    window.small_window()
    high, wide = window.mini.height(), window.mini.width()
    window.mini.move(40, 30)
    window.mini.turn.click()
    m = window.mini
    settle()
    assert m.strip and m.height() < high / 2 and m.width() > wide * 2 and (m.x(), m.y()) == (40, 30)
    assert m.agents["Zapp"]._beside() == "" and m.agents["NineS"]._beside() == "not responding"
    m.grab()
    window.ui["mini"]["x"] = 99_999                                                      # the second screen is gone
    window.small_window(again=True)
    area = QApplication.primaryScreen().availableGeometry()
    assert window.mini.x() < area.right() and window.mini.strip


def test_it_follows_the_look_and_the_figures(window):
    window.small_window()
    first = window.mini
    window.ui["size"] = 130
    window._rebuild()
    assert window.mini is not first and window.mini.height() > first.height()
    s = core.Snapshot(at=1.0)
    window.show_snapshot(s)
    assert window.mini.names == [] and not window.mini.empty.isHidden() and window.mini.stop.isHidden()


def test_it_is_there_again_the_next_time_and_the_keyboard_closes_it(window, home):
    window.small_window()
    QTest.keyClick(window.mini, Qt.Key.Key_Escape)
    assert window.mini is None
    window.small_window()
    window.close()
    assert core.load_ui_state(home)["mini"]["on"] is True and window.mini is None
    again = Window(home, demo=True)
    try:
        settle()
        assert again.mini is not None
    finally:
        again.close()
