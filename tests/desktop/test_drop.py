"""Files dropped on a conversation with the builder. The conversation is the real one, with practice models."""

import pytest
from PySide6.QtCore import QMimeData, QPoint, QPointF, Qt, QUrl
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import QApplication, QPlainTextEdit

from tests.desktop.conftest import settle, until

ACTIONS = Qt.DropAction.CopyAction | Qt.DropAction.MoveAction


def _files(*paths):
    mime = QMimeData()
    mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
    return mime


def _enter(target, mime):
    event = QDragEnterEvent(QPoint(5, 5), ACTIONS, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    event.ignore()
    QApplication.sendEvent(target, event)
    return event


def _drop(view, mime):
    event = QDropEvent(QPointF(5, 5), ACTIONS, mime, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier)
    event.ignore()
    view.dropEvent(event)
    settle()
    return event


@pytest.fixture
def view(window, answer):
    window.go("builder")
    page = window.pages["builder"]
    until(lambda: page.manager is not None)
    answer(yes=True)
    page.plan()
    until(lambda: page.view.session and page.view.can_attach() and page.view.chatting)
    yield page.view
    page.view.session.cancel()
    until(lambda: not page.view.session.thread.is_alive())


def _attached(view):
    got = [e for e in view.session.events_since(0) if e["kind"] == "attachments"]
    return [i["label"] for i in got[-1]["items"]] if got else []


def _folder(tmp_path, name):
    d = tmp_path / name
    d.mkdir()
    (d / "notes.txt").write_text("hello", encoding="utf-8")
    return d


def test_everything_dropped_together_is_attached(view, tmp_path, answer):
    seen = answer(yes=True)
    before = len(seen)
    _drop(view, _files(_folder(tmp_path, "One"), _folder(tmp_path, "Two"), _folder(tmp_path, "Three")))
    until(lambda: len(_attached(view)) == 3 and view.can_attach())
    assert len(seen) == before + 1, "one question for all of them"
    assert not view.to_attach


def test_saying_no_attaches_nothing(view, tmp_path, answer):
    answer(yes=False)
    _drop(view, _files(_folder(tmp_path, "One")))
    assert view.can_attach() and not _attached(view)


def test_what_was_being_typed_is_still_there_afterwards(view, tmp_path, answer):
    view.box.setPlainText("It should also")
    answer(yes=True)
    _drop(view, _files(_folder(tmp_path, "One")))
    until(lambda: _attached(view) and view.can_attach())
    until(lambda: [b.toPlainText() for b in view.answer.findChildren(QPlainTextEdit)] == ["It should also"] and view.seq == view.session.events[-1]["seq"])


def test_a_drop_never_answers_a_yes_or_no_question(view, tmp_path, monkeypatch):
    said = []
    mime = _files(_folder(tmp_path, "One"))
    with monkeypatch.context() as m:
        m.setattr(view.session, "pending", {"id": 9, "kind": "confirm", "prompt": "Begin building this agent? [y/n]: "})
        m.setattr(view.session, "answer", lambda text: said.append(text) or True)
        assert not _enter(view, mime).isAccepted() and not view.drop_hint.isVisible()
        _drop(view, mime)
    assert said == []


def test_nothing_is_taken_while_she_is_working(view, tmp_path, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(view.session, "pending", None)
        assert not _enter(view, _files(_folder(tmp_path, "One"))).isAccepted()


def test_a_file_over_the_text_box_goes_to_the_conversation_as_a_copy(view, tmp_path):
    mime = _files(_folder(tmp_path, "One"))
    event = _enter(view.box.viewport(), mime)
    assert event.isAccepted() and event.dropAction() == Qt.DropAction.CopyAction
    assert view.drop_hint.isVisible() and view.box.toPlainText() == ""


def test_dropping_with_no_conversation_open_does_nothing(window, tmp_path):
    window.go("builder")
    view = window.pages["builder"].view
    assert view.session is None and not _enter(view, _files(tmp_path)).isAccepted()
