"""The window: side bar, pages, one background refresh, one place that talks to Claudia."""

from __future__ import annotations

import os
import time
from dataclasses import replace
from pathlib import Path
from typing import Any, Callable

import shiboken6
from PySide6.QtCore import QByteArray, QPropertyAnimation, QRect, Qt, QTimer, QUrl
from PySide6.QtGui import QAccessible, QAccessibleAnnouncementEvent, QDesktopServices, QGuiApplication, QKeySequence, QShortcut
from PySide6.QtWidgets import (QApplication, QButtonGroup, QComboBox, QDialog, QFrame, QGraphicsOpacityEffect, QHBoxLayout, QLineEdit, QMainWindow,
                               QPlainTextEdit, QStackedWidget, QVBoxLayout, QWidget)

from claudia import __version__, find

from . import core, theme
from .icons import app_icon
from .pages.ask import AskPage
from .pages.builder import BuilderPage
from .pages.fleet import FleetPage
from .pages.history import HistoryPage
from .pages.logs import LogsPage
from .pages.proposals import ProposalsPage
from .pages.settings import SettingsPage
from .pages.spending import SpendingPage
from .pages.tools import ToolsPage
from .settings_files import GROUPS
from .theme import T
from .tour_view import TourBar
from .widgets import Item, LogoMark, NavButton, RowList, Sheet, Status, button, column, label, reveal, row
from .tray import Tray
from .worker import Worker

PAGES = [FleetPage, AskPage, ProposalsPage, BuilderPage, HistoryPage, SpendingPage, LogsPage, ToolsPage, SettingsPage]
# Built right away: fleet is the first page; ask and builder keep a badge and an answer fresh even while another page
# is open. The rest are built the first time they are opened, so the window itself appears sooner.
EAGER = {"fleet", "ask", "builder"}


class _Pages(dict):
    """The nine pages, by key. A page not opened yet is built the first time it is asked for."""

    def __init__(self, classes, make):
        super().__init__()
        self._order = [c.key for c in classes]
        self._by_key = {c.key: c for c in classes}
        self._make = make
        for c in classes:
            if c.key in EAGER:
                self[c.key] = make(c)

    def __missing__(self, key: str):
        page = self._make(self._by_key[key])
        self[key] = page
        return page

    def __contains__(self, key: object) -> bool:
        return key in self._by_key

    def __iter__(self):
        return iter(self._order)

    def built(self):
        """Only the pages that exist already: nothing is built just to look through them."""
        return dict.values(self)
SORTS = {"change": "Change", "proposal": "Idea", "said": "Said", "note": "Note"}
REFRESH_MS = 5000
HOLD_MS = 6000               # how long a rejection can be taken back before it is sent


