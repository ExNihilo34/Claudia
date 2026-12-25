"""What happened to ideas like this one before. 4.9.0.

Every proposal keeps its end: measured better or worse, taken back, or turned down by the owner. This looks up the ones
that resemble a new idea, so the owner (in the window) and the scoring (in Triage) can both learn from them. It only
reads proposals: no model is asked, nothing is written, and no idea is ever dropped because of it.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from typing import Any, Iterable

HELPED, NO_CHANGE, HARMED, UNDONE, TURNED_DOWN = "helped", "no change", "harmed", "undone", "turned down"
WORDS = {HELPED: "It helped", NO_CHANGE: "It made no clear difference", HARMED: "It made things worse", UNDONE: "It was taken back",
         TURNED_DOWN: "You said no"}
TONE = {HELPED: "good", NO_CHANGE: "muted", HARMED: "bad", UNDONE: "warn", TURNED_DOWN: "muted"}
ALIKE = 0.3                    # how much of the wording two changes must share, from 0 to 1
MIN_SHARED = 2                 # and at least this many meaningful words
_STOP = set("""a an and are as at be by for from has have in into is it its of on or so than that the their them then there they this to was were
when with will would can could should not no do does after before every each all any one two three more less new old up out over again also only per four five six seven eight nine ten
day days week weeks time times make makes add adds use uses using set show shows let agent""".split())


@dataclass(frozen=True)
class Past:
    pid: str
    agent: str
    change: str
    outcome: str
    when: str = ""
    detail: str = ""           # "7.15 before, 4.9 after"


def _get(p: Any, key: str) -> Any:
    return p.get(key) if isinstance(p, dict) else getattr(p, key, None)


@lru_cache(maxsize=4096)
def _words(text: str) -> frozenset[str]:
    """The words that say what a change is about, without endings, so "summaries" meets "summary"."""
    out = set()
    for w in re.findall(r"[^\W\d_]{3,}|\d+", text.lower()):
        if w in _STOP:
            continue
        if len(w) > 4:
            w = re.sub(r"(?:ies|y)$", "i", re.sub(r"(?<=[a-z]{3})(?:ing|ed|ly)$", "", w))
            w = re.sub(r"(?<=[^s])e?s$", "", w).rstrip("e")
        out.add(w)
    return frozenset(out)


def words(text: Any) -> frozenset[str]:
    return _words(str(text or ""))


def outcome(p: Any) -> str:
    """How a proposal ended, or '' while it has not, or when its end says nothing about the idea itself."""
    status, m = str(_get(p, "status") or ""), _get(p, "measurement")
    verdict = str(m.get("verdict") or "").lower() if isinstance(m, dict) else ""
    if verdict == "worse":
        return HARMED
    if status == "rolled_back":
        return UNDONE
    if verdict == "better":
        return HELPED
    if verdict.startswith("no clear"):
        return NO_CHANGE
    if status == "rejected":
        history = _get(p, "history")
        last = next((h for h in reversed(history if isinstance(history, list) else []) if isinstance(h, dict) and h.get("to") == "rejected"), {})
        note = str(last.get("note") or "").lower()
        return "" if note.startswith(("duplicate", "merged")) else TURNED_DOWN
    return ""


def _score(value: Any) -> int:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and 1 <= value <= 5 else 3


class Experience:
    """The ideas that came to an end, looked up by the words they share, so hundreds of them stay quick."""

    def __init__(self, proposals: Iterable[Any]) -> None:
        self.ended: list[tuple[Past, frozenset[str]]] = []
        self.by_word: dict[str, list[int]] = {}
        for p in proposals:
            end = outcome(p)
            if not end:
                continue
            m = _get(p, "measurement")
            m = m if isinstance(m, dict) else {}
            detail = f"typically {m['before']} before, {m['after']} after" if m.get("before") is not None and m.get("after") is not None else ""
            has = words(_get(p, "change"))
            for w in has:
                self.by_word.setdefault(w, []).append(len(self.ended))
            self.ended.append((Past(str(_get(p, "id") or ""), str(_get(p, "target_agent") or "?"), str(_get(p, "change") or ""), end,
                                    when=str(_get(p, "created_at") or ""), detail=detail), has))

    def alike(self, p: Any, most: int = 3) -> list[Past]:
        """Earlier ideas like this one, closest first, then newest. Another agent's must be closer to count."""
        pid, agent, mine = str(_get(p, "id") or ""), str(_get(p, "target_agent") or "").lower(), words(_get(p, "change"))
        shared = Counter(i for w in mine for i in self.by_word.get(w, ()))
        found = []
        for i, n in shared.items():
            past, theirs = self.ended[i]
            if n < MIN_SHARED or past.pid == pid:
                continue
            near, same = n / len(mine | theirs), past.agent.lower() == agent
            if near >= (ALIKE if same else ALIKE + 0.15):
                found.append((near + (0.1 if same else 0), past.when, past))
        found.sort(key=lambda x: x[:2], reverse=True)
        return [x[2] for x in found[:max(0, most)]]

    def odds(self, p: Any) -> float:
        """How likely an idea like this is to help, from 0 to 1. One half when nothing is known."""
        good = total = 0.0
        for past in self.alike(p, most=8):
            weight = 0.5 if past.outcome == TURNED_DOWN else 1.0
            total += weight
            good += weight if past.outcome == HELPED else 0.0
        return (good + 1) / (total + 2)

    def worth(self, p: Any) -> float:
        """What an idea may bring for the work it takes, tempered by how such ideas went before. For ordering only."""
        return 2 * self.odds(p) * _score(_get(p, "impact")) / _score(_get(p, "effort"))


def for_scoring(p: Any, others: Iterable[Any], clean: Any = str) -> str:
    """Lines for the model that scores a new idea, or ''. `clean` shortens and redacts."""
    past = Experience(others).alike(p)
    if not past:
        return ""
    says = {HELPED: "measured better", NO_CHANGE: "measured, no clear difference", HARMED: "measured worse", UNDONE: "taken back", TURNED_DOWN: "the owner said no"}
    return "\nEarlier ideas like it, from the records:\n" + "\n".join(f"- {says[x.outcome]}: {x.agent}: {clean(x.change)}" for x in past)
