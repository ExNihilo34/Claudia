"""The window's own parts: lists, facts, notices, dialogs and small charts. All drawn by Qt, all usable by keyboard."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Callable

from PySide6.QtCore import QAbstractListModel, QEvent, QModelIndex, QPointF, QRect, QRectF, QSize, Qt, Signal
from PySide6.QtGui import QColor, QFontMetrics, QKeySequence, QPainter, QPen, QShortcut, QTextOption
from PySide6.QtWidgets import (QAbstractButton, QAbstractItemView, QAbstractScrollArea, QComboBox, QDialog, QDoubleSpinBox, QFrame, QGridLayout, QHBoxLayout, QToolTip,
                               QLabel, QLayout, QListView, QPlainTextEdit, QPushButton, QScrollArea, QSizePolicy, QSplitter, QStackedWidget,
                               QStyle, QStyledItemDelegate, QVBoxLayout, QWidget)

from . import icons
from .theme import T


# ------------------------------------------------------------------------------------------ small helpers
def restyle(w: QWidget) -> None:
    w.style().unpolish(w)
    w.style().polish(w)


def label(text: str = "", role: str = "", tone: str = "", wrap: bool = True, select: bool = False) -> QLabel:
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)            # agents' own words must never be read as markup
    w.setWordWrap(wrap)
    if role:
        w.setProperty("role", role)
    if tone:
        w.setProperty("tone", tone)
    if select:
        w.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
    if wrap:
        w.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        w.setMinimumWidth(40)
    return w


def reveal(w: QWidget, on: bool) -> None:
    """setVisible() for a part that may not have its place in the page yet. Without a place it would show up on the screen as a
    window of its own; so it only stops being hidden, and shows up with the page it is put into."""
    if on and w.parentWidget() is None:
        w.setAttribute(Qt.WidgetAttribute.WA_WState_ExplicitShowHide, False)
    else:
        w.setVisible(on)


def set_tone(w: QWidget, tone: str) -> None:
    if w.property("tone") != tone:
        w.setProperty("tone", tone)
        restyle(w)


def button(text: str, on: Callable[[], Any] | None = None, kind: str = "", tip: str = "", name: str = "") -> QPushButton:
    b = QPushButton(text)
    if kind:
        b.setProperty("kind", kind)
    if tip:
        b.setToolTip(tip)
    b.setAccessibleName(name or text.replace("&", "").rstrip("…"))
    b.setAutoDefault(False)
    if on:
        b.clicked.connect(lambda _=False: on())
    return b


def column(parent: QWidget | None = None, gap: int = 10, margin: int = 0) -> QVBoxLayout:
    lay = QVBoxLayout(parent) if parent is not None else QVBoxLayout()
    lay.setSpacing(T.px(gap))
    lay.setContentsMargins(*[T.px(margin)] * 4)
    return lay


def row(*items: Any, gap: int = 8) -> QHBoxLayout:
    lay = QHBoxLayout()
    lay.setSpacing(T.px(gap))
    lay.setContentsMargins(0, 0, 0, 0)
    for it in items:
        if it is None:
            lay.addStretch(1)
        elif isinstance(it, QLayout):
            lay.addLayout(it)
        else:
            lay.addWidget(it)
    return lay


def clear(layout: QLayout) -> None:
    while layout.count():
        it = layout.takeAt(0)
        if it.widget():
            it.widget().hide()
            it.widget().deleteLater()
        elif it.layout():
            clear(it.layout())
            it.layout().deleteLater()


class Pane(QFrame):
    """A quiet surface with one job. The only box style in the window."""

    def __init__(self, gap: int = 10, margin: int = 16):
        super().__init__()
        self.setObjectName("pane")
        self.lay = column(self, gap, margin)


class Scroll(QScrollArea):
    def __init__(self, inner: QWidget, most: int = 0):
        """`most`: the widest the content gets, so that on a very wide window a button stays near the words it belongs to."""
        super().__init__()
        if most:
            inner.setMaximumWidth(T.px(most))
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        # Wrapped labels report the height they would need when very narrow. Ignored: only height-for-width counts.
        inner.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Ignored)
        self.setWidget(inner)


class Flow(QLayout):
    """Buttons that wrap onto the next line when the window is narrow or the text is large."""

    def __init__(self, *parts: QWidget, gap: int = 8):
        super().__init__()
        self._items: list = []
        self._gap = T.px(gap)
        self.setContentsMargins(0, 0, 0, 0)
        for w in parts:
            self.addWidget(w)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return self._place(QRect(0, 0, width, 0), dry=True)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        self._place(rect, dry=False)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        out = QSize()
        for it in self._items:
            out = out.expandedTo(it.minimumSize())
        return out

    def _place(self, rect: QRect, dry: bool) -> int:
        lines: list[list] = [[]]
        x = 0
        for it in self._items:
            if it.widget() is not None and it.widget().isHidden():
                continue
            hint = it.sizeHint()
            if x and x + hint.width() > rect.width():
                lines.append([])
                x = 0
            lines[-1].append((it, x, hint))
            x += hint.width() + self._gap
        y = rect.y()
        for line in lines:
            high = max((h.height() for _, _, h in line), default=0)
            for it, x, hint in line if not dry else ():
                it.setGeometry(QRect(rect.x() + x, y + (high - hint.height()) // 2, min(hint.width(), rect.width()), hint.height()))      # words beside a button stand at its middle
            y += high + self._gap
        return y - self._gap - rect.y()


class Columns(QLayout):
    """Panes below each other, and in two or three columns side by side when the window is wide. The order goes down each
    column, so the keyboard walks through them as the eye does."""

    def __init__(self, gap: int = 14, least: int = 640, most: int = 3):
        super().__init__()
        self._items: list = []
        self._gap, self._least, self._most = T.px(gap), T.px(least), most
        self.setContentsMargins(0, 0, 0, 0)

    def addItem(self, item) -> None:  # noqa: N802
        self._items.append(item)

    def count(self) -> int:
        return len(self._items)

    def itemAt(self, i: int):  # noqa: N802
        return self._items[i] if 0 <= i < len(self._items) else None

    def takeAt(self, i: int):  # noqa: N802
        return self._items.pop(i) if 0 <= i < len(self._items) else None

    def expandingDirections(self):  # noqa: N802
        return Qt.Orientation(0)

    def hasHeightForWidth(self) -> bool:  # noqa: N802
        return True

    def heightForWidth(self, width: int) -> int:  # noqa: N802
        return max((sum(h for _it, h in c) + self._gap * (len(c) - 1) for c in self._share(width)), default=0)

    def sizeHint(self) -> QSize:  # noqa: N802
        return self.minimumSize()

    def minimumSize(self) -> QSize:  # noqa: N802
        out = QSize()
        for it in self._items:
            out = out.expandedTo(QSize(it.minimumSize().width(), 0))
        return out

    def columns(self, width: int) -> int:
        shown = sum(1 for it in self._items if not it.isEmpty())
        return max(1, min(self._most, shown, (width + self._gap) // (self._least + self._gap)))

    def _share(self, width: int) -> list[list[tuple[Any, int]]]:
        """The panes with their heights, shared out so that the longest column is as short as it can be."""
        n = self.columns(width)
        w = (width - self._gap * (n - 1)) // n
        rows = [(it, it.heightForWidth(w) if it.hasHeightForWidth() else it.sizeHint().height()) for it in self._items if not it.isEmpty()]
        if n == 1 or not rows:
            return [rows] if rows else []

        def split(most: int) -> list[list]:
            out: list[list] = [[]]
            used = 0
            for it, h in rows:
                if out[-1] and used + self._gap + h > most:
                    out.append([])
                    used = 0
                used += h + (self._gap if out[-1] else 0)
                out[-1].append((it, h))
            return out
        low, high = max(h for _it, h in rows), sum(h + self._gap for _it, h in rows)
        while low < high:
            mid = (low + high) // 2
            low, high = (low, mid) if len(split(mid)) <= n else (mid + 1, high)
        return split(low)

    def setGeometry(self, rect: QRect) -> None:  # noqa: N802
        super().setGeometry(rect)
        n = self.columns(rect.width())
        w = (rect.width() - self._gap * (n - 1)) // n
        for i, col in enumerate(self._share(rect.width())):
            y = rect.y()
            for it, h in col:
                it.setGeometry(QRect(rect.x() + i * (w + self._gap), y, w, h))
                y += h + self._gap


class Status(QWidget):
    """The status shape on its own, for headings."""

    def __init__(self, tone: str = "muted", size: int = 14):
        super().__init__()
        self._tone, self._size = tone, size
        self.setFixedSize(T.px(size) + 2, T.px(size) + 2)

    def set(self, tone: str) -> None:
        self._tone = tone
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        icons.status_shape(p, self._tone, QRectF(1, 1, self.width() - 2, self.height() - 2), T.tone(self._tone))
        p.end()


class Fold(QWidget):
    """A title that opens and closes what belongs to it, from the arrow, the words or the keyboard."""

    def __init__(self, title: str, small: str, lines: list[str], open_: bool = False):
        super().__init__()
        self.title = title
        self.arrow = button("", None, "quiet")
        self.arrow.setCheckable(True)
        self.arrow.setFixedSize(T.px(28), T.px(28))
        self.head = label(title, "head")
        self.head.setCursor(Qt.CursorShape.PointingHandCursor)
        self.head.mousePressEvent = lambda _e: self.arrow.toggle()
        self.inside = QWidget()
        inner = column(self.inside, 6)
        for line in lines:
            inner.addWidget(label(line, select=True))
        words = column(None, 3)
        words.addWidget(self.head)
        words.addWidget(label(small, "label"))
        words.addWidget(self.inside)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, T.px(6))
        lay.setSpacing(T.px(6))
        lay.addWidget(self.arrow, 0, Qt.AlignmentFlag.AlignTop)
        lay.addLayout(words, 1)
        self.arrow.setVisible(bool(lines))
        self.arrow.toggled.connect(self._turn)
        self.arrow.setChecked(open_)
        self._turn(open_)

    def _turn(self, open_: bool) -> None:
        self.inside.setVisible(open_)
        self.arrow.setIcon(icons.icon("down" if open_ else "right", T.colour("accent"), T.px(14)))
        self.arrow.setAccessibleName(f"{self.title} {'Open' if open_ else 'Closed'}")


class Banner(QFrame):
    """A notice inside the page: what happened, and what to do about it."""

    def __init__(self, text: str = "", tone: str = "info", action: str = "", on: Callable[[], Any] | None = None):
        super().__init__()
        self.setObjectName("banner")
        self.text = label(text, select=True)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(T.px(12), T.px(9), T.px(12), T.px(9))
        lay.addWidget(self.text, 1)
        self.action = button(action, on, "quiet") if action else None
        if self.action:
            lay.addWidget(self.action)
        self.show_text(text, tone)

    def show_text(self, text: str, tone: str = "info") -> None:
        self.text.setText(text)
        self.setAccessibleName(text)
        set_tone(self, tone)
        reveal(self, bool(text))


class Empty(QWidget):
    """What an empty page says: why it is empty and the one useful next step."""

    def __init__(self, title: str, text: str, action: str = "", on: Callable[[], Any] | None = None, icon: str = ""):
        super().__init__()
        self._icon = icon
        lay = column(self, 8, 24)
        lay.addStretch(2)
        lay.addSpacing(T.px(54) if icon else 0)
        self.head = label(title, "head")
        self.body = label(text, "muted")
        for w in (self.head, self.body):
            w.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            lay.addWidget(w)
        if action:
            lay.addLayout(row(None, button(action, on, "primary"), None))
        lay.addStretch(3)

    def say(self, title: str, text: str) -> None:
        self.head.setText(title)
        self.body.setText(text)

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self._icon:
            p = QPainter(self)
            s = T.px(40)
            icons.paint(p, self._icon, QRectF((self.width() - s) / 2, self.head.y() - s - T.px(12), s, s), T.colour("muted"), 1.4)
            p.end()


class Facts(QWidget):
    """Label and value pairs. Side by side when there is room, stacked when there is not."""

    def __init__(self, pairs: list | None = None):
        super().__init__()
        self._pairs: list[tuple[str, str]] | None = None
        self._wide = True
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setHorizontalSpacing(T.px(18))
        self.grid.setVerticalSpacing(T.px(7))
        self.values: list[QLabel] = []
        self.names: list[QLabel] = []
        self.show_pairs(pairs or [])

    def show_pairs(self, pairs) -> None:
        pairs = [(str(a), str(b)) for a, b in pairs if str(b) != ""]
        if pairs == self._pairs:
            return
        same = self._pairs is not None and [a for a, _ in pairs] == [a for a, _ in self._pairs]
        self._pairs = pairs
        if same:
            for w, (_, value) in zip(self.values, pairs):          # keeps a text selection where it is
                if w.text() != value:
                    w.setText(value)
            return
        clear(self.grid)
        self.names = [label(a, "label") for a, _ in pairs]
        self.values = [label(b, select=True) for _, b in pairs]
        for (a, b), v in zip(pairs, self.values):
            v.setAccessibleName(f"{a}: {b}")
        self._lay()

    def _lay(self) -> None:
        for i, (n, v) in enumerate(zip(self.names, self.values)):
            top = Qt.AlignmentFlag.AlignTop
            if self._wide:
                self.grid.addWidget(n, i, 0, top)
                self.grid.addWidget(v, i, 1)
            else:
                self.grid.addWidget(n, i * 2, 0, 1, 2)
                self.grid.addWidget(v, i * 2 + 1, 0, 1, 2)
        for r in range(self.grid.rowCount() + 1):
            self.grid.setRowStretch(r, 0)
        self.grid.setRowStretch(len(self.names) * (1 if self._wide else 2), 1)        # spare height goes below, not between
        self.grid.setColumnStretch(0, 0 if self._wide else 1)
        self.grid.setColumnStretch(1, 1 if self._wide else 0)
        self._names_wide(self.width())

    def _names_wide(self, width: int) -> None:
        """Two sevenths for the names, and never so much that the eye loses the line on a wide screen."""
        w = min(width * 2 // 7, T.px(210)) if self._wide else 16777215
        for n in self.names:
            n.setMinimumWidth(w if self._wide else 40)
            n.setMaximumWidth(w)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        wide = event.size().width() >= T.px(340)
        if wide != self._wide:
            self._wide = wide
            for w in self.names + self.values:
                self.grid.removeWidget(w)
            self._lay()
        self._names_wide(event.size().width())


# ------------------------------------------------------------------------------------------ lists
@dataclass
class Item:
    key: str
    title: str
    detail: str = ""
    side: str = ""                 # short text at the right of the title line
    tone: str = ""                 # status shape in front; "" = none
    say: str = ""                  # what a screen reader says after the title
    data: Any = field(default=None, compare=False)
    above: str = ""                # a heading over this row, where a new part of the list begins
    marks: tuple[str, ...] = ()    # words to make stand out, in small letters


class Items(QAbstractListModel):
    def __init__(self):
        super().__init__()
        self.rows: list[Item] = []

    def rowCount(self, parent=QModelIndex()) -> int:  # noqa: N802, B008
        return 0 if parent.isValid() else len(self.rows)

    def data(self, index, role=Qt.ItemDataRole.DisplayRole):
        if not index.isValid() or index.row() >= len(self.rows):
            return None
        it = self.rows[index.row()]
        if role == Qt.ItemDataRole.DisplayRole:
            return it.title
        if role == Qt.ItemDataRole.AccessibleTextRole:
            return ". ".join(x for x in (it.above, it.title, it.side, it.say, it.detail) if x)
        if role == Qt.ItemDataRole.UserRole:
            return it
        if role == Qt.ItemDataRole.ToolTipRole and len(it.detail) > 60:
            return it.detail
        return None


class _RowPainter(QStyledItemDelegate):
    def __init__(self, view: "RowList", lines: int):
        super().__init__(view)
        self.lines = lines

    def sizeHint(self, _option, index) -> QSize:  # noqa: N802
        it = index.data(Qt.ItemDataRole.UserRole)
        big, small = QFontMetrics(T.font(14, 600)), QFontMetrics(T.font(13))
        h = big.height() + T.px(18)
        if it is not None and it.detail:
            h += T.px(3) + small.lineSpacing() * self._used(it, small)
        return QSize(T.px(120), h + (self._head(index) if it is not None and it.above else 0))

    @staticmethod
    def _head(index) -> int:
        return QFontMetrics(T.font(12, 600)).height() + T.px(6 if index.row() == 0 else 14)

    def _used(self, it: Item, fm: QFontMetrics) -> int:
        if self.lines == 1:
            return 1
        view = self.parent()
        width = max(T.px(120), view.viewport().width() - T.px(32) - (T.px(24) if it.tone else 0))
        return min(self.lines, max(1, -(-fm.horizontalAdvance(it.detail) * 11 // (10 * width))))

    def paint(self, p: QPainter, option, index) -> None:
        it: Item = index.data(Qt.ItemDataRole.UserRole)
        if it is None:
            return
        p.save()
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(option.rect).adjusted(2, 1, -2, -1)
        if it.above:
            tall = self._head(index)
            p.setFont(T.font(12, 600))
            p.setPen(T.colour("accent"))
            p.drawText(QPointF(r.left() + T.px(12), r.top() + tall - T.px(5) - p.fontMetrics().descent()), it.above)
            r.setTop(r.top() + tall)
        chosen = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        focus = bool(option.state & QStyle.StateFlag.State_HasFocus) and self.parent().hasFocus()
        if chosen or hover:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.colour("select" if chosen else "surface2"))
            p.drawRoundedRect(r, T.px(8), T.px(8))
        if focus:
            p.setPen(QPen(T.colour("focus"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), T.px(8), T.px(8))
        x = r.left() + T.px(12)
        title_font, small = T.font(14, 600), T.font(13)
        fm, fs = QFontMetrics(title_font), QFontMetrics(small)
        y = r.top() + T.px(8)
        if it.tone:
            s = T.px(12)
            icons.status_shape(p, it.tone, QRectF(x, y + (fm.height() - s) / 2, s, s), T.tone(it.tone))
            x += T.px(24)
        right = r.right() - T.px(12)
        if it.side:
            p.setFont(small)
            p.setPen(T.colour("muted"))
            side = fs.elidedText(it.side, Qt.TextElideMode.ElideRight, int((right - x) * .6))
            w = fs.horizontalAdvance(side)
            p.drawText(QPointF(right - w, y + fm.ascent()), side)
            right -= w + T.px(10)
        p.setFont(title_font)
        p.setPen(T.colour("text"))
        _marked(p, x, y + fm.ascent(), fm.elidedText(it.title, Qt.TextElideMode.ElideRight, int(right - x)), it.marks)
        if it.detail:
            p.setFont(small)
            p.setPen(T.colour("muted") if not chosen else T.colour("text"))
            top = y + fm.height() + T.px(3)
            box = QRectF(x, top, r.right() - T.px(12) - x, r.bottom() - top)
            if self._used(it, fs) == 1:
                _marked(p, x, top + fs.ascent(), fs.elidedText(it.detail, Qt.TextElideMode.ElideRight, int(box.width())), it.marks)
            else:
                opt = QTextOption()
                opt.setWrapMode(QTextOption.WrapMode.WordWrap)
                p.setClipRect(box)
                p.drawText(box, _fit(it.detail, fs, int(box.width()), self._used(it, fs)), opt)
        p.restore()


def _marked(p: QPainter, x: float, y: float, text: str, marks: tuple[str, ...]) -> None:
    """One line of text, with the words that were looked for on a tinted ground: not by colour of the letters alone."""
    p.drawText(QPointF(x, y), text)
    fm, low, tint = p.fontMetrics(), text.lower(), T.colour("accent")
    tint.setAlpha(52)
    for m in marks if len(low) == len(text) else ():
        i = low.find(m)
        while i >= 0:
            a, b = fm.horizontalAdvance(text[:i]), fm.horizontalAdvance(text[:i + len(m)])
            box = QRectF(x + a - 1, y - fm.ascent(), b - a + 2, fm.height())
            p.save()
            p.fillRect(box, tint)
            p.fillRect(QRectF(box.left(), box.bottom() - T.px(1), box.width(), T.px(1)), T.colour("accent"))
            p.setClipRect(box)
            p.setPen(T.colour("text"))
            p.drawText(QPointF(x, y), text)
            p.restore()
            i = low.find(m, i + len(m))


def _fit(text: str, fm: QFontMetrics, width: int, lines: int) -> str:
    """Cut text so that it fits in so many lines, ending with an ellipsis when it was cut."""
    words, out, line, used = text.split(), [], "", 1
    for w in words:
        test = f"{line} {w}".strip()
        if fm.horizontalAdvance(test) > width and line:
            if used == lines:
                return " ".join(out[:-1] + [fm.elidedText(line + " " + w, Qt.TextElideMode.ElideRight, width)]) if out else fm.elidedText(test, Qt.TextElideMode.ElideRight, width)
            used, line = used + 1, w
            out.append(w)
        else:
            line = test
            if out:
                out[-1] = f"{out[-1]} {w}"
            else:
                out.append(w)
    return " ".join(out)


class RowList(QListView):
    """A list of Items that keeps its selection and scroll position when the data is refreshed."""

    chosen = Signal(object)          # Item, on any change of selection the user can see
    opened = Signal(object)          # Item, on Enter or double click

    def __init__(self, name: str, lines: int = 2):
        super().__init__()
        self.items = Items()
        self.setModel(self.items)
        self.setItemDelegate(_RowPainter(self, lines))
        self.setAccessibleName(name)
        self.setMouseTracking(True)
        self.setUniformItemSizes(False)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.selectionModel().currentChanged.connect(self._moved)
        self.activated.connect(lambda i: self.opened.emit(i.data(Qt.ItemDataRole.UserRole)))
        self.clicked.connect(lambda i: self.opened.emit(i.data(Qt.ItemDataRole.UserRole)))
        self._quiet = False
        self.fit = False

    def _moved(self, new: QModelIndex, _old: QModelIndex) -> None:
        if not self._quiet and new.isValid():
            self.chosen.emit(new.data(Qt.ItemDataRole.UserRole))

    def current(self) -> Item | None:
        i = self.currentIndex()
        return i.data(Qt.ItemDataRole.UserRole) if i.isValid() else None

    def show_items(self, rows: list[Item], select_first: bool = False) -> None:
        old = self.items.rows
        if rows == old:
            for a, b in zip(old, rows):
                a.data = b.data
            return
        key = self.current().key if self.current() else None
        if [r.key for r in rows] == [r.key for r in old]:
            self.items.rows = rows
            self.items.dataChanged.emit(self.items.index(0), self.items.index(len(rows) - 1))
            self.scheduleDelayedItemsLayout()
            return
        at = self.verticalScrollBar().value()
        self._quiet = True
        self.items.beginResetModel()
        self.items.rows = rows
        self.items.endResetModel()
        self._quiet = False
        if key and self.pick(key, quiet=True):
            pass
        elif select_first and rows:
            self.setCurrentIndex(self.items.index(0))
        self.verticalScrollBar().setValue(at)
        self.updateGeometry()

    def pick(self, key: str, quiet: bool = False) -> bool:
        for i, it in enumerate(self.items.rows):
            if it.key == key:
                self._quiet = quiet
                self.setCurrentIndex(self.items.index(i))
                self._quiet = False
                return True
        return False

    def clear_choice(self) -> None:
        self._quiet = True
        self.selectionModel().clear()
        self._quiet = False

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self.scheduleDelayedItemsLayout()
        if self.fit:
            self.updateGeometry()

    def _content_height(self) -> int:
        return sum(self.sizeHintForRow(i) for i in range(len(self.items.rows))) + 4

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(260), self._content_height() if self.fit else T.px(300))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(160), min(self._content_height(), T.px(120)) if self.fit else T.px(80))


class MasterDetail(QWidget):
    """A list beside its detail. In a narrow window the detail replaces the list, with a way back."""

    arranged = Signal()                    # one of the two was shown or hidden

    def __init__(self, left: QWidget, right: QWidget, back: str = "Back to the list", ratio: tuple[int, int] = (2, 3), narrow: int = 760):
        super().__init__()
        self.left, self.right, self.narrow_at = left, right, narrow
        self.narrow = False
        self.open = False
        self.back = button(back, self.show_list, "quiet")
        self.back.setIcon(icons.icon("back", T.colour("accent"), T.px(16)))
        self.back.hide()
        self.split = QSplitter()
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(T.px(12))
        holder = QWidget()
        lay = column(holder, 6)
        lay.addWidget(self.back, 0, Qt.AlignmentFlag.AlignLeft)
        lay.addWidget(right, 1)
        self.holder = holder
        self.split.addWidget(left)
        self.split.addWidget(holder)
        self.split.setStretchFactor(0, ratio[0])
        self.split.setStretchFactor(1, ratio[1])
        self._ratio = ratio
        self._placed = False
        column(self, 0).addWidget(self.split)
        self._esc = QShortcut(QKeySequence("Esc"), self, self.show_list, context=Qt.ShortcutContext.WidgetWithChildrenShortcut)
        self._esc.setEnabled(False)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        narrow = event.size().width() < T.px(self.narrow_at)
        if not self._placed and not narrow:
            a, b = self._ratio
            w = event.size().width()
            first = min(T.px(520), w * a // (a + b))
            self.split.setSizes([first, w - first])
            self._placed = True
        if narrow != self.narrow:
            self.narrow = narrow
        self._arrange()

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        """As narrow as the wider of the two: when there is no room for both, one gives way."""
        a, b = self.left.minimumSizeHint(), self.right.minimumSizeHint()
        return QSize(max(a.width(), b.width()), max(a.height(), b.height()))

    def _arrange(self) -> None:
        self.left.setVisible(not (self.narrow and self.open))
        self.holder.setVisible(not self.narrow or self.open)
        self.back.setVisible(self.narrow and self.open)
        self._esc.setEnabled(self.narrow and self.open)
        self.arranged.emit()

    def show_detail(self) -> None:
        self.open = True
        self._arrange()

    def show_list(self) -> None:
        self.open = False
        self._arrange()
        views = self.left.findChildren(RowList)
        if views:
            views[0].setFocus()


# ------------------------------------------------------------------------------------------ dialogs
class Sheet(QDialog):
    """Every dialog in the window: a title, plain words, and buttons in the same order each time."""

    def __init__(self, parent: QWidget, title: str, text: str = "", ok: str = "OK", danger: bool = False, cancel: str = "Cancel"):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setModal(True)
        self.comfort = 500                                             # the width that reads well for what is inside
        self.lay = column(self, 12, 22)
        self.lay.setSizeConstraint(QLayout.SizeConstraint.SetNoConstraint)
        self.lay.addWidget(label(title, "head"))
        if text:
            self.lay.addWidget(label(text))
        self.body = column(None, 10)
        self.lay.addLayout(self.body)
        self.problem = label("", tone="bad")
        self.problem.hide()
        self.lay.addWidget(self.problem)
        self.ok = button(ok, self._try, "stop" if danger else "primary")
        self.ok.setAutoDefault(True)
        self.no = button(cancel, self.reject) if cancel else None
        self.lay.addLayout(row(None, *([self.no] if self.no else []), self.ok))
        (self.no if danger and self.no else self.ok).setDefault(True)
        if danger and self.no:
            self.no.setAutoDefault(True)
            self.no.setFocus()
        self.check: Callable[[], str] = lambda: ""

    def showEvent(self, event) -> None:  # noqa: N802
        self._fit()
        super().showEvent(event)

    def _fit(self) -> None:
        """As tall as the words need at a comfortable width, never larger than the screen or the window behind it."""
        room = self.screen().availableGeometry().size()
        w = min(T.px(self.comfort), room.width() - 40)
        need = self._need(w)
        for part in self.findChildren(QAbstractScrollArea):            # a small screen: what scrolls gives way, never the buttons
            spare = part.minimumHeight() - T.px(110)
            if need > room.height() - 60 and spare > 0:
                part.setMinimumHeight(part.minimumHeight() - min(spare, need - room.height() + 60))
                need = self._need(w)
        h = min(need, room.height() - 60)
        self.setMinimumSize(min(w, T.px(320)), min(h, T.px(120)))
        self.resize(w, h)

    def _need(self, w: int) -> int:
        self.lay.invalidate()
        self.lay.activate()
        return self.lay.totalHeightForWidth(w) if self.lay.hasHeightForWidth() else self.lay.totalSizeHint().height()

    def _try(self) -> None:
        wrong = self.check()
        self.problem.setText(wrong)
        self.problem.setVisible(bool(wrong))
        self._fit()
        if not wrong:
            self.accept()


def confirm(parent: QWidget, title: str, text: str, ok: str = "OK", danger: bool = False) -> bool:
    return Sheet(parent, title, text, ok, danger).exec() == QDialog.DialogCode.Accepted


def tell(parent: QWidget, title: str, text: str) -> None:
    Sheet(parent, title, text, "Close", cancel="").exec()


def ask_text(parent: QWidget, title: str, text: str, value: str = "", ok: str = "Send", limit: int = 1500) -> str | None:
    s = Sheet(parent, title, text, ok)
    box = QPlainTextEdit(value)
    box.setAccessibleName(title)
    box.setTabChangesFocus(True)
    box.setMinimumHeight(T.px(110))
    s.body.addWidget(box)
    s.check = lambda: ("Write something first." if not box.toPlainText().strip() else
                       f"That is {len(box.toPlainText()):,} characters; the most Claudia takes is {limit:,}." if len(box.toPlainText()) > limit else "")
    box.setFocus()
    return box.toPlainText().strip() if s.exec() == QDialog.DialogCode.Accepted else None


def ask_money(parent: QWidget, title: str, text: str, value: float, high: float, ok: str = "Add") -> float | None:
    s = Sheet(parent, title, text, ok)
    box = QDoubleSpinBox()
    box.setAccessibleName(title)
    box.setPrefix("$ ")
    box.setDecimals(2)
    box.setRange(0.01, max(0.01, high))
    box.setValue(value)
    s.body.addWidget(box)
    box.setFocus()
    box.selectAll()
    return box.value() if s.exec() == QDialog.DialogCode.Accepted else None


def ask_choice(parent: QWidget, title: str, text: str, choices: list[tuple[str, str]], current: str = "", ok: str = "Use this") -> str | None:
    s = Sheet(parent, title, text, ok)
    box = QComboBox()
    box.setAccessibleName(title)
    for value, words in choices:
        box.addItem(words, value)
    box.setCurrentIndex(max(0, box.findData(current)))
    s.body.addWidget(box)
    box.setFocus()
    return box.currentData() if s.exec() == QDialog.DialogCode.Accepted else None


# ------------------------------------------------------------------------------------------ small drawings
class Meter(QWidget):
    """Spent against a limit, as a bar with the words beside it. The words carry the meaning; the bar only helps."""

    def __init__(self, name: str = "", spent: float = 0.0, limit: float | None = None, unit: str = "$"):
        super().__init__()
        self.name, self.spent, self.limit, self.unit = name, spent, limit, unit
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.set(name, spent, limit)

    def set(self, name: str, spent: float, limit: float | None) -> None:
        self.name, self.spent, self.limit = name, spent, limit
        self.setAccessibleName(f"{name}: {self.words()}")
        self.setToolTip(f"{name}: {self.words()}")
        self.update()

    def words(self) -> str:
        return f"${self.spent:,.2f} of ${self.limit:,.2f}" if self.limit else f"${self.spent:,.2f}, no limit set"

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(220), QFontMetrics(T.font(13)).height() + T.px(14))

    minimumSizeHint = sizeHint

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = T.font(13)
        fm = QFontMetrics(f)
        p.setFont(f)
        words = self.words()
        w = fm.horizontalAdvance(words)
        p.setPen(T.colour("muted"))
        p.drawText(QPointF(self.width() - w, fm.ascent()), words)
        p.setPen(T.colour("text"))
        p.drawText(QPointF(0, fm.ascent()), fm.elidedText(self.name, Qt.TextElideMode.ElideRight, self.width() - w - T.px(12)))
        bar = QRectF(0, fm.height() + T.px(4), self.width(), T.px(6))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(T.colour("border"))
        p.drawRoundedRect(bar, bar.height() / 2, bar.height() / 2)
        part = min(1.0, self.spent / self.limit) if self.limit else 0
        if part > 0:
            p.setBrush(T.colour("bad" if part >= 1 else "warn" if part >= .8 else "accent"))
            p.drawRoundedRect(QRectF(0, bar.y(), max(bar.height(), bar.width() * part), bar.height()), bar.height() / 2, bar.height() / 2)
        p.end()


class KeyWalk:
    """For a chart the left and right arrow keys go through. The keyboard's place shows from the moment it arrives, and a
    chart with nothing in it is passed over. A chart says how many parts it has and what happens at one of them."""

    def _parts(self) -> int:
        raise NotImplementedError

    def _place(self) -> int:
        raise NotImplementedError

    def _go(self, i: int) -> None:
        raise NotImplementedError

    def _walkable(self) -> None:
        """Call this when the parts change."""
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus if self._parts() else Qt.FocusPolicy.NoFocus)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        n, i = self._parts(), self._place()
        if n and event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            by = 1 if event.key() == Qt.Key.Key_Right else -1
            self._go(max(0, min(n - 1, i + by if i >= 0 else 0 if by > 0 else n - 1)))
            self.update()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event) -> None:  # noqa: N802
        n = self._parts()
        if n and event.reason() != Qt.FocusReason.MouseFocusReason and not 0 <= self._place() < n:
            self._go(n - 1)                       # the newest part
        self.update()
        super().focusInEvent(event)

    def focusOutEvent(self, event) -> None:  # noqa: N802
        self.update()
        super().focusOutEvent(event)


class Steps(QWidget):
    """Where something is on its way: done, now, still to come. Hovering a step, or the left and right arrow keys,
    says what it is for, when it was given words."""

    def __init__(self, names: list[str], words: list[str] | None = None):
        super().__init__()
        self.names, self.at, self.tone = names, 0, "accent"
        self.words = words or [""] * len(names)
        self.notes: tuple[str, ...] = ()    # small print under the steps that are still to come
        self.focused = 0                    # the step the keyboard is on
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMouseTracking(True)
        if words:
            self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def _step_at(self, x: float) -> int:
        return max(0, min(len(self.names) - 1, int(x / max(1, self.width()) * len(self.names))))

    def _words_of(self, i: int) -> str:
        state = "done" if i < self.at else "now" if i == self.at else "still to come"
        note = self.notes[i] if i < len(self.notes) and self.notes[i] else ""
        return f"{self.names[i]}: {state}{f', {note}' if note else ''}." + (f" {self.words[i]}" if self.words[i] else "")

    def event(self, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.ToolTip:
            QToolTip.showText(event.globalPos(), self._words_of(self._step_at(event.pos().x())), self)
            return True
        return super().event(event)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.focused = max(0, min(len(self.names) - 1, self.focused + (1 if event.key() == Qt.Key.Key_Right else -1)))
            self._describe_focused()
            self.update()
            return
        super().keyPressEvent(event)

    def focusInEvent(self, event) -> None:  # noqa: N802
        self.focused = max(0, min(self.at, len(self.names) - 1))
        self._describe_focused()
        super().focusInEvent(event)

    def _describe_focused(self) -> None:
        self.setAccessibleDescription(self._words_of(self.focused))

    def set(self, at: int, tone: str = "accent", notes: tuple[str, ...] = ()) -> None:
        if bool(any(notes)) != bool(any(self.notes)):
            self.updateGeometry()
        self.at, self.tone, self.notes = at, tone, notes
        now = "finished" if at >= len(self.names) else f"now at {self.names[at]}, step {at + 1} of {len(self.names)}" if at >= 0 else "not started"
        self.setAccessibleName("Progress: " + now + (". Use the left and right arrow keys to hear about each step." if self.words and any(self.words) else ""))
        self.setToolTip("Progress: " + now)
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(300), T.px(26) + QFontMetrics(T.font(12)).height() * (2 if any(self.notes) else 1))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(160), self.sizeHint().height())

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        n, r = len(self.names), T.px(7)
        f = T.font(12)
        fm = QFontMetrics(f)
        cell = self.width() / n
        y = r + 2
        for i in range(n - 1):
            p.setPen(QPen(T.colour("accent" if i < self.at else "border"), 2))
            p.drawLine(QPointF(cell * (i + .5) + r + 3, y), QPointF(cell * (i + 1.5) - r - 3, y))
        room = max(fm.horizontalAdvance(x) for x in self.names) <= cell - 6
        wide = max((fm.horizontalAdvance(x) for x in self.notes), default=0) <= cell - 6
        for i, name in enumerate(self.names):
            c = QPointF(cell * (i + .5), y)
            if i < self.at:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.colour("accent"))
                p.drawEllipse(c, r, r)
                p.setPen(QPen(T.colour("bg"), 1.8, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
                p.drawPolyline([QPointF(c.x() - r * .42, c.y()), QPointF(c.x() - r * .08, c.y() + r * .36), QPointF(c.x() + r * .45, c.y() - r * .34)])
            elif i == self.at:
                icons.status_shape(p, self.tone, QRectF(c.x() - r, c.y() - r, 2 * r, 2 * r), T.tone(self.tone))
            else:
                p.setPen(QPen(T.colour("control"), 1.5))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(c, r - 1, r - 1)
            if self.hasFocus() and i == self.focused:
                p.setPen(QPen(T.colour("focus"), 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawEllipse(c, r + 3, r + 3)
            if room or i == self.at:
                p.setFont(f)
                p.setPen(T.colour("text" if i == self.at else "muted"))
                w = fm.horizontalAdvance(name)
                x = min(max(0.0, c.x() - w / 2), self.width() - w)
                p.drawText(QPointF(x, y + r + T.px(6) + fm.ascent()), name)
            if wide and i < len(self.notes) and self.notes[i]:
                p.setFont(f)
                p.setPen(T.colour("accent"))
                w = fm.horizontalAdvance(self.notes[i])
                p.drawText(QPointF(min(max(0.0, c.x() - w / 2), self.width() - w), y + r + T.px(6) + fm.height() + fm.ascent()), self.notes[i])
        p.end()


class Strip(KeyWalk, QWidget):
    """What an agent did over the last days: full bars where it ran, a thin line where it rested, a red block below the
    line where it should have run and did not, and nothing but dots where nobody looked. Height says it as well as colour.
    Left and right arrow keys go through every span, the same as moving the mouse over it."""

    SAY = {"up": "Running", "rest": "Off as planned, starting or stopped on purpose", "down": "Down", "unknown": "No record: Claudia was off"}

    def __init__(self, days: bool = True):
        super().__init__()
        self.spans: list = []
        self.now = -1
        self.days = days                  # the names of the days below it
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(T.px(34 if days else 30) + (QFontMetrics(T.font(12)).height() if days else 0))

    def set(self, spans: list, words: str = "") -> None:
        self.spans = spans
        self.now = min(self.now, len(spans) - 1)
        self._walkable()
        self.setAccessibleName(f"The last days. {words} Left and right arrow keys go through each part." if spans else f"The last days. {words}")
        self.update()

    def _words_of(self, s) -> str:
        return f"{self.SAY[s.kind]}: {s.start.astimezone():%a %b %d, %I:%M %p} to {s.end.astimezone():%a %I:%M %p}"

    def _parts(self) -> int:
        return len(self.spans)

    def _place(self) -> int:
        return self.now

    def _go(self, i: int) -> None:
        self.now = i
        self.setAccessibleDescription(self._words_of(self.spans[i]))

    def _x(self, t) -> float:
        first, last = self.spans[0].start, self.spans[-1].end
        return 1 + (self.width() - 2) * (t - first).total_seconds() / max(1.0, (last - first).total_seconds())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        """A short outage is thin on the screen, so the nearest one within a few pixels answers first."""
        at, near = event.position().x(), None
        if self.spans:
            downs = [s for s in self.spans if s.kind == "down" and self._x(s.start) - T.px(5) <= at <= self._x(s.end) + T.px(5)]
            near = downs[0] if downs else next((s for s in self.spans if self._x(s.start) <= at <= self._x(s.end)), None)
        self.setToolTip(self._words_of(near) if near else "")

    def paintEvent(self, _event) -> None:  # noqa: N802
        if not self.spans:
            return
        p = QPainter(self)
        f = T.font(12)
        fm = QFontMetrics(f)
        p.setFont(f)
        tall, thin, mid = T.px(18), max(2, T.px(3)), T.px(5) + T.px(18)
        for s in sorted(self.spans, key=lambda s: s.kind == "down"):          # an outage is drawn last, so it is never covered
            a, b = self._x(s.start), self._x(s.end)
            if s.kind == "up":
                p.fillRect(QRectF(a, mid - tall, max(1.0, b - a), tall), T.colour("good"))
            elif s.kind == "rest":
                p.fillRect(QRectF(a, mid - thin, max(1.0, b - a), thin), T.colour("muted"))
            elif s.kind == "down":
                wide = max(b - a, float(T.px(3)))
                p.fillRect(QRectF(min(a, self.width() - 1 - wide) - 1, 0, wide + 2, mid + T.px(5)), self.palette().window())
                p.fillRect(QRectF(min(a, self.width() - 1 - wide), 0, wide, mid + T.px(5)), T.colour("bad"))
            else:
                p.setPen(QPen(T.colour("control"), max(1, T.px(1.5)), Qt.PenStyle.DotLine))
                p.drawLine(QPointF(a, mid - 1), QPointF(b, mid - 1))
        first, last = self.spans[0].start.astimezone(), self.spans[-1].end.astimezone()
        day, free = first.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1), 0.0
        while day <= last:
            x, name = self._x(day), f"{day:%a}"
            p.setPen(QPen(T.colour("border"), 1))
            p.drawLine(QPointF(x, mid + 1), QPointF(x, mid + T.px(6)))
            if self.days and x >= free and x + fm.horizontalAdvance(name) <= self.width():
                p.setPen(T.colour("muted"))
                p.drawText(QPointF(x, self.height() - fm.descent()), name)
                free = x + fm.horizontalAdvance(name) + T.px(10)
            day += timedelta(days=1)
        if self.hasFocus() and 0 <= self.now < len(self.spans):
            s = self.spans[self.now]
            a, b = self._x(s.start), self._x(s.end)
            p.setPen(QPen(T.colour("focus"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRect(QRectF(a, 0, max(2.0, b - a), mid + T.px(5)))


class Lane(KeyWalk, QWidget):
    """One agent's day from midnight to midnight, drawn like Strip: a frame where it should run, full bars where it did, a
    red block where it was down, a small mark where a new version began, and a line for now. Left and right arrow keys go
    from one moment of the day to the next, the same as moving the mouse over it."""

    def __init__(self, hours: bool = False):
        super().__init__()
        self.lane = self.day = None
        self.hours = hours                # the hours below it
        self.stops: list[tuple] = []       # (when, words), in order: every moment the arrow keys can stop at
        self.now_at = -1
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(T.px(34) + (QFontMetrics(T.font(12)).height() + T.px(4) if hours else 0))

    def set(self, lane, day) -> None:
        self.lane, self.day = lane, day
        self.setAccessibleName(f"{lane.name} today. {lane.words(day.now)}." + (f" It {lane.plan_words}." if lane.plan_words else "") + (" Left and right arrow keys go through the day." if lane.spans or lane.marks or lane.plan else ""))
        stops = [(when, f"New version: {text}") for when, text in lane.marks]
        stops += [(s.start, f"{Strip.SAY[s.kind]} starts") for s in lane.spans] + [(s.end, f"{Strip.SAY[s.kind]} ends") for s in lane.spans]
        stops += [x for a, b in lane.plan for x in ((a, "Should start"), (b, "Should stop"))]
        self.stops = sorted(stops, key=lambda x: x[0])
        self.now_at = min(self.now_at, len(self.stops) - 1)
        self._walkable()
        self.update()

    def _parts(self) -> int:
        return len(self.stops)

    def _place(self) -> int:
        return self.now_at

    def _go(self, i: int) -> None:
        self.now_at = i
        when, words = self.stops[i]
        self.setAccessibleDescription(f"{when.astimezone():%I:%M %p}".lstrip("0") + ": " + words)

    def _x(self, t) -> float:
        return 1 + (self.width() - 2) * (t - self.day.start).total_seconds() / max(1.0, (self.day.end - self.day.start).total_seconds())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self.lane is None:
            return
        at, near = event.position().x(), T.px(5)
        say = lambda t: f"{t.astimezone():%I:%M %p}".lstrip("0")  # noqa: E731
        for when, text in self.lane.marks:
            if abs(self._x(when) - at) <= near:
                return self.setToolTip(f"New version at {say(when)}: {text}")
        spans = sorted(self.lane.spans, key=lambda s: s.kind != "down")
        s = next((s for s in spans if self._x(s.start) - near * (s.kind == "down") <= at <= self._x(s.end) + near * (s.kind == "down")), None)
        if s is not None:
            return self.setToolTip(f"{Strip.SAY[s.kind]}, {say(s.start)} to {say(s.end)}")
        p = next(((a, b) for a, b in self.lane.plan if self._x(a) - near <= at <= self._x(b) + near), None)
        self.setToolTip(f"Should run from {say(p[0])} to {say(p[1])}" if p else "")

    def paintEvent(self, _event) -> None:  # noqa: N802
        if self.lane is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = T.font(12)
        fm = QFontMetrics(f)
        p.setFont(f)
        top, tall, thin = T.px(7), T.px(18), max(2, T.px(3))
        base, now = top + tall, self._x(self.day.now)
        p.setPen(QPen(T.colour("border"), 1))
        for h in range(0, 25, 6):
            x = 1 + (self.width() - 2) * h / 24
            p.drawLine(QPointF(x, 0), QPointF(x, base + T.px(6)))
        frames = [(self.day.start, self.day.end)] if self.lane.always and self.lane.state != "elsewhere" else self.lane.plan
        p.setPen(QPen(T.colour("control"), 1))
        for a, b in frames:
            p.drawRoundedRect(QRectF(self._x(a) + .5, top + .5, max(T.px(4), self._x(b) - self._x(a) - 1), tall - 1), T.px(3), T.px(3))
        p.setPen(Qt.PenStyle.NoPen)
        for s in sorted(self.lane.spans, key=lambda s: s.kind == "down"):
            a, b = self._x(s.start), self._x(s.end)
            if s.kind == "up":
                p.fillRect(QRectF(a, top, max(2.0, b - a), tall), T.colour("good"))
            elif s.kind == "rest":
                p.fillRect(QRectF(a, base - thin, max(1.0, b - a), thin), T.colour("muted"))
            elif s.kind == "down":
                wide = max(b - a, float(T.px(3)))
                p.fillRect(QRectF(a - 1, top - T.px(5), wide + 2, tall + T.px(10)), self.palette().window())
                p.fillRect(QRectF(a, top - T.px(5), wide, tall + T.px(10)), T.colour("bad"))
            else:
                p.setPen(QPen(T.colour("control"), max(1, T.px(1.5)), Qt.PenStyle.DotLine))
                p.drawLine(QPointF(a, base - 1), QPointF(b, base - 1))
                p.setPen(Qt.PenStyle.NoPen)
        for when, _ in self.lane.marks:
            x, r = self._x(when), T.px(5)
            p.setPen(QPen(self.palette().window().color(), 2))
            p.setBrush(T.colour("accent"))
            p.drawPolygon([QPointF(x, top + tall / 2 - r), QPointF(x + r, top + tall / 2), QPointF(x, top + tall / 2 + r), QPointF(x - r, top + tall / 2)])
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(T.colour("text"), max(2, T.px(2))))
        p.drawLine(QPointF(now, 0), QPointF(now, base + T.px(7)))
        if self.hasFocus() and 0 <= self.now_at < len(self.stops):
            at = self._x(self.stops[self.now_at][0])
            p.setPen(QPen(T.colour("focus"), 2))
            p.drawLine(QPointF(at, 0), QPointF(at, base + T.px(7)))
        if self.hours:
            p.setPen(T.colour("muted"))
            for h in range(0, 25, 6):
                x, name = 1 + (self.width() - 2) * h / 24, DayBar.clock(h)
                wide = fm.horizontalAdvance(name)
                p.drawText(QPointF(min(max(1.0, x - wide / 2), self.width() - wide), self.height() - fm.descent()), name)


class Days(KeyWalk, QWidget):
    """One agent's month: a cell for every day. A full cell ran, a red block hangs below the line for the part it was down, a
    thin line rested, dots were not looked at, and a diamond is a new version. A click or the arrow keys pick a day."""

    picked = Signal(int)

    def __init__(self, dates: bool = False):
        super().__init__()
        self.days: list = []
        self.at = -1
        self.dates = dates                # the dates below it
        self.setMouseTracking(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(T.px(150))
        self.setFixedHeight(T.px(42) + (QFontMetrics(T.font(12)).height() + T.px(4) if dates else 0))

    def set(self, row) -> None:
        self.days = row.days
        self.setAccessibleName(f"{row.name}, the last {len(row.days)} days. {row.words()}. Left and right arrow keys go from day to day.")
        self._walkable()
        self.update()

    def choose(self, i: int) -> None:
        """Marks a day without telling anybody (another agent's row was used)."""
        self.at = i
        self.update()

    def _parts(self) -> int:
        return len(self.days)

    def _place(self) -> int:
        return self.at

    def _go(self, i: int) -> None:
        self.at = i
        d = self.days[i]
        self.setAccessibleDescription(f"{d.title()}: {d.words()}")
        self.picked.emit(i)

    def _box(self, i: int) -> tuple[float, float]:
        wide = self.width() / max(1, len(self.days))
        return i * wide, wide

    def _day_at(self, x: float) -> int:
        return max(0, min(len(self.days) - 1, int(x / max(1.0, self.width() / max(1, len(self.days))))))

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self.days:
            d = self.days[self._day_at(event.position().x())]
            self.setToolTip(f"{d.title()}: {d.words()}")

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if self.days and event.button() == Qt.MouseButton.LeftButton:
            self._go(self._day_at(event.position().x()))
            self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = T.font(12)
        fm = QFontMetrics(f)
        p.setFont(f)
        top, tall, hang, thin = T.px(11), T.px(18), T.px(10), max(2, T.px(3))
        base, gap = top + tall, max(1.0, T.px(1.5))
        for i, d in enumerate(self.days):
            x, wide = self._box(i)
            cell, kind = QRectF(x + gap, top, max(2.0, wide - 2 * gap), tall), d.kind()
            if i == self.at:
                p.setPen(QPen(T.colour("focus" if self.hasFocus() else "control"), 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(QRectF(x, top - T.px(4), wide, tall + hang + T.px(6)).adjusted(1, 0, -1, 0), T.px(3), T.px(3))
            p.setPen(Qt.PenStyle.NoPen)
            if kind == "unknown":
                p.setPen(QPen(T.colour("control"), max(1, T.px(1.5)), Qt.PenStyle.DotLine))
                p.drawLine(QPointF(cell.left(), base - 1), QPointF(cell.right(), base - 1))
            elif kind == "rest":
                p.fillRect(QRectF(cell.left(), base - thin, cell.width(), thin), T.colour("muted"))
            else:
                bad = tall * d.bad()
                if d.up:
                    p.fillRect(cell.adjusted(0, min(bad, tall - thin), 0, 0), T.colour("good"))
                if kind == "down":                     # below the line, so its shape says it as well as its colour
                    deep = max(T.px(4), hang * min(1.0, d.bad() * 4))
                    p.fillRect(QRectF(cell.left(), base + max(1, T.px(1)), cell.width(), deep), T.colour("bad"))
            if d.marks:
                r, mid = T.px(4), cell.center().x()
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(T.colour("accent"))
                p.drawPolygon([QPointF(mid, 0), QPointF(mid + r, r), QPointF(mid, 2 * r), QPointF(mid - r, r)])
        if self.dates and self.days:
            p.setPen(T.colour("muted"))
            free = float(self.width())
            for i in range(len(self.days) - 1, -1, -7):
                x, wide = self._box(i)
                name = "Today" if i == len(self.days) - 1 else f"{self.days[i].date:%b} {self.days[i].date.day}"
                long = fm.horizontalAdvance(name)
                left = min(max(0.0, x + wide / 2 - long / 2), self.width() - long)
                if left + long <= free:
                    p.drawText(QPointF(left, self.height() - fm.descent()), name)
                    free = left - T.px(8)


class Troubles(QWidget):
    """The last day of one log: a column for every half hour with an error or a warning. A click, or the arrow keys and Enter,
    goes to that place in the log."""

    chosen = Signal(object)

    def __init__(self):
        super().__init__()
        self.parts: list[tuple] = []
        self.now = -1                      # the column the keyboard is on
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(T.px(44) + QFontMetrics(T.font(12)).height())

    def set(self, parts: list[tuple]) -> None:
        if parts == self.parts:
            return
        self.parts = parts
        self.now = min(self.now, len(parts) - 1)
        self._say()
        self.update()

    def words(self) -> str:
        e, w = sum(p[1] for p in self.parts), sum(p[2] for p in self.parts)
        if not e and not w:
            return "No error and no warning in the last 24 hours"
        return " and ".join(x for x in (f"{e:,} error{'s' if e != 1 else ''}" if e else "", f"{w:,} warning{'s' if w != 1 else ''}" if w else "") if x) + " in the last 24 hours"

    def part_words(self, i: int) -> str:
        when, e, w = self.parts[i]
        at = when.astimezone()
        return f"{at:%a} {at:%I:%M %p}: ".replace(" 0", " ") + (", ".join(x for x in (f"{e} error{'s' if e != 1 else ''}" if e else "", f"{w} warning{'s' if w != 1 else ''}" if w else "") if x) or "nothing")

    def _say(self) -> None:
        self.setAccessibleName(self.words() + (f". {self.part_words(self.now)}. Enter goes there." if self.now >= 0 else ". Arrow keys go from one to the next."))

    def step(self, by: int) -> bool:
        """To the next or last half hour with a trouble in it."""
        n = len(self.parts)
        i = (self.now if self.now >= 0 else (n if by < 0 else -1)) + by
        while 0 <= i < n and not (self.parts[i][1] or self.parts[i][2]):
            i += by
        if not 0 <= i < n:
            return False
        self.now = i
        self._say()
        self.update()
        return True

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Left, Qt.Key.Key_Right):
            self.step(-1 if event.key() == Qt.Key.Key_Left else 1)
        elif event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space) and self.now >= 0:
            self.chosen.emit(self.parts[self.now][0])
        else:
            super().keyPressEvent(event)

    def _at(self, x: float) -> int:
        """The column under the pointer, or the nearest one with something in it, two columns away at most."""
        if not self.parts:
            return -1
        i = min(len(self.parts) - 1, max(0, int(x / max(1, self.width()) * len(self.parts))))
        near = [k for k in (i, i - 1, i + 1, i - 2, i + 2) if 0 <= k < len(self.parts) and (self.parts[k][1] or self.parts[k][2])]
        return near[0] if near else i

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        i = self._at(event.position().x())
        some = i >= 0 and (self.parts[i][1] or self.parts[i][2])
        self.setToolTip(self.part_words(i) + (". Click to go there" if some else "") if i >= 0 else "")
        self.setCursor(Qt.CursorShape.PointingHandCursor if some else Qt.CursorShape.ArrowCursor)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        i = self._at(event.position().x())
        if event.button() == Qt.MouseButton.LeftButton and i >= 0:
            self.now = i
            self._say()
            self.update()
            self.chosen.emit(self.parts[i][0])

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        f = T.font(12)
        fm = QFontMetrics(f)
        p.setFont(f)
        n = len(self.parts)
        if not n:
            return
        base, tall, wide = T.px(36), T.px(30), self.width() / n
        most = max(max(a + b for _, a, b in self.parts), 1)
        p.setPen(QPen(T.colour("control"), 1))
        p.drawLine(QPointF(0, base + .5), QPointF(self.width(), base + .5))
        for i, (when, bad, warn) in enumerate(self.parts):
            x, w = i * wide + 1, max(2.0, wide - 2)
            if bad or warn:
                h = max(float(T.px(6)), tall * ((bad + warn) / most) ** .5)          # one error beside a hundred is still seen
                part = h * bad / (bad + warn)
                part = max(part, T.px(4)) if bad else 0
                p.fillRect(QRectF(x, base - h, w, h), T.colour("warn"))
                if bad:
                    p.fillRect(QRectF(x, base - part, w, part), T.colour("bad"))
            if i == self.now:
                p.setPen(QPen(T.colour("focus"), max(2, T.px(2))))
                p.drawRect(QRectF(x - 1, 2, w + 1, base - 2))
            at = when.astimezone()
            if at.minute == 0 and at.hour % 6 == 0:
                p.setPen(QPen(T.colour("control"), 1))
                p.drawLine(QPointF(x, base), QPointF(x, base + T.px(4)))
                p.setPen(T.colour("muted"))
                name = DayBar.clock(at.hour)
                if x + fm.horizontalAdvance(name) < self.width():
                    p.drawText(QPointF(x, base + T.px(5) + fm.ascent()), name)
        if self.hasFocus():
            p.setPen(QPen(T.colour("focus"), 2))
            p.drawRoundedRect(QRectF(1, 1, self.width() - 2, self.height() - 2), T.px(4), T.px(4))


class DayBar(QWidget):
    """One day from midnight to midnight: the quiet hours, when the break room is read, and now."""

    def __init__(self):
        super().__init__()
        self.start, self.end, self.read = None, 7, 6
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setFixedHeight(T.px(40) + 2 * QFontMetrics(T.font(12)).height())

    @staticmethod
    def clock(h: int) -> str:
        return f"{h % 24 % 12 or 12} {'AM' if h % 24 < 12 else 'PM'}"

    def words(self) -> str:
        if self.start is None or self.start == self.end:
            return "Never quiet"
        n = (self.end - self.start) % 24
        return f"Quiet from {self.clock(self.start)} to {self.clock(self.end)}, {n} hour{'s' if n != 1 else ''}"

    def set(self, start: int | None, end: int, read: int) -> None:
        self.start, self.end, self.read = start, end, read
        self.setAccessibleName(f"The day: {self.words()}. She reads the break room at {self.clock(read)}.")
        self.setToolTip(self.words())
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = T.font(12)
        fm = QFontMetrics(f)
        p.setFont(f)
        w, top, tall, r = self.width() - 2, fm.height() + T.px(6), T.px(16), T.px(5)
        at = lambda h: 1 + w * h / 24  # noqa: E731
        p.setPen(QPen(T.colour("control"), 1))
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.drawRoundedRect(QRectF(1, top, w, tall), r, r)
        if self.start is not None and self.start != self.end:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.colour("accent"))
            for a, b in ([(self.start, self.end)] if self.start < self.end else [(self.start, 24), (0, self.end)]):
                if b > a:
                    p.drawRoundedRect(QRectF(at(a), top, at(b) - at(a), tall), r, r)
        now = datetime.now()
        x = at(now.hour + now.minute / 60)
        p.setPen(QPen(T.colour("text"), max(2, T.px(2))))
        p.drawLine(QPointF(x, top - T.px(4)), QPointF(x, top + tall + T.px(4)))
        p.setPen(T.colour("text"))
        say = self.words()
        p.drawText(QPointF(1, fm.ascent()), say)
        note = f"Now, {now:%I:%M %p}".replace(", 0", ", ")
        wide = fm.horizontalAdvance(note)
        nx = min(max(1.0, x - wide / 2), self.width() - wide)
        if nx > fm.horizontalAdvance(say) + T.px(14):
            p.setPen(T.colour("muted"))
            p.drawText(QPointF(nx, fm.ascent()), note)
        p.setPen(T.colour("muted"))
        base = top + tall + T.px(8) + fm.ascent()
        for h in (0, 6, 12, 18, 24):
            name = self.clock(h)
            wide = fm.horizontalAdvance(name)
            p.drawText(QPointF(min(max(1.0, at(h) - wide / 2), self.width() - wide), base), name)
        p.end()


