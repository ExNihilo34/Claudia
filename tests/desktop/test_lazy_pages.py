"""Only the pages someone looks at (plus the two that watch in the background) are built up front."""
from claudia_desktop.window import EAGER, PAGES


def test_only_the_eager_pages_exist_at_first(window):
    # the snapshot already arrived in the fixture, which only ever touches the current page (fleet) plus the eager ones
    have = {k for k in window.pages if dict.__contains__(window.pages, k)}
    assert EAGER <= have


def test_visiting_a_page_builds_it_once(window):
    assert not dict.__contains__(window.pages, "history")
    window.go("history")
    page = window.pages["history"]
    window.go("fleet")
    window.go("history")
    assert window.pages["history"] is page


def test_every_page_title_is_offered_in_the_palette_without_building_them(window):
    from claudia_desktop.window import Palette
    before = {k for k in window.pages if dict.__contains__(window.pages, k)}
    p = Palette(window)
    titles = {it.title for it in p._everything() if it.key.startswith("p")}
    assert {c.title for c in PAGES} <= titles
    after = {k for k in window.pages if dict.__contains__(window.pages, k)}
    assert before == after
    p.reject()


def test_closing_only_asks_the_pages_that_were_opened(window, qapp):
    window.go("tools")
    assert not dict.__contains__(window.pages, "logs")
    window._quitting = True
    window.close()
    assert not dict.__contains__(window.pages, "logs")


def test_switching_the_look_keeps_working_with_lazy_pages(window):
    window.go("settings")
    window.set_look(size=110)
    window._rebuild()
    assert "settings" in window.pages and window.pages["settings"] is not None
    assert "builder" in window.pages
