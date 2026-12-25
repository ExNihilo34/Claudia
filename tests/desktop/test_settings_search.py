"""Ctrl+F on Settings filters rows to what was typed, and nothing else."""


def _open(window):
    window.go("settings")
    return window.pages["settings"]


def test_typing_hides_rows_that_do_not_match(window):
    page = _open(window)
    page.search.setText("text size")
    assert page.look.isVisibleTo(page) is False
    assert page.size.isVisibleTo(page) is True
    assert not page.none_found.isVisible()


def test_a_word_that_matches_nothing_shows_a_message(window):
    page = _open(window)
    page.search.setText("zzzzqqqqzzzz")
    assert page.none_found.isVisible()


def test_clearing_the_search_shows_everything_again(window):
    page = _open(window)
    page.search.setText("zzz")
    page.search.setText("")
    assert page.look.isVisibleTo(page) is True
    assert not page.none_found.isVisible()


def test_ctrl_f_focuses_the_search_box(window, qapp):
    page = _open(window)
    page.search.setText("quiet")
    window.activateWindow()
    qapp.processEvents()
    page.find()
    qapp.processEvents()
    assert page.search.hasFocus()


def test_a_money_field_and_a_discord_field_are_found_by_their_own_words(window):
    page = _open(window)
    page.search.setText("discord user id")
    w = page.inputs["env:OWNER_DISCORD_ID"]
    assert w.isVisibleTo(page)
    page.search.setText("one build")
    assert not w.isVisibleTo(page)


def test_opening_a_named_setting_clears_a_stale_search(window):
    page = _open(window)
    page.search.setText("quiet")
    page.open_item("Discord")
    assert page.search.text() == ""
    assert page.look.isVisibleTo(page) is True


def test_words_can_be_apart_and_in_any_order(window):
    page = _open(window)
    page.search.setText("size text")
    assert page.size.isVisibleTo(page) and not page.look.isVisibleTo(page)
