"""4.57.0: your note about an agent, on its page, in its proposals and beside a new request."""

from PySide6.QtWidgets import QDialog, QLabel, QPlainTextEdit, QPushButton

from claudia import ownernote

from .conftest import settle, until


def answer_with(monkeypatch, words, seen):
    def run(self):
        box = self.findChild(QPlainTextEdit)
        seen.append((box.toPlainText(), [x.text() for x in self.findChildren(QLabel)]))
        box.setPlainText(words)
        wrong = self.check()
        seen.append(wrong)
        return QDialog.DialogCode.Rejected if wrong else QDialog.DialogCode.Accepted
    monkeypatch.setattr(QDialog, "exec", run)


def names(page):
    return [b.text() for b in page.findChildren(QPushButton) if b.isVisibleTo(page)]


def test_it_stands_under_the_agent_and_can_be_changed(window, monkeypatch):
    window.go("fleet", "Key")
    page = window.pages["fleet"]
    until(lambda: "Leave the shopping list" in page.note.text.text())
    assert "Add a note…" not in names(page)
    page.open_item("NineS")
    settle()
    assert not page.note.isVisible() and "Add a note…" in names(page)
    seen = []
    answer_with(monkeypatch, "Never touch the maps.", seen)
    page.edit_note("NineS")
    assert seen[0][0] == "" and any("a wish, not a lock" in t for t in seen[0][1]) and seen[1] == ""
    assert ownernote.read(window.home, "NineS") == "Never touch the maps."
    until(lambda: page.note.isVisible() and "Never touch the maps." in page.note.text.text())
    answer_with(monkeypatch, "", seen)
    page.edit_note("NineS")
    until(lambda: not page.note.isVisible())
    assert not ownernote.path_of(window.home, "NineS").exists()


def test_a_key_is_not_written_down(window, monkeypatch):
    window.go("fleet", "NineS")
    seen = []
    answer_with(monkeypatch, "sk-ant-api03-abcdefghijklmnopqrstuvwxyz0123456789", seen)
    window.pages["fleet"].edit_note("NineS")
    assert "looks like a key" in seen[1] and ownernote.read(window.home, "NineS") == ""


def test_it_is_in_sight_when_deciding_and_when_asking_for_a_change(window, monkeypatch):
    p = next(p for p in window.snap.proposals if p.get("target_agent") == "Key")
    window.go("proposals", p["id"])
    settle()
    facts = window.pages["proposals"].facts
    assert any("Leave the shopping list" in x.text() for x in facts.findChildren(QLabel)) or "Leave the shopping list" in facts.accessibleName() or "Leave the shopping list" in str(getattr(facts, "pairs", ""))
    shown = []
    monkeypatch.setattr(QDialog, "exec", lambda self: (shown.append([x.text() for x in self.findChildren(QLabel) if not x.isHidden()]), 0)[1])
    window.request_change("Key")
    window.request_change("NineS")
    assert any("goes along: Leave the shopping list" in t for t in shown[0]) and not any("goes along" in t for t in shown[1])
