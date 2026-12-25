"""4.64.0: a question from the small window, and its answer under it."""

from PySide6.QtCore import Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtTest import QTest

from claudia_desktop import core

from .conftest import settle, until


def small(window):
    window.small_window(True)
    settle()
    return window.mini


def ask(m, words):
    m.line.setFocus()
    m.line.setText(words)
    QTest.keyClick(m.line, Qt.Key.Key_Return)


def test_a_question_and_its_answer_stay_in_the_small_window(window):
    m = small(window)
    window.go("settings")
    before = m.height()
    ask(m, "Why did NineS fall over last night?")
    assert m.answer.isVisible() and m.words.text() == "Why did NineS fall over last night?" and m.line.text() == "" and m.height() > before
    assert m.how.text().startswith(("Sent", "Claudia is on it"))
    until(lambda: m.asked and not m.asked.open)
    settle()
    assert m.how.text() == "Answered" and "In the real app I answer" in m.words.text() and window.current == "settings"
    assert m.words.height() >= m.words.heightForWidth(m.words.width()), "nothing of the answer is cut off"
    QTest.keyClick(m.line, Qt.Key.Key_Escape)
    assert not m.answer.isVisible() and m.height() == before and window.mini is m, "Esc clears the answer first"


def test_the_answer_stays_when_the_list_becomes_a_strip(window):
    m = small(window)
    ask(m, "!fleet")
    until(lambda: m.asked and not m.asked.open)
    settle()
    words = m.words.text()
    m.turn.click()
    m = window.mini
    settle()
    assert m.strip and m.answer.isVisible() and m.words.text() == words and "**" not in words
    m.more.click()
    assert window.current == "ask"


def test_what_belongs_to_another_app_is_not_sent_and_the_words_stay(window):
    m = small(window)
    ask(m, "!restart Zapp")
    assert m.asked is None and m.how.text() == "Not sent" and "Zapp" in m.words.text() and m.line.text() == "!restart Zapp" and not m.more.isVisible()
    assert not [r for r in window.desk.requests if "Zapp" in r.text]


def test_a_long_answer_is_cut_and_leads_to_the_whole(window):
    m = small(window)
    m.asked = core.Request("x", "hello", "hello", 0.0, "answered", "word " * 400 + "\nSource: somewhere")
    m.tick()
    assert m.words.text().endswith("…") and len(m.words.text()) <= 701 and m.more.text() == "Read it all" and "Source" not in m.words.text()
    m.asked = core.Request("y", "hello", "hello", 0.0, "refused", "No agent named 'x'.")
    m.tick()
    assert m.how.text() == "Not done" and m._told[0] == "warn" and m.more.text() == "Conversation"


def test_at_the_lower_edge_it_makes_room_upwards_and_goes_back(window):
    m = small(window)
    area = QGuiApplication.primaryScreen().availableGeometry()
    y = area.bottom() - m.height() - 4
    m.move(m.x(), y)
    m.asked = core.Request("x", "hello", "hello", 0.0, "answered", "word " * 60)
    m.tick()
    assert m.y() < y and m.y() + m.height() <= area.bottom() + 1
    m.remember(True)
    assert window.ui["mini"]["y"] == y, "its own place is kept, not the one it moved to"
    m._clear()
    assert m.y() == y


def test_without_claudia_it_says_so(window):
    m = small(window)
    s = window.snap
    ready, s.claudia.ready, s.claudia.reason = s.claudia.ready, False, "Claudia is not running: she was closed."
    m.show_snapshot(s)
    assert not m.line.isEnabled() and m.line.placeholderText() == "Claudia is not running" and "she was closed" in m.line.toolTip()
    s.claudia.ready = ready
    m.show_snapshot(s)
    assert m.line.isEnabled() and m.line.placeholderText() == "Ask Claudia…"


def test_one_question_at_a_time(window):
    m = small(window)
    m.asked = core.Request("x", "first", "first", 0.0, "working")
    ask(m, "second")
    assert m.line.text() == "second" and "One question at a time" in m.how.text()
