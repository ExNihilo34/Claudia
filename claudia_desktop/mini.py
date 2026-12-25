"""The small window: every agent at a glance, always on top, while you work in something else. 4.58.0.

It shows what the Fleet page shows, from the same look at the files, so it costs nothing extra. It stands as a list, or as a strip for the
edge of a wide screen. A click on an agent opens it in the big window; the emergency stop asks there first, as always.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import QPoint, QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QFontMetrics, QGuiApplication, QPainter, QPen
from PySide6.QtWidgets import QAbstractButton, QBoxLayout, QHBoxLayout, QSizePolicy, QWidget

from . import icons
from .core import Snapshot
from .pages.fleet import STATE_TONE, restarting, state_words
from .theme import T
from .widgets import LogoMark, button, clear, label

if TYPE_CHECKING:
    from .window import Window

URGENT = {"bad": 0, "warn": 1}


class AgentButton(QAbstractButton):
    """One agent: its shape, its name and, in the list, its state."""

    def __init__(self, name: str, strip: bool):
        super().__init__()
        self.name, self.strip, self.tone, self.state = name, strip, "muted", ""
        self.setText(name)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAttribute(Qt.WidgetAttribute.WA_Hover)
        self.setSizePolicy(QSizePolicy.Policy.Fixed if strip else QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)

    def say(self, tone: str, state: str, more: str) -> None:
        self.setToolTip(f"{self.name}, {state}" + (f"\n{more}" if more else ""))
        self.setAccessibleName(f"{self.name}, {state}" + (f". {more}" if more else ""))
        if (tone, state) != (self.tone, self.state):
            self.tone, self.state = tone, state
            self.updateGeometry()
            self.update()

    def _beside(self) -> str:
        """In the strip a name is enough while all is well; what is wrong is said in words, never by the colour alone."""
        return self.state if not self.strip or self.tone in ("bad", "warn", "busy") else ""

    def sizeHint(self) -> QSize:  # noqa: N802
        w = T.px(38) + QFontMetrics(T.font(13, 600)).horizontalAdvance(self.name)
        if self._beside():
            w += T.px(8 if self.strip else 16) + QFontMetrics(T.font(12)).horizontalAdvance(self._beside())
        return QSize(w, T.px(28))

    def minimumSizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(60), T.px(28))

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.underMouse() or self.isDown():
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(T.colour("surface2"))
            p.drawRoundedRect(r, T.px(6), T.px(6))
        if self.hasFocus():
            p.setPen(QPen(T.colour("focus"), 2))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(1, 1, -1, -1), T.px(6), T.px(6))
        s = T.px(11)
        icons.status_shape(p, self.tone, QRectF(T.px(10), (self.height() - s) / 2, s, s), T.tone(self.tone))
        f, small = T.font(13, 600), T.font(12)
        fm, fs = QFontMetrics(f), QFontMetrics(small)
        base = (self.height() - fm.height()) / 2 + fm.ascent()
        beside = self._beside()
        wide = fs.horizontalAdvance(beside)
        room = self.width() - T.px(38) - (wide + T.px(8) if beside else 0)
        p.setFont(f)
        p.setPen(T.colour("text"))
        name = fm.elidedText(self.name, Qt.TextElideMode.ElideRight, max(T.px(30), room + 1))
        p.drawText(QPointF(T.px(28), base), name)
        if beside:
            p.setFont(small)
            p.setPen(T.tone(self.tone) if self.tone in ("bad", "warn") else T.colour("muted"))
            x = T.px(28) + fm.horizontalAdvance(name) + T.px(8) if self.strip else self.width() - T.px(10) - wide
            p.drawText(QPointF(x, base), beside)
        p.end()


class Mini(QWidget):
    def __init__(self, app: "Window"):
        super().__init__(None, Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint)
        self.app = app
        self.setObjectName("mini")
        self.setWindowTitle("Claudia, small window")
        self.setAttribute(Qt.WidgetAttribute.WA_QuitOnClose, False)            # the big window decides when the program ends
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)         # it comes to be looked at, not to take the keyboard away
        self.setAccessibleName("Claudia, small window")
        self.setStyleSheet(f"#mini {{ background: {T.c['surface']}; border: 1px solid {T.c['control']}; }}")
        kept = app.ui.get("mini")
        self.kept = kept if isinstance(kept, dict) else {}
        self.strip = bool(self.kept.get("strip"))
        self.agents: dict[str, AgentButton] = {}
        self.names: list[str] = []
        self.box = QBoxLayout(QBoxLayout.Direction.LeftToRight if self.strip else QBoxLayout.Direction.TopToBottom, self)
        self.box.setContentsMargins(T.px(8), T.px(6), T.px(8), T.px(6 if self.strip else 8))
        self.box.setSpacing(T.px(4))
        top = QHBoxLayout()
        top.setSpacing(T.px(6))
        self.needs = button("", self._needs, "quiet", "The next thing that needs you")
        self.turn = button("As a list" if self.strip else "As a strip", self._turn, "quiet", "A list, or a strip for the edge of the screen")
        self.open_ = button("Open", self._open, "quiet", "The big window")
        self.bye = button("Close", self.leave, "quiet", "Ctrl+M in the big window brings it back")
        top.addWidget(LogoMark(20))
        top.addWidget(self.needs)
        self.rows = QBoxLayout(self.box.direction())
        self.rows.setSpacing(0 if not self.strip else T.px(2))
        self.stop = button("Emergency stop", self._stop, "stop", "Stops Zapp and Meowth. It asks first.")
        self.empty = label("Reading…", "muted", wrap=False)
        if self.strip:
            self.box.addLayout(top)
            self.box.addLayout(self.rows)
            self.box.addWidget(self.empty)
            for w in (self.stop, self.open_, self.turn, self.bye):
                self.box.addWidget(w)
        else:
            top.addStretch(1)
            top.addWidget(self.open_)
            top.addWidget(self.bye)
            self.box.addLayout(top)
            self.box.addLayout(self.rows)
            self.box.addWidget(self.empty)
            low = QHBoxLayout()
            low.addWidget(self.stop, 1)
            low.addWidget(self.turn)
            self.box.addLayout(low)
        self.show_snapshot(app.snap)

    # ------------------------------------------------------------------ what it shows
    def show_snapshot(self, s: Snapshot) -> None:
        cards = sorted(s.cards, key=lambda c: URGENT.get(c["tone"], 2) if c["state"] != "elsewhere" else 3)        # what is wrong stands first; the rest keeps its order
        names = [c["name"] for c in cards]
        if names != self.names:
            here = next((n for n, b in self.agents.items() if b.hasFocus()), "")
            clear(self.rows)
            self.agents = {}
            for n in names:
                b = AgentButton(n, self.strip)
                b.clicked.connect(lambda _=False, n=n: self._agent(n))
                self.rows.addWidget(b)
                self.agents[n] = b
            self.names = names
            if here in self.agents:
                self.agents[here].setFocus()
        for c in cards:
            busy = restarting(s, c["name"])
            state = "restarting" if busy else "worth a look" if c["tone"] == "warn" and c["state"] == "running" else state_words(c)
            self.agents[c["name"]].say("busy" if busy else STATE_TONE.get(c["tone"], "muted"), state, str((c["alerts"] or [""])[0]))
        n = len(self.app.needs()[0])
        self.needs.setText(f"{n} need{'s' if n == 1 else ''} you" if n else "All is well" if s.cards else "Claudia")
        self.needs.setAccessibleName(self.needs.text())
        self.needs.setEnabled(bool(n))
        self.empty.setVisible(not cards)
        self.empty.setText("No agents yet" if s.at else "Reading…")
        self.stop.setVisible(any(c.get("can_estop") for c in cards))
        self.fit()

    def fit(self) -> None:
        self.box.invalidate()
        self.box.activate()
        self.layout().activate()
        w = self.sizeHint().width()
        self.setFixedSize(max(w, T.px(230)) if not self.strip else w, self.sizeHint().height())

    # ------------------------------------------------------------------ where it stands
    def place(self) -> None:
        """Where it was left, if that is still on a screen; else in the upper right corner."""
        self.fit()
        areas = [s.availableGeometry() for s in QGuiApplication.screens()]
        x, y = self.kept.get("x"), self.kept.get("y")
        if isinstance(x, int) and isinstance(y, int) and any(a.contains(QPoint(x + 20, y + 10)) for a in areas):
            self.move(x, y)
            return
        area = (self.app.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        self.move(area.right() - self.width() - T.px(16), area.top() + T.px(16))

    def remember(self, on: bool) -> None:
        self.app.ui["mini"] = {"on": on, "strip": self.strip, "x": self.x(), "y": self.y()}
        self.app._remember()

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Escape:
            self.leave()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.LeftButton and self.windowHandle():
            self.windowHandle().startSystemMove()              # Windows moves it, with its own snapping at the edges

    # ------------------------------------------------------------------ doing
    def _agent(self, name: str) -> None:
        self.app.tray.open()
        self.app.go("fleet", name)

    def _needs(self) -> None:
        self.app.tray.open()
        self.app.next_need()

    def _open(self) -> None:
        self.app.tray.open()

    def _stop(self) -> None:
        self.app.tray.open()
        self.app.pages["fleet"].stop_all()

    def _turn(self) -> None:
        self.strip = not self.strip
        self.remember(True)
        self.app.small_window(again=True)

    def leave(self) -> None:
        self.app.small_window(False)
