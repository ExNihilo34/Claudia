"""The real window against the demo fleet: every page, both looks, and the clicks that matter."""

import json

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QAccessible
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QComboBox, QLineEdit, QPlainTextEdit, QPushButton, QWidget

from claudia_desktop import theme
from .conftest import settle, until


def press(page: QWidget, name: str) -> None:
    b = next(b for b in page.findChildren(QAbstractButton) if b.isVisible() and (b.text() == name or b.accessibleName() == name))
    assert b.isEnabled(), f"{name} is greyed out: {b.toolTip()}"
    QTest.mouseClick(b, Qt.MouseButton.LeftButton)


def status(w, pid: str) -> str:
    w.refresh()
    p = w.snap.proposal(pid)
    return p["status"] if p else ""


def pick(w, state: str) -> dict:
    p = next(p for p in w.snap.proposals if p["status"] == state)
    w.go("proposals", p["id"])
    settle()
    return p


@pytest.mark.parametrize("look,size,dims", [("dark", 100, (1280, 820)), ("light", 100, (640, 480)), ("light", 175, (1366, 768)), ("dark", 90, (3440, 1440))])
def test_every_page_draws_and_fits(window, qapp, look, size, dims):
    window.set_look(theme=look, size=size)
    settle()
    window.resize(*dims)
    for key, page in list(window.pages.items()):
        window.go(key)
        settle()
        assert window.width() <= dims[0] and window.height() <= dims[1], f"{key} forces the window to {window.width()}x{window.height()}"
        assert page.width() + window.rail.width() <= window.width()
        for b in page.findChildren(QPushButton):
            if b.isVisible() and b.text():
                assert b.width() >= b.fontMetrics().horizontalAdvance(b.text()), f"{key}: '{b.text()}' is cut off"


def test_every_control_has_a_name_and_can_be_reached_by_keyboard(window, qapp):
    nameless = []
    for key in list(window.pages):
        window.go(key)
        settle()
        for kind in (QAbstractButton, QLineEdit, QPlainTextEdit, QComboBox, QAbstractSpinBox):
            for w in window.pages[key].findChildren(kind):
                if not w.isVisible() or w.objectName().startswith("qt_") or isinstance(w.parent(), (QAbstractSpinBox, QComboBox, QLineEdit)):
                    continue
                a = QAccessible.queryAccessibleInterface(w)
                if not a.text(QAccessible.Text.Name).strip():
                    nameless.append(f"{key}: {type(w).__name__}")
                if w.isEnabled() and w.focusPolicy() == Qt.FocusPolicy.NoFocus:
                    nameless.append(f"{key}: {w.accessibleName() or type(w).__name__} cannot take the focus")
    assert not nameless, nameless


def test_shortcuts_move_between_pages(window):
    window.activateWindow()
    assert QTest.qWaitForWindowActive(window)
    for i, key in enumerate(window.pages):
        QTest.keyClick(window, Qt.Key(Qt.Key.Key_1 + i), Qt.KeyboardModifier.ControlModifier)
        assert window.current == key


def test_approve_builds_and_waits_for_the_owner(window, answer):
    seen = answer(yes=True)
    p = pick(window, "awaiting_approval")
    press(window.pages["proposals"], "Approve")
    assert len(seen) == 1                                   # it asked first
    until(lambda: status(window, p["id"]) in ("approved", "building", "built"))
    assert until(lambda: status(window, p["id"]) == "built")


def test_saying_no_in_the_question_sends_nothing(window, home, answer):
    answer(yes=False)
    p = pick(window, "awaiting_approval")
    press(window.pages["proposals"], "Approve")
    assert not window.desk.requests and status(window, p["id"]) == "awaiting_approval"


def test_switch_on(window, answer):
    answer(yes=True)
    p = pick(window, "built")
    press(window.pages["proposals"], "Switch on")
    until(lambda: status(window, p["id"]) == "shipped")


def test_request_a_change_reaches_claudia(window, answer):
    def fill(d):
        d.findChild(QComboBox).setCurrentText("Key")
        d.findChild(QPlainTextEdit).setPlainText("show the week plan on\none page")
    answer(fill=fill)
    n = len(window.snap.proposals)
    window.request_change("Key")
    r = window.desk.requests[-1]
    assert r.text == "!evolve Key: show the week plan on one page"
    until(lambda: not r.open)
    assert r.state == "answered", r.reply
    until(lambda: (window.refresh(), len(window.snap.proposals) > n)[1])


