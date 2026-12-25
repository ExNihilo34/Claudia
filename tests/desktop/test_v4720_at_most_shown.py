"""4.72.0: Settings and Spending say what the limits come to."""

from .conftest import settle


def test_it_moves_with_the_limits(window):
    window.go("settings")
    p = window.pages["settings"]
    assert p.most_words.text().startswith("Together at most $95.00 in one month. What you build") and not p.most_note.isVisible()
    p.inputs["limits.weekly_evolve_budget_usd"].setValue(20)
    assert p.most_words.text().startswith("Together at most $120.00 in one month, $95.00 until now.") and p.most.said == ["$100.00", "$10.00", "$10.00"]
    p.inputs["env:CLAUDIA_WRITER"].setCurrentIndex(1)
    assert p.most.said[-1] == "$0.00"
    p.load()
    p.inputs["limits.job_cap_usd"].setValue(16)
    settle()
    assert p.most_note.isVisible() and "may cost more than all builds in a week together" in p.most_note.text.text()
    assert "spend more" not in p.changed.text() and not p.changed.property("tone"), "a limit that stops every build is no warning about spending"
    p.inputs["limits.job_cap_usd"].setValue(0)
    assert "above zero" in p.most_note.text.text()
    p.load()
    assert not p.most_note.isVisible()


def test_spending_says_the_same_number(window):
    window.refresh()
    window.go("spending")
    settle()
    assert window.snap.at_most == 95 and "at most $95.00 in one month" in window.pages["spending"].sub.text()
