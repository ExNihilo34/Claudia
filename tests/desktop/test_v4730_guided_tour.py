"""4.73.0: the tour walks through the window, one thing after the other, on the page where it lives."""

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from claudia import highlights
from claudia_desktop.tour_view import TourSheet

from .conftest import settle, until


def test_from_the_first_to_the_last(window):
    bar, all_ = window.tour, highlights.since(None)
    assert not bar.isVisible()
    bar.begin(all_)
    for i, h in enumerate(all_):
        settle()
        assert bar.isVisible() and bar.title.text() == h.title and bar.count.text() == f"{i + 1} of {len(all_)}" and window.focusWidget() is bar.next
        assert not h.page or window.current == h.page
        assert bar.back.isEnabled() is (i > 0) and bar.next.text() == ("Done" if i + 1 == len(all_) else "Next")
        QTest.keyClick(bar.next, Qt.Key.Key_Space)
    assert not bar.isVisible()


def test_back_end_and_a_new_look_in_the_middle(window):
    window.tour.begin(highlights.since(None), 3)
    window.tour.back.click()
    assert window.tour.at == 2
    window.go("logs")
    before = window.tour.count.font().pixelSize()
    window.set_look(size=115)
    until(lambda: window.tour.count.font().pixelSize() != before and window.tour.isVisible())
    assert window.tour.at == 2 and window.current == "logs", "it stands where it was, and moves nobody"
    window.toast("Saved.")
    settle()
    box = window.toast_box
    assert box.y() + box.height() <= box.parentWidget().height() - window.tour.height()
    window.tour.over.click()
    assert not window.tour.isVisible()
    window.set_look(size=100)
    settle()
    assert not window.tour.isVisible()


def test_the_list_begins_it_at_the_first_or_at_the_chosen_one(window, answer):
    page = window.pages["fleet"]
    answer(yes=True)
    page.show_tour()
    assert window.tour.isVisible() and window.tour.at == 0
    window.tour.end()
    answer(yes=False)
    page.show_tour()
    assert not window.tour.isVisible()
    answer(yes=True, fill=lambda s: s._go(s.seen[4]) if isinstance(s, TourSheet) else None)
    page.show_tour()
    assert window.tour.at == 4


def test_an_answer_for_a_page_that_was_drawn_anew_is_asked_for_again(window, monkeypatch):
    """Found while testing the tour: a new text size while a page was still reading was an error, and the page stayed empty."""
    import logging

    from claudia_desktop.worker import gone
    window.go("logs")
    until(lambda: not window.worker.waiting)
    old = window.pages["logs"]
    wrong, asked = [], []
    monkeypatch.setattr(logging.getLogger("claudia_desktop"), "error", lambda *a, **k: wrong.append(a))
    window.worker.run("slow", lambda: __import__("time").sleep(.5), lambda _: old.hidden.setText("too late"))
    window._rebuild()
    monkeypatch.setattr(type(old), "opened", lambda self: asked.append(self))
    until(lambda: asked)
    assert asked == [window.pages["logs"]] and window.pages["logs"] is not old and not wrong
    assert gone(RuntimeError("Internal C++ object (X) already deleted.")) and not gone(RuntimeError("no")) and not gone(ValueError("already deleted"))
