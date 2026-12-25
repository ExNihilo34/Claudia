"""4.28.0: the last day of a log as a bar, and the way from a bar to the lines."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from PySide6.QtCore import Qt
from PySide6.QtTest import QTest

from claudia_desktop import core
from claudia_desktop.pages.logs import find_logs

from .conftest import settle, until


def write(f, now):
    out = []
    for i in range(3000):
        t = (now - timedelta(minutes=0.4 * (3000 - i))).astimezone()
        level = "ERROR broke" if i in (500, 501) else "WARNING slow" if i == 1500 else "INFO fine"
        out.append(f"{t:%Y-%m-%d %H:%M:%S} {level} {i}")
    f.write_text("\n".join(out) + "\n", encoding="utf-8")


def test_from_the_bar_to_the_lines(window):
    now = datetime.now(timezone.utc)
    write(find_logs(window.snap.card("NineS"))[0], now)
    window.go("logs", "NineS")
    p = window.pages["logs"]
    until(lambda: sum(x[1] for x in p.day.parts) == 2)
    assert "2 errors and 1 warning" in p.day_words.text() and "broke 500" not in p.text.toPlainText()      # only the end is shown
    p._step(-1)
    until(lambda: "slow 1500" in p.text.toPlainText())
    p._step(-1)
    until(lambda: "broke 50" in p.text.toPlainText())             # by the minute of the day, both errors are in one bar or in two
    assert "ERROR broke 50" in p.text.textCursor().block().text() and not p.end.isHidden() and "from" in p.count.text()
    p.end.click()
    until(lambda: "fine 2999" in p.text.toPlainText())
    assert p.since is None and p.end.isHidden()
    p.day.setFocus()
    QTest.keyClick(p.day, Qt.Key.Key_Left)
    assert "1 warning" in p.day.accessibleName()
    QTest.keyClick(p.day, Qt.Key.Key_Return)
    until(lambda: "slow 1500" in p.text.toPlainText() and p.since is not None)


def test_a_log_without_trouble_has_no_bar(window):
    f = find_logs(window.snap.card("NineS"))[0]
    f.write_text(f"{datetime.now():%Y-%m-%d %H:%M:%S} INFO fine\n")
    window.go("logs", "NineS")
    p = window.pages["logs"]
    until(lambda: "No error" in p.day_words.text())
    settle()
    assert p.day.isHidden() and p.next.isHidden()


def test_a_key_is_hidden_in_lines_seen_before(tmp_path, monkeypatch):
    f = tmp_path / "a.log"
    f.write_text("2026-12-24 10:00:00 INFO plainwords123456\n")
    assert "plainwords" in core.log_lines(f)[0][1]
    monkeypatch.setenv("OTHER_API_KEY", "plainwords123456")
    assert "plainwords" not in core.log_lines(f)[0][1]
