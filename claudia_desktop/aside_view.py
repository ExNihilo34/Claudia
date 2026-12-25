"""Putting things off that can wait, so that "Needs you" shows what cannot."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QButtonGroup, QCheckBox, QRadioButton, QWidget

from .core import Attention, later, need_key
from .theme import T
from .widgets import Scroll, Sheet, column, label


class AsideSheet(Sheet):
    def __init__(self, parent: QWidget, needs: list[Attention], first: Attention | None = None):
        super().__init__(parent, "What can wait?", "It leaves the list, the numbers and the messages until then. If it becomes something else, or more urgent, it is back at once.", "Put off")
        self.comfort = 560
        inner = QWidget()
        lay = column(inner, 2, 2)
        self.boxes: list[tuple[QCheckBox, Attention]] = []
        for a in needs:
            words = f"{a.title}: {a.detail}" if a.detail else a.title
            b = QCheckBox()
            b.setText(b.fontMetrics().elidedText(words, Qt.TextElideMode.ElideRight, T.px(self.comfort - 44 - 48)).replace("&", "&&"))
            b.setAccessibleName(words)
            b.setToolTip(words)
            b.setChecked(first is not None and need_key(a) == need_key(first))
            lay.addWidget(b)
            self.boxes.append((b, a))
        scroll = Scroll(inner)
        scroll.setMinimumHeight(min(T.px(250), sum(b.sizeHint().height() + T.px(2) for b, _ in self.boxes) + T.px(6)))
        self.body.addWidget(scroll)
        self.body.addWidget(label("For how long?", "label"))
        self.times = QButtonGroup(self)
        self.when: list[float] = []
        times = column(None, 2)
        self.body.addLayout(times)
        for i, (at, words) in enumerate(later(datetime.now().astimezone())):
            r = QRadioButton(words)
            self.times.addButton(r, i)
            self.when.append(at)
            times.addWidget(r)
        self.times.button(0).setChecked(True)
        self.check = lambda: "" if self.chosen() else "Choose at least one."
        self.boxes[0][0].setFocus()

    def chosen(self) -> list[Attention]:
        return [a for b, a in self.boxes if b.isChecked()]

    def until(self) -> float:
        return self.when[self.times.checkedId()]