class Tiles(QWidget):
    """A few numbers side by side, each with what it means and how it was the week before. As many in a line as fit."""

    def __init__(self, least: int = 190):
        super().__init__()
        self.least, self.parts, self.across = least, [], 0
        self.grid = QGridLayout(self)
        self.grid.setContentsMargins(0, 0, 0, 0)
        self.grid.setSpacing(T.px(12))

    def set(self, rows: list[tuple[str, str, str, str]]) -> None:
        """rows: (what it is, the number, the words below, tone of the words)"""
        while len(self.parts) < len(rows):
            p = Pane(2, 14)
            parts = (p, label("", "label"), label("", "title", wrap=False), label("", "muted"))
            for w in parts[1:]:
                p.lay.addWidget(w)
            p.lay.addStretch(1)
            self.parts.append(parts)
        for (pane, name, number, words), r in zip(self.parts, rows):
            name.setText(r[0])
            number.setText(r[1])
            words.setText(r[2])
            set_tone(words, r[3])
            pane.setAccessibleName(f"{r[0]}: {r[1]}. {r[2]}")
        self._place(True)

    def _place(self, again: bool = False) -> None:
        n = len(self.parts)
        fit = max(1, (self.width() + T.px(12)) // T.px(self.least + 12))
        across = n if fit >= n else 2 if fit >= 2 else 1
        if n and (again or across != self.across):
            self.across = across
            for i, (pane, *_rest) in enumerate(self.parts):
                self.grid.addWidget(pane, i // across, i % across)
            for i in range(n):
                self.grid.setColumnStretch(i, 1 if i < across else 0)

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._place()


class BeforeAfter(KeyWalk, QWidget):
    """Single readings as dots on both sides of the moment a version was switched on, with the typical value of each side.
    Left and right arrow keys go from one reading to the next, the same as moving the mouse near it."""

    def __init__(self):
        super().__init__()
        self.before: list = []
        self.after: list = []
        self.left: list = []
        self.since = None
        self.unit = ""
        self._at: list[tuple[QPointF, str]] = []
        self._hover = -1
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setMinimumHeight(T.px(190))
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def _parts(self) -> int:
        return len(self.before) + len(self.after) + len(self.left) if self.since is not None else 0

    def _place(self) -> int:
        return self._hover

    def _go(self, i: int) -> None:
        if not self._at:                          # not drawn yet, so there is no dot to stand on
            return
        self._hover = min(i, len(self._at) - 1)
        self.setToolTip(self._at[self._hover][1])
        self.setAccessibleDescription(self._at[self._hover][1])

    def focusOutEvent(self, event) -> None:  # noqa: N802
        self._hover = -1
        super().focusOutEvent(event)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(420), T.px(190))

    def set(self, before: list, after: list, since, unit: str = "", left: list | None = None) -> None:
        """before and after: (datetime, number) pairs. left: readings that do not count, drawn as open circles."""
        self.before, self.after, self.since, self.unit, self.left = before, after, since, unit, left or []
        self._hover = -1
        self._walkable()
        self.setAccessibleName("Readings before and after. " + "; ".join(
            f"{len(rows)} {name}" + (f", typically {self.words(self.typical(rows))}" if rows else "") for name, rows in (("before", before), ("after", after)))
            + (f"; {len(self.left)} left out" if self.left else ""))
        self.update()

    @staticmethod
    def typical(rows: list) -> float:
        v = sorted(x for _, x in rows)
        return (v[(len(v) - 1) // 2] + v[len(v) // 2]) / 2

    def words(self, v: float) -> str:
        return f"{v:,.0f}{self.unit}" if abs(v) >= 100 else f"{v:.3g}{self.unit}"

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        """The nearest dot answers, so nobody has to hit it exactly."""
        at = event.position()
        near = min(range(len(self._at)), key=lambda i: (self._at[i][0] - at).manhattanLength(), default=-1)
        if near >= 0 and (self._at[near][0] - at).manhattanLength() > T.px(28):
            near = -1
        if near != self._hover:
            self._hover = near
            self.setToolTip(self._at[near][1] if near >= 0 else "")
            self.update()

    def leaveEvent(self, _event) -> None:  # noqa: N802
        if not self.hasFocus():                   # the keyboard keeps its place when the mouse only passes by
            self._hover = -1
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        self._at = []
        rows = self.before + self.after + self.left
        if not rows or self.since is None:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = T.font(12)
        fm = QFontMetrics(f)
        p.setFont(f)
        r = T.px(4)
        first, last = min(min(t for t, _ in rows), self.since), max(max(t for t, _ in rows), self.since)
        span = max(1.0, (last - first).total_seconds())
        low, high = min(0.0, min(v for _, v in rows)), max(v for _, v in rows)
        high = high if high > low else low + 1
        axis = max(fm.horizontalAdvance(self.words(high)), fm.horizontalAdvance(self.words(low))) + T.px(8)
        left, right = axis + r, self.width() - r - 2
        top, base = 2 * fm.height() + T.px(14), self.height() - fm.height() - T.px(8)

        def x(t) -> float:
            return left + (right - left) * (t - first).total_seconds() / span

        def y(v) -> float:
            return base - (base - top) * (v - low) / (high - low)
        p.setPen(QPen(T.colour("border"), 1))
        for v in (low, high):
            p.drawLine(QPointF(axis, y(v)), QPointF(self.width(), y(v)))
        p.setPen(T.colour("muted"))
        for v in (low, high):
            p.drawText(QPointF(axis - T.px(8) - fm.horizontalAdvance(self.words(v)), y(v) + fm.ascent() / 2 - 1), self.words(v))
        cut = x(self.since)
        ring = QPen(T.colour("surface"), 1.5)
        for side, a, b in ((self.before, left, cut), (self.after, cut, right)):
            if side:
                p.setPen(QPen(T.colour("text"), 2))
                p.drawLine(QPointF(a - r, y(self.typical(side))), QPointF(b + (r if b == right else -r), y(self.typical(side))))
        for side, colour in ((self.before, "muted"), (self.after, "accent")):
            for t, v in side:
                at = QPointF(x(t), y(v))
                here = len(self._at) == self._hover
                p.setPen(ring)
                p.setBrush(T.colour("focus" if here else colour))
                p.drawEllipse(at, r + (2 if here else 0), r + (2 if here else 0))
                when = t.astimezone()
                self._at.append((at, f"{self.words(v)}, {when:%b %d}, {when.hour % 12 or 12}:{when:%M} {'AM' if when.hour < 12 else 'PM'}"))
        p.setBrush(Qt.BrushStyle.NoBrush)
        for t, v in self.left:
            here = len(self._at) == self._hover
            p.setPen(QPen(T.colour("focus" if here else "muted"), 1.5))
            p.drawEllipse(QPointF(x(t), y(v)), r, r)
            when = t.astimezone()
            self._at.append((QPointF(x(t), y(v)), f"{self.words(v)}, {when:%b %d}, {when.hour % 12 or 12}:{when:%M} {'AM' if when.hour < 12 else 'PM'}. Left out: an outside failure"))
        p.setPen(QPen(T.colour("text"), 1.5, Qt.PenStyle.DashLine))
        p.drawLine(QPointF(cut, top - T.px(6)), QPointF(cut, base))
        bold = T.font(13, 600)
        bm = QFontMetrics(bold)
        for side, name in ((self.before, "Before"), (self.after, "After")):
            words = f"typically {self.words(self.typical(side))}" if side else "nothing yet"
            wide = max(bm.horizontalAdvance(name), fm.horizontalAdvance(words))
            tx = axis if name == "Before" else min(max(axis, cut + T.px(8)), self.width() - wide)
            p.setPen(T.colour("text"))
            p.setFont(bold)
            p.drawText(QPointF(tx, bm.ascent()), name)
            p.setFont(f)
            p.setPen(T.colour("muted"))
            p.drawText(QPointF(tx, bm.height() + fm.ascent()), words)
        marks = [(left, f"{first.astimezone():%b %d}"), (cut, f"Switched on {self.since.astimezone():%b %d}"), (right, f"{last.astimezone():%b %d}")]
        taken: list[tuple[float, float]] = []
        for at, text in (marks[1], marks[0], marks[2]):
            w = fm.horizontalAdvance(text)
            tx = min(max(axis, at - w / 2), self.width() - w)
            if all(tx > e + 6 or tx + w < s - 6 for s, e in taken):
                taken.append((tx, tx + w))
                p.drawText(QPointF(tx, self.height() - fm.descent()), text)
        p.end()


class Shares(QWidget):
    """Parts of a whole, largest first: the name, a bar, the amount and its share."""

    def __init__(self, name: str, amount: Callable[[float], str] = "${:,.2f}".format, lined: bool = False):
        super().__init__()
        self.name, self.amount, self.lined = name, amount, lined         # lined: the words begin under each other
        self.rows: list[tuple[str, float]] = []
        self.said: list[str] = []
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set(self, rows: list[tuple[str, float]], said: list[str] | None = None) -> None:
        """said: words of its own for the end of each line, in place of the amount and its share."""
        self.rows = rows
        self.said = said or [self._words(v) for _, v in rows]
        self.setAccessibleName(f"{self.name}. " + "; ".join(f"{a}: {b}" for (a, _), b in zip(rows, self.said)))
        self.updateGeometry()
        self.update()

    def _words(self, v: float) -> str:
        part = 100 * v / (sum(x for _, x in self.rows) or 1)
        return f"{self.amount(v)}, {'under 1' if 0 < part < 1 else f'{part:.0f}'}%"

    def _row(self) -> int:
        return QFontMetrics(T.font(13)).height() + T.px(9)

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(320), self._row() * len(self.rows))

    minimumSizeHint = sizeHint

    def paintEvent(self, _event) -> None:  # noqa: N802
        if not self.rows:
            return
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = T.font(13)
        fm = QFontMetrics(f)
        p.setFont(f)
        gap, high = T.px(12), T.px(10)
        right = max(fm.horizontalAdvance(x) for x in self.said)
        left = min(max(fm.horizontalAdvance(a) for a, _ in self.rows) + 2, int((self.width() - right) * .6))
        room = max(T.px(20), self.width() - left - right - 2 * gap)
        peak = max(v for _, v in self.rows) or 1
        for i, (name, v) in enumerate(self.rows):
            y = i * self._row()
            p.setPen(T.colour("text"))
            p.drawText(QPointF(0, y + fm.ascent()), fm.elidedText(name, Qt.TextElideMode.ElideRight, left))
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.colour("accent"))
            if v > 0:
                p.drawRoundedRect(QRectF(left + gap, y + (fm.height() - high) / 2, max(T.px(3), room * v / peak), high), T.px(3), T.px(3))
            p.setPen(T.colour("muted"))
            p.drawText(QPointF(self.width() - right if self.lined else self.width() - fm.horizontalAdvance(self.said[i]), y + fm.ascent()), self.said[i])
        p.end()


class Finds(KeyWalk, QWidget):
    """Builds side by side, and what a second model found in each: a full square with a mark is serious, an empty one is small,
    a dash is nothing. Left and right arrow keys go from build to build."""

    HIGH = 6

    def __init__(self, name: str):
        super().__init__()
        self.name, self.rows, self.at = name, [], -1
        self.setMouseTracking(True)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def set(self, rows: list[dict]) -> None:
        """rows: what builds.caught gives, oldest first."""
        self.rows = rows
        self.at = min(self.at, len(rows) - 1)
        self.setAccessibleName(f"{self.name}, {len(rows)} build{'' if len(rows) == 1 else 's'}. " + ". ".join(self._words(r) for r in self._shown()[-3:]) + ". Left and right arrow keys go through them.")
        self._walkable()
        self.updateGeometry()
        self.update()

    @staticmethod
    def _words(r: dict) -> str:
        c = r["checked"]
        found = [f"{c['serious']} serious" if c["serious"] else "", f"{c['small']} small" if c["small"] else ""]
        words = ", ".join(x for x in found if x) or "nothing found"
        return f"{r['agent']} {r['version']}: {words}" + ("" if c["first"] is None else ", tests passed at the first try" if c["first"] else ", tests needed repairs") + (f", sent back {c['back']} time{'' if c['back'] == 1 else 's'} at the end" if c["back"] else "")

    def _wide(self) -> float:
        return float(T.px(74))

    def _shown(self) -> list[dict]:
        """The newest that fit."""
        return self.rows[-max(1, int(self.width() / self._wide())):]

    def _parts(self) -> int:
        return len(self._shown())

    def _place(self) -> int:
        return min(self.at, self._parts() - 1)

    def _go(self, i: int) -> None:
        self.at = i
        self.setAccessibleDescription(self._words(self._shown()[i]))

    def _unit(self) -> int:
        return T.px(13)

    def _deep(self) -> int:
        """The tallest stack, so that a few small finds leave no hole above them."""
        return max([1, *(min(self.HIGH, r["checked"]["serious"] + r["checked"]["small"]) for r in self.rows)])

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(320), self._deep() * (self._unit() + T.px(3)) + 2 * QFontMetrics(T.font(12)).height() + T.px(14))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(90), self.sizeHint().height())

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        i, shown = int(event.position().x() / self._wide()), self._shown()
        self.setToolTip(self._words(shown[i]) if 0 <= i < len(shown) else "")

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = T.font(12)
        fm = QFontMetrics(f)
        p.setFont(f)
        unit, wide, gap = self._unit(), self._wide(), T.px(3)
        base = self.height() - fm.height() - T.px(6)
        for i, r in enumerate(self._shown()):
            x, c = i * wide, r["checked"]
            kinds = ["bad"] * c["serious"] + ["warn"] * c["small"]
            for n, tone in enumerate(kinds[:self.HIGH]):
                box = QRectF(x + 1, base - (n + 1) * (unit + gap) + gap, unit, unit)
                if tone == "bad":
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(T.colour("bad"))
                    p.drawRoundedRect(box, T.px(3), T.px(3))
                    p.setPen(QPen(self.palette().window().color(), max(1.5, T.px(2))))
                    p.drawLine(QPointF(box.center().x(), box.top() + unit * .22), QPointF(box.center().x(), box.top() + unit * .55))
                    p.drawPoint(QPointF(box.center().x(), box.top() + unit * .78))
                else:
                    p.setPen(QPen(T.colour("warn"), max(1, T.px(1.5))))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRoundedRect(box.adjusted(1, 1, -1, -1), T.px(3), T.px(3))
            p.setPen(T.colour("muted"))
            if len(kinds) > self.HIGH:
                p.drawText(QPointF(x, base - self.HIGH * (unit + gap) - T.px(2)), f"+{len(kinds) - self.HIGH}")
            if not kinds:
                p.setPen(QPen(T.colour("muted"), max(2, T.px(2))))
                p.drawLine(QPointF(x + 1, base - T.px(2)), QPointF(x + unit, base - T.px(2)))
                p.setPen(T.colour("muted"))
            p.drawText(QPointF(x, self.height() - fm.descent() - T.px(2)), fm.elidedText(r["agent"], Qt.TextElideMode.ElideRight, int(wide - T.px(8))))
            if self.hasFocus() and i == self._place():
                p.setPen(QPen(T.colour("focus"), 2))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRoundedRect(QRectF(x - 1, 1, wide - T.px(4), self.height() - 2).intersected(QRectF(self.rect()).adjusted(1, 1, -1, -1)), T.px(4), T.px(4))
        p.end()


