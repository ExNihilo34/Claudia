"""Sessions: a planning conversation, a build, a resume or a check running on a background thread, talking
to the Claudia app through the same `say / ask / confirm / status / data` interface the console uses.
(4.0.0: moved here from triumvirate.webui; the browser page it used to serve is now a native window.)

Every message, question, stage change, estimate, escalation and release becomes one event in an ordered
per-session log. `ask` blocks the session's thread until the window gives an answer (exactly like a
console waiting for the owner to type), so the engine needs no knowledge of the front end.
"""

from __future__ import annotations

import argparse
import itertools
import queue
import threading
import traceback
from datetime import datetime
from pathlib import Path

from triumvirate.config import Config, load_config
from triumvirate.ui import ConsoleUI, UserStop

MAX_EVENTS = 5000


class SessionUI(ConsoleUI):
    """UI adapter: text and structured facts go out as events; answers come back from the window."""

    def __init__(self, session: "Session"):
        self.session = session

    def say(self, text: str = "") -> None:
        self.session.emit("say", {"text": text})
        self._check_cancel()

    def status(self, text: str) -> None:
        self.session.emit("status", {"text": text})
        self._check_cancel()

    def _check_cancel(self) -> None:
        """Cooperative cancellation: a cancelled session stops at its next line of output (an in-flight model
        call finishes first and is cached, so nothing paid for is lost on resume)."""
        if self.session.cancelled:
            raise SessionCancelled()

    def data(self, kind: str, payload: dict | None = None) -> None:
        self.session.emit(kind, dict(payload or {}))

    def ask(self, prompt: str = "> ") -> str:
        return self.session.request_input(prompt, kind="ask")

    def confirm(self, prompt: str) -> bool:
        while True:
            ans = self.session.request_input(prompt, kind="confirm").strip().lower()
            if ans in {"y", "yes", "true"}:
                return True
            if ans in {"n", "no", "false", "/quit"}:
                return False
            self.say("Please answer yes or no.")


class SessionCancelled(UserStop):
    pass


class Session:
    _ids = itertools.count(1)

    def __init__(self, kind: str, *, label: str = "", mock: bool = False):
        self.id = f"s{next(Session._ids)}-{datetime.now():%H%M%S}"
        self.kind = kind                       # chat | build | resume | doctor | backtest
        self.label = label
        self.mock = mock
        self.created = datetime.now().isoformat(timespec="seconds")
        self.status = "starting"               # starting | running | waiting | done | error | cancelled
        self.exit_code: int | None = None
        self.error = ""
        self.run_id = ""
        self.events: list[dict] = []
        self._seq = 0
        self.pending: dict | None = None
        self._answers: queue.Queue[str] = queue.Queue()
        self._cond = threading.Condition()
        self._cancelled = False
        self._ask_ids = itertools.count(1)
        self.thread: threading.Thread | None = None

    # ------------------------------------------------------------------ events
    def emit(self, kind: str, payload: dict) -> dict:
        with self._cond:
            self._seq += 1
            seq = self._seq
            ev = {**payload, "seq": seq, "ts": datetime.now().isoformat(timespec="seconds"), "kind": kind}
            if kind == "run" and payload.get("run_id"):
                self.run_id = str(payload["run_id"])
            if kind in {"stage", "escalation", "release"} and payload.get("run_id") and not self.run_id:
                self.run_id = str(payload["run_id"])
            self.events.append(ev)
            if len(self.events) > MAX_EVENTS:
                # keep the first event (what this session is) and the newest ones
                self.events = self.events[:1] + self.events[-(MAX_EVENTS - 1):]
            self._cond.notify_all()
            return ev

    def events_since(self, seq: int) -> list[dict]:
        with self._cond:
            return [e for e in self.events if e["seq"] > seq]

    def wait_for_events(self, seq: int, timeout: float = 25.0) -> list[dict]:
        with self._cond:
            if not any(e["seq"] > seq for e in self.events):
                self._cond.wait(timeout=timeout)
            return [e for e in self.events if e["seq"] > seq]

    # ------------------------------------------------------------------ questions and answers
    def request_input(self, prompt: str, *, kind: str) -> str:
        if self._cancelled:
            raise SessionCancelled()
        with self._cond:
            ask_id = next(self._ask_ids)
            self.pending = {"id": ask_id, "kind": kind, "prompt": prompt}
            self.status = "waiting"
        self.emit("ask", {"id": ask_id, "input": kind, "prompt": prompt})
        answer = self._answers.get()      # blocks the session thread, like input() on a console
        with self._cond:
            self.pending = None
            if not self._cancelled:
                self.status = "running"
        self.emit("answered", {"id": ask_id, "text": answer if kind == "ask" else answer.strip().lower()})
        if self._cancelled:
            raise SessionCancelled()
        return answer

    def answer(self, text: str) -> bool:
        """One answer per question. 4.0.0: a second click before the session woke up used to answer the NEXT question."""
        with self._cond:
            if self.pending is None:
                return False
            self.pending = None
            self.status = "running"
            self._answers.put(text)
        return True

    def cancel(self) -> None:
        with self._cond:
            self._cancelled = True
            had_pending, self.pending = self.pending is not None, None
        if had_pending:
            self._answers.put("/quit")
        self.emit("cancel", {"text": "Cancel requested. A build keeps its saved progress and can be resumed."})

    @property
    def cancelled(self) -> bool:
        return self._cancelled

    # ------------------------------------------------------------------ running
    def start(self, target) -> None:
        def run():
            self.status = "running"
            self.emit("start", {"session_kind": self.kind, "label": self.label, "mock": self.mock})
            try:
                code = target(SessionUI(self))
                self.exit_code = int(code or 0)
                self.status = "cancelled" if self._cancelled else "done"
            except SessionCancelled:
                self.exit_code = 130
                self.status = "cancelled"
            except Exception as exc:  # noqa: BLE001 - the window must learn about any failure
                self.exit_code = 1
                self.status = "error"
                self.error = f"{type(exc).__name__}: {exc}"
                self.emit("error", {"text": self.error, "trace": traceback.format_exc()[-4000:]})
            finally:
                with self._cond:
                    self.pending = None
                self.emit("end", {"status": self.status, "exit_code": self.exit_code, "run_id": self.run_id})

        self.thread = threading.Thread(target=run, name=f"triumvirate-{self.id}", daemon=True)
        self.thread.start()

    def snapshot(self) -> dict:
        with self._cond:
            return {"id": self.id, "kind": self.kind, "label": self.label, "mock": self.mock, "created": self.created,
                    "status": self.status, "exit_code": self.exit_code, "error": self.error, "run_id": self.run_id,
                    "pending": dict(self.pending) if self.pending else None, "events": len(self.events)}


