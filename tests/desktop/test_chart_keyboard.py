"""Every chart that answers the mouse also answers the keyboard."""
from datetime import datetime, timedelta, timezone

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QKeyEvent

from claudia_desktop.widgets import Bars, BeforeAfter, Strip


def _press(w, key):
    w.keyPressEvent(QKeyEvent(QEvent.Type.KeyPress, key, Qt.KeyboardModifier.NoModifier))


class _Span:
    def __init__(self, kind, start, end):
        self.kind, self.start, self.end = kind, start, end


def test_the_seven_day_strip_answers_arrow_keys(qapp):
    w = Strip()
    w.show()
    now = datetime.now(timezone.utc)
    spans = [_Span("up", now - timedelta(days=2), now - timedelta(days=1)), _Span("down", now - timedelta(days=1), now)]
    w.set(spans)
    assert w.focusPolicy() == Qt.FocusPolicy.StrongFocus
    _press(w, Qt.Key.Key_Right)
    assert w.now == 0 and "Running" in w.accessibleDescription()
    _press(w, Qt.Key.Key_Right)
    assert w.now == 1 and "Down" in w.accessibleDescription()
    _press(w, Qt.Key.Key_Left)
    assert w.now == 0
    w.close()


def test_a_strip_with_nothing_recorded_does_nothing_on_a_key(qapp):
    w = Strip()
    w.show()
    _press(w, Qt.Key.Key_Right)
    assert w.now == -1
    w.close()


def test_the_spending_bars_answer_arrow_keys(qapp):
    w = Bars("This week")
    w.show()
    w.set([("Mon", 1.0), ("Tue", 2.0), ("Wed", 0.0)])
    _press(w, Qt.Key.Key_Right)
    _press(w, Qt.Key.Key_Right)
    assert w._hover == 1 and "Tue" in w.accessibleDescription()
    w.close()


def test_the_before_and_after_chart_answers_arrow_keys(qapp):
    now = datetime.now(timezone.utc)
    w = BeforeAfter()
    w.show()
    w.set([(now - timedelta(days=3), 1.0)], [(now - timedelta(days=1), 2.0)], now - timedelta(days=2))
    qapp.processEvents()
    _press(w, Qt.Key.Key_Right)
    assert w._hover == 0
    assert w.accessibleDescription()
    w.close()


def test_the_todays_lane_answers_arrow_keys(qapp):
    from claudia.today import Lane as DataLane
    from claudia_desktop.widgets import Lane
    from claudia import uptime

    midnight = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)

    class _Day:
        start, end, now = midnight, midnight + timedelta(days=1), midnight + timedelta(hours=9)

    lane = DataLane("Zapp", "running", always=False, plan=[(midnight + timedelta(hours=8), midnight + timedelta(hours=20))],
                     spans=[uptime.Span(midnight + timedelta(hours=8), midnight + timedelta(hours=9), "up")],
                     marks=[(midnight + timedelta(hours=8, minutes=5), "a new thing")])
    w = Lane()
    w.show()
    w.set(lane, _Day())
    assert len(w.stops) == 5                    # plan start, plan end, span start, span end, mark
    seen = set()
    for _ in range(len(w.stops)):
        _press(w, Qt.Key.Key_Right)
        seen.add(w.accessibleDescription())
    assert len(seen) == len(w.stops)
    w.close()


def _tab_into(qapp, w):
    from PySide6.QtWidgets import QPushButton, QVBoxLayout, QWidget
    box = QWidget()
    lay = QVBoxLayout(box)
    first = QPushButton("before")
    lay.addWidget(first)
    lay.addWidget(w)
    box.resize(400, 300)
    box.show()
    box.activateWindow()
    qapp.processEvents()
    first.setFocus()
    plain = w.grab().toImage()
    w.setFocus(Qt.FocusReason.TabFocusReason)
    qapp.processEvents()
    return box, first, plain


def test_the_keyboards_place_shows_as_soon_as_it_arrives(qapp):
    now = datetime.now(timezone.utc)
    strip, bars, dots = Strip(), Bars("This week"), BeforeAfter()
    strip.set([_Span("up", now - timedelta(days=2), now - timedelta(days=1)), _Span("down", now - timedelta(days=1), now)])
    bars.set([("Mon", 1.0), ("Tue", 0.0)])
    dots.set([(now - timedelta(days=3), 1.0)], [(now - timedelta(days=1), 2.0)], now - timedelta(days=2))
    for w, last in ((strip, 1), (bars, 1), (dots, 1)):
        box, first, plain = _tab_into(qapp, w)
        assert w._place() == last and w.accessibleDescription(), type(w).__name__
        assert w.grab().toImage() != plain, f"{type(w).__name__} shows no focus"
        first.setFocus()
        qapp.processEvents()
        assert w.grab().toImage() == plain, f"{type(w).__name__} keeps its mark after the keyboard has left"
        box.close()


def test_tab_passes_over_an_empty_chart(qapp):
    for w in (Strip(), Bars("This week"), BeforeAfter()):
        assert w.focusPolicy() == Qt.FocusPolicy.NoFocus
