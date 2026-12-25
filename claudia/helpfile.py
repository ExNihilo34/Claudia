"""A help file: everything known about one agent's trouble on one page, to give to Claude or to a friend. 4.22.0.

Asking for help used to mean opening a log, a folder and the history, and copying the right parts without a key in them.
This puts it together: how the agent is, what keeps going wrong, when it was down and what came before, what the newest
version changed, which files it is made of, and the end of its log.

Nothing is sent anywhere. Keys, addresses, long id numbers and the name of the Windows account are taken out, and money
unless it is asked for. No AI, no cost.
"""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from . import __version__, compare, outages, ownernote, problems, telemetry, uptime
from .outside import log_files
from .safety import redact

LINES = 120                        # of the log
FILES = 60
MOST = 60_000                      # characters: more than this does not fit into most chats

_MAIL = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_LONG_ID = re.compile(r"(?<![\w.])\d{12,}(?![\w.])")
_USER = re.compile(r"((?:[A-Za-z]:)?[\\/]+(?:Users|home)[\\/]+)[^\\/\r\n\"'<>|:]+", re.I)
_PHONE = re.compile(r"(?<![\w.+-])\+?1?[ .-]?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}(?![\w-])")
_IP = re.compile(r"(?<![\w.])(?!127\.0\.0\.1|0\.0\.0\.0)\d{1,3}(?:\.\d{1,3}){3}(?![\w.])")
_DOLLARS = re.compile(r"[-+]?(?:US)?\$\s?[-+]?\d[\d,]*(?:\.\d+)?(?:\s?[kKmMbB]\b)?")
_HELD = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?(?=\s?(?:BTC|ETH|SOL|DOGE|XRP|ADA|LTC|AVAX|SHIB|USDC|USD|shares?)\b)", re.I)
_MONEY = re.compile(r"((?:balance|equity|cash|value|pnl|p&l|profit|loss|gain|position|quantity|qty|shares|amount|price|total|cost|usd|budget|buying.?power|notional|proceeds)"
                    r"(?:[\w ]{0,14}[\"']?\s*[:=]\s*[\"']?|s?\s+(?:(?:is|of|at|was)\s+)?))[-+]?\d[\d,]*(?:\.\d+)?(?![\d-]*-\d\d)", re.I)


def clean(text: str, money: bool = False) -> str:
    """Take out what does not belong in someone else's hands."""
    out = redact(str(text))
    out = _USER.sub(r"\1me", out)
    out = _MAIL.sub("[address]", out)
    out = _PHONE.sub("[phone]", out)
    out = _IP.sub("[ip]", out)
    out = _LONG_ID.sub("[id]", out)
    if not money:
        out = _MONEY.sub(r"\1[money]", _HELD.sub("[amount]", _DOLLARS.sub("$[money]", out)))
    return out


def _part(title: str, lines: Iterable[str]) -> str:
    body = "\n".join(x for x in lines if x)
    return f"## {title}\n\n{body}\n" if body else ""


def _tree(code: Path) -> list[str]:
    try:
        files, _ = compare._files(code)
    except (ValueError, OSError):
        return []
    rows = [f"- {name} ({max(1, round(p.stat().st_size / 1024))} KB)" for name, p in sorted(files.items(), key=lambda x: (x[0].count("/"), x[0].lower()))[:FILES]]
    return rows + ([f"- and {len(files) - FILES} more"] if len(files) > FILES else [])


def _log_end(folders: Iterable[Path], now: datetime) -> list[str]:
    """The last lines of all its logs together, by time. A line that repeats is written once, with how often."""
    lines = [x for _, x in outages._read(folders, now - timedelta(days=7))][-LINES:]
    if not lines:                                       # a log without times: its end as it is
        newest = next(iter(log_files(list(folders), now - timedelta(days=30))), None)
        lines = telemetry.tail_lines(newest, LINES) if newest else []
    out: list[list] = []
    for x in lines:
        x = x.rstrip()[:400].replace("```", "'''")
        bare = outages._HEAD.sub("", x)
        if not bare:
            continue
        if out and out[-1][1] == bare:
            out[-1][2] += 1
        else:
            out.append([x, bare, 1])
    return [x + (f"   (this line {n} times)" if n > 1 else "") for x, _, n in out]


