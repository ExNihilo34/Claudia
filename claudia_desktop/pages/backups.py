"""The backups: which versions were kept, whether each zip opens, and room for the next one."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QGridLayout, QWidget

from claudia import vault

from ..core import local
from ..theme import T
from ..widgets import Banner, Item, MasterDetail, Meter, Pane, RowList, Scroll, Status, button, clear, column, confirm, label, row

WIDEST = 1000                      # further apart, a button is no longer beside its words
SHOWN = 20                         # rows in one agent's table


class Room(Meter):
    """The disk that holds the backups: how much of it is used."""

    def words(self) -> str:
        return f"{vault.size_text(self.limit - self.spent)} free of {vault.size_text(self.limit)}" if self.limit else "unknown"


class BackupsPanel(QWidget):
    def __init__(self, app):
        super().__init__()
        self.app, self.shelves, self._drawn = app, [], None
        lay = column(self, 12)
        top = Pane(8, 18)
        self.shape, self.head = Status("muted", 16), label("Reading the backups…", "big", select=True)
        self.every = button("", lambda: self.app.send("!backup all", self.every.text()), "primary")
        self.every.hide()
        line = row(self.shape, self.head, self.every, button("Open the folder", lambda: self.app.open_path(self.folder())), gap=12)
        line.setStretch(1, 1)
        top.lay.addLayout(line)
        top.lay.addWidget(label("Before a version is replaced it is packed into a zip. Every file in every zip is read here, so you know that it opens. Keys are never in it.", "muted"))
        self.open_ = label("", "", "warn", select=True)
        self.open_.hide()
        top.lay.addWidget(self.open_)
        self.room = Room("The disk they are on", 0, None)
        top.lay.addWidget(self.room)
        lay.addWidget(top)
        self.list = RowList("Backups by agent")
        self.list.chosen.connect(lambda it: self._show(it.data))
        self.list.opened.connect(lambda it: (self._show(it.data), self.md.show_detail()))
        left = Pane(0, 12)
        left.lay.addWidget(self.list)
        body = QWidget()
        inner = column(body, 12, 4)
        self.name = label("", "big")
        self.make = button("Back up now", self._make)
        line = row(self.name, self.make)
        line.setStretch(0, 1)
        inner.addLayout(line)
        self.note = Banner("", "warn")
        inner.addWidget(self.note)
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
        lay.addWidget(self.md, 1)

    def folder(self) -> Path:
        return self.app.reader.backups_dir()

    # ------------------------------------------------------------------ reading
    def read(self) -> None:
        """Off the window's thread. A zip that has not changed since the last look is not read again."""
        fleet, folder = [(c["name"], c.get("version") or "") for c in self.app.snap.cards], self.folder()
        if fleet:
            self.app.worker.run("backups", lambda: (vault.shelves(vault.everyone(fleet, folder), folder), vault.room(folder)), self.show_backups, self._failed)

    def _failed(self, exc) -> None:
        self.shape.set("warn")
        self.head.setText(f"The backups could not be read: {exc}")

    def show_backups(self, got) -> None:
        self.shelves, space = got
        n, hurt = sum(len(s.backups) for s in self.shelves), sum(len(s.damaged) for s in self.shelves)
        tight = vault.tight(space)
        self.shape.set("bad" if any(s.tone == "bad" for s in self.shelves) else "warn" if hurt or tight else "good" if n else "muted")
        size = vault.size_text(sum(s.size for s in self.shelves))
        self.head.setText("No backups yet" if not n else f"{hurt} of {n} backups {'is' if hurt == 1 else 'are'} damaged" if hurt else
                          ("One backup, and it opens" if n == 1 else f"All {n} backups open") + f", {size} together")
        self.room.setVisible(space is not None)
        if space:
            self.room.set("The disk is nearly full" if tight else "The disk they are on", space[1] - space[0], space[1])
        here = {c["name"] for c in self.app.snap.cards if c["state"] != "elsewhere"}
        todo, c = [s for s in self.shelves if s.agent in here and not s.safe], self.app.snap.claudia
        busy = any(r.open and r.text == "!backup all" for r in self.app.desk.requests)
        self.every.setVisible(bool(todo))
        self.every.setText("Backing up…" if busy else f"Back up {todo[0].agent}" if len(todo) == 1 else f"Back up all {len(todo)}")
        self.every.setEnabled(c.ready and not busy)
        self.every.setToolTip("Packs what runs now. The agents keep running, and keys are left out." if c.ready else c.reason)
        self.open_.setVisible(bool(todo))
        self.open_.setText(f"No good backup of what runs now: {', '.join(f'{s.agent} {s.running}' for s in todo)}.")
        self.list.show_items([Item(s.agent, s.agent, (s.words() + ("" if s.safe or s.tone == "bad" else f", none of {s.running}")) if s.backups else "No backup yet", local(s.backups[0].made, "%b %d") if s.backups else "", s.tone, "", s) for s in self.shelves], select_first=True)
        cur = self.list.current()
        if cur:
            self._show(cur.data)

    # ------------------------------------------------------------------ one agent
    def _show(self, s: vault.Shelf) -> None:
        card, c = self.app.snap.card(s.agent), self.app.snap.claudia
        self.name.setText(f"{s.agent} {s.running}".strip() + (" is running" if s.running else ", no longer in the fleet" if not card else ""))
        self.make.setVisible(card is not None)
        self.make.setEnabled(c.ready)
        self.make.setToolTip(f"Packs {s.agent} {s.running} as it is now. The agent keeps running." if c.ready else c.reason)
        now = (s.agent, s.running, c.ready, [(b.path, b.size, b.wrong) for b in s.backups])
        if now == self._drawn:                      # nothing moved, so the focus stays where it is
            return
        self._drawn = now
        self.note.show_text("No backup yet. One is made before a version is replaced, or now with the button above." if not s.backups else
                            f"{s.words()} Make a new one now." if s.tone == "bad" else "A damaged backup cannot be opened. The others are fine." if s.damaged else "",
                            "info" if not s.backups else "bad" if s.tone == "bad" else "warn")
        clear(self.grid)
        for i, b in enumerate(s.backups[:SHOWN]):
            what = b.version or b.path.stem
            shape = Status("bad" if b.wrong else "good", 11)
            shape.setToolTip(b.wrong or "Every file in it opens")
            self.grid.addWidget(shape, i, 0, Qt.AlignmentFlag.AlignVCenter)
            name = label(what, wrap=False)
            name.setToolTip(str(b.path))
            name.setAccessibleName(f"{s.agent} {what}, {b.wrong or 'opens'}")
            about = f"{local(b.made, '%b %d, {time}')}, {vault.size_text(b.size)}" + (f". {b.wrong}" if b.wrong else f", {b.files} file{'s' if b.files != 1 else ''}")
            words = column(gap=1)
            words.addWidget(name)
            words.addWidget(label(about + (", the running version" if b.version and b.version == s.running else ""), "" if b.wrong else "muted", "bad" if b.wrong else ""))
            self.grid.addLayout(words, i, 1)
            back = button("Go back…", lambda _=False, v=b.version: self._back(s.agent, v), "quiet", name=f"Go back to {s.agent} {what}")
            there = bool(card) and self._there(Path(card["home"]), s.agent, b.version)
            back.setEnabled(c.ready and there and b.version != s.running)
            back.setToolTip("It is the running version" if b.version == s.running else c.reason if not c.ready else f"{s.agent} restarts on {what}" if there else
                            "Its folder is no longer on the disk. Take a copy out of the zip first.")
            take = button("Take a copy out", lambda _=False, b=b: self._unpack(b), "quiet", name=f"Take a copy of {s.agent} {what} out of its zip",
                          tip="Unpacks it into a folder beside the zip and opens that. Changes no agent.")
            take.setEnabled(not b.wrong)
            if b.wrong:
                back.hide()
                take.hide()
            self.grid.addWidget(back, i, 2)
            self.grid.addWidget(take, i, 3)
        rest = len(s.backups) - SHOWN
        self.more.setVisible(rest > 0)
        self.more.setText(f"{rest} older ones are in the folder.")

    @staticmethod
    def _there(home: Path, agent: str, version: str) -> bool:
        """The version's own folder still lies beside the agent's, which going back needs."""
        try:
            return bool(version) and any(p.is_dir() and p != home and p.name.lower().startswith(agent.lower()) and p.name.endswith(f"v{version}") for p in home.parent.iterdir())
        except OSError:
            return False

    def pick(self, agent: str) -> None:
        if self.list.pick(agent):
            self.md.show_detail()

    # ------------------------------------------------------------------ doing
    def _make(self) -> None:
        cur = self.list.current()
        if cur:
            self.app.send(f"!backup {cur.data.agent}", f"Back up {cur.data.agent}")

    def _back(self, agent: str, version: str) -> None:
        if confirm(self, f"Go back to {agent} {version}?", f"{agent} restarts on {version}. The newer version stays on disk, so you can switch it on again.", "Go back"):
            self.app.send(f"!rollback {agent} {version}", f"{agent} back to {version}")

    def _unpack(self, b: vault.Backup) -> None:
        def done(folder: Path) -> None:
            self.app.toast(f"The copy is in {folder.name}. Keys are not in it.", "good")
            self.app.open_path(folder)
        if not self.app.worker.run("unpack", lambda: vault.unpack(b.path), done, lambda e: self.app.toast(f"No copy: {e}", "bad")):
            self.app.toast("One copy at a time.", "warn")