def test_nothing_is_sent_while_claudia_is_off(window, engine, home):
    engine.listening = False
    from claudia_desktop import demo
    demo.beat(home / "health.json", "4.0.0", 900)
    until(lambda: (window.refresh(), not window.snap.claudia.ready)[1])
    pick(window, "awaiting_approval")
    b = next(b for b in window.pages["proposals"].findChildren(QPushButton) if b.text() == "Approve")
    assert not b.isEnabled() and "not running" in b.toolTip()
    assert window.send("!queue") is None and not window.desk.requests


def test_emergency_stop_works_even_when_claudia_is_off(window, engine, home, answer):
    engine.listening = False
    answer(yes=True)
    window.go("fleet")
    window.estop(["zapp", "meowth"])
    assert (home.parent / "Meowth" / "HALT").exists()
    assert (home.parent / "Zapp" / "data" / "control" / "stop.request").exists()


def test_ask_a_question_and_read_the_answer(window):
    window.go("ask")
    page = window.pages["ask"]
    page.send("how is everyone?")
    until(lambda: not window.desk.busy())
    until(lambda: any("demo" in x.lower() for x in _words(page)))


def _words(page):
    from PySide6.QtWidgets import QLabel
    return [x.text() for x in page.findChildren(QLabel)]


def test_settings_save_and_survive_a_change_of_look(window, home, qapp):
    window.go("settings")
    page = window.pages["settings"]
    where = "evolve.monthly_topup_allowance_usd"
    from claudia_desktop.settings_files import FIELDS
    page._set(FIELDS[where], 3.5)
    page._touch()
    window.set_look(theme="light")
    until(lambda: window.pages["settings"] is not page)
    page = window.pages["settings"]
    assert page.changes() == {where: 3.5}                   # typed, not saved, still there
    assert page.save()
    from claudia.config import load_settings
    assert load_settings(home).monthly_topup_allowance == 3.5 and not page.changes()


def test_agent_words_are_never_read_as_markup(window, home):
    f = next((home / "proposals" / "queue").glob("*.json"))
    d = json.loads(f.read_text(encoding="utf-8"))
    d["change"], d["status"] = "<b>bold</b> <img src='http://example.invalid/x.png'>", "awaiting_approval"
    f.write_text(json.dumps(d), encoding="utf-8")
    until(lambda: (window.refresh(), window.snap.proposal(d["id"])["change"] == d["change"])[1])
    window.go("proposals", d["id"])
    assert window.pages["proposals"].change.text() == d["change"]
    assert window.pages["proposals"].change.textFormat() == Qt.TextFormat.PlainText


def test_text_size_steps_stay_inside_the_list(window, qapp):
    for _ in range(9):
        window._zoom(1)
        settle()
        settle()
    assert theme.T.size == theme.SIZES[-1]


def test_a_practice_build_from_first_question_to_finished_agent(window, answer):
    """The builder page end to end, with pretend models: talk, answer the questions, build, open the result."""
    window.go("builder")
    page = window.pages["builder"]
    until(lambda: page.manager is not None)
    answer(yes=True)
    page.plan()
    s = until(lambda: page.view.session)
    assert s.mock                                                     # the demo can only practise
    for text in ("I need a word counter", "yes", "/done", "none", "yes"):
        until(lambda: s.pending, 30)
        assert s.answer(text)
    until(lambda: s.status in ("done", "error"), 60)
    assert s.status == "done", s.snapshot()
    page.view.pump()
    settle()
    assert any("WordCount" in x for x in _words(page.view))
    window.set_look(theme="light")                                    # the finished session is still there in the new look
    until(lambda: window.pages["builder"] is not page)
    assert window.pages["builder"].view.session is s


def test_what_it_changes_opens_with_the_summary_and_every_file(window, answer):
    from claudia_desktop.changes_view import ChangesDialog
    seen = answer(yes=True)
    pick(window, "built")
    press(window.pages["proposals"], "What it changes…")
    until(lambda: any(isinstance(d, ChangesDialog) for d in seen))
    d = next(d for d in seen if isinstance(d, ChangesDialog))
    names = [i.title for i in d.files.items.rows]
    assert names[0] == "Summary" and "shopping.py" in names
    assert any("write_handoff" in x for x in _words(d))
    d.files.pick("key/shopping.py")
    assert "+def write_handoff(items, path):" in d.text.toPlainText()
    d._next()
    assert d.text.textCursor().block().text().startswith(("+", "-"))


