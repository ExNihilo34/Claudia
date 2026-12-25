"""What a command means, in the words of the button that sends it. 4.48.0. Used by the window's conversation and the iPhone."""

from __future__ import annotations

import re
from typing import Any, Iterable

QUESTIONS = {"fleet": "How is the fleet?", "queue": "What waits for me?", "usage": "What have you spent?", "spend": "What have you spent?", "budgets": "What have you spent?",
             "changes": "Recent changes", "problems": "What keeps going wrong?", "today": "How is today going?", "week": "How was the week?", "month": "How was the month?",
             "backups": "Are the backups good?", "whatsnew": "What's new about you?", "help": "Everything you can do", "builds": "Recent builds", "note": "Your notes",
             "status": "How are you?", "settings": "What are the settings?", "freeze": "Pause new work", "unfreeze": "Resume work"}
ABOUT = {"fleet": "How is {}?", "changes": "Recent changes to {}", "find": "Find: {}", "problems": "What keeps going wrong with {}?", "restart": "Restart {}", "backup": "Back up {}",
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
    if name == "note":
        agent, _, what = rest.partition(" ")
        return f"Your note about {agent}" if not what.strip() else f"No note about {agent} any more" if what.strip() == "-" else f"Keep in mind about {agent}: {_short(what, 200)}"
    if name == "evolve" and ":" in rest:
        agent, _, what = rest.partition(":")
        return f"Change to {agent.strip()}: {what.strip()}"
    if (name, rest.lower()) == ("backup", "all"):
        return "Back up every agent that has no backup of what runs now"
    return ABOUT[name].format(rest) if name in ABOUT and "\n" not in rest else text


PAGES = {"fleet": ("fleet", ""), "queue": ("proposals", ""), "usage": ("spending", ""), "spend": ("spending", ""), "budgets": ("spending", ""), "changes": ("history", ""),
         "problems": ("logs", ""), "today": ("history", "today"), "week": ("history", "week"), "month": ("history", "month"), "backups": ("history", "backups"), "builds": ("builder", "")}
OPEN = {"fleet": "Open the Fleet page", "proposals": "Open Proposals", "spending": "Open Spending", "history": "Open History", "logs": "Open Logs", "builder": "Open the Builder"}


def leads(asked: str, answer: str, cards: Iterable[dict] = (), proposals: Iterable[dict] = (), *, own_app: Iterable[str] = (), most: int = 3) -> list[tuple[str, str, str]]:
    """Where an answer leads: [(what, key, words)], what = "restart", "page:<name>". The page a question belongs to comes first,
    then an agent in trouble with its restart, then the proposals and agents that the answer names. own_app: agents that are
    never restarted from here."""
    out: list[tuple[str, str, str]] = []
    command, _, rest = str(asked or "").strip().partition(" ")
    if command.startswith("!") and not rest.strip():
        page, key = PAGES.get(command[1:].lower(), ("", ""))
        if page:
            out.append((f"page:{page}", key, OPEN[page]))
            return out                                  # an overview names everybody; a button for each would be noise
    said = f"{answer}\n{asked}"
    known = {str(p.get("id")): p for p in proposals}
    ids = [x for x in dict.fromkeys(PID.findall(said)) if x in known]
    named = [c for c in cards if c.get("name") and c["name"] != "Claudia" and re.search(rf"(?<!\w){re.escape(str(c['name']))}(?!\w)", said)]
    named.sort(key=lambda c: said.index(str(c["name"])))
    if len(named) > most:
        return [("page:fleet", "", OPEN["fleet"])]
    no = {x.lower() for x in own_app}
    for c in named:
        if c.get("tone") == "bad" and c.get("state") != "elsewhere" and c["name"].lower() not in no:
            out.append(("restart", c["name"], f"Restart {c['name']}…"))
    out += [("page:proposals", x, f"Open the proposal for {known[x].get('target_agent') or '?'}") for x in ids]
    out += [("page:fleet", c["name"], f"Open {c['name']}") for c in named]
    return out[:most]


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
