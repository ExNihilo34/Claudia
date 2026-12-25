"""4.60.0: Ctrl+K also finds what happened, and opens it where it stands."""

from claudia import inbox, ownernote
from claudia_desktop.window import Palette

from .conftest import settle, until


def opened(window):
    box = Palette(window)
    box.show()
    until(lambda: box.past is not None)
    return box


def rows(box, words):
    box.box.setText(words)
    settle()
    return box.list.items.rows


def test_pages_first_then_what_happened_then_the_question(window):
    box = opened(window)
    assert all(not it.above for it in rows(box, "")) and not box.none.isVisible()
    got = rows(box, "summary")
    assert got[0].above.startswith("What happened (") and "NineS: Shorten the daily summary" in got[0].title and got[0].marks == ("summary",)
    assert got[-1].title == "Ask Claudia: “summary”" and got[-1].above
    got = rows(box, "backups")
    assert got[0].above == "Go to" and got[0].title == "Backups"
    assert not any(it.key.startswith("f") for it in rows(box, "s"))                    # one letter is in everything
    got = rows(box, "xylophone")
    assert box.none.isVisible() and [it.key for it in got] == ["ask"]


def pick(box, start, page):
    it = next(it for it in box.list.items.rows if (it.title == start or it.title.startswith(start + " ")) and it.key.startswith("f"))
    box.list.pick(it.key)
    box._go()
    until(lambda: box.app.current == page)
    settle()


def test_each_kind_opens_where_it_stands(window):
    inbox.record(window.home, "owner", "Where does the marzipan come from?")
    ownernote.save(window.home, "NineS", "No marzipan tips.")
    box = opened(window)
    assert [it.detail for it in rows(box, "marzipan")[:2]] == ["No marzipan tips.", "Where does the marzipan come from?"]
    pick(box, "You", "ask")
    assert window.current == "ask" and window.pages["ask"].search.text() == "marzipan"
    box = opened(window)
    rows(box, "marzipan")
    pick(box, "Your note about NineS", "fleet")
    assert window.current == "fleet" and window.pages["fleet"].agent == "NineS"
    box = opened(window)
    rows(box, "map cache")
    pick(box, "NineS: Warm the map cache", "proposals")
    assert window.current == "proposals" and window.snap.proposal(window.pages["proposals"].pid)["change"].startswith("Warm the map cache")


def test_a_version_opens_as_the_one_chosen_change_whatever_was_filtered_before(window):
    window.go("history", "NineS")
    page = window.pages["history"]
    page.search.setText("nothing like it")
    settle()
    box = opened(window)
    rows(box, "repeated snacks")
    pick(box, "Key 2.3.0", "history")
    cur = page.list.current()
    assert window.current == "history" and page.md.isVisible() and cur.title == "Key 2.3.0" and "snacks" in cur.detail


def test_a_question_goes_into_the_box_and_is_not_sent(window):
    box = opened(window)
    rows(box, "why is the sky blue")
    box._go()
    until(lambda: window.current == "ask")
    assert window.pages["ask"].box.toPlainText() == "why is the sky blue" and not window.desk.busy()


def test_closed_before_the_reading_was_done(window):
    box = Palette(window)
    box.close()
    box.deleteLater()
    settle()
    assert opened(window).past