def make(card: dict, spans: dict, changes: Iterable[Any], now: datetime, *, question: str = "", money: bool = False, config_dir: Path | None = None) -> str:
    """The page, in Markdown. `card` is one of telemetry.cards."""
    name, home, code = card["name"], Path(card["home"]), Path(card.get("code") or card["home"])
    folders = {home, code}
    keeps = problems.scan([(name, folders)], now)
    downs = outages.look(name, spans, folders, changes)
    mine = [c for c in changes if c.agent == name and c.kind != "undocumented"][:8]
    try:
        c = compare.compare(*compare.folders_of(home, "", str(card.get("version") or "")), agent=name, config_dir=config_dir)
        new = compare.text(c) if c.files or c.settings else ""
    except (ValueError, OSError):
        new = ""
    log = _log_end(folders, now)
    note = ownernote.read(Path(config_dir).parent, name) if config_dir else ""
    fence = "```"
    parts = [
        f"# {name} {card.get('version') or ''}: help wanted\n",
        f"{question.strip()}\n" if question.strip() else "",
        "Below is what is known about it. Please say what the most likely cause is, how sure you are, what to check first, and which file to change. "
        "Say so when something needed for that is missing. Keep the explanation simple: the owner is not a programmer.\n",
        _part("How it is now", [f"- State: {card.get('state') or 'unknown'}", f"- It says: {card.get('headline') or 'nothing'}"] + [f"- Needs a look: {a}" for a in card.get("alerts") or ()]
              + ([f"- Last 7 days: {uptime.words(spans[name])}"] if spans.get(name) else [])),
        _part("What the owner wants kept in mind", [note] if note else []),
        _part("What keeps going wrong", [f"- {p.times} times in 7 days, on {p.days} day{'s' if p.days != 1 else ''}, {p.before} the week before, {'error' if p.error else 'warning'}, "
                                                      f"last {p.last.astimezone():%b %d %H:%M}: {p.text}" for p in keeps[:8]]),
        _part("When it was down", [f"- {o.start.astimezone():%b %d %H:%M}, {'still down' if o.going else 'for ' + uptime.length_words(o.end - o.start)}. {o.cause}" for o in downs]),
        _part("Its last changes", [f"- {c.when.astimezone():%b %d}  {c.version}  {c.title}" for c in mine]),
        _part("What the running version changed", [fence, new, fence] if new else []),
        _part("Its files", _tree(code)),
        _part("The end of its log", [fence, *log, fence] if log else []),
        f"---\nMade {now.astimezone():%b %d, %Y %H:%M} by Claudia {__version__}. Taken out: keys, addresses, long id numbers{'' if money else ', money'}.\n"]
    text = clean("\n".join(p for p in parts if p), money)
    if len(text) > MOST:                                # the log is the part that can wait: its oldest lines go first
        head, mark, tail = text.partition("## The end of its log")
        text = head + mark + "\n\n```\n" + tail[-max(2000, MOST - len(head) - 200):].partition("\n")[2] if mark else text[:MOST]
    return text


def of_agent(name: str, base: Path, now: datetime, **kw: Any) -> str:
    """For the command line: read everything, then make the page. Raises ValueError for a name nobody has."""
    from . import changes, fleet
    base, root = Path(base), Path(base).parent
    agents = fleet.discover(root, base / "config" / "agents.toml", now=now)
    agent = fleet.find(agents, name)
    if agent is None:
        raise ValueError(f"No agent named '{name}'. I can see: {', '.join(a.name for a in agents) or 'none'}.")
    return make(telemetry.card(agent, root, now=now), uptime.recent(base / "logs", now), changes.collect(agents, root, base), now, config_dir=base / "config", **kw)


def sections(text: str) -> list[tuple[str, str]]:
    """The page cut at its headings: [("", the top), (heading, its text), ...]. Joined together they are the page again."""
    out, fenced = [("", "")], False
    for line in text.splitlines(keepends=True):
        fenced ^= line.startswith("```")
        if line.startswith("## ") and not fenced:
            out.append((line[3:].strip(), ""))
        out[-1] = (out[-1][0], out[-1][1] + line)
    return out