class Bars(KeyWalk, QWidget):
    """Amounts per day as columns, with the largest one written out. Left and right arrow keys go from one day to the
    next, the same as moving the mouse over it."""

    def __init__(self, name: str):
        super().__init__()
        self.name = name
        self.rows: list[tuple[str, float]] = []
        self.words: Callable[[float], str] = lambda v: f"${v:,.2f}"
        self.setMinimumHeight(T.px(120))
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._hover = -1

    def set(self, rows: list[tuple[str, float]]) -> None:
        self.rows = rows
        self._hover = min(self._hover, len(rows) - 1)
        self._walkable()
        self.setAccessibleName(f"{self.name}. " + (", ".join(f"{a} {self.words(v)}" for a, v in rows if v) or "nothing yet") + (" Left and right arrow keys go from day to day." if rows else ""))
        self.update()

    def _parts(self) -> int:
        return len(self.rows)

    def _place(self) -> int:
        return self._hover

    def _go(self, i: int) -> None:
        self._hover = i
        self.setToolTip(f"{self.rows[i][0]}: {self.words(self.rows[i][1])}")
        self.setAccessibleDescription(self.toolTip())

    def focusOutEvent(self, event) -> None:  # noqa: N802
        self._hover = -1
        super().focusOutEvent(event)

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        i = int(event.position().x() / (self.width() / len(self.rows))) if self.rows else -1
        if i != self._hover:
            self._hover = i
            self.setToolTip(f"{self.rows[i][0]}: {self.words(self.rows[i][1])}" if 0 <= i < len(self.rows) else "")
            self.update()

    def leaveEvent(self, _event) -> None:  # noqa: N802
        if not self.hasFocus():                   # the keyboard keeps its place when the mouse only passes by
            self._hover = -1
        self.update()

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        f = T.font(12)
        fm = QFontMetrics(f)
        p.setFont(f)
        base, top = self.height() - fm.height() - T.px(6), fm.height() + T.px(6)
        p.setPen(QPen(T.colour("border"), 1))
        p.drawLine(QPointF(0, base), QPointF(self.width(), base))
        if self.rows:
            peak = max(v for _, v in self.rows) or 1
            cell = self.width() / len(self.rows)
            bw = min(T.px(28), cell * .62)
            most = max(range(len(self.rows)), key=lambda i: self.rows[i][1])
            step = max(1, round(T.px(52) / cell + .49))
            for i, (name, v) in enumerate(self.rows):
                x = cell * i + (cell - bw) / 2
                h = (base - top) * v / peak
                if i == self._hover and self.hasFocus():           # a day with nothing spent has no column to light up
                    p.setPen(QPen(T.colour("focus"), 2))
                    p.setBrush(Qt.BrushStyle.NoBrush)
                    p.drawRoundedRect(QRectF(x - T.px(3), base - h - T.px(3), bw + T.px(6), h + T.px(6)), T.px(4), T.px(4))
                if v > 0:
                    p.setPen(Qt.PenStyle.NoPen)
                    p.setBrush(T.colour("focus" if i == self._hover else "accent"))
                    p.drawRoundedRect(QRectF(x, base - h, bw, h), T.px(3), T.px(3))
                if (i == most and v > 0) or i == self._hover:
                    text = self.words(v)
                    w = fm.horizontalAdvance(text)
                    p.setPen(T.colour("text"))
                    p.drawText(QPointF(min(max(0.0, x + bw / 2 - w / 2), self.width() - w), base - h - T.px(4)), text)
                if (len(self.rows) - 1 - i) % step == 0:
                    w = fm.horizontalAdvance(name)
                    p.setPen(T.colour("muted"))
                    p.drawText(QPointF(min(max(0.0, x + bw / 2 - w / 2), self.width() - w), self.height() - fm.descent()), name)
        p.end()


