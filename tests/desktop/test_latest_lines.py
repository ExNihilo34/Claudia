"""4.55.0: with room for it, the Fleet page shows what an agent is doing right now, and a conversation stays in a column."""

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from claudia_desktop import core
from claudia_desktop.pages.fleet import TAIL

from .conftest import settle, until

LOG = """2026-12-24 21:05:00,120 INFO nines.main: itinerary saved
not a line of its own
2026-12-24 21:06:00 WARNING nines.net: slow answer
2026-12-24 21:07:00 ERROR nines.main: could not save
Traceback (most recent call last):
  File "x.py", line 3, in save
    open(path)
PermissionError: [Errno 13] in use
2026-12-24 00:07:00 INFO token is sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789
2026-13-99 88:99:00 INFO an impossible time
"""


def test_the_newest_lines_in_plain_words(tmp_path):
    f = tmp_path / "nines.log"
    f.write_text(LOG, encoding="utf-8")
    got = core.log_tail(f)
    assert got[0] == ("9:05 PM", "itinerary saved", "") and got[1] == ("9:06 PM", "slow answer", "warn")
    assert got[2] == ("9:07 PM", "could not save (PermissionError: [Errno 13] in use)", "bad")
    assert got[3][0] == "12:07 AM" and "abcdefghijklmnop" not in got[3][1] and len(got) == 4
    assert core.log_tail(f, 1) == got[-1:] and core.log_tail(tmp_path / "none.log") == []


def test_the_last_error_reads_like_a_sentence():
    now = core.datetime.now().astimezone().replace(microsecond=0)
    assert core.in_words(f"{now:%Y-%m-%d %H:%M:%S} ERROR nines.main: could not save") == f"could not save (today, {core.clock(now)})"
    assert core.in_words("none in the recent log") == "none in the recent log" and core.in_words("") == "" and core.in_words(None) == ""
    assert core.in_words("2026-12-24 21:07:00 ERROR") == "2026-12-24 21:07:00 ERROR"           # nothing left to say: as it is


def test_only_where_there_is_room_and_never_another_agents_lines(window):
    window.go("fleet")
    page = window.pages["fleet"]
    window.resize(1200, 800)
    settle()
    assert not page.tail.isVisible()
    window.resize(2000, 1100)
    until(lambda: page.tail.isVisible())
    assert len(page.tail.lines) == TAIL and any(t == "bad" and "map server" in w for _c, w, t in page.tail.lines) and page.tail_head.isVisible()
    page.open_item("Key")
    assert not any("map server" in w for _c, w, _t in page.tail.lines)                  # at once, before the new ones are read
    until(lambda: page.tail.isVisible())
    assert any("food log saved" in w for _c, w, _t in page.tail.lines)
    page.open_item("Kelevra")                                                            # lives on another computer
    settle()
    assert not page.tail.isVisible() and not page.tail_head.isVisible()
    page.open_item("Zapp")
    until(lambda: page.tail.isVisible())
    page.tail.grab()
    QTest.mouseClick(page.tail, Qt.MouseButton.LeftButton, pos=page.tail.rect().center())
    assert window.current == "logs"


def test_the_keyboard_opens_the_log_too(window):
    window.go("fleet")
    page = window.pages["fleet"]
    window.resize(2000, 1100)
    until(lambda: page.tail.isVisible())
    assert page.tail.accessibleName() and page.tail.accessibleDescription()
    window.activateWindow()
    page.tail.setFocus()
    settle()
    QTest.keyClick(page.tail, Qt.Key.Key_Return)
    assert window.current == "logs"


def test_a_conversation_stays_in_a_readable_column(window):
    window.go("ask")
    page = window.pages["ask"]
    for width, whole in ((1200, True), (3440, False)):
        window.resize(width, 900)
        settle()
        m = page.lay.contentsMargins()
        assert m.left() == m.right() and (m.left() < 30) == whole
        assert page.width() - 2 * m.left() <= 1240 or whole
