"""Builder: plan an agent with the AI models, see what it costs, build it, and look back at what was built."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtWidgets import (QBoxLayout, QCheckBox, QDoubleSpinBox, QFileDialog, QHBoxLayout, QLineEdit, QMenu, QPlainTextEdit, QStackedWidget, QTabBar,
                               QVBoxLayout, QWidget)

from claudia import builds

from ..core import MODE_WORDS, RUN_TONE, RUN_WORDS, Snapshot, local, money
from ..theme import T
from ..widgets import (Banner, Empty, Facts, Flow, Item, MasterDetail, Meter, Pane, RowList, Scroll, Shares, Sheet, Status, Steps, ask_choice, button, clear, column,
                       confirm, label, row, stacked)
from . import Page
from .ask import Bubble
from .start import StartView
from .workshop import WorkshopView

STAGES = ["Contract", "Build", "Review", "Fix", "Verify", "Last look", "Release"]
STAGE_KEYS = ["contract", "build", "review", "remediate", "verify", "final_review", "release"]
STAGE_WORDS = ["Agrees, in plain steps, exactly what will be built before any code is written.",
               "Writes the code for what was agreed.",
               "A second model reads the code for mistakes, without having written it.",
               "Fixes what the review found.",
               "Runs the tests and checks the result against the contract.",
               "One more look by a model that has not seen the code yet, before it is handed over.",
               "Packs the result, ready to switch on."]
RISK = {0: "Only reads and advises", 1: "Changes things that can be undone", 2: "Money, or things that cannot be undone"}
DRAFT_ORDER = ["name", "version", "summary", "purpose", "users", "functions", "capabilities", "requirements", "interface", "side_effect_tier", "credentials", "dependencies",
               "targets", "permissions", "prohibited_actions", "approvals", "data_handling", "failure_handling", "backtest", "conditions_of_use", "exclusions"]


def draft_words(value: Any) -> str:
    if isinstance(value, list):
        return "\n".join("• " + draft_words(v) for v in value)
    if isinstance(value, dict):
        head = next((str(value[k]) for k in ("id", "name", "signature", "command") if value.get(k)), "")
        tail = next((str(value[k]) for k in ("text", "purpose", "behavior", "description") if value.get(k)), "")
        return f"{head}: {tail}" if head and tail else head or tail or ", ".join(f"{k} {v}" for k, v in value.items())
    return str(value)


def estimate_pairs(e: dict) -> list[tuple[str, str]]:
    out = [("Expected", f"{money(e.get('expected'))}, somewhere from {money(e.get('low'))} to {money(e.get('high'))}")]
    if e.get("conversation"):
        out.append(("With the conversation", money(e.get("total_expected"))))
    out.append(("Hard stop", f"{money(e.get('run_budget'))}. The build pauses there and asks you."))
    by: dict[str, float] = {}
    for ln in e.get("lines") or []:
        by[ln["model"]] = by.get(ln["model"], 0.0) + ln["usd"]
    out += [(m, money(v)) for m, v in sorted(by.items(), key=lambda x: -x[1])]
    if e.get("files"):
        out.append(("Based on", f"about {e['files']} files of code"))
    return out


CHAT_PROMPT = re.compile(r"You>\s*$")          # how the planning conversation asks for the owner's next message


def attached_pairs(a: dict) -> list[tuple[str, str]]:
    """One attached folder or file: what it is for, and what of it stays on this computer."""
    n, keys, secret = a.get("files") or 0, a.get("keys") or [], a.get("secret_files") or []
    held = []
    if secret:
        more = f" and {len(secret) - 4} more" if len(secret) > 4 else ""
        held.append(f"Never opened: {', '.join(secret[:4])}{more}")
    if keys:
        total = sum(k[1] for k in keys)
        more = f" and {len(keys) - 4} more files" if len(keys) > 4 else ""
        held.append(f"{total} value{'' if total == 1 else 's'} that looked like a key, blanked in {', '.join(k[0] for k in keys[:4])}{more}")
    use = {"improve": "The agent to improve", "agent": "Another agent, for reference"}.get(str(a.get("role")), "For reference")
    return [(str(a.get("label") or "Files"), f"{use}, {n} file{'' if n == 1 else 's'}"),
            ("Stays on this computer", "\n".join(held) or "Nothing in it looked like a key.")]


class Card(Pane):
    def __init__(self, title: str, tone: str = ""):
        super().__init__(8, 14)
        self.lay.addWidget(label(title, "head", tone))


class SessionView(QWidget):
    """One conversation or build, live. Folders and files dropped on it are attached, like the "Attach a folder" button, once
    the owner has said yes: a drop is easily an accident, and what is attached is sent to the AI models."""

    def __init__(self, page: "BuilderPage"):
        super().__init__()
        self.page, self.app = page, page.app
        self.session = None
        self.seq = 0
        self.setAcceptDrops(True)
        lay = column(self, 10)
        self.shape = Status("busy", 14)
        self.name = label("", "head")
        self.state = label("", "muted")
        self.more = button("New", self._menu)
        self.stop = button("Stop", self._stop, "danger")
        head = row(self.shape, self.name, self.state, self.stop, self.more, gap=10)
        head.setStretch(1, 3)
        head.setStretch(2, 2)
        lay.addLayout(head)
        self.steps = Steps(STAGES, STAGE_WORDS)
        self.cost = Meter("Spent on this build")
        self.build_box = QWidget()
        bl = column(self.build_box, 8)
        bl.addWidget(self.steps)
        bl.addWidget(self.cost)
        lay.addWidget(self.build_box)
        self.mid = QBoxLayout(QBoxLayout.Direction.LeftToRight)
        self.mid.setSpacing(T.px(12))
        talk_pane = Pane(8, 12)
        holder = QWidget()
        self.talk = column(holder, 10, 4)
        self.talk.addStretch(1)
        self.scroll = Scroll(holder)
        self.scroll.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.scroll.setAccessibleName("Conversation with the builder")
        talk_pane.lay.addWidget(self.scroll, 1)
        self.live = label("", "muted")
        talk_pane.lay.addWidget(self.live)
        self.answer = QWidget()
        self.answer_lay = column(self.answer, 8)
        talk_pane.lay.addWidget(self.answer)
        self.side = Pane(8, 14)
        self.side_head = label("Draft", "head")
        self.side.lay.addWidget(self.side_head)
        self.draft = Facts([("Nothing yet", "The plan fills in here while you talk.")])
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setMaximumBlockCount(5000)
        self.log.setFont(T.font(12, mono=True))
        self.log.setAccessibleName("Build log")
        self.side_stack = stacked(Scroll(self.draft), self.log)
        self.side.lay.addWidget(self.side_stack, 1)
        self.mid.addWidget(talk_pane, 3)
        self.mid.addWidget(self.side, 2)
        lay.addLayout(self.mid, 1)
        self.drop_hint = label("Drop a folder or a file to attach it", "head")
        self.drop_hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.drop_hint.setParent(talk_pane)
        self.drop_hint.hide()
        self.talk_pane = talk_pane
        self.typed = ""
        self.first = ""                           # said before the conversation began; sent as soon as it is the owner's turn
        self.to_attach: list[str] = []            # dropped together, attached one after the other

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        wide = event.size().width() >= T.px(820)
        self.side.setVisible(wide or self.side_stack.currentIndex() == 1)
        self.mid.setDirection(QBoxLayout.Direction.LeftToRight if wide else QBoxLayout.Direction.TopToBottom)
        self.drop_hint.setGeometry(self.talk_pane.rect().adjusted(4, 4, -4, -4))

    @staticmethod
    def _dropped(event) -> list[str]:
        return [u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]

    def can_attach(self) -> bool:
        """Only while the planning conversation waits for the owner's next message. Any other question (yes or no before a
        build, a money risk) would take the attachment for its answer."""
        waiting = self.session.pending if self.session is not None else None
        return bool(waiting and waiting["kind"] == "ask" and CHAT_PROMPT.search(waiting["prompt"]))

    def dragEnterEvent(self, event) -> None:  # noqa: N802
        if self._dropped(event) and self.can_attach():
            event.setDropAction(Qt.DropAction.CopyAction)            # never "move": the owner's files stay where they are
            event.accept()
            self.drop_hint.setGeometry(self.talk_pane.rect().adjusted(4, 4, -4, -4))
            self.drop_hint.setStyleSheet(f"background: {T.c['select']}; border: 2px dashed {T.c['accent']}; border-radius: {T.px(8)}px;")
            self.drop_hint.show()
            self.drop_hint.raise_()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self.drop_hint.hide()

    def dropEvent(self, event) -> None:  # noqa: N802
        self.drop_hint.hide()
        paths = self._dropped(event)
        if not paths or not self.can_attach():
            return
        event.setDropAction(Qt.DropAction.CopyAction)
        event.accept()
        QTimer.singleShot(0, lambda: self.attach(paths))         # the drag ends first: Explorer waits for it

    def attach(self, paths: list[str]) -> None:
        names = [Path(p).name or p for p in paths]
        what = names[0] if len(names) == 1 else f"{len(names)} things"
        where = ("This is practice, so nothing is sent anywhere." if self.session and self.session.mock else
                 "Their contents are sent to the AI models that do the work. Files that hold keys are never opened.")
        listed = "" if len(names) == 1 else "\n".join(names[:8]) + (f"\nand {len(names) - 8} more" if len(names) > 8 else "") + "\n\n"
        if not confirm(self, f"Attach {what}?", listed + where, "Attach"):
            return
        if not self.can_attach():
            return self.app.toast("Not attached: the builder is not waiting for you any more.", "warn")
        self.to_attach = list(paths)
        self._attach_next()

    def _attach_next(self) -> None:
        self._send(f"/attach {self.to_attach.pop(0)}", keep=True)

    def _menu(self) -> None:
        m = QMenu(self)
        m.addAction("The builder's first page", self.page.home)
        m.addAction("Plan a new agent…", self.page.plan)
        m.addAction("Improve an agent…", self.page.upgrade)
        m.addSeparator()
        for s in sorted(self.page.manager.sessions.values(), key=lambda s: s.created, reverse=True)[:12]:
            a = m.addAction(f"{s.label}  ({RUN_WORDS.get(s.status, s.status)})", lambda s=s: self.show_session(s))
            a.setCheckable(True)
            a.setChecked(s is self.session)
        m.exec(self.more.mapToGlobal(self.more.rect().bottomLeft()))

    # ------------------------------------------------------------------ following a session
    def show_session(self, s, typed: str = "", first: str = "") -> None:
        self.session, self.seq, self.first = s, 0, first
        clear(self.talk)
        self.talk.addStretch(1)
        self.log.clear()
        self.draft.show_pairs([("Nothing yet", "The plan fills in here while you talk.")])
        self.build_box.hide()
        self.side_stack.setCurrentIndex(0)
        self.side_head.setText("Draft")
        self.side.setVisible(s.kind == "chat" and self.width() >= T.px(820))
        self.in_build, self.cap, self.chatting, self.typed, self.to_attach = False, 0.0, False, typed, []
        clear(self.answer_lay)
        self.name.setText(s.label + (" (practice)" if s.mock else ""))
        self.page.tabs.setCurrentIndex(0)
        self.pump()

    def pump(self) -> None:
        s = self.session
        if s is None:
            return
        for ev in s.events_since(self.seq):
            self.seq = ev["seq"]
            try:
                self._event(ev)
            except Exception as exc:  # noqa: BLE001 - one odd event must not stop the view
                self._line(f"(could not show one step: {exc.__class__.__name__})")
        self.shape.set(RUN_TONE.get(s.status, "busy"))
        self.state.setText(RUN_WORDS.get(s.status, s.status))
        self.stop.setVisible(s.status in ("starting", "running", "waiting"))

    def _event(self, ev: dict) -> None:
        kind = ev["kind"]
        if kind == "start":
            if ev.get("mock"):
                self._line("Practice: no AI model is called and nothing is charged. It always plans the same small example.")
        elif kind == "say":
            self._say(str(ev.get("text") or ""))
        elif kind == "status":
            self.live.setText(ev["text"])
            if self.in_build:
                self.log.appendPlainText("… " + ev["text"])
        elif kind == "advisors":
            self._line(("All three models answer" if ev.get("convened") else "One model answers") + (f": {ev['reason']}" if ev.get("reason") else ""))
        elif kind == "briefing":
            self._bubble("builder", ev.get("text", ""), "What I found in your files")
        elif kind == "attachments":
            self._attached(ev)
        elif kind == "draft":
            d = ev.get("draft") or {}
            keys = sorted(d, key=lambda k: DRAFT_ORDER.index(k) if k in DRAFT_ORDER else 99)
            self.draft.show_pairs([(k.replace("_", " ").capitalize(), RISK.get(d[k], draft_words(d[k])) if k == "side_effect_tier" else draft_words(d[k])) for k in keys if d[k] not in (None, "", [], {})]
                                  or [("Nothing yet", "The plan fills in here while you talk.")])
            if ev.get("ready"):
                self.live.setText("There is enough to write the plan. Finish when you are ready.")
        elif kind == "cost":
            self.side_head.setText(f"Draft, {money(ev.get('conversation_usd', 0))} so far")
        elif kind == "questions":
            c = Card("Before this becomes the plan")
            for i, q in enumerate(ev.get("items") or [], 1):
                c.lay.addWidget(label(f"{i}. {q.get('question', '')}" + (f" ({q['why']})" if q.get("why") else ""), select=True))
            self._add(c)
        elif kind == "spec":
            self._spec(ev)
        elif kind == "estimate":
            c = Card("What this build should cost")
            c.lay.addWidget(Facts(estimate_pairs(ev)))
            for b in ev.get("blocking") or []:
                c.lay.addWidget(Banner(str(b), "warn"))
            self._add(c)
        elif kind == "ask":
            self._ask(ev)
        elif kind == "answered":
            clear(self.answer_lay)
            text = str(ev.get("text") or "")
            if text and not re.match(r"^/(attach|spec|cost|files|council|quick|help)", text):
                self._bubble("owner", text)
            self.live.setText("Working…")
        elif kind == "run":
            self._start_build(ev)
        elif kind == "stage":
            self._start_build(ev)
            done = ev.get("status") == "done"
            i = int(ev.get("index", 0))
            self.steps.set(i + 1 if done else i, "busy")
            self.cost.set("Spent on this build", float(ev.get("cost_so_far") or 0), self.cap or None)
            if not done:
                self.live.setText(f"{STAGES[i]}…")
        elif kind == "escalation":
            self._escalation(ev)
        elif kind == "release":
            self._release(ev)
        elif kind == "backtest":
            self._line("The check passed." if ev.get("ok") else "The check failed. The lines above say where.")
        elif kind == "error":
            c = Card("This stopped with an error", "bad")
            c.lay.addWidget(label(str(ev.get("text") or ""), select=True))
            self._add(c)
            if ev.get("trace"):
                self._show_log()
                self.log.appendPlainText(ev["trace"])
        elif kind == "cancel":
            self._line(str(ev.get("text") or ""))
        elif kind == "end":
            clear(self.answer_lay)
            self.live.setText({"done": "Finished.", "cancelled": "Stopped.", "error": "Ended with an error."}.get(ev.get("status"), ""))
            self.answer_lay.addLayout(row(button("Plan a new agent…", self.page.plan), button("See all builds", lambda: self.page.tabs.setCurrentIndex(2)), None))
            self.page.reload()

    def _show_log(self) -> None:
        self.side_stack.setCurrentIndex(1)
        self.side_head.setText("Log")
        self.side.show()

    def _start_build(self, ev: dict) -> None:
        if ev.get("run_cap"):
            self.cap = float(ev["run_cap"])
        if not self.in_build:
            self.in_build = True
            self.build_box.show()
            self._show_log()
            at = STAGE_KEYS.index(ev["resumed_at"]) if ev.get("resumed_at") in STAGE_KEYS else 0
            self.steps.set(at, "busy")
            self.cost.set("Spent on this build", float(ev.get("spent") or 0), self.cap or None)
            if ev.get("name"):
                self.name.setText(f"Building {ev['name']} {ev.get('version') or ''}" + (" (practice)" if self.session.mock else ""))
            self._line("The build has started. It saves after every step, so it can be picked up again if it stops.")

    def _say(self, text: str) -> None:
        text = text.strip("\n")
        if not text.strip() or re.match(r"^(TRIUMVIRATE - planning conversation|Describe the agent you want|MOCK MODE:|Attached:? |Attached:\n|Skipped secret files|Note: attached file|WHAT I FOUND IN YOUR FILES)", text.lstrip()):
            return
        if text.lstrip().startswith("Triumvirate> "):
            self._bubble("builder", text.lstrip()[len("Triumvirate> "):], "Builder")
        elif self.in_build:
            self.log.appendPlainText(text)
        elif re.search(r"ESTIMATED COST OF THIS BUILD|PROPOSED AGENT:|TOTAL COST OF PRODUCING|COST OF THIS RUN|WEEKLY USAGE BY MODEL", text):
            self.log.appendPlainText(text)              # the same facts are shown as cards
        else:
            self._line(text.strip())

    def _spec(self, ev: dict) -> None:
        sp = ev.get("spec") or {}
        c = Card(f"The plan: {sp.get('name', '')} {sp.get('version', '')}")
        c.lay.addWidget(label(str(sp.get("summary") or ""), select=True))
        reqs = sp.get("requirements") or []
        c.lay.addWidget(Facts([("Risk", RISK.get(sp.get("side_effect_tier"), "")), ("Must do", f"{len(reqs)} things, each checked before release"),
                               ("Keys it needs", ", ".join(x.get("name", "") for x in sp.get("credentials") or [])), ("Improves", str(ev.get("upgrade_of") or "")),
                               ("Saved as", str(ev.get("path") or ""))]))
        every = label("\n".join(f"{r.get('id', '')}  {r.get('text', '')}" for r in reqs), "muted", select=True)
        every.hide()
        show = button("Show every requirement", kind="quiet")
        show.clicked.connect(lambda: (every.setVisible(every.isHidden()), show.setText("Show every requirement" if every.isHidden() else "Hide the requirements")))
        c.lay.addWidget(show, 0, Qt.AlignmentFlag.AlignLeft)
        c.lay.addWidget(every)
        self._add(c)

    def _escalation(self, ev: dict) -> None:
        if ev.get("stage") in STAGE_KEYS:
            self.steps.set(STAGE_KEYS.index(ev["stage"]), "bad")
        c = Card("The build stopped and needs you", "bad")
        c.lay.addWidget(label(str(ev.get("reason") or ""), select=True))
        c.lay.addWidget(Facts([("Suggested next step", str(ev.get("recommendation") or "")), ("What was tried", "\n".join(ev.get("attempts") or [])),
                               ("Spent so far", money(ev.get("spent") or 0))]))
        rid, mock = ev.get("run_id") or self.session.run_id, self.session.mock
        c.lay.addWidget(button("Continue the build…", lambda: self.page.resume(rid, mock), "primary"), 0, Qt.AlignmentFlag.AlignLeft)
        self._add(c)
        self.live.setText("Your decision is needed.")

    def _release(self, ev: dict) -> None:
        self.steps.set(len(STAGES))
        c = Card(f"{ev.get('name', 'The agent')} {ev.get('version', '')} is ready" + (" (practice)" if ev.get("mock") else ""), "good")
        checks = ev.get("checks") or {}
        c.lay.addWidget(Facts([("Folder", str(ev.get("location") or "")), ("User guide", str(ev.get("guide") or "")), ("Checks", str(checks.get("counts") or checks.get("summary") or "")),
                               ("Cost", money(ev.get("total_cost") or 0) + (", pretend money" if ev.get("mock") else "")), ("First start", str(ev.get("startup") or "").strip()),
                               ("Keys", str(ev.get("keys") or "").strip())]))
        b = [button("Open the folder", lambda: self.app.open_path(ev.get("location")), "primary")]
        if ev.get("guide"):
            b.append(button("Open the guide", lambda: self.app.open_path(ev.get("guide"))))
        c.lay.addLayout(row(*b, None))
        self._add(c)
        self.live.setText("Finished.")

    # ------------------------------------------------------------------ drawing lines
    def _add(self, w: QWidget) -> None:
        self.talk.addWidget(w)
        QTimer.singleShot(0, self._to_end)
        QTimer.singleShot(60, self._to_end)

    def _to_end(self) -> None:
        try:
            bar = self.scroll.verticalScrollBar()
            bar.setValue(bar.maximum())
        except RuntimeError:
            pass

    def _attached(self, ev: dict) -> None:
        """What was attached, and what of it never leaves this computer."""
        items = ev.get("items")
        if not items:                          # a conversation saved before 4.7.0 has only the plain text
            return self._line(str(ev.get("listing") or ""))
        c = Card("What you attached")
        for a in items:
            c.lay.addWidget(Facts(attached_pairs(a)))
        sent = ("Practice sends nothing anywhere." if self.session and self.session.mock else
                "The rest is sent to the AI models that do the work.")
        c.lay.addWidget(label(f"{sent} Blanking keys is a safety net, not a promise: a short password, or one with symbols in it, can be missed.", "muted"))
        self._add(c)

    def _line(self, text: str) -> None:
        if text.strip():
            self._add(label(text, "muted", select=True))

    def _bubble(self, who: str, text: str, name: str = "") -> None:
        b = Bubble(who, text, "")
        if name:
            b.who.setText(name)
        holder = QWidget()
        line = QHBoxLayout(holder)
        line.setContentsMargins(0, 0, 0, 0)
        if who == "owner":
            line.addStretch(1)
        line.addWidget(b, 100)
        if who != "owner":
            line.addStretch(1)
        self._add(holder)

    # ------------------------------------------------------------------ answering
    def _ask(self, ev: dict) -> None:
        clear(self.answer_lay)
        raw = str(ev.get("prompt") or "")
        self.chatting = bool(CHAT_PROMPT.search(raw))
        if self.to_attach:
            if self.can_attach():
                return self._attach_next()
            self.to_attach = []
        if self.chatting and self.first:
            text, self.first = self.first, ""
            return self._send(text, keep=True)
        prompt = re.sub(r"\s*\[y/n\]:?\s*$|\n?>\s*$", "", raw).strip()
        if self.chatting:
            self._composer("Describe the agent, or answer the question above", 74)
            tools = QWidget()
            flow = Flow(gap=6)
            tools.setLayout(flow)
            for words, on, tip in (
                ("Attach a folder…", self._attach_folder, "An existing agent to improve, or a folder it should use"), ("Attach a file…", self._attach_file, ""),
                ("Ask all three models next", lambda: self._send("/council", keep=True), "All three answer your next message"),
                ("Quick answer next", lambda: self._send("/quick", keep=True), "One model answers your next message"), ("Leave", self._leave, "Keeps the conversation in its folder")):
                flow.addWidget(button(words, on, "chip", tip))
            flow.addWidget(button("Write the plan", self._finish, "primary", "Ends the conversation and writes the full plan"))
            self.answer_lay.addWidget(tools)
            self.live.setText("Your turn.")
            return
        self.answer_lay.addWidget(label(prompt, "" if len(prompt) < 200 else "", select=True))
        self.live.setText("Waiting for your answer.")
        if ev.get("input") == "confirm":
            yes = button("Yes", lambda: self._send("yes"), "primary")
            self.answer_lay.addLayout(row(yes, button("No", lambda: self._send("no")), None))
            yes.setFocus()
            return
        choices = []
        if "money, messages, both, or none" in prompt:
            choices = ["none", "messages", "money", "both"]
        elif "Type yes to continue" in prompt:
            choices = ["yes"]
        if re.search("skip", prompt, re.I):
            choices.append("skip")
        words = {"yes": "Yes, I have read this", "skip": "Skip, use sensible answers"}
        self._composer("Your answer", 74 if "answers" in prompt else 40)
        if choices:
            self.answer_lay.addLayout(row(*[button(words.get(c, c.capitalize()), lambda c=c: self._send(c)) for c in choices], None))

    def _composer(self, hint: str, height: int) -> None:
        self.box = QPlainTextEdit(self.typed)
        self.box.setPlaceholderText(hint)
        self.box.setAccessibleName("Your answer to the builder")
        self.box.setFixedHeight(T.px(height))
        self.box.setTabChangesFocus(True)
        self.box.textChanged.connect(lambda: setattr(self, "typed", self.box.toPlainText()))
        self.box.installEventFilter(self)
        self.box.viewport().installEventFilter(self)
        self.answer_lay.addLayout(row(self.box, button("Send", lambda: self._send(self.box.toPlainText()), "primary", "Enter sends, Shift+Enter starts a new line")))
        self.box.setFocus()

    def eventFilter(self, obj, event) -> bool:  # noqa: N802
        if event.type() == QEvent.Type.DragEnter and event.mimeData().hasUrls():
            event.ignore()                        # a file goes to the conversation, not as an address into the text
            return True
        if event.type() == QEvent.Type.KeyPress and event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and not event.modifiers() & Qt.KeyboardModifier.ShiftModifier:
            self._send(self.box.toPlainText())
            return True
        return super().eventFilter(obj, event)

    def _send(self, text: str, keep: bool = False) -> None:
        """keep: what the owner was typing comes back with the next question."""
        text = (text or "").strip()
        if text and self.session is not None and self.session.answer(text):
            if not keep:
                self.typed = ""
            clear(self.answer_lay)
            self.live.setText("Working…")

    def _attach_folder(self) -> None:
        p = QFileDialog.getExistingDirectory(self, "Attach a folder", str(self.app.root))
        if p:
            self._send(f"/attach {p}", keep=True)

    def _attach_file(self) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Attach a file", str(self.app.root))
        if p:
            self._send(f"/attach {p}", keep=True)

    def _finish(self) -> None:
        if confirm(self, "Write the plan now?", "The conversation ends and the full plan is written. You see the cost before anything is built.", "Write the plan"):
            self._send("/done")

    def _leave(self) -> None:
        if confirm(self, "Leave without building?", "The conversation so far is kept in its folder.", "Leave"):
            self._send("/quit")

    def _stop(self) -> None:
        if self.session and confirm(self, "Stop this?", "It stops after the step it is on. A build keeps what it has and can be continued later.", "Stop", danger=True):
            self.session.cancel()


class BuilderPage(Page):
    key, title, icon = "builder", "Builder", "builder"

    def build(self) -> None:
        self.manager = None
        self.service = None
        self.trouble = ""
        self.sub.setText("Plan an agent in a conversation, see the price, then let the models build and test it.")
        self.practice = QCheckBox("Practice")
        self.practice.setToolTip("No AI model is called and nothing is charged")
        self.b_up = button("Improve an agent…", self.upgrade)
        self.b_plan = button("Plan a new agent…", self.plan, "primary")
        for w in (self.practice, self.b_up, self.b_plan):
            self.head.addWidget(w, 0, Qt.AlignmentFlag.AlignTop)
        self.tabs = QTabBar()
        self.tabs.setDrawBase(False)
        self.tabs.setExpanding(False)
        self.tabs.setAccessibleName("Parts of the builder")
        for t in ("Now", "Plans", "Builds", "Lessons", "Workshop"):
            self.tabs.addTab(t)
        self.lay.addWidget(self.tabs)
        self.bad = Banner("", "bad", "Open the settings file", lambda: self.app.open_path(self.app.builder_config))
        self.lay.addWidget(self.bad)
        self.stack = QStackedWidget()
        self.lay.addWidget(self.stack, 1)
        self.view = SessionView(self)
        self.idle = StartView(self)
        self.practice.toggled.connect(lambda _: (self.idle._ready(), self.reload()))
        self.now = stacked(self.idle, self.view)
        self.stack.addWidget(self.now)
        self.stack.addWidget(self._plans())
        self.stack.addWidget(self._builds())
        self.stack.addWidget(self._lessons())
        self.shop = WorkshopView(self)
        self.stack.addWidget(self.shop)
        self.tabs.currentChanged.connect(self._tab)
        self._head()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._pump)
        self._connect()

    def _connect(self) -> None:
        try:
            from triumvirate.config import load_config
            from triumvirate.service import BuilderService
            from triumvirate.sessions import SessionManager
            cfg = load_config(self.app.builder_config)
            self.manager = SessionManager(cfg, self.app.builder_config, force_mock=self.app.mock or self.app.demo)
            self.service = BuilderService(cfg, self.app.builder_config, self.manager)
            self.trouble = ""
        except Exception as exc:  # noqa: BLE001 - the rest of the window works without the builder
            self.trouble = f"The builder's settings do not load: {exc}"
        self.bad.show_text(self.trouble, "bad")
        for w in (self.b_plan, self.b_up):
            w.setEnabled(not self.trouble)
        if self.manager and self.manager.force_mock:
            self.practice.setChecked(True)
            self.practice.setEnabled(False)
            self.practice.setToolTip("This window was opened for practice, so nothing can be charged")

    # ------------------------------------------------------------------ plans
    def _plans(self) -> QWidget:
        self.plan_list = RowList("Saved plans")
        self.plan_list.chosen.connect(lambda it: self._plan(it))
        self.plan_list.opened.connect(lambda it: (self._plan(it), self.plan_md.show_detail()))
        self.plan_none = Empty("No saved plans", "A plan is saved at the end of every conversation.", icon="proposals")
        self.plan_left = stacked(self.plan_list, self.plan_none)
        left = Pane(8, 12)
        left.lay.addWidget(self.plan_left)
        body = QWidget()
        lay = column(body, 12, 4)
        self.plan_name = label("", "big")
        self.plan_text = label("", select=True)
        self.plan_facts = Facts()
        self.plan_cost = Facts()
        self.plan_note = Banner("", "warn")
        for w in (self.plan_name, self.plan_text, self.plan_facts):
            lay.addWidget(w)
        lay.addWidget(label("What it should cost", "head"))
        lay.addWidget(self.plan_note)
        lay.addWidget(self.plan_cost)
        lay.addLayout(row(button("Build it…", self.build_plan, "primary"), button("Open the file", lambda: self._plan_item and self.app.open_path(self._plan_item.key)), None))
        lay.addStretch(1)
        self._plan_item: Item | None = None
        right = Pane(0, 18)
        self.plan_stack = stacked(Empty("Choose a plan", "Its cost and what it must do are shown here.", icon="proposals"), Scroll(body))
        right.lay.addWidget(self.plan_stack)
        self.plan_md = MasterDetail(left, right, "All plans", (2, 3))
        return self.plan_md

    def _plan(self, it: Item) -> None:
        self._plan_item = it
        self.plan_stack.setCurrentIndex(1)
        d = it.data
        self.plan_name.setText(it.title)
        self.plan_text.setText(d["summary"])
        self.plan_facts.show_pairs([("Risk", RISK.get(d["tier"], "")), ("Must do", f"{d['requirements']} things"), ("Attached", "\n".join(map(str, d.get("attachments") or []))), ("File", d["file"])])
        self.plan_cost.show_pairs([("Expected", "Working it out…")])
        self.plan_note.show_text("")

        def done(e):
            if self._plan_item and self._plan_item.key == it.key:
                self.plan_cost.show_pairs([("Models", MODE_WORDS.get(e.get("provider_mode"), ""))] + estimate_pairs(e))
                self.plan_note.show_text("\n".join(map(str, e.get("blocking") or [])), "warn")

        def failed(exc):
            if self._plan_item and self._plan_item.key == it.key:
                self.plan_cost.show_pairs([("Expected", "Not known")])
                self.plan_note.show_text(str(exc), "bad")
        self.app.worker.run("estimate:" + it.key, lambda: self.service.estimate(it.key), done, failed)

    def build_plan(self) -> None:
        if not self._plan_item:
            return
        pilot = self._plan_item.data.get("pilot")
        s = Sheet(self, f"Build {self._plan_item.title}?", "You see the price once more and confirm it before anything is spent." if not self.practice.isChecked() else
                  "Practice: the models are simulated and nothing is charged.", "Start")
        cap = QDoubleSpinBox()
        cap.setPrefix("$ ")
        cap.setRange(0, 1000)
        cap.setSpecialValueText("Usual limit")
        cap.setValue(4 if pilot else 0)
        cap.setAccessibleName("Stop at")
        s.body.addWidget(label("Stop and ask me when it has cost", "label"))
        s.body.addWidget(cap)
        if s.exec():
            self.follow(self.manager.start_build(spec_path=self._plan_item.key, cap=cap.value() or None, mock=self.practice.isChecked()))

    # ------------------------------------------------------------------ builds
    def _builds(self) -> QWidget:
        self.hide_practice = QCheckBox("Hide practice builds")
        self.hide_practice.toggled.connect(lambda _: self._list_runs())
        self.find_run = QLineEdit()
        self.find_run.setPlaceholderText("Search builds")
        self.find_run.setAccessibleName("Search builds")
        self.find_run.textChanged.connect(lambda _: self._list_runs())
        self.run_list = RowList("Builds")
        self.run_list.chosen.connect(lambda it: self._run(it.key))
        self.run_list.opened.connect(lambda it: (self._run(it.key), self.run_md.show_detail()))
        self.run_none = Empty("No builds yet", "Finished and stopped builds are kept here with everything they wrote.", icon="builder")
        self.run_left = stacked(self.run_list, self.run_none)
        left = Pane(8, 12)
        line = row(self.find_run, self.hide_practice)
        line.setStretch(0, 1)
        left.lay.addLayout(line)
        left.lay.addWidget(self.run_left, 1)
        body = QWidget()
        lay = column(body, 12, 4)
        self.run_shape = Status("muted", 14)
        self.run_state = label("", "label")
        self.run_name = label("", "big")
        r = row(self.run_shape, self.run_state)
        r.setStretch(1, 1)
        lay.addLayout(r)
        lay.addWidget(self.run_name)
        self.run_steps = Steps(STAGES, STAGE_WORDS)
        self.run_cost = Meter("Spent")
        lay.addWidget(self.run_steps)
        lay.addWidget(self.run_cost)
        self.run_note = Banner("", "bad")
        lay.addWidget(self.run_note)
        self.run_go = button("Continue the build…", lambda: self.resume(self.run_id, self._run_mock), "primary")
        self.run_open = button("Open the new version", lambda: self.app.open_path(self._run_release))
        self.run_dir = button("Open the build folder", lambda: self.app.open_path(self._run_folder))
        lay.addLayout(row(self.run_go, self.run_open, self.run_dir, None))
        self.run_course_head = label("Step by step", "head")
        self.run_course = Shares("Step by step", lined=True)
        self.run_found = label("", "muted", select=True)
        for x in (self.run_course_head, self.run_course, self.run_found):
            lay.addWidget(x)
        self.run_facts = Facts()
        lay.addWidget(self.run_facts)
        lay.addWidget(label("What it wrote", "head"))
        docs = QWidget()
        self.run_docs = Flow(gap=6)
        docs.setLayout(self.run_docs)
        lay.addWidget(docs)
        self.doc_text = QPlainTextEdit()
        self.doc_text.setReadOnly(True)
        self.doc_text.setAccessibleName("Document")
        self.doc_text.setMinimumHeight(T.px(280))
        self.doc_text.hide()
        lay.addWidget(self.doc_text)
        lay.addStretch(1)
        self.run_id, self._run_mock, self._run_release, self._run_folder = "", False, "", ""
        right = Pane(0, 18)
        self.run_stack = stacked(Empty("Choose a build", "Its steps, cost and documents are shown here.", icon="builder"), Scroll(body))
        right.lay.addWidget(self.run_stack)
        self.run_md = MasterDetail(left, right, "All builds", (2, 3))
        self._runs: list[dict] = []
        return self.run_md

    def _list_runs(self) -> None:
        q = self.find_run.text().strip().lower()
        rows = [Item(r["run_id"], f"{r['name'] or r['run_id']} {r['version']}".strip(), (r.get("escalation") or {}).get("reason") or RUN_WORDS.get(r["status"], r["status"]) + (", practice" if r["mock"] else ""),
                     money(r["cost"]), RUN_TONE.get(r["status"], "muted"), data=r)
                for r in self._runs if not (self.hide_practice.isChecked() and r["mock"]) and (not q or q in f"{r['run_id']} {r['name']} {r['status']}".lower())]
        self.run_list.show_items(rows, select_first=True)
        self.run_left.setCurrentIndex(0 if rows else 1)
        self.run_none.say("No match" if self._runs else "No builds yet", "Try a shorter word." if self._runs else "Finished and stopped builds are kept here with everything they wrote.")

    def _run(self, rid: str) -> None:
        self.run_id = rid

        def done(r):
            if self.run_id != rid:
                return
            st = r["state"]
            spec, esc = st.get("spec") or {}, st.get("escalation") or {}
            status = st.get("status", "")
            self.run_stack.setCurrentIndex(1)
            self.run_shape.set(RUN_TONE.get(status, "muted"))
            self.run_state.setText(f"{RUN_WORDS.get(status, status)}, started {local(st.get('created'), '%b %d, {time}')}" + (", practice" if st.get("mock") else ""))
            self.run_name.setText(f"{spec.get('name') or rid} {spec.get('version') or ''}".strip())
            self.run_steps.set(r["stage_index"], RUN_TONE.get(status, "accent"))
            self.run_cost.set("Spent", r["cost"], st.get("run_cap") or None)
            stopped = status == "escalated"
            self.run_note.show_text("\n\n".join(x for x in (str(esc.get("reason") or ""), str(esc.get("recommendation") or "")) if x) if stopped else "", "bad")
            self.run_go.setVisible(status in ("escalated", "interrupted", "running"))
            self._run_mock = bool(st.get("mock"))
            self._run_release = st.get("release_dir") or ""
            self.run_open.setVisible(bool(self._run_release))
            self._run_folder = str(self.service._cfg().runs_dir / rid)
            est = st.get("estimate") or {}
            self.run_facts.show_pairs([("Estimated", f"{money(est.get('expected'))}, from {money(est.get('low'))} to {money(est.get('high'))}" if est.get("expected") else ""),
                                       ("Improves", str(st.get("base_source") or "")), ("Model calls", str(r["calls"] or "")),
                                       ("Per model", ", ".join(f"{k} {money(v)}" for k, v in r["by_model"].items())), ("Number", rid)])
            steps = builds.course(st, r["by_stage"])
            self.run_course.set([(name, usd) for name, usd, _ in steps], [said for _, _, said in steps])
            self.run_course_head.setVisible(bool(steps))
            self.run_course.setVisible(bool(steps))
            self.run_found.setText(builds.outcome(st))
            self.run_found.setVisible(bool(self.run_found.text()))
            clear(self.run_docs)
            for name in r["docs"]:
                words = re.sub(r"[_-]+", " ", Path(name).stem).capitalize()
                self.run_docs.addWidget(button(words, lambda n=name: self._doc(rid, n), "chip", name))
            self.doc_text.hide()
        self.app.worker.run("run:" + rid, lambda: self.service.run(rid), done, lambda e: self.app.toast(f"Could not read that build: {e}", "bad"))

    def _doc(self, rid: str, name: str) -> None:
        def done(d):
            from claudia.safety import redact
            self.doc_text.setPlainText(redact(d["text"]) + ("\n\n(cut here; the file is longer)" if d["truncated"] else ""))
            self.doc_text.show()
            self.doc_text.setFocus()
        self.app.worker.run(f"doc:{rid}/{name}", lambda: self.service.run_doc(rid, name), done, lambda e: self.app.toast(str(e), "bad"))

    def resume(self, rid: str, mock: bool = False) -> None:
        if not rid or not self.manager:
            return
        s = Sheet(self, "Continue this build?", "It carries on where it stopped." + (" Practice: nothing is charged." if mock else ""), "Continue")
        note = QPlainTextEdit()
        note.setPlaceholderText("Anything the models should know, for example: the day ends at midnight Pacific time")
        note.setAccessibleName("A note for the models")
        note.setTabChangesFocus(True)
        note.setFixedHeight(T.px(90))
        cap = QDoubleSpinBox()
        cap.setPrefix("$ ")
        cap.setRange(0, 1000)
        cap.setSpecialValueText("Same limit as before")
        cap.setAccessibleName("New limit for the whole build")
        s.body.addWidget(label("A note for the models (optional)", "label"))
        s.body.addWidget(note)
        s.body.addWidget(label("New limit for the whole build", "label"))
        s.body.addWidget(cap)
        note.setFocus()
        if s.exec():
            self.follow(self.manager.start_resume(run_id=rid, note=note.toPlainText().strip(), cap=cap.value() or None, mock=mock))

    # ------------------------------------------------------------------ lessons
    def _lessons(self) -> QWidget:
        inner = QWidget()
        self.lesson_flow = QVBoxLayout(inner)
        self.lesson_flow.setContentsMargins(0, 0, 0, 0)
        self.lesson_flow.setSpacing(T.px(14))
        self.lesson_flow.addStretch(1)
        return Scroll(inner)

    def _show_lessons(self, d: dict) -> None:
        clear(self.lesson_flow)
        a = Pane(10, 18)
        a.lay.addWidget(label("What the builder has learned", "head"))
        a.lay.addWidget(label("Short rules taken from mistakes in earlier builds. Every new build gets them.", "muted"))
        for x in d["lessons"]:
            n = x["count"] if isinstance(x.get("count"), int) else 1
            a.lay.addWidget(label(f"{x.get('lesson') or x.get('text') or ''}" + (f"  (seen {n} times)" if n > 1 else ""), select=True))
        if not d["lessons"]:
            a.lay.addWidget(label("Nothing yet. The first real build that needed a fix adds the first one.", "muted"))
        b = Pane(10, 18)
        b.lay.addWidget(label("How well the models did", "head"))
        rows = []
        for role, models in (d["routing"] or {}).items():
            for m, s in models.items():
                rows.append((f"{role.replace('_', ' ')}, {m}", f"{s.get('successes', 0)} of {s.get('runs', 0)} builds released" + (f", {money(s['cost'])}" if isinstance(s.get("cost"), (int, float)) else "")))
        b.lay.addWidget(Facts(rows or [("Records", "No finished builds counted yet")]))
        for t in d["suggestions"]:
            b.lay.addWidget(label(str(t), "muted", select=True))
        b.lay.addWidget(Facts([("Estimates", str(d["calibration_summary"]))]))
        c = Pane(10, 18)
        c.lay.addWidget(label("Changes the builder made to itself", "head"))
        on = (d["overrides"] or {}).get("active") or []
        c.lay.addWidget(Facts([("In use", ", ".join(map(str, on)) or "None"), ("Candidates", ", ".join(map(str, d["candidates"])) or "None"),
                               ("How they are tried", f"python -m triumvirate improve auto builds the practice agents twice and compares. It costs up to {money(d['improve_cap'])}, so it is never started from here.")]))
        if on:
            c.lay.addWidget(button("Undo the last one…", self._undo_improve), 0, Qt.AlignmentFlag.AlignLeft)
        for p in (a, b, c):
            self.lesson_flow.addWidget(p)
        self.lesson_flow.addStretch(1)

    def _undo_improve(self) -> None:
        if confirm(self, "Undo the last change?", "The builder goes back to the setting it had before.", "Undo"):
            self.follow(self.manager.start_improve_rollback())

    # ------------------------------------------------------------------ starting
    def plan(self, attach: list[str] | None = None, first: str = "") -> None:
        if not self.manager:
            return
        practice = self.practice.isChecked()
        s = Sheet(self, "Improve an agent" if attach else "Plan a new agent", ("Practice: no AI model is called and nothing is charged." if practice else
                  "Talking to the models costs a few cents. A build starts only after you have seen its price and said yes.")
                  + (f"\n\nIt becomes a new version beside the old one: {attach[0]}" if attach else ""), "Start talking")
        note = QLineEdit()
        note.setPlaceholderText("Optional: what the attached files are")
        note.setAccessibleName("What the attached files are")
        if attach:
            s.body.addWidget(note)
        if s.exec():
            self.follow(self.manager.start_chat(mock=practice, attach=attach or [], note=note.text().strip()), first)

    def upgrade(self) -> None:
        cards = [c for c in self.app.snap.cards if c.get("code")]
        folder = ask_choice(self, "Improve an agent", "Which one? The result is a new version beside it. Nothing that runs is changed.",
                            [(c["code"], f"{c['name']} {c['version']}") for c in cards] + [("", "Another folder…")], ok="Next")
        if folder is None:
            return
        folder = folder or QFileDialog.getExistingDirectory(self, "Choose the agent's folder", str(self.app.root))
        if folder:
            self.plan([folder])

    def talk(self, attach: list[str], text: str) -> None:
        """A conversation that opens with what the owner has already written."""
        if self.manager:
            self.follow(self.manager.start_chat(mock=self.practice.isChecked(), attach=attach, note=""), say=text)

    def ask(self) -> None:
        """The first page with the cursor in its question."""
        self.tabs.setCurrentIndex(0)
        self.home()
        self.idle.text.setFocus()

    def home(self) -> None:
        """The first page again. What is running goes on, and is one click away there."""
        self.now.setCurrentIndex(0)
        self._head()
        self.reload()

    def follow(self, session, first: str = "", say: str = "") -> None:
        self.now.setCurrentIndex(1)
        self._head()
        self.view.show_session(session, first, say)
        self.timer.start(200)
        self.app.update_counts()

    def busy(self) -> list:
        return self.manager.active() if self.manager else []

    def _pump(self) -> None:
        self.view.pump()
        if not self.busy():
            self.view.pump()
            self.timer.stop()
        self.app.update_counts()

    # ------------------------------------------------------------------ page
    def _head(self) -> None:
        """While nothing is being built the page itself asks what to build, so the two buttons would only say it again."""
        asks = self.stack.currentIndex() == 0 and self.now.currentIndex() == 0
        self.b_plan.setVisible(not asks)
        self.b_up.setVisible(not asks and self.width() >= T.px(700))          # it is also in the menu of the first page, and the list of agents there

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._head()

    def _tab(self, i: int) -> None:
        self.stack.setCurrentIndex(i)
        self._head()
        self.reload()

    def reload(self) -> None:
        if self.stack.currentIndex() == 4:                  # only reads folders, so it works without the builder's settings
            self.shop.reload()
            return
        if not self.service:
            return
        if self.stack.currentIndex() == 0:
            if self.now.currentIndex() == 0:
                self.app.worker.run("lying", lambda: (self.service.runs()["runs"], self.service.specs()["specs"]), lambda d: self.idle.show_work(*d),
                                    lambda e: self.app.toast(str(e), "bad"))
        elif self.stack.currentIndex() == 1:
            def plans(d):
                rows = [Item(x["path"], f"{x['name']} {x['version']}", x["summary"], "example" if ex else "", data=x) for ex, xs in ((False, d["specs"]), (True, d["benchmarks"])) for x in xs]
                self.plan_list.show_items(rows, select_first=True)
                self.plan_left.setCurrentIndex(0 if rows else 1)
            self.app.worker.run("plans", self.service.specs, plans, lambda e: self.app.toast(str(e), "bad"))
        elif self.stack.currentIndex() == 2:
            def runs(d):
                self._runs = d["runs"]
                self._list_runs()
            self.app.worker.run("runs", self.service.runs, runs, lambda e: self.app.toast(str(e), "bad"))
        elif self.stack.currentIndex() == 3:
            self.app.worker.run("lessons", self.service.learn, self._show_lessons, lambda e: self.app.toast(str(e), "bad"))

    def opened(self) -> None:
        self.reload()

    def show_snapshot(self, s: Snapshot) -> None:
        self.idle.show_snapshot(s)
        if self.stack.currentIndex() in (0, 4):
            self.reload()

    def open_plan(self, path: str) -> None:
        self.tabs.setCurrentIndex(1)
        self.reload()
        QTimer.singleShot(250, lambda: self.plan_list.pick(path) and self.plan_md.show_detail())

    def open_item(self, key: str) -> None:
        if key.startswith("workshop"):
            self.shop.name = key.partition(":")[2] or self.shop.name
            self.tabs.setCurrentIndex(4)
            return
        self.tabs.setCurrentIndex(2)
        self.reload()
        QTimer.singleShot(250, lambda: (self.run_list.pick(key), self._run(key), self.run_md.show_detail()))

    def find(self) -> None:
        if self.stack.currentIndex() == 0 and self.now.currentIndex() == 0:
            self.idle.text.setFocus()
        elif self.stack.currentIndex() == 2:
            self.find_run.setFocus()

    def leave_ok(self) -> bool:
        live = self.busy()
        if not live:
            return True
        if confirm(self, "Something is still running", f"{live[0].label} stops when the window closes. A build keeps what it has and can be continued later.", "Close anyway", danger=True):
            for s in live:
                s.cancel()
            return True
        return False
