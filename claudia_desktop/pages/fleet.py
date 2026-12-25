"""Fleet: is everything all right, and if not, what needs the owner. The first thing Claudia shows."""

from __future__ import annotations

import itertools
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtGui import QTextCursor
from PySide6.QtWidgets import QBoxLayout, QHBoxLayout, QMenu, QPlainTextEdit, QSizePolicy, QVBoxLayout, QWidget

from claudia import __version__, emergency, firststeps, highlights, month, outages, ownernote, restarts, uptime, whatsnew
from claudia.fleet import utcnow

from ..core import OWN_APP_ONLY, Snapshot, clock, her_page, in_words, is_stopped, later, local, log_tail, news, news_line, stop_state, when
from ..theme import T
from ..tour_view import TourSheet
from ..widgets import (Banner, Days, Empty, Facts, Flow, Fold, Item, MasterDetail, Pane, RowList, Scroll, Sheet, Status, Strip, Tail, button, clear, column, confirm,
                       label, row, stacked)
from . import Page
from .logs import find_logs

STATE_TONE = {"good": "good", "warn": "warn", "bad": "bad"}


CHANGES = Path(__file__).resolve().parents[2] / "CHANGELOG.md"
TAIL = 10                                                 # lines of the log under an agent, where there is room
MANY = 8                                                  # more versions than this are not a list to read


class FirstSteps(QWidget):
    """A fresh computer: what is ready and what comes next, instead of an empty page."""

    def __init__(self, page: "FleetPage"):
        super().__init__()
        self.page = page
        self._shown = None
        lay = column(self, 14, 24)
        lay.addWidget(label("Getting Claudia ready", "big"))
        lay.addWidget(label("Nothing here yet. Once an agent has a home, she watches it here.", "muted"))
        self.rows = QVBoxLayout()
        self.rows.setSpacing(T.px(14))
        lay.addLayout(self.rows)
        self._buttons = Flow()
        lay.addLayout(self._buttons)
        lay.addStretch(1)

    def show_steps(self, home, claudia_ready: bool) -> None:
        got = firststeps.steps(home, has_agents=False, claudia_ready=claudia_ready)
        env, example = (home / ".env").is_file(), (home / ".env.example").is_file()
        if (got, env, example) == self._shown:            # nothing new: the buttons, and the keyboard on them, stay
            return
        self._shown = got, env, example
        clear(self.rows)
        for step in got:
            line = QHBoxLayout()
            line.setSpacing(T.px(12))
            line.addWidget(Status("good" if step.done else "muted", 16), 0, Qt.AlignmentFlag.AlignTop)
            words = QVBoxLayout()
            words.setSpacing(T.px(2))
            words.addWidget(label(f"{step.name}: {'ready' if step.done else 'to do'}", "head"))
            words.addWidget(label(step.words, "muted"))
            line.addLayout(words, 1)
            self.rows.addLayout(line)
        clear(self._buttons)
        if not all(s.done for s in got[:3]):
            self._buttons.addWidget(button("Open Settings", lambda: self.page.app.go("settings"), "primary"))
        if not env:
            if example:
                self._buttons.addWidget(button("Open .env.example", lambda: self.page.app.open_path(home / ".env.example"), "quiet"))
        else:
            self._buttons.addWidget(button("Open .env", lambda: self.page.app.open_path(home / ".env"), "quiet"))
        self._buttons.addWidget(button("Start Claudia", lambda: self.page.app.go("tools"), "quiet"))


