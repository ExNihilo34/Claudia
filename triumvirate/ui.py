"""Console input/output, kept behind a small interface so conversations are testable.

The same interface is implemented by the web interface (triumvirate.webui.sessions.WebUI), so the
conversation and the pipeline never know which front end they are talking to. `data()` carries
structured facts (draft spec, estimate, stage change, escalation, release) that a graphical front end
can render; the console ignores it because the same facts are already printed as text.
"""

from __future__ import annotations

import sys
from collections import deque


class UserStop(Exception):
    """The owner stopped the session from a front end (the web interface's Cancel). Treated like Ctrl+C:
    progress is saved and the run can be resumed."""


class ConsoleUI:
    def say(self, text: str = "") -> None:
        print(text, flush=True)

    def ask(self, prompt: str = "> ") -> str:
        try:
            line = input(prompt)
        except EOFError:
            return "/quit"
        if line.strip() == '"""':  # multi-line paste mode
            self.say('(paste or type; finish with a line containing only """)')
            lines = []
            while True:
                try:
                    nxt = input()
                except EOFError:
                    break
                if nxt.strip() == '"""':
                    break
                lines.append(nxt)
            return "\n".join(lines)
        return line

    def confirm(self, prompt: str) -> bool:
        while True:
            ans = self.ask(f"{prompt} [y/n]: ").strip().lower()
            if ans in {"y", "yes"}:
                return True
            if ans in {"n", "no", "/quit"}:
                return False
            self.say("Please answer y or n.")

    def status(self, text: str) -> None:
        sys.stdout.write(f"  ... {text}\n")
        sys.stdout.flush()

    def data(self, kind: str, payload: dict | None = None) -> None:
        """Structured event for graphical front ends; the console already prints the same facts as text."""
        return None


class ScriptedUI(ConsoleUI):
    """Feeds pre-written answers; records everything said (used by tests and benchmarks)."""

    def __init__(self, answers: list[str]):
        self.answers = deque(answers)
        self.transcript: list[str] = []
        self.events: list[tuple[str, dict]] = []

    def say(self, text: str = "") -> None:
        self.transcript.append(text)

    def ask(self, prompt: str = "> ") -> str:
        self.transcript.append(prompt)
        return self.answers.popleft() if self.answers else "/quit"

    def status(self, text: str) -> None:
        self.transcript.append(f"... {text}")

    def data(self, kind: str, payload: dict | None = None) -> None:
        self.events.append((kind, dict(payload or {})))

    @property
    def text(self) -> str:
        return "\n".join(self.transcript)