class NavButton(QAbstractButton):
    """One place in the side bar: icon, name, and how many things there need the owner."""

    def __init__(self, icon: str, text: str, key: str = ""):
        super().__init__()
        self.icon_name, self.count, self.count_tone, self.compact = icon, 0, "accent", False
        self.setText(text)
        self.setCheckable(True)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.key = key
        self.set_count(0)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)

    def set_count(self, n: int, tone: str = "accent") -> None:
        self.count, self.count_tone = n, tone
        self.setAccessibleName(self.text() + (f", {n} need you" if n else ""))
        self.setToolTip(self.text() + (f" ({n} need you)" if n else "") + (f"   {self.key}" if self.key else ""))
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(56 if self.compact else 190), T.px(40))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(48), T.px(34))

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(2, 1, -2, -1)
        on = self.isChecked()
        if on or self.underMouse() or self.isDown():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.colour("select" if on else "surface2"))
            p.drawRoundedRect(r, T.px(8), T.px(8))
        if on:
            p.setBrush(T.colour("accent"))
            p.drawRoundedRect(QRectF(r.left(), r.top() + T.px(9), T.px(3), r.height() - T.px(18)), 1.5, 1.5)
        if self.hasFocus():
            p.setPen(QPen(T.colour("focus"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), T.px(8), T.px(8))
        s = T.px(19)
        x = (self.width() - s) / 2 if self.compact else T.px(14)
        icons.paint(p, self.icon_name, QRectF(x, (self.height() - s) / 2, s, s), T.colour("text" if on else "muted"))
        f = T.font(14, 600 if on else 400)
        p.setFont(f)
        fm = QFontMetrics(f)
        base = (self.height() - fm.height()) / 2 + fm.ascent()
        if not self.compact:
            p.setPen(T.colour("text" if on else "muted"))
            p.drawText(QPointF(T.px(44), base), self.text())
        if self.count:
            fs = T.font(12, 600)
            fms = QFontMetrics(fs)
            text = str(self.count)
            w = max(T.px(20), fms.horizontalAdvance(text) + T.px(12))
            h = T.px(20) if not self.compact else T.px(16)
            box = QRectF(self.width() - w - T.px(10), (self.height() - h) / 2, w, h) if not self.compact else QRectF(self.width() / 2 + T.px(3), T.px(2), w, h)
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.tone(self.count_tone))
            p.drawRoundedRect(box, h / 2, h / 2)
            p.setPen(QColor("#111215") if T.is_dark else QColor("#ffffff"))
            p.setFont(fs)
            p.drawText(box, Qt.AlignmentFlag.AlignCenter, text)
        p.end()


