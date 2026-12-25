"""4.48.0: the conversation shows what was asked in words, and where it came from."""

from claudia import inbox
from claudia_desktop.pages.ask import Bubble

from .conftest import settle, until


def test_the_conversation_speaks_plainly(window, home):
    pid = next(p["id"] for p in window.snap.proposals if p["id"].endswith("-a2051f"))           # its number holds the day the example was made
    inbox.record(home, "owner", f"!approve {pid}", via="app", device="iPhone")
    window.go("ask")
    page = window.pages["ask"]

    def mine():
        settle()
        page.refresh()
        return next((b for b in page.findChildren(Bubble) if b.text.text().startswith("Approve. NineS: ")), None)
    b = until(mine)
    assert "from your iPhone" in b.who.text() and b.text.toolTip() == f"!approve {pid}"
