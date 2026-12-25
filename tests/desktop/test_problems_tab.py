"""4.15.0: Logs opens on what keeps going wrong."""

from __future__ import annotations

from .conftest import settle, until


def test_from_a_count_to_a_request_or_out_of_sight(window, monkeypatch):
    window.go("logs")
    page = window.pages["logs"]
    until(lambda: page.plist.items.rows)
    top = page.plist.items.rows[0]
    assert top.data.agent == "NineS" and "map server did not answer" in page.p_text.text()
    asked = []
    monkeypatch.setattr(window, "request_change", lambda agent, text="": asked.append((agent, text)))
    page.p_fix.click()
    assert asked[0][0] == "NineS" and asked[0][1].startswith("Its log shows this problem ")
    n = len(page.plist.items.rows)
    page.p_hide.click()
    settle()
    assert len(page.plist.items.rows) == n - 1 and window.ui["aside"] == [top.key] and page.hidden.text() == "Show the one I set aside"
    page.hidden.setChecked(True)
    page.plist.pick(top.key)
    settle()
    assert len(page.plist.items.rows) == n and page.p_hide.text() == "Bring it back"
    page.p_hide.click()
    settle()
    assert window.ui["aside"] == [] and not page.hidden.isVisibleTo(page)


def test_find_it_in_the_log_shows_the_lines(window):
    window.go("logs")
    page = window.pages["logs"]
    until(lambda: page.plist.items.rows)
    page.plist.pick(page.plist.items.rows[0].key)
    settle()
    page.p_log.click()
    until(lambda: page.rows and page.shown())
    assert page.tabs.currentIndex() == 1 and page.agent.currentText() == "NineS"
    assert all("map server" in line for _, line in page.shown())
