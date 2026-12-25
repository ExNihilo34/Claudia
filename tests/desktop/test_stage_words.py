"""Hovering a build step says what it is for, in plain words."""
from PySide6.QtCore import QEvent, QPoint
from PySide6.QtGui import QHelpEvent

from claudia_desktop.pages.builder import STAGE_WORDS, STAGES
from claudia_desktop.widgets import Steps


def test_every_stage_has_its_own_words(qapp):
    assert len(STAGE_WORDS) == len(STAGES)
    assert len(set(STAGE_WORDS)) == len(STAGE_WORDS)
    assert all(w.endswith(".") for w in STAGE_WORDS)


def test_hovering_a_step_shows_its_words_and_its_state(qapp, monkeypatch):
    shown = []
    from claudia_desktop import widgets
    monkeypatch.setattr(widgets.QToolTip, "showText", staticmethod(lambda pos, text, w=None: shown.append(text)))
    w = Steps(STAGES, STAGE_WORDS)
    w.resize(700, 40)
    w.show()
    w.set(2)
    cell = w.width() / len(STAGES)
    local = QPoint(int(cell * 4.5), 10)
    event = QHelpEvent(QEvent.Type.ToolTip, local, w.mapToGlobal(local))
    assert w.event(event) is True
    assert shown and "Verify" in shown[0] and STAGE_WORDS[4] in shown[0] and "still to come" in shown[0]
    shown.clear()
    local0 = QPoint(int(cell * 0.5), 10)
    event0 = QHelpEvent(QEvent.Type.ToolTip, local0, w.mapToGlobal(local0))
    w.event(event0)
    assert "done" in shown[0]
    w.close()
