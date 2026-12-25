"""4.49.0: a wide screen is used: panes in columns, names near their values, and what came before beside a proposal."""

from datetime import datetime, timedelta

import pytest
from PySide6.QtCore import QRect
from PySide6.QtWidgets import QBoxLayout, QLabel, QWidget

from claudia_desktop import core
from claudia_desktop.widgets import Columns, Facts

from .conftest import settle


class Block(QLabel):
    def __init__(self, h: int):
        super().__init__("x")
        self.setFixedHeight(h)


def lay(heights, width, **kw):
    w = QWidget()
    c = Columns(10, 300, **kw)
    w.setLayout(c)
    blocks = [Block(h) for h in heights]
    for b in blocks:
        c.addWidget(b)
    w.resize(width, 2000)
    w.show()
    settle()
    return w, c, blocks


@pytest.mark.parametrize("width, n", [(300, 1), (609, 1), (610, 2), (919, 2), (920, 3), (3000, 3)])
def test_as_many_columns_as_fit(qapp, width, n):
    w, c, blocks = lay([100, 100, 100, 100, 100, 100], width)
    assert c.columns(width) == n and len({b.x() for b in blocks}) == n
    w.close()


def test_the_order_goes_down_each_column_and_the_columns_are_even(qapp):
    w, c, b = lay([50, 60, 200, 40, 150, 30], 920)
    places = [(x.x(), x.y()) for x in b]
    assert places == sorted(places), "column by column, from top to bottom, in the order of the keyboard"
    assert c.heightForWidth(920) == max(x.y() + x.height() for x in b) == 240, "no other way to share them out is shorter"
    assert all(not QRect(x.geometry()).intersects(y.geometry()) for x in b for y in b if x is not y)
    w.close()


def test_hidden_panes_leave_no_hole(qapp):
    w, c, b = lay([50, 60, 70], 920)
    b[0].hide()
    settle()
    assert (b[1].x(), b[1].y()) == (0, 0) and c.columns(920) == 2
    b[1].hide()
    b[2].hide()
    assert c.heightForWidth(920) == 0
    w.close()


def test_names_stay_near_their_values(qapp):
    f = Facts([("When", "now"), ("A fairly long name for a fact (7 days)", "x")])
    f.resize(2600, 200)
    f.show()
    settle()
    assert f.values[0].x() < 260
    f.resize(600, 200)
    settle()
    assert 160 < f.values[0].x() < 200
    f.resize(200, 300)
    settle()
    assert f.values[0].x() == f.names[0].x() and f.values[0].y() > f.names[0].y()
    f.close()


def test_settings_and_tools_use_the_width(window):
    window.resize(3440, 1440)
    settle()
    window.go("settings")
    settle()
    page = window.pages["settings"]
    assert len({g.x() for g in page.groups.values()}) == 3 and page.scroll.verticalScrollBar().maximum() == 0, "everything at once"
    page.open_item("Keys")
    window.resize(1100, 760)
    settle()
    assert len({g.x() for g in page.groups.values()}) == 1
    page.open_item("Keys")
    settle()
    top = page.groups["Keys"].mapTo(page.scroll.viewport(), page.groups["Keys"].rect().topLeft()).y()
    assert 0 <= top < page.scroll.viewport().height()


def test_what_came_before_stands_beside_a_proposal(window):
    window.go("proposals")
    page = window.pages["proposals"]
    window.resize(3440, 1440)
    settle()
    assert page.sides.direction() == QBoxLayout.Direction.LeftToRight and page.history.mapTo(page, page.history.rect().topLeft()).x() > page.facts.mapTo(page, page.facts.rect().topLeft()).x() + 400
    window.resize(1280, 820)
    settle()
    assert page.sides.direction() == QBoxLayout.Direction.TopToBottom


def test_today_and_yesterday():
    now = datetime.now().astimezone()
    noon = now.replace(hour=12, minute=0, second=0, microsecond=0)
    assert core.when(noon) == "today, 12:00 PM" and core.when(noon - timedelta(days=1)) == "yesterday, 12:00 PM"
    old = noon - timedelta(days=3)
    assert core.when(old.isoformat()) == f"{old:%b %d}, 12:00 PM" and core.when(None) == ""


def test_changes_of_one_version_stand_under_one_heading(window):
    window.go("fleet", "NineS")
    settle()
    page = window.pages["fleet"]
    texts = [x.text() for x in page.recent.parentWidget().findChildren(QLabel) if x.isVisible()]
    heads = [t for t in texts if "  2." in t]
    assert heads and len(heads) == len(set(heads))
