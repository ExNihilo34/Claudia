"""The disk: which agents take the room, and which of their old versions nothing runs any more. It looks and deletes nothing."""

from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QWidget

from claudia import room, vault
from claudia.vault import size_text

from ..core import clock
from ..theme import T
from ..widgets import Banner, Item, MasterDetail, Pane, RowList, Scroll, Shares, Status, button, clear, column, label, row
from .backups import Room as DiskMeter

WIDEST = 1000                      # further apart, a button is no longer beside its words
SHOWN = 30                         # versions in one agent's table
OTHERS = "Everything else"
WORDS = {"running": "running", "before": "the way back", "older": "not running", "newer": "newer, not switched on"}


class DiskPanel(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app, self.got, self.at = app, None, None
        lay = column(self, 12)
        top = Pane(8, 18)
        self.shape, self.head = Status("muted", 16), label("Counting what is on the disk…", "big", select=True)
        self.again = button("Count again", lambda: self.read(True))
        line = row(self.shape, self.head, self.again, gap=12)
        line.setStretch(1, 1)
        top.lay.addLayout(line)
        self.note = label("Every new version is a folder of its own, and the old ones stay. Claudia only counts them: she deletes nothing.", "muted")
        top.lay.addWidget(self.note)
        self.meter = DiskMeter("The disk they are on", 0, None)
        self.meter.hide()
        top.lay.addWidget(self.meter)
        lay.addWidget(top)
        self.list = RowList("Room on the disk by agent")
        self.list.chosen.connect(lambda it: self._show(it.data))
        self.list.opened.connect(lambda it: (self._show(it.data), self.md.show_detail()))
        left = Pane(0, 12)
        left.lay.addWidget(self.list)
        body = QWidget()
        inner = column(body, 12, 4)
        self.name = label("", "big")
        self.open = button("Open the folder", self._open)
        line = row(self.name, self.open)
        line.setStretch(0, 1)
        inner.addLayout(line)
        self.shares = Shares("What takes the room", size_text)
        inner.addWidget(self.shares)
        self.hint = Banner("", "info")
        inner.addWidget(self.hint)
        self.head2 = label("Its versions", "head")
        inner.addWidget(self.head2)
        self.grid = QGridLayout()
        self.grid.setHorizontalSpacing(T.px(14))
        self.grid.setVerticalSpacing(T.px(8))
        self.grid.setColumnStretch(1, 1)
        inner.addLayout(self.grid)
        self.more = label("", "muted")
        inner.addWidget(self.more)
        inner.addStretch(1)
        right = Pane(0, 18)
        right.lay.addWidget(Scroll(body, WIDEST))
        self.md = MasterDetail(left, right, "All agents", (2, 3))
        self.md.hide()
        lay.addWidget(self.md, 1)
        lay.addStretch(0)

    # ------------------------------------------------------------------ reading
    def read(self, again: bool = False) -> None:
        """Counting walks through every folder, so it is done once and then only when asked."""
        here = [(c["name"], c["home"], c["code"]) for c in self.app.snap.cards if c["state"] != "elsewhere"]
        if not here or (self.got and not again):
            return
        reader = self.app.reader
        if self.app.worker.run("disk", lambda: room.look(here, reader.root, reader.backups_dir()), self.show_room, self._failed):
            self.again.setEnabled(False)
            self.head.setText("Counting what is on the disk…")

    def _failed(self, exc) -> None:
        self.again.setEnabled(True)
        self.shape.set("warn")
        self.head.setText(f"The disk could not be read: {exc}")

    def show_room(self, r: room.Room) -> None:
        self.got, self.at = r, datetime.now().astimezone()
        self.again.setEnabled(True)
        tight = vault.tight(r.disk)
        self.shape.set("warn" if tight or not r.whole else "good")
        self.head.setText(r.verdict())
        closed = f" {r.closed} folder{'s' if r.closed != 1 else ''} could not be looked into." if r.closed else ""
        self.note.setText("Every new version is a folder of its own, and the old ones stay. Claudia only counts them: she deletes nothing. "
                          f"Counted at {clock(self.at)}." + closed + ("" if r.whole else " There was more than a minute could count."))
        self.meter.setVisible(r.disk is not None)
        if r.disk:
            self.meter.set("The disk is nearly full" if tight else "The disk they are on", r.disk[1] - r.disk[0], r.disk[1])
        rows = [Item(s.agent, s.agent, s.words(), size_text(s.total), "", "", s) for s in r.shares]
        if r.others:
            rows.append(Item(OTHERS, OTHERS, "Other folders beside the agents", size_text(sum(n for _, n in r.others)), "", "", r.others))
        self.md.show()
        self.list.show_items(rows, select_first=True)
        cur = self.list.current()
        if cur:
            self._show(cur.data)

    # ------------------------------------------------------------------ one agent
    def _show(self, s) -> None:
        clear(self.grid)
        plain = isinstance(s, list)
        self.name.setText(OTHERS if plain else f"{s.agent}, {size_text(s.total)}")
        self.shares.set([(name, float(n)) for name, n in (s[:SHOWN] if plain else s.parts())])
        self.head2.setVisible(not plain and bool(s.versions))
        old = [] if plain else s.unused
        bare = [v.version for v in old if not v.kept]
        self.hint.setVisible(bool(old))
        if old:
            one = len(old) == 1
            self.hint.show_text(f"{'One old version does' if one else f'{len(old)} old versions do'} not run any more. If you need the room, look inside before you remove {'it' if one else 'one'}: a folder may hold records of its own. "
                                + ("There is a backup of it that opens." if one and not bare else "There is a backup of each that opens." if not bare else
                                   "There is no good backup of it." if one else f"There is no good backup of {', '.join(bare[:5])}{' and others' if len(bare) > 5 else ''}."), "warn" if bare else "info")
        rows = [] if plain else s.versions[:SHOWN]
        for i, v in enumerate(rows):
            shape = Status({"running": "good", "before": "busy", "newer": "busy"}.get(v.kind, "muted"), 11)
            self.grid.addWidget(shape, i, 0, Qt.AlignmentFlag.AlignVCenter)
            kept = "" if v.kind == "running" else ", a backup of it opens" if v.kept else ", no good backup"
            words = column(gap=1)
            name = label(v.version or v.path.name, wrap=False)
            name.setToolTip(str(v.path))
            name.setAccessibleName(f"{s.agent} {v.version}, {WORDS[v.kind]}, {size_text(v.size)}{kept}")
            words.addWidget(name)
            words.addWidget(label(f"{WORDS[v.kind][:1].upper()}{WORDS[v.kind][1:]}{kept}", "muted"))
            self.grid.addLayout(words, i, 1)
            size = label(size_text(v.size), wrap=False)
            size.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.grid.addWidget(size, i, 2)
            self.grid.addWidget(button("Open", lambda _=False, p=v.path: self.app.open_path(p), "quiet", name=f"Open the folder of {s.agent} {v.version}"), i, 3)
        rest = 0 if plain else len(s.versions) - SHOWN
        self.more.setVisible(rest > 0)
        self.more.setText(f"{rest} older ones are in the same place.")

    def _open(self) -> None:
        cur = self.list.current()
        if cur:
            self.app.open_path(self.app.reader.root if isinstance(cur.data, list) else cur.data.home)
