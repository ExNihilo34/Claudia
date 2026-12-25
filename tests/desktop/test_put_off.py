"""4.54.0: what can wait leaves "Needs you" for a while, and is back at once when it becomes something else or more urgent."""

import json
import time
from datetime import datetime
from types import SimpleNamespace

from PySide6.QtCore import Qt

from claudia_desktop import core
from claudia_desktop.aside_view import AsideSheet
from claudia_desktop.core import Attention, later, need_key, set_apart

from .conftest import settle, until


def test_moving_numbers_are_the_same_trouble_and_anything_else_is_not():
    a = Attention("agent", "NineS", "NineS", "No heartbeat for 70 min: NineS looks stopped or stuck.", "bad")
    assert need_key(a) == need_key(Attention("agent", "NineS", "NineS", "No heartbeat for 2 h: NineS looks stopped or stuck.", "bad"))
    assert need_key(a) == need_key(Attention("agent", "NineS", "NineS", "No heartbeat for 1 h 10 min: NineS looks stopped or stuck.", "bad"))
    for other in (Attention("agent", "NineS", "NineS", a.detail, "warn"), Attention("agent", "Key", "Key", a.detail, "bad"),
                  Attention("agent", "NineS", "NineS", "12 errors in its log today.", "bad")):
        assert need_key(a) != need_key(other)


def test_it_comes_back_when_the_time_is_up_and_a_damaged_record_hides_nothing():
    a = Attention("agent", "Meowth", "Meowth", "2 orders wait", "warn")
    aside = {need_key(a): 1000.0}
    assert set_apart([a], aside, 999.0) == ([], [a]) and set_apart([a], aside, 1000.0) == ([a], [])
    for odd in (None, [], "x", {need_key(a): "soon"}, {need_key(a): None}, {need_key(a): float("nan")}):
        assert set_apart([a], odd, 1.0) == ([a], [])


def test_the_times_make_sense_at_any_hour():
    def words(h):
        now = datetime(2026, 12, 24, h, 30).astimezone()
        got = later(now)
        assert all(t > now.timestamp() for t, _w in got) and [t for t, _ in got] == sorted(t for t, _ in got)
        return [w for _t, w in got]
    assert words(1) == ["For an hour, until 2:30 AM", "Until this morning, 8:00 AM", "Until this evening, 6:00 PM", "Until tomorrow morning, 8:00 AM", "For a week"]
    assert words(10) == ["For an hour, until 11:30 AM", "Until this evening, 6:00 PM", "Until tomorrow morning, 8:00 AM", "For a week"]
    assert words(23) == ["For an hour, until 12:30 AM", "Until tomorrow morning, 8:00 AM", "For a week"]


def test_put_off_and_back(window, answer):
    page = window.pages["fleet"]
    window.go("fleet")
    before = window.needs()[0]
    count = window.nav["fleet"].count

    def fill(s):
        assert isinstance(s, AsideSheet) and s.check() == "Choose at least one."
        for b, a in s.boxes:
            b.setChecked(a.target == "Meowth")
            assert a.detail in b.toolTip() and b.accessibleName() == b.toolTip()
        s.times.button(1).setChecked(True)
    answer(yes=True, fill=fill)
    page.b_later.click()
    settle()
    shown, off = window.needs()
    assert [a.target for a in off] == ["Meowth"] and len(shown) == len(before) - 1 == len(page.needs.items.rows)
    assert window.nav["fleet"].count == count - 1 and page.put_off.text() == "1 put off. Show it again" and page.put_off.isVisible()
    assert core.load_ui_state(window.home)["later"]                                    # also after the window was closed
    page.put_off.click()
    settle()
    assert window.needs() == (before, []) and not page.put_off.isVisible() and "later" not in window.ui


def test_everything_put_off_is_calm_and_nothing_is_announced(window, monkeypatch):
    page = window.pages["fleet"]
    said = []
    monkeypatch.setattr(window.tray, "say", lambda *a: said.append(a))
    monkeypatch.setattr(type(window), "isActiveWindow", lambda self: False)
    needs = window.needs()[0]
    window.put_off(needs, time.time() + 3600)
    assert page.calm.text() == "Nothing else needs you now." and not page.b_later.isVisible()
    window.tray.known, window.tray.told = set(), {}
    assert window.tray.look(window.snap) == [] and not said
    window.next_need()
    assert "Nothing needs you" in window.toast_box.text.text()
    window.take_back()
    assert window.tray.look(window.snap) and said                                      # now they are news again


def test_a_right_click_puts_one_off(window, monkeypatch):
    page = window.pages["fleet"]
    row = next(i for i, it in enumerate(page.needs.items.rows) if it.data.target == "Meowth")
    asked = []
    monkeypatch.setattr(page, "_times", lambda a: (asked.append(a), SimpleNamespace(exec=lambda at: None))[1])
    page._need_menu(page.needs.visualRect(page.needs.items.index(row)).center())
    monkeypatch.undo()
    menu = page._times(asked[0])
    next(x for x in menu.actions() if x.text().startswith("For an hour")).trigger()
    assert [a.target for a in window.needs()[1]] == ["Meowth"]
    assert page.needs.contextMenuPolicy() == Qt.ContextMenuPolicy.CustomContextMenu


def test_what_is_put_off_and_the_problems_set_aside_do_not_wipe_each_other(window):
    """Both were kept under one name from 4.54.0 to 4.56.0: setting a problem aside brought back all that was put off."""
    window.go("logs")
    page = window.pages["logs"]
    until(lambda: page.plist.items.rows)
    window.put_off(window.needs()[0][:2], time.time() + 3600)
    page._problem(page.plist.items.rows[0].data)
    page._aside()
    assert len(window.needs()[1]) == 2 and len(window.ui["aside"]) == 1
    window.put_off(window.needs()[0][:1], time.time() + 3600)
    assert len(window.needs()[1]) == 3 and len(window.ui["aside"]) == 1
    path = core.ui_state_path(window.home)
    path.write_text(json.dumps({"aside": {"a": 5.0}}), encoding="utf-8")                # a window of those versions
    assert core.load_ui_state(window.home) == {"later": {"a": 5.0}}
