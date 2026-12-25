"""4.21.0: the backups in the window."""

from __future__ import annotations

from claudia import vault

from .conftest import settle, until


def test_the_tab_lists_opens_and_copies(window, home, monkeypatch):
    window.go("history", "backups")
    kept = window.pages["history"].kept
    until(lambda: len(kept.shelves) > 3)
    assert kept.head.text() == "1 of 7 backups is damaged" and kept.room.isVisible()
    assert kept.list.pick("NineS")
    assert kept.name.text() == "NineS 2.10.0 is running" and kept.make.isEnabled()
    settle()
    buttons = [kept.grid.itemAtPosition(i, 3).widget() for i in range(3)]
    assert [b.isHidden() for b in buttons] == [False, False, True] and buttons[0].accessibleName() == "Take a copy of NineS 2.9.0 out of its zip"
    opened = []
    monkeypatch.setattr(window, "open_path", opened.append)
    buttons[0].click()
    until(lambda: opened)
    assert (opened[0] / "app.py").is_file() and opened[0].parent.name == vault.UNPACKED
    assert kept.list.pick("Cerberus")
    assert kept.make.isHidden() and "no longer in the fleet" in kept.name.text()


def test_back_up_now_goes_through_claudia(window, home, engine):
    window.go("history", "backups")
    kept = window.pages["history"].kept
    until(lambda: kept.shelves)
    kept.list.pick("Morpheus")
    kept.make.click()
    until(lambda: list((home.parent / "backups" / "Morpheus").glob("*.zip")), 15)
    window.refresh()
    until(lambda: "1 backup, it opens" in next(s for s in kept.shelves if s.agent == "Morpheus").words(), 15)


def test_a_nearly_full_disk_is_said_on_the_first_page(window):
    from claudia_desktop import core
    window.snap.space = (vault.GB, 500 * vault.GB)
    assert "The disk is nearly full" in [a.title for a in core.attention(window.snap)]


def test_one_button_backs_up_all_that_have_none(window):
    """4.67.0"""
    window.go("history", "backups")
    kept = window.pages["history"].kept
    until(lambda: kept.shelves)
    settle()
    assert kept.every.isVisible() and kept.every.text() == "Back up all 6" and "Zapp 6.2.0" in kept.open_.text() and "Kelevra" not in kept.open_.text()
    kept.list.pick("Zapp")
    assert "none of 6.2.0" in kept.list.current().detail and not kept.note.isVisible(), "a good agent gets no word about a damaged backup"
    kept.every.click()
    kept.read()
    until(lambda: (window.refresh(), kept.read(), kept.every.isHidden())[-1], 20)
    assert kept.open_.isHidden() and all(s.safe for s in kept.shelves if s.running and s.agent != "Kelevra")