def test_a_result_shows_its_readings_and_an_early_sign_of_harm_is_loud(window):
    import copy
    page = window.pages["proposals"]
    pick(window, "measured")
    until(lambda: page.chart.isVisible())
    assert "typically" in page.chart.accessibleName() and page.chart.before and page.chart.after
    window.grab()
    at = page.chart._at[0][0].toPoint()
    QTest.mouseMove(page.chart, at)
    settle()
    assert page.chart.toolTip().split(",")[0].endswith("s")
    pick(window, "awaiting_approval")
    assert not page.chart.isVisible()
    s = copy.deepcopy(window.snap)
    p = next(p for p in s.proposals if p["status"] == "shipped")
    p["early"] = {"day": 3, "worse": True, "verdict": "worse", "before": 1, "after": 4}
    window.show_snapshot(s)
    from claudia_desktop.core import attention
    assert any("Early sign of harm" in a.title and a.target == p["id"] for a in attention(s))
    window.go("proposals", p["id"])
    settle()
    assert "Early sign, day 3 of 7" in page.notes.itemAt(0).widget().text.text()
    until(lambda: page.chart.isVisible() and page.chart.property("pid") == p["id"])


def test_the_workshop_shows_what_is_missing_and_hands_it_to_the_builder(window, answer):
    b = window.pages["builder"]
    window.go("builder", "workshop:Scout")
    until(lambda: b.shop.guests)
    assert [g.name for g in b.shop.guests] == ["Bookshelf", "Morpheus", "Scout"]
    assert b.shop.steps_head.text() == "6 of 8 steps to a finished agent"
    assert "never-shown" not in " ".join(v.text() for v in b.shop.facts.values)
    answer(yes=True)
    b.shop.b_stop.click()
    until(lambda: "asked to stop" in b.shop.state.text())
    b.shop.take_out()
    until(lambda: [g.name for g in b.shop.guests] == ["Bookshelf", "Morpheus"])
    b.shop.add_folder(str(window.root / "Scout"))
    until(lambda: len(b.shop.guests) == 3)
    b.shop._choose("Scout")
    b.shop.finish()
    until(lambda: getattr(b.view, "box", None) and b.view.typed.startswith("Make Scout a finished agent") and b.view.box.toPlainText() == b.view.typed)
    assert b.tabs.currentIndex() == 0


def test_what_is_attached_says_what_stays_on_this_computer(window, answer):
    b = window.pages["builder"]
    answer(yes=True)
    b.practice.setChecked(True)
    b.plan([str(window.root / "Bookshelf_v0.1.0")])

    def words():
        return "\n".join(_words(b.view)) if b.view else ""

    until(lambda: "Stays on this computer" in words())
    text = words()
    assert "Never opened: .env" in text and "1 value that looked like a key, blanked in settings.json" in text
    assert "4demo2show" not in text and "WHAT I FOUND" not in text


def test_a_rejection_can_be_taken_back_and_is_sent_once(window, qapp, monkeypatch):
    page = window.pages["proposals"]
    window.activateWindow()
    QTest.qWaitForWindowActive(window)
    p = pick(window, "awaiting_approval")
    press(page, "Reject")
    settle()
    assert window.held and not window.desk.requests and window.toast_box.undo.isVisible()
    assert not any(b.isEnabled() for b in page.buttons.findChildren(QPushButton) if b.text() == "Reject")
    QTest.keyClick(window, Qt.Key.Key_Z, Qt.KeyboardModifier.ControlModifier)
    until(lambda: window.held is None)
    assert not window.desk.requests and not window.hold.isActive()
    settle()
    press(page, "Reject")
    window.flush()
    assert [r.text for r in window.desk.requests] == [f"!reject {p['id']}"]
    until(lambda: status(window, p["id"]) == "rejected")


def test_closing_sends_what_was_held(window, home):
    from claudia import inbox
    p = pick(window, "awaiting_approval")
    press(window.pages["proposals"], "Reject")
    window.close()
    until(lambda: any(r["text"] == f"!reject {p['id']}" for r in inbox.said(home)))


