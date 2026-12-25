"""4.14.0: the way back stands beside the reason to take it."""

from __future__ import annotations

from claudia_desktop.pages import fleet

from .conftest import until


def test_a_new_version_that_does_worse_offers_the_way_back(window, monkeypatch):
    page = window.pages["fleet"]
    page.open_item("Key")
    until(lambda: page.care.action.isVisibleTo(page))
    assert "a problem 3 times that the week before did not have" in page.care.text.text()
    assert page.care.action.text() == "Go back to 2.2.0…"
    assert any(i.title == "Key: a look at 2.3.0" for i in page.needs.items.rows)
    sent = []
    monkeypatch.setattr(window, "send", lambda text, what="": sent.append(text))
    monkeypatch.setattr(fleet, "confirm", lambda *a, **k: False)
    page.care.action.click()
    assert sent == []
    monkeypatch.setattr(fleet, "confirm", lambda *a, **k: True)
    page.care.action.click()
    assert sent == ["!rollback Key 2.2.0"]
    page.open_item("Zapp")
    assert not page.care.isVisibleTo(page)
