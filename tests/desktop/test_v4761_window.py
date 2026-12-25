"""4.76.1: what the window looked like with the Windows version of Qt: no parts that flash up by themselves, no holes in a page."""

from __future__ import annotations

import sys
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QBoxLayout, QVBoxLayout, QWidget

from claudia import one
from claudia_desktop.pages import tools, workshop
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


def test_the_start_buttons_run_the_start_file_itself(tmp_path, monkeypatch):
    """Both went through `start` with a title that Windows took for a program: nothing started, and the page said "Starting"."""
    ran, said = [], []
    monkeypatch.setattr(one, "own_window", lambda bat, env=None: ran.append(bat))
    monkeypatch.setattr(sys, "platform", "win32")
    monkeypatch.setattr(workshop, "confirm", lambda *_a, **_k: True)
    mine, scout = tmp_path / "start_claudia.bat", tmp_path / "start_scout.bat"
    mine.write_text("@echo off\n", encoding="utf-8")
    app = SimpleNamespace(home=tmp_path, demo=False, toast=lambda words, tone: said.append(words), snap=SimpleNamespace(claudia=SimpleNamespace(ready=False)))
    tools.ToolsPage._start(SimpleNamespace(app=app))
    workshop.WorkshopView.start(SimpleNamespace(app=app, guest=lambda: SimpleNamespace(name="Scout", start=scout)))
    assert ran == [mine, scout] and said[0].startswith("Starting Claudia.") and said[1] == "Starting Scout."
