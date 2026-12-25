"""4.76.1: what the window looked like with the Windows version of Qt: no parts that flash up by themselves, no holes in a page."""

from __future__ import annotations

import pytest
from PySide6.QtWidgets import QBoxLayout, QVBoxLayout, QWidget

from claudia_desktop.widgets import Banner, reveal

from .conftest import settle


def test_a_notice_without_a_place_waits_for_it(qapp):
    page = QWidget()
    lay = QVBoxLayout(page)
    for words in ("Zapp has not answered for an hour.", ""):
        b = Banner(words, "bad")
        assert not b.isVisible()                         # as a window of its own it would be
        lay.addWidget(b)
    late = Banner("")
    late.show_text("Said before it had a place.")
    assert not late.isVisible()
    lay.addWidget(late)
    page.show()
    settle()
    assert [lay.itemAt(i).widget().isVisible() for i in range(3)] == [True, False, True]
    reveal(late, False)
    assert not late.isVisible()
    page.close()


@pytest.mark.parametrize("page, flow", [("fleet", "flow"), ("proposals", "sides")])
def test_in_a_tall_window_no_hole_between_the_parts(window, page, flow):
    window.resize(1100, 1500)
    if page == "fleet":
        window.go("fleet", "Morpheus")
    else:
        window.go(page)
    settle()
    box: QBoxLayout = getattr(window.pages[page], flow)
    first = box.itemAt(0).widget()
    assert box.direction() == QBoxLayout.Direction.TopToBottom
    assert abs(first.height() - first.heightForWidth(first.width())) <= 2
