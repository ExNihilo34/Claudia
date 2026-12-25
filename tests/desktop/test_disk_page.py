"""4.56.0: the Disk tab: who takes the room, which old versions do not run any more, and nothing that deletes them."""

from PySide6.QtWidgets import QPushButton

from claudia_desktop import core
from claudia_desktop.pages.history import TABS

from .conftest import settle, until


def test_who_takes_the_room(window):
    window.go("history", "disk")
    panel = window.pages["history"].disk
    until(lambda: panel.got)
    settle()
    assert panel.list.current().title == "NineS" and "2 old versions" in panel.hint.text.text() and "no good backup of 2.8.0, 2.7.0" in panel.hint.text.text()
    assert "old versions that do not run any more" in panel.head.text() and "deletes nothing" in panel.note.text() and panel.meter.isVisible()
    names = [b.accessibleName() or b.text() for b in panel.findChildren(QPushButton)]
    assert not any(w in n.lower() for n in names for w in ("delete", "remove", "clean")) and "Open the folder of NineS 2.7.0" in names
    assert "$" not in panel.shares.accessibleName() and "MB" in panel.shares.accessibleName()
    panel.list.pick("Key")
    settle()
    assert "One old version does not run any more" in panel.hint.text.text() and "There is a backup of it that opens." in panel.hint.text.text()
    panel.list.pick("Zapp")
    settle()
    assert not panel.hint.isVisible()
    panel.list.pick("Everything else")
    settle()
    assert "Triumvirate_runs" in panel.shares.accessibleName() and not panel.head2.isVisible()


def test_it_counts_once_and_again_when_asked(window, monkeypatch):
    from claudia_desktop.pages import disk
    looks = []
    real = disk.room.look
    monkeypatch.setattr(disk.room, "look", lambda *a, **k: (looks.append(1), real(*a, **k))[1])
    window.go("history", "disk")
    panel = window.pages["history"].disk
    until(lambda: panel.got)
    window.refresh() if hasattr(window, "refresh") else None
    for _ in range(3):
        window.pages["history"].show_snapshot(window.snap)
        settle()
    assert len(looks) == 1
    panel.again.click()
    until(lambda: len(looks) == 2 and panel.again.isEnabled())
    monkeypatch.setattr(disk.room, "look", lambda *a, **k: 1 / 0)
    panel.again.click()
    until(lambda: "could not be read" in panel.head.text())
    assert panel.again.isEnabled()


def test_a_full_disk_leads_there(window):
    a = core.Attention("claudia", "Claudia", core.DISK_FULL, "3 GB free", "warn")
    assert core.her_page(a) == ("history", "disk") and core.her_page(core.Attention("claudia", "Claudia", "Claudia is paused", "", "warn")) == ("tools", "")
    window.go(*core.her_page(a))
    assert window.pages["history"].tabs.currentIndex() == TABS["disk"]
