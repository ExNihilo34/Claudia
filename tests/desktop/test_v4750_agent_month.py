"""4.75.0: the last 30 days on an agent's own page."""

from claudia_desktop.pages.history import MONTH

from .conftest import settle, until


def _open(window, name):
    window.go("fleet", name)
    p = window.pages["fleet"]
    settle()
    return p


def test_seven_days_become_thirty_and_back_and_the_choice_stays(window):
    p = _open(window, "NineS")
    assert p.week_head.text() == "Last 7 days" and not p.week.isHidden() and p.month.isHidden() and p.compare.isHidden()
    p.longer.click()
    assert until(lambda: not p.month.isHidden())
    assert p.week_head.text() == "Last 30 days" and p.week.isHidden() and len(p.month.days) == 30
    assert "% of the time it should be" in p.week_words.text() and p.longer.accessibleName() == "Show the last 7 days"
    assert window.ui["days"] == "month"
    p.longer.click()
    assert p.month.isHidden() and not p.week.isHidden() and window.ui["days"] == "week"


def test_a_day_says_what_it_was_like_and_the_next_agent_starts_without_one(window):
    p = _open(window, "NineS")
    p.longer.click()
    assert until(lambda: not p.month.isHidden())
    i = next(i for i, d in enumerate(p.month.days) if d.downs)
    p.month._go(i)
    assert p.week_words.text() == f"{p.month.days[i].title()}: {p.month.days[i].words()}."
    window.go("fleet", "Zapp")
    assert until(lambda: p.month_of == "Zapp")
    assert p.month.at == -1 and p.week_words.text() == "No trouble."


def test_an_answer_for_an_agent_that_is_no_longer_shown_is_not_shown(window):
    p = _open(window, "NineS")
    p.longer.click()
    assert until(lambda: p.month_of == "NineS")
    row = p._row
    window.go("fleet", "Zapp")
    assert until(lambda: p.month_of == "Zapp")
    p._show_month("NineS", type("M", (), {"rows": [row]})())
    assert p._row.name == "Zapp" and p.month_of == "Zapp"


def test_an_agent_on_another_computer_has_no_days_here(window):
    p = _open(window, "NineS")
    p.longer.click()
    away = next(c["name"] for c in window.snap.cards if c["state"] == "elsewhere")
    window.go("fleet", away)
    settle()
    assert all(w.isHidden() for w in (p.week_head, p.longer, p.compare, p.week, p.month, p.week_words))


def test_from_one_agent_to_all_of_them(window):
    p = _open(window, "NineS")
    p.longer.click()
    assert until(lambda: not p.compare.isHidden())
    p.compare.click()
    assert window.pages["history"].tabs.currentIndex() == MONTH
