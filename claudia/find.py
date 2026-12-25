"""Find anything that happened to the agents, by any words in it: versions, ideas and decisions, what was said, notes. 4.60.0.

Reads what is kept on this computer already. Nothing is written and nothing is sent to an AI model."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Mapping

from . import saying
from .fleet import parse_ts

KINDS = {"change": "Changes", "proposal": "Ideas and decisions", "said": "Said in the conversation", "note": "Your notes"}
OLD = datetime(1970, 1, 1, tzinfo=timezone.utc)


@dataclass(frozen=True)
class Past:
    kind: str                       # a key of KINDS
    key: str                        # what the window opens: a change, a proposal's id, an agent; "" for something said
    agent: str
    title: str
    text: str
    when: datetime | None = None
    more: str = ""                  # looked through as well, shown only when the words are nowhere else

    def shown(self, words: Any, most: int = 110) -> str:
        """The part of it to show for these words."""
        seen = f"{self.title}\n{self.text}".lower()
        return around(self.text if all(w in seen for w in split(words)) else self.more, words, most)


def _plain(text: Any) -> str:
    return " ".join(str(text or "").replace("**", "").replace("`", "").split())


def _join(*parts: Any) -> str:
    return " ".join(p if p.endswith((".", "!", "?")) else p + "." for p in map(_plain, parts) if p)


def gather(changes: Iterable[Any] = (), proposals: Iterable[dict] = (), said: Iterable[dict] = (), notes: Mapping[str, str] | None = None) -> list[Past]:
    """Everything there is to look through, newest first; notes come before all, they hold until they are taken away."""
    known, out = list(proposals), []
    for c in changes:
        out.append(Past("change", c.key, c.agent, f"{c.agent} {c.version}".strip(), _plain(c.title), c.when, _join(c.detail, c.where, c.ref)))
    for p in known:
        ended = p.get("measurement")
        steps = p.get("history") if isinstance(p.get("history"), list) else []
        words = _join(p.get("problem"), p.get("expected_gain"), ended.get("reason") if isinstance(ended, dict) else "")
        more = _join(p.get("tier_reason"), p.get("metric"), p.get("measure_note"), *(h.get("note") for h in steps if isinstance(h, dict)), p.get("id"))
        out.append(Past("proposal", str(p.get("id") or ""), str(p.get("target_agent") or ""), f"{p.get('target_agent') or 'An agent'}: {_plain(p.get('change')) or 'an idea'}",
                        words, parse_ts(p.get("created_at")), more))
    for r in said:
        mine = r.get("who") == "owner"
        text = saying.in_words(r["text"], known) if mine else saying.with_names(str(r["text"]), known)
        out.append(Past("said", "", "", "You" if mine else "Claudia", _plain(text), parse_ts(r.get("ts"))))
    out.sort(key=lambda x: x.when or OLD, reverse=True)
    return [Past("note", a, a, f"Your note about {a}", _plain(t)) for a, t in (notes or {}).items() if _plain(t)] + out


def split(words: Any) -> list[str]:
    return list(words) if isinstance(words, (list, tuple)) else str(words or "").lower().split()


def look(past: Iterable[Past], words: Any) -> list[Past]:
    """What holds all of the words, in any order and case."""
    want = split(words)
    return [x for x in past if all(w in f"{x.title}\n{x.text}\n{x.more}".lower() for w in want)] if want else []


def around(text: str, words: Any, most: int = 110) -> str:
    """The part of a long text that holds the words that were looked for, cut between words."""
    if len(text) <= most:
        return text
    at = [i for i in (text.lower().find(w) for w in split(words)) if i >= 0]
    start = max(0, min(at) - most // 4) if at else 0
    if start:
        start = text.find(" ", start) + 1 or start
    end = start + most
    if end < len(text):
        end = max(text.rfind(" ", start, end), start + most // 2)
    return ("…" if start else "") + text[start:end].strip() + ("…" if end < len(text) else "")


def discord_text(past: list[Past], words: str, most: int = 12) -> str:
    """The answer to !find: how much there is of each kind, then the newest."""
    got = look(past, words)
    if not got:
        return f"Nothing I kept holds \"{words}\". Fewer or shorter words find more."
    counts = [f"{sum(x.kind == k for x in got)} in {name[0].lower() + name[1:]}" for k, name in KINDS.items() if any(x.kind == k for x in got)]
    lines = [f"**{len(got)} thing{'' if len(got) == 1 else 's'} with \"{words}\"**: {', '.join(counts)}" + (f". The newest {most}:" if len(got) > most else ".")]
    for x in got[:most]:
        day = x.when.astimezone().strftime("%b %d") if x.when else "kept"
        lines.append(f"- {day}, **{re.sub(r'[*`]', '', x.title)[:90]}**: {x.shown(words)}")
    text = "\n".join(lines)
    return text if len(text) <= 1900 else text[:1900].rsplit("\n", 1)[0]
