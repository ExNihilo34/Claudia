"""4.12.0: the Spending page says what the money bought and leaves out what says nothing."""

from __future__ import annotations


def test_the_spending_page(window):
    page = window.pages["spending"]
    window.go("spending")
    assert "2 finished versions for $4.25, about $2.12 each." in page.bought_words.text()
    assert "$2.40 went into a build that is not finished." in page.bought_words.text()
    assert page.steps.accessibleName().startswith("Spent per step. Writing the code: $")
    assert "gpt-5.6-sol" in page.unused.text() and "claude-opus-5-5" not in page.unused.text()
    assert page.models.count() == 2
