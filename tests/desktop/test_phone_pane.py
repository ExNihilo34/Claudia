"""4.46.0: the iPhone on the Settings page: the switch, the sheet with the QR code, the phones that are in."""

from __future__ import annotations

import json
import urllib.request

import pytest
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QPushButton

from claudia import phone
from claudia_desktop.phone_view import ConnectSheet

from .conftest import settle, until


@pytest.fixture
def pane(window):
    window.go("settings")
    settle()
    page = window.pages["settings"]
    page.open_item("iPhone")
    settle()
    return page.phone


def come_in(home, code: str) -> str:
    s = phone.state(home)
    r = urllib.request.Request(f"http://{s['host']}:{s['port']}/v1/pair", method="POST", data=json.dumps({"code": code, "device": "My iPhone"}).encode())
    with urllib.request.urlopen(r, timeout=10) as x:
        return json.loads(x.read())["token"]


def test_off_until_it_is_switched_on(window, pane, home):
    assert not pane.on.isChecked() and pane.text.text() == "Off. No phone can reach Claudia."
    pane.on.setFocus()
    QTest.keyClick(pane.on, Qt.Key.Key_Space)
    assert phone.wanted(home)["on"] is True
    until(lambda: pane.look() or pane.text.text().startswith("Open on 127.0.0.1"))
    QTest.keyClick(pane.on, Qt.Key.Key_Space)
    until(lambda: phone.state(home).get("why") == "off")
    pane.look()
    assert pane.text.text() == "Off. No phone can reach Claudia."


def test_the_sheet_shows_the_code_and_notices_the_phone(window, pane, home):
    s = ConnectSheet(window)
    s.show()
    until(lambda: s.shown)
    assert s.square.dots and s.shown.startswith("claudia://pair?host=127.0.0.1&port=") and f"code={s.code}" in s.shown
    assert s.typed.text() == s.code and s.where.text().startswith("127.0.0.1 : ") and s.left.text().startswith("Works once, for 4:5")
    assert s.square.accessibleName() and s.fresh.text() == "New code"
    old = s.code
    s.renew()
    assert s.code != old and phone.wanted(home)["pair"]
    until(lambda: s.shown and s.code in s.shown)
    come_in(home, s.code)
    until(lambda: "My iPhone is connected." in s.head.text())
    assert not s.box.isVisible() and s.height() < 330
    s.accept()
    settle()
    assert not phone.wanted(home).get("pair"), "the code is gone with the sheet"


def test_a_code_that_ran_out(window, pane, home):
    s = ConnectSheet(window)
    until(lambda: s.look() or s.shown)
    s.until = s.until.replace(year=2020)
    s.look()
    assert s.head.text() == "This code has run out. Ask for a new one." and not s.square.dots and s.typed.text() == "…"
    s.reject()


def test_the_phones_are_listed_and_can_be_removed(window, pane, home, answer):
    code, _ = phone.new_code(home)
    until(lambda: phone.state(home).get("host"))
    come_in(home, code)
    pane.look()
    settle()
    gone = next(b for b in pane.findChildren(QPushButton) if b.accessibleName() == "Remove My iPhone")
    seen = answer(yes=True)
    QTest.mouseClick(gone, Qt.MouseButton.LeftButton)
    settle()
    assert seen[0].windowTitle() == "Remove My iPhone?" and phone.state(home)["phones"] == []
    assert not any(b.accessibleName() == "Remove My iPhone" for b in pane.findChildren(QPushButton))


def test_the_pane_is_found_by_searching(window, pane):
    page = window.pages["settings"]
    page.search.setText("tailscale")
    settle()
    assert pane.isVisible()
    page.search.setText("oracle")
    settle()
    assert not pane.isVisible()
    page.search.setText("")


def test_when_nobody_comes_the_sheet_says_what_may_be_in_the_way(window, pane, home, monkeypatch):
    """4.47.0: the Windows firewall, with one button that opens one port."""
    from datetime import timedelta

    from claudia_desktop import phone_view
    monkeypatch.setattr(phone_view, "windows", lambda: True)
    monkeypatch.setattr(window, "demo", False)
    asked, there = [], [False]
    monkeypatch.setattr(phone, "let_through", lambda port: asked.append(port) or True)
    monkeypatch.setattr(phone, "rule_there", lambda port: there[0])
    monkeypatch.setattr(phone_view.time, "sleep", lambda s: None)
    s = ConnectSheet(window)
    s.show()
    until(lambda: s.shown)
    assert s.ask.text().startswith("If Windows asks") and not s.through.isVisible()
    s.opened -= timedelta(seconds=30)
    s.look()
    assert s.ask.text().startswith("Nothing has reached this computer yet.") and s.through.isVisible()
    QTest.mouseClick(s.through, Qt.MouseButton.LeftButton)
    until(lambda: "did not add the rule" in s.ask.text())
    there[0] = True
    QTest.mouseClick(s.through, Qt.MouseButton.LeftButton)
    until(lambda: s.ask.text().startswith("Windows lets your iPhone through now."))
    assert asked == [phone.state(home)["port"]] * 2 and not s.through.isVisible()
    s.accept()


def test_the_sheet_says_when_the_phone_is_at_the_door(window, pane, home, engine):
    s = ConnectSheet(window)
    s.show()
    until(lambda: s.shown)
    engine.phone.knocked("100.70.1.2")
    s.look()
    assert s.head.text() == "Your iPhone reaches this computer. Now it needs the code."
    s.reject()