def _args(**kw) -> argparse.Namespace:
    base = {"mock": False, "config": None, "attach": [], "note": "", "yes": False, "cap": None, "run_id": "",
            "ping": False, "spec": None, "agent_dir": None}
    base.update(kw)
    return argparse.Namespace(**base)


class SessionManager:
    """Starts and tracks sessions. One manager per open window."""

    def __init__(self, cfg: Config, config_path: Path | None, *, force_mock: bool = False):
        self.cfg = cfg
        self.config_path = Path(config_path) if config_path else None
        self.force_mock = force_mock      # started with --mock: every session is a simulation, whatever the window asks
        self.sessions: dict[str, Session] = {}
        self._lock = threading.Lock()

    def _mock(self, requested: bool) -> bool:
        return True if self.force_mock else bool(requested)

    def _fresh_cfg(self) -> Config:
        """Settings are re-read for every new session so an edit to triumvirate.toml takes effect without a restart."""
        return load_config(self.config_path)

    def _register(self, s: Session) -> Session:
        with self._lock:
            self.sessions[s.id] = s
        return s

    def get(self, sid: str) -> Session | None:
        with self._lock:
            return self.sessions.get(sid)

    def list(self) -> list[dict]:
        with self._lock:
            items = list(self.sessions.values())
        return [s.snapshot() for s in sorted(items, key=lambda x: x.created, reverse=True)]

    def active(self) -> list[Session]:
        with self._lock:
            return [s for s in self.sessions.values() if s.status in {"starting", "running", "waiting"}]

    # ------------------------------------------------------------------ starters
    def start_chat(self, *, mock: bool, attach: list[str], note: str = "") -> Session:
        from triumvirate.cli import cmd_chat

        cfg = self._fresh_cfg()
        mock = self._mock(mock)
        s = self._register(Session("chat", label="Planning conversation", mock=mock))
        s.start(lambda ui: cmd_chat(cfg, _args(mock=mock, config=self.config_path), ui, attach=list(attach), note=note))
        return s

    def start_build(self, *, spec_path: str, cap: float | None, mock: bool,
                    provider_mode: str | None = None) -> Session:
        from triumvirate.cli import cmd_build

        cfg = self._fresh_cfg()
        mock = self._mock(mock)
        s = self._register(Session("build", label=f"Build {Path(spec_path).name}", mock=mock))
        s.start(lambda ui: cmd_build(cfg, _args(mock=mock, config=self.config_path, spec=Path(spec_path),
                                                cap=cap, yes=False, provider_mode=provider_mode), ui))
        return s

    def start_resume(self, *, run_id: str, note: str, cap: float | None, mock: bool) -> Session:
        from triumvirate.cli import cmd_resume

        cfg = self._fresh_cfg()
        mock = self._mock(mock)
        s = self._register(Session("resume", label=f"Resume {run_id}", mock=mock))
        s.run_id = run_id
        s.start(lambda ui: cmd_resume(cfg, _args(mock=mock, config=self.config_path, run_id=run_id, note=note,
                                                 cap=cap), ui))
        return s

    def start_doctor(self, *, ping: bool, mock: bool) -> Session:
        from triumvirate.cli import cmd_doctor

        cfg = self._fresh_cfg()
        mock = self._mock(mock)
        s = self._register(Session("doctor", label="Setup check" + (" with ping" if ping else ""), mock=mock))
        s.start(lambda ui: cmd_doctor(cfg, _args(mock=mock, config=self.config_path, ping=ping), ui))
        return s

    def start_backtest(self, *, agent_dir: str) -> Session:
        from triumvirate.backtest import backtest_agent

        cfg = self._fresh_cfg()
        s = self._register(Session("backtest", label=f"Backtest {Path(agent_dir).name}"))

        def run(ui):
            ok, text = backtest_agent(Path(agent_dir), cfg)
            ui.say(text)
            ui.data("backtest", {"ok": ok, "agent_dir": agent_dir})
            return 0 if ok else 1

        s.start(run)
        return s

    def start_improve_rollback(self) -> Session:
        from triumvirate.improve import Overrides

        cfg = self._fresh_cfg()
        s = self._register(Session("rollback", label="Undo last adopted variant"))

        def run(ui):
            removed = Overrides(cfg.memory_dir / "overrides.json").rollback()
            ui.say(f"Rolled back: {removed}" if removed else "Nothing to roll back.")
            return 0

        s.start(run)
        return s