class Tail(QWidget):
    """The newest lines of a log, one row each, cut where the room ends. A click opens the whole log."""

    clicked = Signal()

    def __init__(self, name: str):
        super().__init__()
        self.name, self.lines = name, []
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.setAccessibleName(name)
        self.setMouseTracking(True)
        self._row = T.px(21)

    def show_lines(self, lines: list[tuple[str, str, str]]) -> None:
        if lines != self.lines:
            grown = len(lines) != len(self.lines)
            self.lines = lines
            self.setAccessibleDescription(". ".join(f"{t} {words}" for t, words, _tone in lines[-3:]))
            if grown:
                self.updateGeometry()
            self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(300), len(self.lines) * self._row + T.px(4))

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        i = int((event.position().y() - 2) // self._row)
        self.setToolTip(self.lines[i][1] if 0 <= i < len(self.lines) else "")

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.rect().contains(event.position().toPoint()):
            self.clicked.emit()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter, Qt.Key.Key_Space):
            self.clicked.emit()
        else:
            super().keyPressEvent(event)

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        fm = self.fontMetrics()
        left = fm.horizontalAdvance("12:00 PM") + T.px(14)
        for i, (t, words, tone) in enumerate(self.lines):
            r = QRect(T.px(4), T.px(2) + i * self._row, self.width() - T.px(8), self._row)
            p.setPen(T.colour("muted"))
            p.drawText(r, Qt.AlignmentFlag.AlignVCenter, t)
            if tone:                                             # a shape as well as a colour
                icons.status_shape(p, tone, QRectF(r.x() + left - T.px(4), r.y() + (self._row - T.px(11)) / 2, T.px(11), T.px(11)), T.tone(tone))
            p.setPen(T.tone(tone) if tone else T.colour("text"))
            r.setLeft(r.left() + left + (T.px(14) if tone else 0))
            p.drawText(r, Qt.AlignmentFlag.AlignVCenter, fm.elidedText(words, Qt.TextElideMode.ElideRight, r.width()))
        if self.hasFocus():
            p.setPen(QPen(T.colour("focus"), 2))
            p.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), T.px(5), T.px(5))
        p.end()


class LogoMark(QWidget):
    def __init__(self, size: int = 28):
        super().__init__()
        self.setFixedSize(T.px(size), T.px(size))

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        icons.logo(p, QRectF(0, 0, self.width(), self.height()))
        p.end()


def stacked(*pages: QWidget) -> QStackedWidget:
    s = QStackedWidget()
    for w in pages:
        s.addWidget(w)
    return s


