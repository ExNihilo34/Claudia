"""4.71.0: the week's page says whether it comes by itself, and leads to the choice."""

from .conftest import settle, until


def test_from_the_page_to_the_setting_and_back(window):
    window.go("history", "week")
    h, s = window.pages["history"], window.pages["settings"]
    h.tabs.setCurrentIndex(1)
    until(lambda: h.week.week is not None)
    assert h.week.by_itself.text() == "Get it every week…"
    h.week.by_itself.click()
    settle()
    box = s.inputs["schedule.week_message"]
    assert window.current == "settings" and box.currentText() == "Never"
    box.setCurrentIndex(box.findData("0 8"))
    assert "Never becomes Every Monday at 8 AM" in s.changed.text() and s.save()
    window.go("history")
    h.week.read()
    until(lambda: h.week.by_itself.text() == "Comes every Monday at 8 AM")