def test_ideas_like_this_one_are_one_click_away_and_can_lead_the_list(window):
    page = window.pages["proposals"]
    p = next(p for p in window.snap.proposals if p["change"].startswith("Shorten the daily summary to five"))
    window.go("proposals", p["id"])
    settle()
    assert not page.past_head.isHidden() and any("It helped, typically 8.4 before, 7.3 after" in t for t in _words(page))
    press(page, "Open")
    settle()
    assert window.snap.proposal(page.pid)["change"] == "Shorten the daily summary to eight lines."
    page._filter("waiting")
    press(page, "Newest first")
    settle()
    assert page.best.text() == "Best first" and window.ui["proposals"] == "best"
    assert page.list.model().index(0, 0).data().startswith("NineS")
    press(page, "Best first")
    assert page.best.text() == "Newest first"


def test_up_arrow_in_an_empty_box_brings_back_the_last_message(window):
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QKeyEvent
    from PySide6.QtCore import QEvent
    window.go("ask")
    page = window.pages["ask"]
    page.send("what is the fleet doing?")
    until(lambda: not window.desk.busy())
    assert page.box.toPlainText() == ""
    up = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Up, Qt.KeyboardModifier.NoModifier)
    assert page.eventFilter(page.box, up) is True
    assert page.box.toPlainText() == "what is the fleet doing?"


def test_up_arrow_with_words_already_typed_does_nothing_special(window):
    window.go("ask")
    page = window.pages["ask"]
    page.box.setPlainText("already typing")
    from PySide6.QtCore import Qt, QEvent
    from PySide6.QtGui import QKeyEvent
    up = QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Up, Qt.KeyboardModifier.NoModifier)
    assert page.eventFilter(page.box, up) is False
    assert page.box.toPlainText() == "already typing"


def test_a_button_offers_what_is_new(window):
    from claudia_desktop.pages.ask import QUICK
    assert any(cmd == "!whatsnew" for _, cmd in QUICK)


def test_ctrl_j_goes_to_the_next_thing_that_needs_the_owner_and_wraps(window):
    from claudia_desktop import core
    needs = core.attention(window.snap)
    assert len(needs) >= 2, "the demo fleet should have more than one thing to see here"
    window.next_need()
    first = window.toast_box.text.text()
    assert needs[0].title in first
    for _ in range(len(needs) - 1):
        window.next_need()
    window.next_need()                                  # past the last one: back to the first
    assert needs[0].title in window.toast_box.text.text()


def test_ctrl_j_with_nothing_waiting_says_so(window, monkeypatch):
    from claudia_desktop import core
    monkeypatch.setattr(core, "attention", lambda s: [])
    window.next_need()
    assert "Nothing needs you" in window.toast_box.text.text()


def test_dropping_a_folder_attaches_it_to_the_conversation(window, answer, tmp_path, monkeypatch):
    from PySide6.QtCore import QMimeData, QPoint, QUrl
    from PySide6.QtGui import QDragEnterEvent, QDropEvent
    window.go("builder")
    page = window.pages["builder"]
    until(lambda: page.manager is not None)
    answer(yes=True)
    page.plan()
    until(lambda: page.view.session)
    view = page.view
    folder = tmp_path / "MyAgent"
    folder.mkdir()
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(folder))])
    from PySide6.QtCore import Qt as _Qt0
    enter = QDragEnterEvent(QPoint(5, 5), _Qt0.DropAction.CopyAction, mime, _Qt0.MouseButton.LeftButton, _Qt0.KeyboardModifier.NoModifier)
    view.dragEnterEvent(enter)
    assert view.drop_hint.isVisible()
    view.dragLeaveEvent(enter)
    assert not view.drop_hint.isVisible()
    said = []
    monkeypatch.setattr(view.session, "answer", lambda text: said.append(text) or True)
    from PySide6.QtCore import Qt as _Qt
    drop = QDropEvent(QPoint(5, 5), _Qt.DropAction.CopyAction, mime, _Qt.MouseButton.LeftButton, _Qt.KeyboardModifier.NoModifier)
    view.dropEvent(drop)
    assert said == [f"/attach {folder}"]


def test_dropping_without_a_conversation_does_nothing(window):
    from PySide6.QtCore import QMimeData, QPoint, QUrl
    from PySide6.QtGui import QDragEnterEvent
    from PySide6.QtCore import Qt as _Qt
    window.go("builder")
    view = window.pages["builder"].view
    assert view.session is None
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile("/tmp")])
    enter = QDragEnterEvent(QPoint(5, 5), _Qt.DropAction.CopyAction, mime, _Qt.MouseButton.LeftButton, _Qt.KeyboardModifier.NoModifier)
    view.dragEnterEvent(enter)
    assert not view.drop_hint.isVisible()
