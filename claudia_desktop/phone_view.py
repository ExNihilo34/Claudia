"""The iPhone in the window: the switch, the phones that are in, and the sheet with the QR code. 4.46.0."""

from __future__ import annotations

import socket
from datetime import datetime, timezone

from PySide6.QtCore import QRectF, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import QCheckBox, QSizePolicy, QVBoxLayout, QWidget

from claudia import fleet, phone

from . import qr
from .theme import T
from .widgets import Pane, Sheet, Status, button, clear, column, confirm, label, row


class QrCode(QWidget):
    """Always dark on white, whatever the colours of the window: that is what cameras look for."""

    def __init__(self) -> None:
        super().__init__()
        self.dots: list[list[bool]] = []
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        self.setAccessibleName("QR code. The same values stand next to it in words.")

    def show_text(self, text: str) -> None:
        self.dots = qr.matrix(text) if text else []
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        return QSize(T.px(196), T.px(196))

    def paintEvent(self, _event) -> None:  # noqa: N802
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor("white"))
        p.drawRoundedRect(QRectF(self.rect()), T.px(8), T.px(8))
        n = len(self.dots)
        if not n:
            return
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        real = self.devicePixelRatioF()
        step = max(1, int(min(self.width(), self.height()) * real) // (n + 8)) / real        # whole pixels, so that every square is as wide as the next
        left, top = (self.width() - step * n) / 2, (self.height() - step * n) / 2
        p.setBrush(QColor("black"))
        for r, line in enumerate(self.dots):
            for c, dark in enumerate(line):
                if dark:
                    p.drawRect(QRectF(left + c * step, top + r * step, step, step))


class ConnectSheet(Sheet):
    """One code for one phone. It is gone when the sheet closes."""

    def __init__(self, app):
        super().__init__(app, "Connect an iPhone", ok="Close", cancel="")
        self.app, self.before = app, {p["id"] for p in phone.state(app.home)["phones"]}
        self.code, self.until, self.shown = "", datetime.now(timezone.utc), ""
        self.shape, self.head = Status("busy", 14), label("Opening…")
        line = row(self.shape, self.head)
        line.setStretch(1, 1)
        self.body.addLayout(line)
        self.how = label("On the iPhone, switch Tailscale on and open the Claudia app. Point it at this code, or type what stands next to it.")
        if app.demo:
            self.how.setText("This is the demo: it shows how it looks, and no real phone can reach it.")
        self.body.addWidget(self.how)
        self.box = QWidget()
        self.square = QrCode()
        self.typed, self.where, self.left = label("…", "title", wrap=False, select=True), label("…", wrap=False, select=True), label("", "muted", wrap=False)
        side = QWidget()
        lay = column(side, 4)
        for name, w in (("Code", self.typed), ("Address and port", self.where)):
            lay.addWidget(label(name, "label", wrap=False))
            lay.addWidget(w)
            lay.addSpacing(T.px(6))
        lay.addWidget(self.left)
        lay.addStretch(1)
        self.fresh = button("New code", self.renew)
        lay.addWidget(self.fresh, 0, Qt.AlignmentFlag.AlignLeft)
        both = row(self.square, side, gap=18)
        both.setStretch(1, 1)
        self.box.setLayout(both)
        self.body.addWidget(self.box)
        self.ask = label("If Windows asks whether Python may be reached, allow it for private networks.", "muted")
        self.body.addWidget(self.ask)
        self.timer = QTimer(self)
        self.timer.setInterval(500)
        self.timer.timeout.connect(self.look)
        self.finished.connect(self._over)
        self.renew()
        self.timer.start()

    def renew(self) -> None:
        self.code, self.until = phone.new_code(self.app.home)
        self.shown = ""
        self.look()

    def look(self) -> None:
        home, now = self.app.home, datetime.now(timezone.utc)
        s = phone.state(home)
        new = next((p for p in s["phones"] if p["id"] not in self.before), None)
        if new:
            self._say("good", f"{new['name']} is connected.")
            self.how.setText("It shows your agents now. You can remove it at any time on the Settings page.")
            self.box.hide()
            self.ask.hide()
            self.timer.stop()
            self._fit()
            return
        tone, words = phone.words(home, self.app.snap.claudia.ready)
        left = int((self.until - now).total_seconds())
        if tone == "good":
            tone, words = ("good", "Ready for one iPhone.") if left > 0 else ("warn", "This code has run out. Ask for a new one.")
        self._say(tone, words)
        ready = tone == "good"
        text = phone.link_text(s["host"], s["port"], self.code, socket.gethostname()) if ready else ""
        if text != self.shown or not ready:
            self.shown = text
            self.square.show_text(text)
            self.typed.setText(self.code if ready else "…")
            self.where.setText(f"{s['host']} : {s['port']}" if ready else "…")
        self.left.setText(f"Works once, for {left // 60}:{left % 60:02d}." if ready else "")

    def _say(self, tone: str, words: str) -> None:
        self.shape.set(tone)
        if words != self.head.text():
            self.head.setText(words)
            self.app.say(words)

    def _over(self) -> None:
        self.timer.stop()
        phone.no_code(self.app.home)


class PhonePane(Pane):
    """On the Settings page. It applies at once: there is nothing to save."""

    WORDS = "iphone phone mobile app tailscale connect qr code remove"

    def __init__(self, app):
        super().__init__(10, 18)
        self.app, self._drawn = app, None
        self.lay.addWidget(label("iPhone", "head"))
        self.lay.addWidget(label("See your agents, talk to Claudia, decide and stop Zapp and Meowth from the Claudia app on your iPhone. It cannot change settings, money limits "
                                 "or keys. The phone reaches this computer through your own Tailscale network, never over the open internet.", "muted"))
        self.on = QCheckBox("Let my iPhone in")
        self.on.toggled.connect(self._switch)
        self.lay.addWidget(self.on)
        self.shape, self.text = Status("muted", 12), label("")
        line = row(self.shape, self.text)
        line.setStretch(1, 1)
        self.lay.addLayout(line)
        self.phones = QVBoxLayout()
        self.phones.setSpacing(T.px(6))
        self.lay.addLayout(self.phones)
        self.connect_one = button("Connect an iPhone…", self.connect_phone, "primary")
        self.lay.addWidget(self.connect_one, 0, Qt.AlignmentFlag.AlignLeft)
        self.timer = QTimer(self)
        self.timer.setInterval(1000)
        self.timer.timeout.connect(self.look)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self.look()
        self.timer.start()

    def hideEvent(self, event) -> None:  # noqa: N802
        self.timer.stop()
        super().hideEvent(event)

    def look(self) -> None:
        home = self.app.home
        on, rows = bool(phone.wanted(home).get("on")), phone.state(home)["phones"]
        tone, words = phone.words(home, self.app.snap.claudia.ready)
        self.on.blockSignals(True)
        self.on.setChecked(on)
        self.on.blockSignals(False)
        self.shape.set(tone)
        self.text.setText(words)
        now = datetime.now(timezone.utc)
        lines = [(p["id"], str(p["name"]), self._seen(p, now)) for p in rows]
        if lines == self._drawn:
            return
        self._drawn = lines
        clear(self.phones)
        for pid, name, seen in lines:
            who = label(name)
            box = QWidget()
            lay = column(box, 1)
            lay.addWidget(who)
            lay.addWidget(label(seen, "label"))
            gone = button("Remove…", lambda _=False, i=pid, n=name: self._remove(i, n), "quiet")
            gone.setAccessibleName(f"Remove {name}")
            line = row(box, gone)
            line.setStretch(0, 1)
            self.phones.addLayout(line)

    @staticmethod
    def _seen(p: dict, now: datetime) -> str:
        seen, added = fleet.parse_ts(p.get("seen")), fleet.parse_ts(p.get("added"))
        since = f"Connected {added.astimezone():%b} {added.astimezone().day}" if added else "Connected"
        s = (now - seen).total_seconds() if seen else None
        return since if s is None else f"{since}, last here {'just now' if s < 150 else fleet.age_text(s)}"

    # ------------------------------------------------------------------ doing
    def _switch(self, on: bool) -> None:
        try:
            phone.switch(self.app.home, on)
        except OSError as exc:
            self.app.toast(f"That could not be saved ({type(exc).__name__}). Nothing was changed.", "bad")
        self.look()

    def connect_phone(self) -> None:
        try:
            s = ConnectSheet(self.app)
        except OSError as exc:
            self.app.toast(f"No code could be made ({type(exc).__name__}).", "bad")
            return
        s.exec()
        self.look()

    def _remove(self, pid: str, name: str) -> None:
        if confirm(self, f"Remove {name}?", "It can see and do nothing here any more, until you connect it again.", "Remove", danger=True):
            phone.remove(self.app.home, pid)
            self.app.toast(f"{name} is removed.", "good")
            self.look()
