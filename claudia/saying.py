"""What a command means, in the words of the button that sends it. 4.48.0. Used by the window's conversation and the iPhone."""

from __future__ import annotations

import re
from typing import Any, Iterable

QUESTIONS = {"fleet": "How is the fleet?", "queue": "What waits for me?", "usage": "What have you spent?", "spend": "What have you spent?", "budgets": "What have you spent?",
             "changes": "Recent changes", "problems": "What keeps going wrong?", "today": "How is today going?", "week": "How was the week?",
             "backups": "Are the backups good?", "whatsnew": "What's new about you?", "help": "Everything you can do", "builds": "Recent builds",
             "status": "How are you?", "settings": "What are the settings?", "freeze": "Pause new work", "unfreeze": "Resume work"}
ABOUT = {"fleet": "How is {}?", "changes": "Recent changes to {}", "problems": "What keeps going wrong with {}?", "restart": "Restart {}", "backup": "Back up {}",
         "settings": "What are the settings of {}?", "estop": "Emergency stop: {}"}
DECISIONS = {"approve": "Approve", "reject": "Reject", "deploy": "Switch on", "resume": "Resume the build", "measure": "Measure", "why": "Why this tier?",
             "topup": "Add budget", "package": "Package for an assistant", "edit": "Edit", "mode": "Choose models", "diff": "What would change?"}
LONG = 140
PID = re.compile(r"\bP\d{8}-[0-9a-f]{4,}\b")


def in_words(text: str, proposals: Iterable[dict] = ()) -> str:
    """"!approve P2026…" as "Approve. NineS: Shorten the daily summary". What is not known stays as it was typed."""
    text = str(text or "")
    if not text.startswith("!"):
        return text
    name, _, rest = text[1:].strip().partition(" ")
    name, rest = name.lower(), rest.strip()
    if not rest:
        return QUESTIONS.get(name, text)
    if name in DECISIONS:
        pid, _, more = rest.partition(" ")
        p: dict[str, Any] | None = next((p for p in proposals if p.get("id") == pid), None)
        about = _about(p) if p else pid
        end = "" if DECISIONS[name].endswith("?") else "."
        return f"{DECISIONS[name]}{end} {about}" + (f" ({_short(more, 60)})" if more.strip() else "")
    if name == "rollback":
        agent, _, version = rest.partition(" ")
        return f"{agent} back to {version}" if version.strip() else f"{agent} back to the version before"
    if name == "evolve" and ":" in rest:
        agent, _, what = rest.partition(":")
        return f"Change to {agent.strip()}: {what.strip()}"
    return ABOUT[name].format(rest) if name in ABOUT and "\n" not in rest else text


def _about(p: dict) -> str:
    return f"{p.get('target_agent') or '?'}: {_short(p.get('change') or p.get('problem') or p.get('id'))}"


def _short(text: Any, most: int = LONG) -> str:
    words = " ".join(str(text or "").split())
    return words if len(words) <= most else words[:most - 1].rsplit(" ", 1)[0].rstrip(",.;:") + "…"


def with_names(text: str, proposals: Iterable[dict] = ()) -> str:
    """Claudia's own words, with a proposal's number replaced by what it is about, where the line does not say so itself."""
    text = str(text or "")
    if not PID.search(text):
        return text
    known = {str(p.get("id")): p for p in proposals}

    def line(words: str) -> str:
        def name(m: re.Match) -> str:
            p = known.get(m[0])
            agent = str(p.get("target_agent") or "") if p else ""
            if not agent or re.search(rf"\b{re.escape(agent)}\b", words) or "!" in words[:m.start()]:        # a command to type keeps its number
                return m[0]
            return f"{agent} (\"{_short(p.get('change') or p.get('problem') or m[0], 60).rstrip('.')}\")"
        return PID.sub(name, words)
    return "\n".join(line(x) for x in text.split("\n"))
