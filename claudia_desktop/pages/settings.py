"""Settings: a form that cannot break Claudia. Checked first, backed up first, then saved."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QCheckBox, QComboBox, QDoubleSpinBox, QGridLayout, QLineEdit, QSpinBox, QWidget

from claudia import inuse, limits

from ..core import Snapshot, local
from ..phone_view import PhonePane
from ..settings_files import FIELDS, GROUPS, MONEY, Field, SettingsError, SettingsFiles
from ..theme import NAMES, SIZES, T
from ..widgets import Banner, Columns, DayBar, Flow, Item, Pane, RowList, Scroll, Shares, Sheet, button, column, confirm, label, row, set_tone
from . import Page


class _NoWheel:
    """A number must not change because the page was scrolled over it."""

    def wheelEvent(self, event) -> None:  # noqa: N802
        event.ignore()


class Whole(_NoWheel, QSpinBox):
    pass


class Decimal(_NoWheel, QDoubleSpinBox):
    pass


class Choice(_NoWheel, QComboBox):
    pass


class SettingsPage(Page):
    key, title, icon = "settings", "Settings", "settings"

    def build(self) -> None:
        self.files = SettingsFiles(self.app.home, self.app.reader.backups_dir())
        self.saved: dict[str, Any] = {}
        self.had: dict[str, bool] = {}                  # which keys are set; never what they are
        self.secrets: dict[str, str] = {}
        self.inputs: dict[str, QWidget] = {}
        self.groups: dict[str, QWidget] = {}
        self.back: dict[str, QWidget] = {}              # under a changed setting: what it was, and one click back to it
        self._loading = False
        self.sub.setText("Changes are checked before they are saved, and the old settings are kept as a zip.")
        self.before = button("Older settings…", self._older, tip="How they were before each change made here")
        self.head.addWidget(self.before, 0, Qt.AlignmentFlag.AlignTop)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search settings")
        self.search.setAccessibleName("Search settings")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._filter)
        self.none_found = label("No setting matches that.", "muted")
        self.none_found.hide()
        self.lay.addWidget(self.search)
        self.lay.addWidget(self.none_found)
        self._field_rows: list[tuple[str, QWidget, QWidget, QWidget]] = []      # (searchable words, words box, input, its pane)
        self.problem = Banner("", "bad", "Open the file", lambda: self.app.open_path(self.files.toml))
        self.lay.addWidget(self.problem)
        self.kept = None
        self.older = Banner("", "info", "Put it back", self._put_back)
        self.lay.addWidget(self.older)
        self.restart = Banner("", "warn", "Restart Claudia", lambda: (self.app.send("!restart Claudia", "Restart Claudia"), self.restart.hide()))
        self.lay.addWidget(self.restart)
        inner = QWidget()
        lay = Columns(14)
        inner.setLayout(lay)
        lay.addWidget(self._window_group())
        for title, words, fields in GROUPS:
            p = Pane(10, 18)
            p.lay.addWidget(label(title, "head"))
            if words:
                p.lay.addWidget(label(words, "muted"))
            grid = QGridLayout()
            grid.setHorizontalSpacing(T.px(18))
            grid.setVerticalSpacing(T.px(12))
            grid.setColumnStretch(0, 3)
            grid.setColumnStretch(1, 2)
            for i, f in enumerate(fields):
                words_box = QWidget()
                wl = column(words_box, 1)
                name = label(f.label)
                wl.addWidget(name)
                if f.help:
                    wl.addWidget(label(f.help, "label"))
                w = self._input(f)
                name.setBuddy(w)
                grid.addWidget(words_box, i, 0)
                grid.addWidget(w, i, 1, Qt.AlignmentFlag.AlignVCenter)
                self.inputs[f.where] = w
                back = self.back[f.where] = button("", lambda f=f: self._back(f), "quiet")
                back.hide()
                wl.addWidget(back, 0, Qt.AlignmentFlag.AlignLeft)
                self._field_rows.append((f"{f.label} {f.help} {title}".lower(), words_box, w, p))
            p.lay.addLayout(grid)
            if any(f.where == "schedule.quiet_from" for f in fields):
                self.day = DayBar()
                p.lay.addWidget(self.day)
            if any(f.where == "limits.job_cap_usd" for f in fields):
                self.most_words = label("")
                self.most = Shares("At most in one month", lined=True)
                self.most_note = Banner("", "warn")
                for x in (self.most_words, self.most, self.most_note):
                    p.lay.addWidget(x)
            if any(f.env == "ORACLE_API_KEY" for f in fields):
                self.try_it = button("Try Oracle", self._try_oracle, tip="Sends one tiny question, free")
                self.tried = label("", "muted", select=True)
                line = row(self.try_it, self.tried)
                line.setStretch(1, 1)
                p.lay.addLayout(line)
            lay.addWidget(p)
            self.groups[title] = p
        self.phone = self.groups["iPhone"] = PhonePane(self.app)
        lay.addWidget(self.phone)
        self._field_rows.append((PhonePane.WORDS, self.phone, self.phone, self.phone))
        lay.addWidget(self._files_group())
        self.scroll = Scroll(inner)
        self.lay.addWidget(self.scroll, 1)
        self.bar = Pane(0, 10)
        self.changed = label("")
        self.undo = button("Discard", self.load)
        self.keep = button("Save", self.save, "primary", "Ctrl+S")
        line = row(self.changed, self.undo, self.keep)
        line.setStretch(0, 1)
        self.bar.lay.addLayout(line)
        self.bar.hide()
        self.lay.addWidget(self.bar)
        self.load()

    # ------------------------------------------------------------------ this window
    def _window_group(self) -> QWidget:
        p = Pane(10, 18)
        p.lay.addWidget(label("This window", "head"))
        self.look = Choice()
        self.look.setAccessibleName("Colours")
        for v, w in NAMES:
            self.look.addItem(w, v)
        self.look.setCurrentIndex(max(0, self.look.findData(self.app.ui.get("theme", "system"))))
        self.size = Choice()
        self.size.setAccessibleName("Text size")
        for n in SIZES:
            self.size.addItem(f"{n}%", n)
        self.size.setCurrentIndex(max(0, self.size.findData(self.app.ui.get("size", 100))))
        self.motion = QCheckBox("Less movement")
        self.motion.setChecked(not self.app.ui.get("motion", True))
        self.look.currentIndexChanged.connect(lambda _: self.app.set_look(theme=self.look.currentData()))
        self.size.currentIndexChanged.connect(lambda _: self.app.set_look(size=self.size.currentData()))
        self.motion.toggled.connect(lambda on: self.app.set_look(motion=not on))
        grid = QGridLayout()
        grid.setHorizontalSpacing(T.px(18))
        grid.setVerticalSpacing(T.px(12))
        grid.setColumnStretch(0, 3)
        grid.setColumnStretch(1, 2)
        for i, (name, w) in enumerate((("Colours", self.look), ("Text size", self.size))):
            n = label(name)
            n.setBuddy(w)
            grid.addWidget(n, i, 0)
            grid.addWidget(w, i, 1)
            self._field_rows.append((f"{name} this window".lower(), n, w, p))
        grid.addWidget(self.motion, 2, 0, 1, 2)
        self._field_rows.append(("less movement this window".lower(), self.motion, self.motion, p))
        self.notify = QCheckBox("Tell me when something new needs me")
        self.notify.setToolTip("A notification from Windows, only while this window is not in front")
        self.notify.setChecked(bool(self.app.ui.get("notify", True)))
        self.notify.toggled.connect(lambda on: self.app.keep(notify=on))
        self.stay = QCheckBox("Keep watching when I close the window")
        self.stay.setToolTip("She stays among the small icons by the clock. Right-click her mark there to quit.")
        self.stay.setChecked(bool(self.app.ui.get("stay", False)))
        self.stay.toggled.connect(lambda on: self.app.keep(stay=on))
        if not self.app.tray.icon:
            self.stay.setEnabled(False)
            self.stay.setToolTip("This computer has no tray")
        grid.addWidget(self.notify, 3, 0, 1, 2)
        grid.addWidget(self.stay, 4, 0, 1, 2)
        self._field_rows.append(("tell me when something new needs me notification this window".lower(), self.notify, self.notify, p))
        self._field_rows.append(("keep watching from the tray when i close the window".lower(), self.stay, self.stay, p))
        p.lay.addLayout(grid)
        self.groups["This window"] = p
        return p

    def _files_group(self) -> QWidget:
        p = Pane(10, 18)
        p.lay.addWidget(label("Everything else", "head"))
        p.lay.addWidget(label("Risk levels, locked settings, the list of agents and the builder's models live in their own files. They change rarely, so there is no form for them.", "muted"))
        config = self.app.home / "config"
        p.lay.addLayout(Flow(button("Agents list", lambda: self.app.open_path(config / "agents.toml")), button("Builder", lambda: self.app.open_path(config / "triumvirate.toml")),
                            button("Risk levels", lambda: self.app.open_path(config / "tiers.toml")), button("Settings backups", lambda: self.app.open_path(self.files.backups))))
        return p

    # ------------------------------------------------------------------ fields
    def _input(self, f: Field) -> QWidget:
        if f.kind == "bool":
            w: QWidget = QCheckBox("On")
            w.toggled.connect(self._touch)
        elif f.kind == "choice":
            w = Choice()
            for v, words in f.choices:
                w.addItem(words, v)
            w.currentIndexChanged.connect(self._touch)
        elif f.kind == "int":
            w = Whole()
            w.setRange(int(f.low), int(f.high))
            w.valueChanged.connect(self._touch)
        elif f.kind == "float":
            w = Decimal()
            w.setRange(f.low, f.high)
            w.setDecimals(2 if f.unit else 1)
            w.setPrefix(f"{f.unit} " if f.unit else "")
            w.valueChanged.connect(self._touch)
        elif f.kind == "secret":
            w = button("", lambda f=f: self._replace(f))
        else:
            w = QLineEdit()
            w.textChanged.connect(self._touch)
        w.setAccessibleName(f.label)
        if f.help:
            w.setAccessibleDescription(f.help)
        return w

    def _set(self, f: Field, value: Any) -> None:
        w = self.inputs[f.where]
        if f.kind == "bool":
            w.setChecked(bool(value))
        elif f.kind == "choice":
            w.setCurrentIndex(max(0, w.findData(value)))
        elif f.kind in ("int", "float"):
            try:
                w.setValue(int(value) if f.kind == "int" else float(value))
            except (TypeError, ValueError):
                w.setValue(w.minimum())
        elif f.kind == "secret":
            new = f.where in self.secrets
            w.setText("New key, not saved yet" if new else "Set. Replace…" if value else "Not set. Add…")
            w.setAccessibleName(f"{f.label}: {w.text()}")
        else:
            w.setText(str(value or ""))
            w.setCursorPosition(0)                      # a long address shows its beginning

    def _get(self, f: Field) -> Any:
        w = self.inputs[f.where]
        return (w.isChecked() if f.kind == "bool" else w.currentData() if f.kind == "choice" else w.value() if f.kind in ("int", "float") else w.text().strip())

    def load(self) -> None:
        self._loading = True
        self.secrets.clear()
        try:
            self.saved = self.files.values()
            self.problem.show_text("")
            self.older.show_text("")
        except SettingsError as exc:
            self.problem.show_text(str(exc), "bad")
            self.kept = self.files.last_good()
            self.older.show_text(f"The copy of {local(self.kept.when)} still works. {self._limits_of(self.kept)}" if self.kept else "", "info")
            for w in (*self.inputs.values(), self.before):
                w.setEnabled(False)
        else:
            self.before.setEnabled(True)
            for _, _, fields in GROUPS:
                for f in fields:
                    self.inputs[f.where].setEnabled(True)
                    self._set(f, self.saved[f.where])
            self.had = {w: bool(v) for w, v in self.saved.items() if FIELDS[w].kind == "secret"}
            self.saved = {f.where: self._get(f) for _, _, fields in GROUPS for f in fields if f.kind != "secret"}
        self._loading = False
        self._touch()

    @staticmethod
    def _limits_of(kept) -> str:
        return "Money limits in it: " + ", ".join(f"{k} ${float(v):,.2f}" for k, v in kept.money.items()) + "." if kept.money else ""

    def _put_back(self) -> None:
        kept = self.kept
        if kept is None:
            return
        lost = f"\n\nMade just before you changed: {', '.join(kept.before)}. Check {'that' if len(kept.before) == 1 else 'those'} again afterwards." if kept.before else ""
        if not confirm(self, "Put the older settings back?", f"Claudia's settings become those of {local(kept.when)}. {self._limits_of(kept)}{lost}\n\n"
                       "The damaged file is kept beside it. Your keys are in another file and are not touched.", "Put it back"):
            return
        try:
            aside = self.files.put_back(kept)
        except SettingsError as exc:
            self.problem.show_text(str(exc), "bad")
            return
        self.load()
        self.app.toast("The older settings are back." + (f" The damaged file is now {aside.name}." if aside else ""), "good")
        self._not_yet(True)
        self.app.refresh()

    def changes(self) -> dict[str, Any]:
        out = {f.where: self._get(f) for _, _, fields in GROUPS for f in fields if f.kind != "secret" and f.where in self.saved and self._get(f) != self.saved[f.where]}
        return {**out, **self.secrets}

    def _touch(self, *_a) -> None:
        if self._loading or not hasattr(self, "bar"):
            return
        start = self.inputs["schedule.quiet_from"].currentData()
        self.day.set(int(start) if start else None, int(self.inputs["schedule.quiet_to"].currentData() or 7), int(self.inputs["schedule.scribe_hour"].value()))
        self._most()
        ch = self.changes()
        self.bar.setVisible(bool(ch))
        for where, b in self.back.items():
            if where in ch:
                was = "" if where in self.secrets else f"Was {self._words(FIELDS[where], self.saved[where])}. "
                b.setText(was + (("Keep the old key" if self.had.get(where) else "Drop the new key") if where in self.secrets else "Put it back"))
                b.setAccessibleName(f"{FIELDS[where].label}: {b.text()}")
            elif b.hasFocus():
                self.inputs[where].setFocus()
            b.setVisible(where in ch)
        self.changed.setText(self._told(ch))
        set_tone(self.changed, "warn" if self._raised(ch) else "")

    def _most(self) -> None:
        """What the money limits come to together, while they are being changed."""
        def parts(get) -> list[tuple[str, float]]:
            return limits.month_at_most(*(get(w) for w in ("limits.job_cap_usd", "limits.weekly_evolve_budget_usd", "evolve.monthly_topup_allowance_usd", "limits.monthly_model_cap_usd")),
                                        get("env:CLAUDIA_WRITER") == "oracle")
        now, was = parts(lambda w: self._get(FIELDS[w])), parts(lambda w: self.saved.get(w))
        total, old = sum(v for _, v in now), sum(v for _, v in was)
        self.most_words.setText(f"Together at most ${total:,.2f} in one month" + (f", ${old:,.2f} until now" if abs(total - old) >= .01 else "") + ". What you build yourself in the Builder has its own limit each time.")
        self.most.set(now, [f"${v:,.2f}" for _, v in now])
        job, week = (self._get(FIELDS[w]) for w in ("limits.job_cap_usd", "limits.weekly_evolve_budget_usd"))
        self.most_note.show_text("" if not limits.never_fits(job, week) else "No build can start: both limits for builds must be above zero." if not (job and week) else
                                 "No build can start: one build may cost more than all builds in a week together.", "warn")

    # ------------------------------------------------------------------ what is about to change
    def _words(self, f: Field, value: Any) -> str:
        """A value as the form shows it."""
        if f.kind == "bool":
            return "on" if value else "off"
        if f.kind == "choice":
            return next((words for v, words in f.choices if v == value), str(value) or "blank")
        if f.kind in ("int", "float") and isinstance(value, (int, float)):
            return f"${value:,.2f}" if f.unit == "$" else f"{value:,g}"
        return (f"{str(value)[:38]}…" if len(str(value)) > 39 else str(value)) or "blank"

    def _told(self, ch: dict[str, Any]) -> str:
        """One change with its old and new value; of several, first the money limits that go up."""
        if not ch:
            return ""
        step = lambda w: f"{FIELDS[w].label}: {self._words(FIELDS[w], self.saved[w])} becomes {self._words(FIELDS[w], ch[w])}"      # noqa: E731
        up = self._raised(ch)
        if len(ch) == 1:
            where = next(iter(ch))
            said = f"{FIELDS[where].label}: a new key" if where in self.secrets else step(where)
            return f"{said}. Not saved yet." + (" Claudia may then spend more." if up else "")
        names = [FIELDS[w].label for w in ch]
        if up:
            return f"{len(ch)} changes not saved yet. Claudia may then spend more. {'. '.join(map(step, up))}."
        return f"{len(ch)} changes not saved yet: {', '.join(names[:3])}{f' and {len(names) - 3} more' if len(names) > 3 else ''}."

    def _raised(self, ch: dict[str, Any]) -> list[str]:
        dead = limits.never_fits(self._get(FIELDS["limits.job_cap_usd"]), self._get(FIELDS["limits.weekly_evolve_budget_usd"]))         # then no build starts at all
        return [w for w, v in ch.items() if w in MONEY and v > self.saved[w] and not (dead and w == "limits.job_cap_usd")]

    def _older(self) -> None:
        """Puts older settings into the form, not into the file: there they can be read, changed and saved like any other change."""
        now = {**self.saved, **{w: v for w, v in self.changes().items() if w not in self.secrets}}
        rows, by_key = [], {}
        for old in self.files.older():
            diff = {w: v for w, v in old.values.items() if w in now and v != now[w]}
            if diff:
                told = [f"{FIELDS[w].label} {self._words(FIELDS[w], v)} instead of {self._words(FIELDS[w], now[w])}" for w, v in diff.items()]
                by_key[old.path.name] = diff
                rows.append(Item(old.path.name, f"Before {local(old.when)}", "; ".join(told[:4]) + (f"; and {len(told) - 4} more" if len(told) > 4 else ""), tone="muted"))
        if not rows:
            self.app.toast("There are no older settings that differ from these. Each change made here keeps a copy of how it was before.", "good")
            return
        s = Sheet(self, "Older settings", "How they were before each change made here. Choose one: it is put into the form for you to look at, and nothing changes until you save. Keys are never kept.",
                  "Put into the form")
        s.comfort = 760
        pick = RowList("Older settings")
        pick.setMinimumHeight(T.px(300))
        pick.show_items(rows, select_first=True)
        s.body.addWidget(pick, 1)
        pick.setFocus()
        if s.exec() and pick.current():
            for w, v in by_key[pick.current().key].items():
                self._set(FIELDS[w], v)
            self._touch()
            first = next((w for w in FIELDS if w in self.changes()), "")
            if first:
                self.open_item(first)

    def _back(self, f: Field) -> None:
        self.secrets.pop(f.where, None)
        self._set(f, self.had.get(f.where, False) if f.kind == "secret" else self.saved[f.where])
        self.inputs[f.where].setFocus()
        self._touch()
        self.app.say(f"{f.label}: the new key is dropped." if f.kind == "secret" else f"{f.label} is back to {self._words(f, self.saved[f.where])}.")

    def _replace(self, f: Field) -> None:
        s = Sheet(self, f.label, "Paste the new key. It is written to the .env file in Claudia's folder and never shown again.", "Use this key")
        box = QLineEdit()
        box.setEchoMode(QLineEdit.EchoMode.Password)
        box.setAccessibleName(f.label)
        s.body.addWidget(box)
        s.check = lambda: SettingsFiles.check(f.where, box.text())
        box.setFocus()
        if s.exec():
            self.secrets[f.where] = box.text().strip()
            self._set(f, True)
            self._touch()

    def _try_oracle(self) -> None:
        if any(FIELDS[k].env.startswith("ORACLE") for k in self.changes()):
            return self._tell_oracle("Save the address and the key first, then try them.", "warn")
        if self.app.demo:
            return self._tell_oracle("The demo talks to nobody. In the real window this sends one tiny question.", "")
        if self.app.worker.run("oracle", self.files.oracle().check, lambda words: self._tell_oracle(words, "good"), lambda e: self._tell_oracle(str(e), "bad")):
            self.try_it.setEnabled(False)
            self._tell_oracle("Asking Oracle…", "")

    def _tell_oracle(self, words: str, tone: str) -> None:
        self.tried.setText(words)
        set_tone(self.tried, tone)
        self.try_it.setEnabled(words != "Asking Oracle…")
        self.app.say(words)

    def save(self) -> bool:
        ch = self.changes()
        if not ch:
            return True
        if self.app.demo and any(k.startswith("env:") and k in self.secrets for k in ch):
            self.app.toast("The demo does not store keys.", "warn")
            return False
        try:
            self.files.save(ch)
        except SettingsError as exc:
            self.problem.show_text(str(exc), "bad")
            self.app.say(str(exc))
            return False
        self.load()
        at_once = all(w in inuse.AT_ONCE for w in ch) and self.app.snap.claudia.ready
        self.app.toast(f"Saved {len(ch)} change{'s' if len(ch) != 1 else ''}. " + ("Claudia uses it at once." if at_once and len(ch) == 1 else "Claudia uses them at once." if at_once else
                       "The old settings are in the backups folder."), "good")
        self._not_yet(not at_once)
        self.app.refresh()
        return True

    def _not_yet(self, changed: bool = False) -> None:
        """What Claudia still does the old way, because she reads her settings only when she starts."""
        if not self.app.snap.claudia.ready:
            self.restart.show_text("")                   # she reads them when she starts
            return
        try:
            got = self.files.not_yet()
        except SettingsError:
            got = ([], False)                            # the page says already that the file is damaged
        if got is None:                                  # an older Claudia, who does not say what she started with
            if changed:
                self.restart.show_text("Claudia uses the new settings after a restart.", "warn")
            return
        diff, env = got
        told = [f"{FIELDS[w].label}: {self._words(FIELDS[w], old)}, not {self._words(FIELDS[w], new)}" for w, old, new in diff]
        words = "Claudia still works with the old settings until she is restarted. " + ". ".join(told[:4]) + (f". And {len(told) - 4} more" if len(told) > 4 else "") + "." if told else ""
        if env:
            words += (" Also" if words else "Claudia still works with the old settings until she is restarted:") + " what was changed in the .env file (keys, Discord, who writes her words, rehearsal)."
        self.restart.show_text(words, "warn")

    # ------------------------------------------------------------------ page
    def show_snapshot(self, s: Snapshot) -> None:
        self._not_yet()

    def opened(self) -> None:
        if not self.changes():
            self.load()

    def open_item(self, key: str) -> None:
        if self.search.text():
            self.search.setText("")
        field = self.inputs.get(key)                        # one setting: its group in view, and the cursor in it
        if field is not None:
            self.scroll.ensureWidgetVisible(field, 0, T.px(120))
            field.setFocus(Qt.FocusReason.ShortcutFocusReason)
            return
        g = self.groups.get(key)
        if g:
            self.scroll.ensureWidgetVisible(g, 0, T.px(10))
            self.scroll.verticalScrollBar().setValue(g.y())
            w = next((x for x in g.findChildren(QWidget) if x.focusPolicy() & Qt.FocusPolicy.TabFocus), None)
            if w:
                w.setFocus()

    # ------------------------------------------------------------------ search
    def find(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def _filter(self, text: str) -> None:
        """Hides whole rows and whole groups that do not match, so nothing moves under a mouse that is already there."""
        want = text.lower().split()
        seen_panes: dict[QWidget, bool] = {}
        for words, box, w, pane in self._field_rows:
            show = all(w in words for w in want)
            box.setVisible(show)
            w.setVisible(show)
            seen_panes[pane] = seen_panes.get(pane, False) or show
        any_match = not want
        for pane, show in seen_panes.items():
            pane.setVisible(show)
            any_match = any_match or show
        self.none_found.setVisible(bool(want) and not any_match)

    def leave_ok(self) -> bool:
        ch = self.changes()
        if not ch:
            return True
        s = Sheet(self, "Save your changes?", self._told(ch), "Save", cancel="Keep editing")
        drop = button("Discard", lambda: s.done(2))
        s.lay.itemAt(s.lay.count() - 1).layout().insertWidget(0, drop)
        answer = s.exec()
        return self.save() if answer == 1 else answer == 2