class Toast(QFrame):
    """A short message at the bottom. It stays until read when something went wrong."""

    def __init__(self, parent: QWidget):
        super().__init__(parent)
        self.setObjectName("toast")
        self.shape = Status("good", 13)
        self.text = label("")
        self.text.setMaximumWidth(T.px(560))
        self.undo = button("Undo", lambda: parent.undo(), "quiet", "Take it back  Ctrl+Z")
        self._what: Callable[[], Any] | None = None
        self.act = button("", self._act, "quiet")
        self.x = button("Close", self.hide, "quiet")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(T.px(16), T.px(8), T.px(8), T.px(8))
        lay.setSpacing(T.px(10))
        lay.addWidget(self.shape)
        lay.addWidget(self.text, 1)
        lay.addWidget(self.undo)
        lay.addWidget(self.act)
        lay.addWidget(self.x)
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(self.hide)
        self.restyle()
        self.hide()

    def restyle(self) -> None:
        self.setStyleSheet(f"#toast {{ background: {T.c['surface2']}; border: 1px solid {T.c['control']}; border-radius: {T.px(10)}px; }}")

    def _act(self) -> None:
        self.hide()
        if self._what:
            self._what()

    def say(self, text: str, tone: str, undo: bool = False, act: tuple[str, Callable[[], Any]] | None = None) -> None:
        self.shape.set(tone)
        self.undo.setVisible(undo)
        words, self._what = act or ("", None)
        self.act.setText(words)
        self.act.setVisible(bool(act))
        self.text.setText(text)
        self.setAccessibleName(text)
        self.show()
        self.place()
        self.raise_()
        self.timer.stop()
        if tone not in ("bad", "warn"):
            self.timer.start(6000)

    def place(self) -> None:
        p = self.parentWidget()
        w = min(p.width() - T.px(40), T.px(640))
        self.text.setMaximumWidth(w)
        self.setFixedWidth(min(w, max(T.px(320), self.text.fontMetrics().horizontalAdvance(self.text.text()) + T.px(150 + 80 * self.undo.isVisibleTo(self) + 110 * self.act.isVisibleTo(self)))))
        self.adjustSize()
        h = self.layout().heightForWidth(self.width()) if self.layout().hasHeightForWidth() else self.sizeHint().height()
        self.resize(self.width(), max(h + self.height() - self.contentsRect().height(), T.px(44)))      # with its border, or the last line is cut
        tour = getattr(self.window(), "tour", None)
        under = tour.height() if tour is not None and tour.isVisible() else T.px(22)               # above the tour, not over it
        self.move((p.width() - self.width()) // 2, p.height() - self.height() - under)


class Palette(QDialog):
    """Ctrl+K: go anywhere, do anything, and find anything that happened, by typing a word of it."""

    def __init__(self, app: "Window"):
        super().__init__(app)
        self.setWindowTitle("Go to")
        self.setWindowFlag(Qt.WindowType.FramelessWindowHint)
        self.setModal(True)
        self.app = app
        lay = column(self, 8, 12)
        self.box = QLineEdit()
        self.box.setPlaceholderText("Go to a page or an agent, do something, or find what happened")
        self.box.setAccessibleName("Go to, or find")
        self.box.setMaxLength(200)
        self.list = RowList("Results", lines=1)
        self.none = label("Nothing matches.", "muted")
        lay.addWidget(self.box)
        lay.addWidget(self.none)
        lay.addWidget(self.list, 1)
        self.setStyleSheet(f"QDialog {{ background: {T.c['surface']}; border: 1px solid {T.c['control']}; }}")
        self.all = self._everything()
        self.past: list[find.Past] | None = None            # read in the background; the pages are there at once
        self.timer = QTimer(self)
        self.timer.setSingleShot(True)
        self.timer.timeout.connect(lambda: self._filter(self.box.text()))
        snap, home = app.snap, app.home
        app.worker.run(f"past{id(self)}", lambda: core.past(snap, home), self._read, self._not_read)
        self.box.textChanged.connect(lambda t: self.timer.start(90) if len(self.past or ()) > 5000 else self._filter(t))
        self.box.returnPressed.connect(self._go)
        self.list.opened.connect(lambda _: self._go())
        self.box.installEventFilter(self)
        self.resize(min(T.px(680), app.width() - T.px(40)), min(T.px(560), app.height() - T.px(120)))
        self.move(app.mapToGlobal(app.rect().center()).x() - self.width() // 2, app.mapToGlobal(app.rect().topLeft()).y() + T.px(90))
        self._filter("")

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if obj is self.box and event.type() == event.Type.KeyPress and event.key() in (Qt.Key.Key_Down, Qt.Key.Key_Up):
            i = self.list.currentIndex().row() + (1 if event.key() == Qt.Key.Key_Down else -1)
            if 0 <= i < len(self.list.items.rows):
                self.list.setCurrentIndex(self.list.items.index(i))
            return True
        return super().eventFilter(obj, event)

    def _everything(self) -> list[Item]:
        a, s = self.app, self.app.snap
        out = [Item("p" + c.key, c.title, f"Page, Ctrl+{i + 1}", data=lambda k=c.key: a.go(k)) for i, c in enumerate(PAGES)]
        out += [Item("a" + c["name"], c["name"], f"Agent, {c['state']}", data=lambda n=c["name"]: a.go("fleet", n)) for c in s.cards]
        out += [Item("x1", "Request a change", "Describe it and Claudia builds it", data=a.request_change),
                Item("x2", "Emergency stop", "Zapp and Meowth", data=lambda: a.pages["fleet"].stop_all()),
                Item("x3", "Plan a new agent", "Builder", data=lambda: (a.go("builder"), a.pages["builder"].ask())),
                Item("x13", "Check this computer", "Python, disk, messages, start with Windows, iPhone", data=lambda: (a.go("tools"), a.pages["tools"].check_computer())),
                Item("x15", "Small window", "Every agent at a glance, always on top, Ctrl+M", data=a.small_window),
                Item("x7", "Workshop", "Agents that are still being made", data=lambda: a.go("builder", "workshop")),
                Item("x9", "Today, hour by hour", "History", data=lambda: a.go("history", "today")),
                Item("x9m", "The month, day by day", "History", data=lambda: a.go("history", "month")),
                Item("x8", "Backups", "History", data=lambda: a.go("history", "backups")),
                Item("x14", "What takes the room on the disk", "History", data=lambda: a.go("history", "disk")),
                Item("x4", "Check Claudia", "Tools", data=lambda: (a.go("tools"), a.pages["tools"]._check())),
                Item("x5", "Light or dark", "This window", data=lambda: a.set_look(theme=("contrast_" if T.name.startswith("contrast") else "") + ("light" if T.is_dark else "dark"))),
                Item("x10", "Normal contrast" if T.name.startswith("contrast") else "High contrast", "This window",
                     data=lambda: a.set_look(theme=T.name.removeprefix("contrast_") if T.name.startswith("contrast") else f"contrast_{T.name}")),
                Item("x6", "Keyboard shortcuts", "Help", data=a.shortcuts),
                Item("x11", "What Claudia can do", "Help", data=lambda: a.pages["fleet"].show_tour()),
                Item("x12", "Connect an iPhone", "Settings", data=lambda: a.go("settings", "iPhone"))]
        out += [Item("s" + f.where, f.label, f"Setting, {title}", data=lambda w=f.where: a.go("settings", w)) for title, _words, fields in GROUPS for f in fields]
        out += [Item("h" + c["name"], f"{c['name']} help file", "To give to Claude", data=lambda n=c["name"]: a.help_file(n)) for c in s.cards]
        out += [Item("l" + c["name"], f"{c['name']} log", "Logs", data=lambda n=c["name"]: a.go("logs", n)) for c in s.cards]
        return out

    def _read(self, past: list[find.Past]) -> None:
        if shiboken6.isValid(self):
            self.past = past
            self._filter(self.box.text())

    def _not_read(self, _e: Exception) -> None:
        if shiboken6.isValid(self):
            self.past = []
            self._filter(self.box.text())

    def _filter(self, text: str) -> None:
        words = find.split(text)
        rows = [it for it in self.all if all(w in f"{it.title} {it.detail}".lower() for w in words)]
        rows.sort(key=lambda it: 0 if not words or it.title.lower().startswith(words[0]) else 1)
        looks = len("".join(words)) > 1                       # one letter is in everything
        got = find.look(self.past or (), text) if looks else []
        if got:
            rows = rows[:8]
        if words and rows:
            rows[0] = replace(rows[0], above="Go to")
        there = len(rows)
        for i, x in enumerate(got[:60]):
            many = f"{len(got):,}" + (", the newest 60 shown" if len(got) > 60 else "")
            rows.append(Item(f"f{i}{x.kind}{x.key}", x.title, x.shown(words), ", ".join(p for p in (SORTS[x.kind], core.local(x.when, "%b %d") if x.when else "") if p),
                             above="" if i else f"What happened ({many})", marks=tuple(words), data=lambda x=x: self._open(x, text)))
        if looks and len(text.strip()) > 2:
            said = " ".join(text.split())
            rows.append(Item("ask", f"Ask Claudia: “{said}”", "Puts it in the question box, where you send it", above="Not what you meant?", data=lambda: self.app.go("ask", said)))
        self.list.show_items(rows[:140])
        if rows:
            self.list.setCurrentIndex(self.list.items.index(0))
        self.none.setText("Looking…" if looks and self.past is None else "Nothing here holds these words.")
        self.none.setVisible(not there and not got)

    def _open(self, x: find.Past, text: str) -> None:
        page, item = core.place(x)
        self.app.go(page, item)
        if page == "ask":
            self.app.pages["ask"].look_for(" ".join(text.split()))

    def _go(self) -> None:
        it = self.list.current()
        self.accept()
        if it:
            QTimer.singleShot(0, it.data)


class Window(QMainWindow):
    def __init__(self, home: Path, *, demo: bool = False, mock: bool = False, page: str = "fleet", builder_config: Path | None = None, refresh: bool = True):
        super().__init__()
        self.home, self.root = Path(home), Path(home).parent
        self.demo, self.mock = demo, mock
        self.builder_config = Path(builder_config) if builder_config else self._builder_config()
        self.reader = core.Reader(self.home)
        self.desk = core.Desk(self.home)
        self.worker = Worker(self)
        self.worker.late.connect(self._read_again)
        self.snap = core.Snapshot()
        self._need: tuple = (None, 0)                 # what Ctrl+J showed last, and its place in the list
        self.ui = core.load_ui_state(self.home)
        self.setWindowTitle("Claudia" + (" (demo)" if demo else ""))
        self.setWindowIcon(app_icon())
        self._closing = self._quitting = False
        self._told_wrong = 0.0
        self.tray = Tray(self)
        self.mini = None                              # the small window, while it is open
        self.held: tuple[str, str] | None = None
        self.hold = QTimer(self)
        self.hold.setSingleShot(True)
        self.hold.timeout.connect(self.flush)
        self._stay_alive()
        self.current = page if page in {p.key for p in PAGES} else "fleet"
        self._build()
        seen_version = self.ui.get("version_seen")
        self.pages["fleet"].show_version(seen_version)
        if seen_version is None and self.pages["fleet"].counts_from is None:      # a new home: from here on, every update is news
            self.ui["version_seen"] = __version__
            self._remember()
        self._place()
        self._keys()
        self.go(self.current)
        self.tick = QTimer(self)
        self.tick.timeout.connect(self.refresh)
        self.poller = QTimer(self)
        self.poller.timeout.connect(self._poll)
        if refresh:
            if isinstance(self.ui.get("mini"), dict) and self.ui["mini"].get("on"):
                QTimer.singleShot(0, lambda: self.mini or self._closing or self.small_window(True))
            self.refresh()
            self.tick.start(REFRESH_MS)
            self.poller.start(500)

    def _builder_config(self) -> Path | None:
        p = self.home / "config" / "triumvirate.toml"
        return p if p.is_file() else None

    # ------------------------------------------------------------------ building
    def _build(self) -> None:
        body = QWidget()
        lay = QHBoxLayout(body)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(0)
        self.rail = QWidget()
        self.rail.setObjectName("rail")
        self.rail.setAttribute(Qt.WidgetAttribute.WA_StyledBackground)
        self.rail_lay = QVBoxLayout(self.rail)
        self.rail_lay.setContentsMargins(T.px(8), T.px(16), T.px(8), T.px(12))
        self.rail_lay.setSpacing(T.px(3))
        self.word = label("Claudia", "big", wrap=False)
        mark = row(LogoMark(26), self.word, gap=10)
        mark.setContentsMargins(T.px(9), 0, 0, T.px(14))
        mark.setStretch(1, 1)
        self.rail_lay.addLayout(mark)
        self.group = QButtonGroup(self)
        self.nav: dict[str, NavButton] = {}
        self.stack = QStackedWidget()

        def make(cls):
            page = cls(self)
            self.stack.addWidget(page)
            return page
        self.pages = _Pages(PAGES, make)
        for i, cls in enumerate(PAGES):
            b = NavButton(cls.icon, cls.title, f"Ctrl+{i + 1}")
            b.clicked.connect(lambda _=False, k=cls.key: self.go(k))
            self.group.addButton(b)
            self.nav[cls.key] = b
            if cls is LogsPage:
                self.rail_lay.addStretch(1)
            self.rail_lay.addWidget(b)
        self.doing = QWidget()                    # what she was asked for from this window, on every page, until she has answered
        dl = column(self.doing, 2)
        dl.setContentsMargins(T.px(13), T.px(10), T.px(6), 0)
        self.doing_what = label("", "", wrap=True)
        self.doing_how = label("", "label", wrap=True)
        line = row(Status("busy", 10), self.doing_what)
        line.setStretch(1, 1)
        dl.addLayout(line)
        dl.addWidget(self.doing_how)
        self.doing.hide()
        self.rail_lay.addWidget(self.doing)
        self.foot = QWidget()
        fl = column(self.foot, 2)
        fl.setContentsMargins(T.px(13), T.px(10), T.px(6), 0)
        self.dot = Status("muted", 10)
        self.foot_text = label("", "label", wrap=False)
        line = row(self.dot, self.foot_text)
        line.setStretch(1, 1)
        fl.addLayout(line)
        self.version = label(f"{'Demo, ' if self.demo else ''}{__version__}", "label", wrap=False)
        self.version.setToolTip(str(self.home))
        fl.addWidget(self.version)
        self.rail_lay.addWidget(self.foot)
        lay.addWidget(self.rail)
        beside = column(gap=0)
        beside.addWidget(self.stack, 1)
        self.tour = TourBar(self)
        beside.addWidget(self.tour)
        lay.addLayout(beside, 1)
        self.setCentralWidget(body)
        room = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry().width()
        self.setMinimumSize(max(640, min(T.px(520), room - 40)), 480)       # larger words need a wider window to stand whole
        self.toast_box = Toast(body)
        self.update_counts()

    def _place(self) -> None:
        geo = self.ui.get("geometry")
        if isinstance(geo, str) and self.restoreGeometry(QByteArray.fromBase64(geo.encode())):
            return
        area = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
        w, h = min(T.px(1280), int(area.width() * .92)), min(T.px(820), int(area.height() * .92))
        self.setGeometry(QRect(area.x() + (area.width() - w) // 2, area.y() + (area.height() - h) // 2, w, h))

    def _keys(self) -> None:
        def key(seq: str, on) -> None:
            QShortcut(QKeySequence(seq), self, on)
        for i, k in enumerate(self.pages):
            key(f"Ctrl+{i + 1}", lambda k=k: self.go(k))
        key("Ctrl+K", self.palette_box)
        key("F5", lambda: (self.refresh(), self.toast("Up to date.", "good")))
        key("Ctrl+F", lambda: self.pages[self.current].find())
        key("Ctrl+N", self.request_change)
        key("Ctrl+Shift+S", lambda: self.pages["fleet"].stop_all())
        key("Ctrl+S", lambda: self.pages["settings"].save() if self.current == "settings" else None)
        key("Ctrl+Z", self.undo)
        key("Ctrl+J", self.next_need)
        key("Ctrl+M", self.small_window)
        key("F1", self.shortcuts)
        for seq, step in (("Ctrl++", 1), ("Ctrl+=", 1), ("Ctrl+-", -1)):
            key(seq, lambda step=step: self._zoom(step))
        key("Ctrl+0", lambda: self.set_look(size=100))

    def needs(self) -> tuple[list[core.Attention], list[core.Attention]]:
        """What needs the owner, and what the owner has put off for now."""
        return core.set_apart(core.attention(self.snap), self.ui.get("later"), time.time())

    def put_off(self, which: list[core.Attention], until: float) -> None:
        now = time.time()
        old = self.ui.get("later") if isinstance(self.ui.get("later"), dict) else {}
        self.ui["later"] = {**{k: v for k, v in old.items() if isinstance(v, (int, float)) and v > now}, **{core.need_key(a): until for a in which}}
        self._remember()
        self._needs_changed()

    def take_back(self) -> None:
        self.ui.pop("later", None)
        self._remember()
        self._needs_changed()

    def _needs_changed(self) -> None:
        self.pages[self.current].show_snapshot(self.snap)
        self.update_counts()

    def next_need(self) -> None:
        """Ctrl+J: straight to the most urgent thing, from anywhere. Again for the one after it."""
        needs = self.needs()[0]
        if not needs:
            self.toast("Nothing needs you right now.", "good")
            return
        keys = [(a.kind, a.target, a.title) for a in needs]
        last, i = self._need
        i = keys.index(last) + 1 if last in keys else i           # the last one was dealt with: its place is the next one's
        a = needs[i % len(needs)]
        self._need = keys[i % len(needs)], i % len(needs)
        page, item = core.her_page(a) if a.kind == "claudia" else ("proposals" if a.kind == "proposal" else "fleet", a.target if a.kind in ("proposal", "agent") else "")
        self.go(page, item)
        self.toast(f"{a.title}: {a.detail}"[:200], a.tone)

    def _zoom(self, step: int) -> None:
        i = theme.SIZES.index(T.size) + step
        if 0 <= i < len(theme.SIZES):
            self.set_look(size=theme.SIZES[i])

    def shortcuts(self) -> None:
        from .widgets import Facts
        s = Sheet(self, "Keyboard shortcuts", ok="Close", cancel="")
        s.body.addWidget(Facts([("Go anywhere, find anything", "Ctrl+K"), ("Pages", "Ctrl+1 to Ctrl+9"), ("Search this page", "Ctrl+F"), ("Next and last trouble in a log", "F3, Shift+F3"), ("Request a change", "Ctrl+N"),
                                ("The next thing that needs you", "Ctrl+J"),
                                ("The small window, always on top", "Ctrl+M"),
                                ("Emergency stop", "Ctrl+Shift+S"), ("Take back a rejection", "Ctrl+Z"), ("Read everything again", "F5"), ("Larger, smaller, normal text", "Ctrl++  Ctrl+-  Ctrl+0"),
                                ("Save settings", "Ctrl+S"), ("Back to the list, in a small window", "Esc"), ("This list", "F1")]))
        s.exec()

    # ------------------------------------------------------------------ moving around
    def go(self, key: str, item: str = "") -> None:
        if key not in self.pages:
            return
        change = key != self.current or not self.nav[key].isChecked()
        self.current = key
        self.nav[key].setChecked(True)
        page = self.pages[key]
        self.stack.setCurrentWidget(page)
        page.show_snapshot(self.snap)
        if change:
            page.opened()
            self._fade(page)
        if item:
            page.open_item(item)

    def _fade(self, page: QWidget) -> None:
        if not T.motion or not self.isVisible():
            return
        eff = QGraphicsOpacityEffect(page)
        page.setGraphicsEffect(eff)
        anim = QPropertyAnimation(eff, b"opacity", page)
        anim.setDuration(110)
        anim.setStartValue(.35)
        anim.setEndValue(1.0)
        anim.finished.connect(lambda: page.setGraphicsEffect(None))
        anim.start(QPropertyAnimation.DeletionPolicy.DeleteWhenStopped)

    def palette_box(self) -> None:
        Palette(self).exec()

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        compact = event.size().width() < T.px(900)
        if self.nav["fleet"].compact != compact:
            for b in self.nav.values():
                b.compact = compact
                b.updateGeometry()
            self.word.setVisible(not compact)
            self.foot_text.setVisible(not compact)
            self.version.setVisible(not compact)
        self.rail.setFixedWidth(T.px(64 if compact else 204))
        if self.toast_box.isVisible():
            self.toast_box.place()

    # ------------------------------------------------------------------ data
    def refresh(self) -> None:
        self.worker.run("snapshot", self.reader.read, self.show_snapshot, lambda e: self.toast(f"Could not read the fleet: {e}", "bad"))

    def show_snapshot(self, s: core.Snapshot) -> None:
        before, self.snap = self.snap, s
        if self._closing:
            return
        for name, x in s.restarts.items():                      # the end of a restart is said once, on whatever page
            was = before.restarts.get(name)
            if was and was.state == core.restarts.WAITING and x.state != core.restarts.WAITING:
                self.toast(x.words, "good" if x.state == core.restarts.BACK else "bad")
        if s.cards and not isinstance(self.ui.get("seen"), dict):
            self.ui["seen"] = core.seen_now(s)                  # the first time there is no news, only a starting point
            self._remember()
        self.pages[self.current].show_snapshot(s)
        self.update_counts()
        if self.mini:
            self.mini.show_snapshot(s)
        self.tray.look(s)

    def small_window(self, on: bool | None = None, again: bool = False) -> None:
        """Ctrl+M: every agent at a glance, always on top. The same again takes it away. `again`: draw the open one anew."""
        from .mini import Mini
        old, self.mini = self.mini, None
        if old:
            if not again:
                old.remember(False)
            old.hide()
            old.deleteLater()
        if again or (old is None if on is None else on):
            self.mini = Mini(self)
            if again and old:
                self.mini.asked = old.asked                     # a list or a strip, the answer stays
                self.mini.tick()
            self.mini.place()
            self.mini.show()
            self.mini.remember(True)

    def update_counts(self) -> None:
        s = self.snap
        needs = self.needs()[0]
        self.nav["fleet"].set_count(len(needs), "bad" if any(a.tone == "bad" for a in needs) else "accent")
        self.nav["proposals"].set_count(sum(1 for p in s.proposals if p.get("status") in core.WAITING))
        b = self.pages.get("builder")
        asking = sum(1 for x in b.busy() if x.status == "waiting") if b else 0
        self.nav["builder"].set_count(asking)
        c = s.claudia
        self.dot.set("muted" if not s.at else "bad" if not c.ready else "warn" if c.frozen or c.stopped or c.discord else "good")
        self.foot_text.setText("Reading…" if not s.at else "Not running" if not c.ready else "Paused" if c.frozen or c.stopped else "Running, no Discord" if c.discord else "Running, quiet hours" if c.quiet else "Running")
        self.foot.setToolTip(c.discord or c.quiet or c.reason)

    def _poll(self) -> None:
        if not self.desk.busy() and self.doing.isHidden() and not self.snap.restarts:
            return
        changed = self.desk.poll()
        self._show_doing()
        if self.mini:
            self.mini.tick()
        if any(x.state == core.restarts.WAITING for x in self.snap.restarts.values()) and time.time() - self.snap.at > 1.5:
            self.refresh()                                      # somebody is waiting for exactly this
        for r in changed:
            if not r.open:
                self._answered(r)
        if self.current == "ask" or changed:
            self.pages["ask"].refresh()
        if changed:
            self.pages[self.current].show_snapshot(self.snap)

    def _show_doing(self) -> None:
        got = self.desk.doing(self.snap.restarts)
        self.doing.setVisible(got is not None)
        if got is None:
            return
        what, how = got
        small = self.nav["fleet"].compact
        self.doing_what.setVisible(not small)
        self.doing_how.setVisible(not small)
        self.doing_what.setText(what if len(what) <= 60 else what[:59].rstrip() + "…")
        self.doing_how.setText(how)
        self.doing.setToolTip(f"{what}\n{how}")
        self.doing.setAccessibleName(f"{what}. {how}")

    def _answered(self, r: core.Request) -> None:
        if not getattr(r, "quiet", False) or (self.current != "ask" and r.state != "answered"):
            first = r.reply.strip().replace("**", "").split("\n")[0]
            self.toast(first[:260] or r.title, {"answered": "good", "refused": "warn"}.get(r.state, "bad"))
        self.refresh()
        QTimer.singleShot(1500, self.refresh)

    # ------------------------------------------------------------------ doing
    def send(self, text: str, title: str = "", quiet: bool = False) -> core.Request | None:
        try:
            r = self.desk.send(text, title)
        except ValueError as exc:
            self.toast(str(exc), "warn")
            return None
        r.quiet = quiet
        if not quiet:
            self.toast(f"{title or text}: sent to Claudia.", "busy")
        return r

    def send_soon(self, text: str, title: str, words: str) -> None:
        """Send after a few seconds, so a slip can be taken back without a question in front of every click."""
        self.flush()
        self.held = (text, title)
        self.hold.start(HOLD_MS)
        self.toast_box.say(words, "accent", undo=True)
        self.say(words + ". Press Control Z to undo.")
        self.pages[self.current].show_snapshot(self.snap)

    def flush(self) -> None:
        """Send what is being held, now."""
        self.hold.stop()
        held, self.held = self.held, None
        if held:
            self.toast_box.hide()
            self.send(*held)
            if not self._closing:
                self.pages[self.current].show_snapshot(self.snap)

    def undo(self) -> None:
        if self.held:
            self.hold.stop()
            title, self.held = self.held[1], None
            self.toast(f"{title}: taken back. Nothing was sent.", "good")
            self.pages[self.current].show_snapshot(self.snap)

    def request_change(self, agent: str = "", text: str = "") -> None:
        if not self.snap.claudia.ready:
            self.toast(self.snap.claudia.reason, "warn")
            return
        names = [c["name"] for c in self.snap.cards if c["state"] != "elsewhere"]
        cap = f" It may cost up to {core.money(self.snap.job_cap)}." if self.snap.job_cap is not None else ""
        s = Sheet(self, "Request a change", "Say what should be different, in plain words. Claudia builds it as a new version and tests it." + cap, "Send to Claudia")
        who = QComboBox()
        who.addItems(names)
        who.setCurrentIndex(max(0, who.findText(agent)))
        who.setAccessibleName("Agent")
        what = QPlainTextEdit()
        what.setPlaceholderText("For example: send the daily summary at 7 PM instead of 9 PM")
        what.setAccessibleName("What should change")
        what.setPlainText(text)
        what.setTabChangesFocus(True)
        what.setMinimumHeight(T.px(110))
        mode = QComboBox()
        for v, w in ((None, "Usual models"), ("anthropic-only", core.MODE_WORDS["anthropic_only"]), ("tri-provider", core.MODE_WORDS["tri_provider"])):
            mode.addItem(w, v)
        mode.setAccessibleName("Models")
        note, kept = label("", "muted"), label("", "muted")

        def explain() -> None:
            n = who.currentText().lower()
            mine = (self.snap.card(who.currentText()) or {}).get("note", "")
            kept.setText(f"Your note about {who.currentText()} goes along: {mine}" if mine else "")
            reveal(kept, bool(mine))
            note.setText("Anything that touches money or orders asks you again before it is switched on." if n in core.OWN_APP_ONLY else
                         "Small changes are switched on when their tests pass. Risky ones ask you first.")
        who.currentIndexChanged.connect(explain)
        explain()
        for name, w in (("Agent", who), ("What should change", what), ("Models", mode)):
            n = label(name, "label")
            n.setBuddy(w)
            s.body.addWidget(n)
            s.body.addWidget(w)
        s.body.addWidget(kept)
        s.body.addWidget(note)
        s.check = lambda: ("Say what should change." if len(what.toPlainText().split()) < 2 else "Please keep it under 1,500 characters." if len(what.toPlainText()) > 1500 else "")
        what.setFocus()
        if s.exec():
            flag = f" --{mode.currentData()}" if mode.currentData() else ""
            self.send(f"!evolve {who.currentText()}: {' '.join(what.toPlainText().split())}{flag}", f"Change to {who.currentText()}")

    def show_changes(self, title: str, make, note: str = "") -> None:
        """Compare two versions in the background, then show the result. `make` returns a claudia.compare.Comparison."""
        def done(c) -> None:
            if not self._closing:
                from .changes_view import ChangesDialog
                ChangesDialog(self, title, c, note).exec()
        if self.worker.run("compare", make, done, lambda e: self.toast(f"Could not compare: {e}", "warn")):
            self.toast("Comparing the two versions…", "busy")

    def help_file(self, name: str, question: str = "") -> None:
        from .help_view import HelpDialog
        HelpDialog(self, name, question).exec()

    def estop(self, names: list[str]) -> None:
        """Sets the switches, then shows for each agent whether it really stopped."""
        from .stop_view import StopSheet
        results = core.estop(names, self.snap.cards, self.root, logs=self.home / "logs")
        homes = {n: next((Path(c["home"]) for c in self.snap.cards if c["name"] == n), self.root / n) for n, _, _ in results}
        self.stop_view = StopSheet(self, results, homes)
        self.stop_view.open()
        self.refresh()

    def open_path(self, path) -> None:
        p = Path(str(path or ""))
        if not str(path or "") or not p.exists():
            self.toast(f"That does not exist: {path}" if path else "There is nothing to open.", "warn")
            return
        if self.demo and os.environ.get("QT_QPA_PLATFORM") == "offscreen":
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(str(p))):
            self.copy(str(p), "Windows did not open it, so the path is copied instead.")

    def copy(self, text: str, words: str = "Copied.") -> None:
        QGuiApplication.clipboard().setText(text)
        self.toast(words, "good")

    def toast(self, text: str, tone: str = "good", act: tuple[str, Callable[[], Any]] | None = None) -> None:
        self.toast_box.say(text, tone, act=act)
        self.say(text)

    def went_wrong(self) -> None:
        """An unexpected error in the window was just written down. Said once in ten minutes: a fault in drawing would come back with every picture."""
        now = time.monotonic()
        if self._closing or now < self._told_wrong:
            return
        self._told_wrong = now + 600
        self.toast("Something in this window went wrong. It is written down. Claudia and the agents go on.", "warn",
                   ("Help file…", lambda: self.help_file("Claudia", "Something in her window went wrong. What is it, and how is it repaired?")))

    def say(self, text: str) -> None:
        """Tell a screen reader."""
        if QAccessible.isActive():
            QAccessible.updateAccessibility(QAccessibleAnnouncementEvent(self, text))

    # ------------------------------------------------------------------ look
    def set_look(self, **kw) -> None:
        self.ui.update(kw)
        self._remember()
        if set(kw) - {"motion"}:
            QTimer.singleShot(0, self._rebuild)
        else:
            T.motion = bool(self.ui.get("motion", True))

    def _read_again(self, _key: str) -> None:
        """What a page had asked for came after the page was drawn anew: the new one asks again."""
        page = self.pages.get(self.current)
        if page and not self._closing:
            page.show_snapshot(self.snap)
            page.opened()

    def _rebuild(self) -> None:
        """Lengths and colours are baked into the parts, so a new look draws the window again, on the same page."""
        settings, builder = self.pages["settings"], self.pages["builder"]
        pending, live, wish = settings.changes(), builder.view.session, builder.idle.text.toPlainText()
        key, manager, service = self.current, builder.manager, builder.service
        tour = self.tour.seen, self.tour.at
        at = settings.scroll.verticalScrollBar().value() if key == "settings" else 0
        old = self.takeCentralWidget()
        builder.timer.stop()
        shiboken6.delete(old)                         # now, so the new look is not first applied to every old part
        theme.apply(QApplication.instance(), self.ui.get("theme", "system"), self.ui.get("size", 100), self.ui.get("motion", True))
        self._build()
        self.pages["fleet"].show_version(self.ui.get("version_seen"))
        nb, ns = self.pages["builder"], self.pages["settings"]
        if manager is not None:
            nb.manager, nb.service = manager, service
            if live is not None:
                nb.follow(live)
        nb.idle.text.setPlainText(wish)
        ns._loading = True
        for where, value in pending.items():
            from .settings_files import FIELDS
            if FIELDS[where].kind == "secret":
                ns.secrets[where] = value
                value = True
            ns._set(FIELDS[where], value)
        ns._loading = False
        ns._touch()
        self.nav[key].setChecked(True)
        self.go(key)
        self.tour.begin(*tour, go=False)
        size = self.size()
        self.nav["fleet"].compact = not (size.width() < T.px(900))          # makes the next line lay the side bar out again
        from PySide6.QtGui import QResizeEvent
        self.resizeEvent(QResizeEvent(size, size))
        if at:
            QTimer.singleShot(0, lambda: ns.scroll.verticalScrollBar().setValue(at))
        if key == "settings":
            ns.look.setFocus()
        if self.mini:
            self.mini.remember(True)
            self.small_window(again=True)

    def keep(self, **kw) -> None:
        self.ui.update(kw)
        self._remember()
        self._stay_alive()

    def _stay_alive(self) -> None:
        """With the window hidden in the tray, closing a dialog must not end the program."""
        QApplication.instance().setQuitOnLastWindowClosed(not (self.ui.get("stay") and self.tray.icon))

    def _remember(self) -> None:
        core.save_ui_state(self.home, self.ui)

    # ------------------------------------------------------------------ closing
    def quit(self) -> None:
        self._quitting = True
        if not self.close():
            self._quitting = False

    def seen(self) -> None:
        """The owner has read the news: from now on only what is newer counts."""
        self.ui["seen"] = core.seen_now(self.snap)
        self._remember()

    def closeEvent(self, event) -> None:  # noqa: N802
        if self.ui.get("stay") and self.tray.icon and not self._quitting:
            event.ignore()
            self.hide()
            if not self.ui.get("stay_told"):
                self.ui["stay_told"] = True
                self._remember()
                self.tray.say("Claudia is still here", "She keeps watching from the tray. Right-click her mark there to quit.")
            return
        for p in self.pages.built():
            if not p.leave_ok():
                event.ignore()
                return
        self._closing = True
        self.flush()                                    # what was being held was still meant
        self.tick.stop()
        self.poller.stop()
        if self.mini:                                   # it is there again the next time
            self.mini.remember(True)
            self.mini.hide()
            self.mini.deleteLater()
            self.mini = None
        self.ui["geometry"] = bytes(self.saveGeometry().toBase64()).decode()
        self.ui["closed"] = int(time.time())
        self._remember()
        self.worker.close()
        if self.tray.icon:
            self.tray.icon.hide()
        super().closeEvent(event)
        if self._quitting:
            QApplication.instance().quit()


