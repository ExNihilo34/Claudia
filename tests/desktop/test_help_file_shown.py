"""4.22.0: the help file in the window."""

from __future__ import annotations

from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import QFileDialog

from claudia_desktop.help_view import HelpDialog

from .conftest import until


def test_read_leave_out_copy_and_save(window, tmp_path, monkeypatch):
    d = HelpDialog(window, "Zapp", "Why so few buys?")
    until(lambda: d.boxes)
    assert "Why so few buys?" in d.page() and "[money]" in d.page() and "taken out" in d.count.text()
    d.boxes["The end of its log"].click()
    assert "practice buy" not in d.text.toPlainText() and "How it is now" in d.text.toPlainText()
    d.money.click()
    until(lambda: "[money]" not in d.page())
    assert "practice buy" not in d.page()                          # what was left out stays out
    d.ask.setText("Another question")
    until(lambda: "Another question" in d.text.toPlainText())
    path = tmp_path / "help.md"
    monkeypatch.setattr(QFileDialog, "getSaveFileName", lambda *_a: (str(path), ""))
    d.save.click()
    assert path.read_text(encoding="utf-8") == d.page()
    d.take.click()
    assert QGuiApplication.clipboard().text() == d.page()
