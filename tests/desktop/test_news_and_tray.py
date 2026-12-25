"""New in 4.2.0: what is new since the owner last looked, and being told when something needs them."""

import copy

from PySide6.QtGui import QCloseEvent

from claudia_desktop import core
from .conftest import settle


class FakeIcon:
    def __init__(self):
        self.said = []

    def showMessage(self, title, text, *_):  # noqa: N802
        self.said.append((title, text))

    def setToolTip(self, _):  # noqa: N802
        pass

    def hide(self):
        pass


def test_nothing_is_new_right_after_looking(home):
    s = core.Reader(home).read()
    assert core.news(core.seen_now(s), s) == []


def test_new_version_moved_proposal_and_new_change_are_news(home):
    s = core.Reader(home).read()
    seen = core.seen_now(s)
    later = copy.deepcopy(s)
    later.cards[0]["version"] = "99.0.0"
    later.proposals[0]["status"] = "deployed"
    lost = next(c for c in s.changes if c.kind not in ("deploy", "undocumented", "measurement"))
    seen["changes"].remove(core._mark(lost))
    seen["at"] = lost.when.timestamp()
    found = core.news(seen, later)
    assert [n.page for n in found] == ["history", "proposals", "history"]
    assert "99.0.0" in found[0].title and found[2].detail == lost.title
    assert core.news_line(found) == "1 agent on a new version, 1 proposal moved, 1 change noted"


def test_a_damaged_mark_is_no_news_and_no_crash(home):
    s = core.Reader(home).read()
    assert core.news(None, s) == [] and core.news("x", s) == []
    core.news({"at": None, "changes": None, "proposals": [], "versions": 3}, s)


def test_the_first_start_has_no_news_and_got_it_clears_the_banner(window):
    page = window.pages["fleet"]
    assert not page.news.isVisible()
    window.ui["seen"]["versions"]["Key"] = "0.0.1"
    window.show_snapshot(window.snap)
    settle()
    assert page.news.isVisible() and "1 agent on a new version" in page.news.text.text()
    page.got_it.click()
    settle()
    assert not page.news.isVisible()
    assert core.load_ui_state(window.home)["seen"]["versions"]["Key"] != "0.0.1"


def hidden_with_new_trouble(window):
    window.tray.icon = FakeIcon()
    window.hide()
    window.tray.look(window.snap, now=0)
    s = copy.deepcopy(window.snap)
    p = next(p for p in s.proposals if p["status"] not in core.WAITING)
    p["status"] = "awaiting_approval"
    return s, p


def test_new_trouble_is_announced_once_and_opens_the_right_page(window):
    old = window.snap
    s, p = hidden_with_new_trouble(window)
    assert [a.target for a in window.tray.look(s, now=10)] == [p["id"]]
    assert len(window.tray.icon.said) == 1
    assert window.tray.look(s, now=20) == []                       # still there: not again
    window.tray.look(old, now=30)
    assert window.tray.look(s, now=40) == []                       # flapping: not within half an hour
    window.tray.look(old, now=50)
    assert len(window.tray.look(s, now=4000)) == 1
    window.tray._clicked()
    assert window.isVisible() and window.current == "proposals"


def test_notifications_can_be_switched_off(window):
    s, _ = hidden_with_new_trouble(window)
    window.keep(notify=False)
    assert window.tray.look(s, now=10) == [] and window.tray.icon.said == []


def test_closing_keeps_watching_only_when_asked(window):
    window.tray.icon = FakeIcon()
    window.keep(stay=True)
    e = QCloseEvent()
    window.closeEvent(e)
    assert not e.isAccepted() and not window.isVisible() and len(window.tray.icon.said) == 1
    window.tray.open()
    window.closeEvent(QCloseEvent())
    assert len(window.tray.icon.said) == 1                          # explained once
    window.tray.open()
    window.keep(stay=False)