class FleetPage(Page):
    key, title, icon = "fleet", "Fleet", "fleet"

    def build(self) -> None:
        self.agent = ""
        self.counts_from: str | None = None            # the version "What's new" counts from
        self._drawn: tuple | None = None
        self.wide = False                             # room for two columns, and for the newest lines of the log
        self.stop = button("Emergency stop", self.stop_all, "stop", "Stops Zapp and Meowth at once. Sells nothing.  Ctrl+Shift+S")
        self.small = button("Small window", lambda: self.app.small_window(), "quiet", "Every agent at a glance, always on top of what you work in.  Ctrl+M")
        self.head.addWidget(self.small, 0, Qt.AlignmentFlag.AlignTop)
        self.stop_shape, self.stop_words = Status("muted", 12), label("", "muted", wrap=False)
        self.stop_line = QWidget()
        self.stop_line.setLayout(row(self.stop_shape, self.stop_words, gap=6))
        self.stop_line.setFixedHeight(self.stop.sizeHint().height())
        self.head.addWidget(self.stop_line, 0, Qt.AlignmentFlag.AlignTop)
        self.head.addWidget(self.stop, 0, Qt.AlignmentFlag.AlignTop)

        self.updated = Banner("", "accent", "What's new", self.show_whats_new)
        self.not_now = button("Not now", lambda: self.updated.hide(), "quiet")
        self.updated.layout().addWidget(self.not_now)
        self.lay.addWidget(self.updated)
        self.news = Banner("", "info", "Show me", self.show_news)
        self.got_it = button("Got it", self._got_it, "quiet", "Start counting from now")
        self.news.layout().addWidget(self.got_it)
        self.lay.addWidget(self.news)
        self.needs_head = label("Needs you", "head")
        self.b_later = button("Later…", self.later, "quiet", "Put things off that can wait")
        self.needs = RowList("Things that need you")
        self.needs.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.needs.customContextMenuRequested.connect(self._need_menu)
        self.put_off = button("", lambda: self.app.take_back(), "quiet", "Shows them again now")
        self.needs.fit = True
        self.needs.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Maximum)
        self.needs.setMaximumHeight(T.px(330))
        self.needs.opened.connect(self._open_need)
        self.calm = label("Nothing. Every agent is doing what it should.", "muted")
        self.agents = RowList("Agents", lines=1)
        self.agents.chosen.connect(lambda it: self._choose(it.key))
        self.agents.opened.connect(lambda it: (self._choose(it.key), self.md.show_detail()))
        left = Pane(8, 12)
        top = row(self.needs_head, self.b_later)
        top.setStretch(0, 1)
        left.lay.addLayout(top)
        for w in (self.calm, self.needs):
            left.lay.addWidget(w)
        left.lay.addWidget(self.put_off, 0, Qt.AlignmentFlag.AlignLeft)
        left.lay.addWidget(label("Agents", "head"))
        self.none_yet = label("None found yet.", "muted")
        self.none_yet.hide()
        self.guide = button("Getting Claudia ready", lambda: self.md.show_detail(), "primary")      # a narrow window shows only the list
        self.guide.hide()
        left.lay.addWidget(self.none_yet)
        left.lay.addWidget(self.guide, 0, Qt.AlignmentFlag.AlignLeft)
        left.lay.addWidget(self.agents, 1)

        self.detail = QWidget()
        self.flow = QBoxLayout(QBoxLayout.Direction.TopToBottom, self.detail)
        self.flow.setContentsMargins(T.px(4), T.px(4), T.px(4), T.px(4))
        self.flow.setSpacing(T.px(24))
        main = QWidget()
        self.main = column(main, 12)
        self.shape = Status("muted", 16)
        self.name = label("", "big", wrap=False)
        self.state = label("", "muted")
        self.main.addLayout(row(self.shape, self.name, self.state, gap=10))
        self.main.itemAt(0).layout().setStretch(2, 1)
        self.headline = label("", select=True)
        self.main.addWidget(self.headline)
        self.again = Banner("", "info", "Open log", lambda: self.app.go("logs", self.agent))
        self.main.addWidget(self.again)
        self.note = Banner("", "accent", "Edit…", lambda: self.edit_note(self.agent))
        self.main.addWidget(self.note)
        self.week_head = label("Last 7 days", "label", wrap=False)
        self.longer = button("30 days", self._longer, "quiet")
        self.compare = button("Beside the others", lambda: self.app.go("history", "month"), "quiet", "The month of every agent, one below the other")
        self.main.addLayout(row(self.week_head, self.longer, self.compare, None, gap=8))
        self.week = Strip()
        self.month = Days(dates=True)
        self.month.picked.connect(lambda _: self._month_said())
        self.month_of, self._row = "", None
        self.week_words = label("", "muted", select=True)
        for w in (self.week, self.month, self.week_words):
            self.main.addWidget(w)
        self.month.hide()
        self.why = button("What happened?", self.show_outages, "quiet", "The outages of the last 7 days, each with what came before it")
        self.main.addWidget(self.why, 0, Qt.AlignmentFlag.AlignLeft)
        self.care = Banner("", "info", "Go back…", self.go_back)
        self.main.addWidget(self.care)
        self.habit = Banner("", "warn", "See the month", lambda: self.app.go("history", "month"))
        self.main.addWidget(self.habit)
        self.alerts = QVBoxLayout()
        self.alerts.setSpacing(T.px(6))
        self.main.addLayout(self.alerts)
        self.facts = Facts()
        self.main.addWidget(self.facts)
        self.buttons = QWidget()
        self.button_flow = Flow()
        self.buttons.setLayout(self.button_flow)
        self.main.addWidget(self.buttons)
        self.tail_head = label("Latest from its log", "head")
        self.tail = Tail("The newest lines of its log")
        self.tail.clicked.connect(lambda: self.app.go("logs", self.agent))
        self.tail_of = ""
        self.main.addSpacing(T.px(8))
        for w in (self.tail_head, self.tail):
            w.hide()
            self.main.addWidget(w)
        self.main.addStretch(1)
        side = QWidget()
        self.side = column(side, 8)
        self.side.addWidget(label("Recent changes", "head"))
        self.recent = QVBoxLayout()
        self.recent.setSpacing(T.px(10))
        self.side.addLayout(self.recent)
        self.side.addStretch(1)
        self.flow.addWidget(main, 3)
        self.flow.addWidget(side, 2)

        right = Pane(0, 16)
        self.empty = Empty("Looking for your agents…", "Reading the folders beside Claudia's.", icon="fleet")
        self.first = FirstSteps(self)
        self.stack = stacked(self.empty, Scroll(self.detail), Scroll(self.first))
        right.lay.addWidget(self.stack)
        self.md = MasterDetail(left, right, "All agents", (4, 7))
        self.lay.addWidget(self.md, 1)
        self.md.arranged.connect(self._show_guide)

    def _show_guide(self) -> None:
        nothing = self.stack.currentIndex() == 2
        self.none_yet.setVisible(nothing)
        self.guide.setVisible(nothing and self.md.narrow)
        self.md.back.setText("Back to the list" if nothing else "All agents")

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        wide = event.size().width() >= T.px(1380)
        self.flow.setDirection(QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom)
        self.flow.setStretch(0, 3 if wide else 0)               # below each other the room that is left goes to the end, not between them
        if wide != self.wide:
            self.wide = wide
            self._read_tail()
        self._stop_line()
        self._share_height()

    def _stop_line(self) -> None:
        """Whether the red button would work, beside it. In a small window the list says it when it would not."""
        tone, words, everything = stop_state(self.app.snap)
        self.stop_line.setVisible(bool(words) and self.width() >= T.px(820))
        self.stop_shape.set(tone or "muted")
        self.stop_words.setText(words)
        self.stop_line.setToolTip(everything)
        self.stop_line.setAccessibleName(f"{words}. {everything}")

    def _share_height(self) -> None:
        """Whole rows only, and never so many that the agents below have no room."""
        one = self.needs.sizeHintForRow(0)
        if one > 0:
            self.needs.setMaximumHeight(one * max(1, min(7, int(self.height() * 0.42 / one))) + 2)

    # ------------------------------------------------------------------ drawing
    def show_version(self, seen: str | None) -> None:
        """Called once, when the window opens, with the version the owner last saw (None the very first time)."""
        self.counts_from = seen or (None if self.app.demo else whatsnew.came_from(self.app.home))
        if self.counts_from is None:
            self.updated.hide()
            return
        fresh = whatsnew.since(CHANGES, self.counts_from)
        if fresh:
            more = f" That and {len(fresh) - 1} more since you last looked." if len(fresh) > 1 else ""
            self.updated.show_text(f"Claudia is now {__version__}, with a window of her own. See what is worth knowing first." if seen is None else
                                   f"Claudia is now {__version__}. {fresh[0].title}{more}")
        else:
            self.updated.hide()

    def show_snapshot(self, s: Snapshot) -> None:
        away = [c for c in s.cards if c["state"] == "elsewhere"]
        running = sum(1 for c in s.cards if c["state"] == "running")
        needs, off = self.app.needs()
        self.sub.setText(f"{running} of {len(s.cards) - len(away)} running" + (f", {len(away)} on another computer" if away else "") + (f", updated {clock(datetime.fromtimestamp(s.at))}" if s.at else ""))
        self._stop_line()
        fresh = news(self.app.ui.get("seen"), s)
        self.news.show_text(f"Since {local(datetime.fromtimestamp(float(self.app.ui['seen'].get('at') or 0), timezone.utc))}: {news_line(fresh)}." if fresh else "", "info")
        self.needs.itemDelegate().lines = 2 if len(needs) <= 4 else 1
        self.needs.show_items([Item(f"{a.kind}:{a.target}:{a.detail[:40]}", a.title, a.detail, tone=a.tone,
                                    say={"bad": "urgent", "warn": "worth a look", "accent": "your decision"}[a.tone], data=a) for a in needs])
        self.needs_head.setText(f"Needs you ({len(needs)})" if needs else "Needs you")
        self.needs.setVisible(bool(needs))
        self._share_height()
        self.b_later.setVisible(bool(needs))
        self.put_off.setText(f"{len(off)} put off. Show {'it' if len(off) == 1 else 'them'} again")
        self.put_off.setAccessibleName(self.put_off.text())
        self.put_off.setVisible(bool(off))
        self.calm.setText("Nothing else needs you now." if off else "Nothing. Every agent is doing what it should.")
        self.calm.setVisible(not needs and bool(s.cards))
        self.agents.show_items([Item(c["name"], c["name"], "" if _plain(c["headline"]) == c["state"] else _plain(c["headline"]),
                                     "restarting" if restarting(s, c["name"]) else state_words(c), "busy" if restarting(s, c["name"]) else STATE_TONE.get(c["tone"], "muted"),
                                     data=c) for c in s.cards])
        if not s.cards:
            if s.at:
                self.first.show_steps(self.app.home, s.claudia.ready)
                self.stack.setCurrentIndex(2)
            else:
                self.empty.say("Looking for your agents…", "Reading the folders beside Claudia's.")
                self.stack.setCurrentIndex(0)
            self._show_guide()
            return
        if self.stack.currentIndex() == 2:                       # the first agent was found
            self.stack.setCurrentIndex(1)
            self._show_guide()
            if self.md.narrow and self.md.open:
                self.md.show_list()
        if not s.card(self.agent):
            worst = next((c for t in ("bad", "warn") for c in s.cards if c["tone"] == t), s.cards[0])
            self.agent = worst["name"]
        self.agents.pick(self.agent, quiet=True)
        self._show_agent(s)

    def _show_agent(self, s: Snapshot) -> None:
        c = s.card(self.agent)
        if not c:
            return
        self.stack.setCurrentIndex(1)
        again = s.restarts.get(c["name"])
        self._read_tail()
        busy = restarting(s, c["name"]) or any(r.open and r.text.lower() == f"!restart {c['name']}".lower() for r in self.app.desk.requests)
        recent = [x for x in s.changes if x.agent == c["name"] and x.kind != "undocumented"][:6]
        sig = (repr({k: v for k, v in c.items() if k != "heartbeat"}), s.claudia.ready, busy, tuple(x.key for x in recent),
               tuple((x.kind, x.start) for x in s.uptime.get(c["name"], [])[1:]), int(s.at // 600), repr(s.care.get(c["name"])), repr(s.habits.get(c["name"])))
        self.shape.set("busy" if busy else STATE_TONE.get(c["tone"], "muted"))
        self.name.setText(c["name"])
        self.again.show_text("" if again is None else f"{again.words} {again.seconds} s so far." if again.state == restarts.WAITING else again.words,
                             "" if again is None else "info" if again.state == restarts.WAITING else "good" if again.state == restarts.BACK else "warn" if again.state == restarts.UNKNOWN else "bad")
        self.again.action.setVisible(again is not None and again.state in restarts.BAD)
        self.state.setText(", ".join(x for x in (c["version"].strip("?"), state_words(c)) if x) + (f", last heartbeat {c['heartbeat']}" if c["heartbeat"] and c["state"] != "elsewhere" else ""))
        if sig == self._drawn:
            return
        self._drawn = sig
        self._show_week([] if c["state"] == "elsewhere" else s.uptime.get(c["name"], []))
        habit = s.habits.get(c["name"])
        self.habit.show_text(habit.words() if habit else "", "warn")
        care = s.care.get(c["name"])
        self.care.show_text(care.words(datetime.now(timezone.utc)) if care else "", "warn" if care and care.worry else "good")
        self._back = care.old if care and care.worry and any(d["agent"] == c["name"] and d.get("old_version") == care.old and d.get("new_version") == care.new for d in s.deploys) else ""
        self.care.action.setVisible(bool(self._back) and s.claudia.ready)
        self.care.action.setText(f"Go back to {self._back}…")
        self.headline.setText(_plain(c["headline"]))
        self.headline.setVisible(bool(c["headline"]))
        self.note.show_text(f"Your note: {c['note']}" if c.get("note") else "", "accent")
        focused = self.focusWidget().accessibleName() if self.focusWidget() and self.buttons.isAncestorOf(self.focusWidget()) else ""
        clear(self.alerts)
        for a in c["alerts"]:
            self.alerts.addWidget(Banner(a, "bad" if c["tone"] == "bad" else "warn"))
        for a in c["flags"]:
            if a not in c["alerts"] and not a.startswith(("SAYS: ", "STOPPED: ")):          # both are said above already
                self.alerts.addWidget(Banner(a, "info"))
        self.facts.show_pairs([(k, in_words(v) if k == "Last error in its log" else v) for k, v in c["rows"]])
        clear(self.button_flow)
        name = c["name"]
        for b in self._agent_buttons(c, s, busy):
            self.button_flow.addWidget(b)
            if focused and b.accessibleName() == focused:
                b.setFocus()
        clear(self.recent)
        for (day, version), of in itertools.groupby(recent, lambda x: (local(x.when, "%b %d"), x.version)):      # one heading for what belongs together
            box = column(None, 2)
            box.addWidget(label(f"{day}{'  ' + version if version else ''}", "label"))
            for x in of:
                box.addWidget(label(x.title))
            self.recent.addLayout(box)
        if not recent:
            self.recent.addWidget(label(f"Nothing recorded for {name} yet.", "muted"))
        else:
            self.recent.addWidget(button("All changes", lambda: self.app.go("history", name), "quiet"), 0, Qt.AlignmentFlag.AlignLeft)

    def _show_week(self, got: list) -> None:
        text = uptime.words(got)
        last = uptime.last_down(got)
        if text and last:
            now = last.end >= got[-1].end
            text += f" {'Down since' if now else 'Last down'} {when(last.start).removeprefix('today, ') if now else when(last.start)}."
        thirty = self.app.ui.get("days") == "month"
        for w in (self.week_head, self.longer, self.week_words):
            w.setVisible(bool(text))
        self.week.setVisible(bool(text) and not thirty)
        self.month.setVisible(bool(text) and thirty and self.month_of == self.agent)
        self.compare.setVisible(bool(text) and thirty)
        self.why.setVisible(bool(text and last))
        self.week_head.setText("Last 30 days" if thirty else "Last 7 days")
        self.longer.setText("7 days" if thirty else "30 days")
        self.longer.setAccessibleName(f"Show the last {self.longer.text()}")
        if text and thirty:
            if self.month_of != self.agent:
                self.week_words.setText("Reading the month…")
            self._read_month()
        elif text:
            self.week.set(got, text)
            self.week_words.setText(text)

    def _longer(self) -> None:
        self.app.keep(days="week" if self.app.ui.get("days") == "month" else "month")
        self._drawn = None
        self._show_agent(self.app.snap)

    def _read_month(self) -> None:
        name = self.agent
        who = [SimpleNamespace(name=name, state=(self.app.snap.card(name) or {}).get("state", ""))]
        self.app.worker.run("one month", lambda: month.of_home(self.app.home, utcnow(), who), lambda m: self._show_month(name, m), lambda _: self.week_words.setText("The month could not be read."))

    def _show_month(self, name: str, m: month.Month) -> None:
        if name != self.agent:                       # another agent was chosen while it was read
            self._show_week(self.app.snap.uptime.get(self.agent, []))
            return
        if self.app.ui.get("days") != "month" or not m.rows:
            return
        if self.month_of != name:
            self.month.choose(-1)
        self.month_of, self._row = name, m.rows[0]
        self.month.set(self._row)
        self.month.show()
        self._month_said()

    def _month_said(self) -> None:
        """The day that was picked, or the whole month."""
        if self._row is None:
            return
        at, text, share = self.month.at, self._row.words(), self._row.share()
        if share is not None and self._row.downs:
            text += f", on for {min(99.9, share):.1f}% of the time it should be"
        if 0 <= at < len(self._row.days):
            d = self._row.days[at]
            text = f"{d.title()}: {d.words()}."
        self.week_words.setText(text[:1].upper() + text[1:] + ("" if text.endswith(".") else "."))

    def _agent_buttons(self, c: dict, s: Snapshot, busy: bool) -> list:
        name, out = c["name"], []
        ready, why = s.claudia.ready, s.claudia.reason
        if c["state"] == "elsewhere":
            out.append(button("Read the note", lambda: self.app.open_path(dict(c["rows"]).get("The note")), tip="What the move left in its folder: how to look at it there, and how to bring it back"))
        elif name != "Claudia":
            b = button("Request a change…", lambda: self.app.request_change(name), "primary")
            if not ready:
                b.setEnabled(False)
                b.setToolTip(why)
            out.append(b)
            if name.lower() not in OWN_APP_ONLY:
                r = button("Restarting…" if busy else "Restart", lambda: self.restart(name))
                r.setEnabled(ready and not busy)
                if not ready:
                    r.setToolTip(why)
                out.append(r)
        out.append(button("Ask about it", lambda: self.app.go("ask", f"How is {name} doing?")))
        out.append(button("Open log", lambda: self.app.go("logs", name)))
        out.append(button("Open folder", lambda: self.app.open_path(c["home"])))
        out.append(button("Help file…", lambda: self.app.help_file(name), tip="Everything known about it on one page, without keys, to give to Claude"))
        if c["can_estop"]:
            b = button("Already stopped" if is_stopped(c) else f"Stop {name}", lambda: self.stop_agents([name]), "danger",
                       f"Sets {name}'s stop switch. Sells nothing. Only {name}'s own app can start trading again.")
            b.setEnabled(not is_stopped(c))
            out.append(b)
        if not c.get("note"):                          # with one, the way to change it stands beside it
            out.append(button("Add a note…", lambda: self.edit_note(name), "quiet", f"What Claudia should keep in mind about {name}"))
        return out

    def _read_tail(self) -> None:
        """What it is doing right now, in its own words. Only where there is room, and only while the page is on screen."""
        c = self.app.snap.card(self.agent)
        if not self.wide or not c or c["state"] == "elsewhere":
            self.tail_head.hide()
            self.tail.hide()
            return
        name = c["name"]
        if self.tail_of != name:                      # never the lines of the one that was shown before
            self.tail_of = name
            self._show_tail(name, [])

        def look() -> list:
            found = find_logs(c)
            return log_tail(found[0], TAIL) if found else []
        self.app.worker.run("tail:" + name, look, lambda lines: self._show_tail(name, lines), lambda _e: self._show_tail(name, []))

    def _show_tail(self, name: str, lines: list) -> None:
        if name != self.agent:
            return
        self.tail.show_lines(lines)
        for w in (self.tail_head, self.tail):
            w.setVisible(bool(lines) and self.wide)

    # ------------------------------------------------------------------ doing
    def edit_note(self, name: str) -> None:
        """What Claudia should keep in mind about this agent. Written straight to its small file, so she need not run for it."""
        have = ownernote.read(self.app.home, name)
        s = Sheet(self, f"Your note about {name}", "What Claudia should keep in mind, in your words. It goes along whenever a model answers about "
                  f"{name}, scores an idea for it or builds a change to it. It is a wish, not a lock: limits and approvals stay as they are.", "Keep in mind")
        box = QPlainTextEdit(have)
        box.setPlaceholderText("For example: leave the shopping list as it is. Nothing new before January.")
        box.setAccessibleName(f"Your note about {name}")
        box.setTabChangesFocus(True)
        box.setMinimumHeight(T.px(110))
        left = label("", "muted")
        box.textChanged.connect(lambda: left.setText(f"{ownernote.MOST - len(box.toPlainText().strip())} characters left" if len(box.toPlainText().strip()) <= ownernote.MOST else
                                                     f"{len(box.toPlainText().strip()) - ownernote.MOST} characters too many"))
        box.textChanged.emit()
        s.body.addWidget(box)
        s.body.addWidget(left)
        if have:
            s.body.addWidget(label("Empty the box to take the note away.", "muted"))

        def write() -> str:
            try:
                ownernote.save(self.app.home, name, box.toPlainText())
            except ValueError as exc:
                return str(exc)
            except OSError as exc:
                return f"It could not be saved: {exc.strerror or exc.__class__.__name__}."
            return ""
        s.check = write
        box.setFocus()
        box.moveCursor(QTextCursor.MoveOperation.End)
        if s.exec() and box.toPlainText().strip() != have:
            self.app.toast(f"Claudia keeps that in mind about {name}." if box.toPlainText().strip() else f"The note about {name} is gone.", "good")
            self.app.refresh()

    def go_back(self) -> None:
        name, old = self.agent, self._back
        if old and confirm(self, f"Go back to {name} {old}?", f"{name} restarts on {old}. The newer version stays on disk, so you can switch it on again.", "Go back"):
            self.app.send(f"!rollback {name} {old}", f"{name} back to {old}")

    def show_outages(self) -> None:
        c = self.app.snap.card(self.agent)
        if not c:
            return
        name, s = c["name"], self.app.snap
        self.app.worker.run("outages:" + name, lambda: outages.look(name, s.uptime, {Path(c[k]) for k in ("home", "code") if c.get(k)}, s.changes),
                            lambda found: self._outages(c, found), lambda e: self.app.toast(f"Could not read the logs: {e}", "bad"))

    def _outages(self, c: dict, found: list) -> None:
        name = c["name"]
        if not found:
            self.app.toast(f"{name} has no outage in the last 7 days.", "good")
            return
        ready = self.app.snap.claudia.ready
        s = Sheet(self, f"{name}: {len(found)} outage{'' if len(found) == 1 else 's'} in 7 days", outages.pattern(found), "Request a fix…" if ready else "Open log", cancel="Close")
        s.setMinimumWidth(T.px(560))
        inner = QWidget()
        lay = column(inner, 12)
        for o in found:
            box = Pane(6, 12)
            box.lay.addWidget(label(f"{local(o.start, '%a %b %d, {time}')}, " + ("still down" if o.going else f"for {uptime.length_words(o.end - o.start)}"), "head"))
            box.lay.addWidget(label(o.cause, select=True))
            if o.lines:
                text = QPlainTextEdit("\n".join(o.lines))
                text.setReadOnly(True)
                text.setFont(T.font(12, mono=True))
                text.setAccessibleName("The log just before")
                text.setTabChangesFocus(True)
                text.setFixedHeight(T.px(170))
                text.hide()
                show = button("Show the log just before", kind="quiet")
                show.clicked.connect(lambda _=False, t=text, b=show: (t.setVisible(t.isHidden()), b.setText("Show the log just before" if t.isHidden() else "Hide the log")))
                box.lay.addWidget(show, 0, Qt.AlignmentFlag.AlignLeft)
                box.lay.addWidget(text)
            lay.addWidget(box)
        lay.addStretch(1)
        area = Scroll(inner)
        area.setMinimumHeight(T.px(min(420, 130 * len(found) + 20)))
        s.body.addWidget(area)
        if s.exec():
            if ready:
                self.app.request_change(name, outages.fix_text(found))
            else:
                self.app.go("logs", name)

    def show_news(self) -> None:
        items = news(self.app.ui.get("seen"), self.app.snap)
        s = Sheet(self, "Since you last looked", news_line(items) + ".", "Got it", cancel="Close")
        rows = RowList("What is new")
        rows.show_items([Item(str(i), n.title, n.detail, tone=n.tone, data=n) for i, n in enumerate(items)])
        rows.setMinimumHeight(min(T.px(380), T.px(56) * max(1, len(items)) + 8))
        went: list = []
        rows.opened.connect(lambda it: (went.append(it.data), s.reject()))
        s.body.addWidget(rows)
        rows.setFocus()
        if s.exec():
            self._got_it()
        elif went:
            self.app.go(went[0].page, went[0].target)

    def _got_it(self) -> None:
        self.app.seen()
        self.show_snapshot(self.app.snap)

    def show_whats_new(self) -> None:
        """A few versions as a list. After a big step up, first what is worth seeing: a long list is no welcome."""
        entries = whatsnew.since(CHANGES, self.counts_from or str(self.app.ui.get("version_seen") or "0.0.0"))
        tour = highlights.since(self.counts_from)
        if len(entries) > MANY and len(tour) > 2:
            s = TourSheet(self, tour, len(entries))
            at = s.chosen(bool(s.exec()))
            if s.wants_all:
                self._every_version(entries)
            self._versions_seen()
            self._tour_goes(s, at)
        else:
            self._every_version(entries)
            self._versions_seen()

    def show_tour(self) -> None:
        """The same from "Go to", at any time."""
        s = TourSheet(self, highlights.since(None))
        at = s.chosen(bool(s.exec()))
        if s.wants_all:
            self._every_version(whatsnew.read(CHANGES))
        self._tour_goes(s, at)

    def _tour_goes(self, s: TourSheet, at: int | None) -> None:
        if at is None:
            return
        if s.gone_to and not s.gone_to.page:
            self.app.shortcuts()
        else:
            self.app.tour.begin(s.seen, at)

    def _every_version(self, entries: list) -> None:
        window = [e for e in entries if e.version == (4, 0, 0)]              # from 3.x: the window itself is the news to start with
        entries = window + [e for e in entries if e not in window]
        many = len(entries) > 3
        order = "the biggest change first, then the newest" if window else "the newest first"
        s = Sheet(self, "What's new", "Nothing yet." if not entries else f"{len(entries)} versions, {order}. Choose one to read more about it." if many else "",
                  "Got it", cancel="")
        body = QWidget()
        lay = column(body, 6 if many else 18, 2)
        for i, e in enumerate(entries):
            lay.addWidget(Fold(e.title, f"{e.version_text}, {e.date}", ["• " + p for p in e.points], open_=not many or i == 0))
        lay.addStretch(1)
        scroll = Scroll(body)
        scroll.setMinimumHeight(min(T.px(460), T.px(90) * max(1, len(entries)) + 40))
        s.body.addWidget(scroll)
        s.exec()

    def _versions_seen(self) -> None:
        self.counts_from = __version__
        self.app.ui["version_seen"] = __version__
        self.app._remember()
        self.updated.hide()

    def _choose(self, name: str) -> None:
        self.agent = name
        self._show_agent(self.app.snap)

    def later(self) -> None:
        from ..aside_view import AsideSheet
        needs = self.app.needs()[0]
        if not needs:
            return
        now = self.needs.current()
        s = AsideSheet(self, needs, now.data if now else None)
        if s.exec() and s.chosen():
            self.app.put_off(s.chosen(), s.until())

    def _need_menu(self, at) -> None:
        i = self.needs.indexAt(at)
        if not i.isValid():
            return
        self._times(i.data(Qt.ItemDataRole.UserRole).data).exec(self.needs.viewport().mapToGlobal(at))

    def _times(self, a) -> QMenu:
        m = QMenu(self)
        m.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        m.addAction("Put off").setEnabled(False)
        m.addSeparator()
        for until, words in later(datetime.now().astimezone()):
            m.addAction(words, lambda u=until: self.app.put_off([a], u))
        return m

    def _open_need(self, it: Item) -> None:
        a = it.data
        if a.kind == "agent":
            self.open_item(a.target)
        elif a.kind == "proposal":
            self.app.go("proposals", a.target)
        elif a.kind == "file":
            self.app.open_path(self.app.home / "proposals" / "queue" if "proposals folder" in a.detail else self.app.home)
        elif a.kind == "claudia":
            self.app.go(*her_page(a))

    def open_item(self, key: str) -> None:
        self.agent = key
        self.agents.pick(key, quiet=True)
        self._show_agent(self.app.snap)
        self.md.show_detail()

    def restart(self, name: str) -> None:
        if confirm(self, f"Restart {name}?", f"{name} stops and starts again on the same version. It answers nothing until it is back, and this page tells you when it is.", "Restart"):
            self.app.send(f"!restart {name}", f"Restart {name}")

    def stop_all(self) -> None:
        names = [c["name"] for c in self.app.snap.cards if c["can_estop"] and not is_stopped(c)]
        if not names:
            if any(c["can_estop"] for c in self.app.snap.cards):
                self.app.toast("Zapp and Meowth are already stopped.", "good")
                return
            names = ["Zapp", "Meowth"]
        self.stop_agents(names)

    def stop_agents(self, names: list[str]) -> None:
        who = " and ".join(names)
        doubt = [c["stop"]["words"] for c in map(self.app.snap.card, names) if c and c.get("stop", {}).get("state") in (emergency.BROKEN, emergency.UNSURE, emergency.AWAY)]
        if not confirm(self, f"Stop {who} now?", f"This sets the stop switch of {who}. New orders stop. Nothing is sold: what they hold stays as it is.\n\n"
                       f"Claudia cannot undo this. You start trading again in {'their own apps' if len(names) > 1 else 'its own app'}." + "".join(f"\n\n{d}" for d in doubt), f"Stop {who}", danger=True):
            return
        self.app.estop(names)


def restarting(s: Snapshot, name: str) -> bool:
    x = s.restarts.get(name)
    return x is not None and x.state == restarts.WAITING


def state_words(c: dict) -> str:
    return f"on {c.get('place') or 'another computer'}" if c["state"] == "elsewhere" else c["state"]


def _plain(headline: str) -> str:
    return str(headline).replace(" | ", ", ")
