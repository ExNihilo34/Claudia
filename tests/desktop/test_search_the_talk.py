"""4.52.0: Ctrl+F looks through everything that was said, and an answer has the next step under it."""

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from claudia_desktop.pages.ask import Bubble

from .conftest import settle, until


def _bubbles(page):
    return [b.text.text() for b in page.scroll.widget().findChildren(Bubble)]


def _press(page, words):
    next(b for b in page.scroll.widget().findChildren(QPushButton) if b.text() == words).click()


def test_find_and_back_again(window):
    window.go("ask")
    page = window.pages["ask"]
    until(lambda: _bubbles(page))
    every = _bubbles(page)
    window.activateWindow()
    page.find()
    settle()
    QTest.keyClicks(page.search, "nines QUIET")
    until(lambda: page.found)
    assert _bubbles(page) == [] and "Nothing here" in page.wait.text()
    page.search.setText("nines why")
    until(lambda: page.found and page.found[0] == "nines why")
    assert _bubbles(page) == ["Why is NineS not answering?"] and "1 message with these words" in page.wait.text()
    window.refresh()
    settle()
    assert _bubbles(page) == ["Why is NineS not answering?"]                    # a refresh does not end the search
    page.search.setFocus()
    QTest.keyClick(page.search, Qt.Key.Key_Escape)
    settle()
    assert _bubbles(page) == every and page.search.text() == "" and page.box.hasFocus()


def test_sending_ends_the_search(window):
    window.go("ask")
    page = window.pages["ask"]
    page.search.setText("nines")
    until(lambda: page.found)
    page.send("!queue")
    assert page.found is None and page.search.text() == "" and "What waits for me?" in _bubbles(page)


def test_the_next_step_is_under_the_newest_answer(window, answer):
    window.go("ask")
    page = window.pages["ask"]
    until(lambda: any(b.text() == "Open NineS" for b in page.scroll.widget().findChildren(QPushButton)))
    seen = answer(yes=False)
    _press(page, "Restart NineS…")
    assert seen and "Restart NineS?" in seen[0].windowTitle() and not window.desk.requests       # it asks, and No is no
    _press(page, "Open NineS")
    assert window.current == "fleet" and window.pages["fleet"].agent == "NineS"
    window.go("ask")
    page.send("!queue")
    until(lambda: not window.desk.busy() and any(b.text() == "Open Proposals" for b in page.scroll.widget().findChildren(QPushButton)))
    _press(page, "Open Proposals")
    assert window.current == "proposals"
