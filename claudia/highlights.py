"""What is worth seeing after a big step up, in the order of its use. Fifty versions are a list nobody reads. 4.50.0."""

from __future__ import annotations

from dataclasses import dataclass

from .whatsnew import parse_version


@dataclass(frozen=True)
class Highlight:
    since: str                     # the version that brought it
    icon: str
    title: str
    text: str
    page: str = ""                 # where "Show me" goes
    item: str = ""


ALL = (
    Highlight("4.0.0", "fleet", "What needs you comes first",
              "The first page starts with what needs you, the most urgent on top. What can wait is put off with \"Later\" until a time you choose, and is back at once when it gets worse.", "fleet"),
    Highlight("4.46.0", "phone", "Claudia on your iPhone",
              "See your agents, decide, and stop Zapp and Meowth from the Claudia app. Off until you switch it on, and only over Tailscale.", "settings", "iPhone"),
    Highlight("4.58.0", "fleet", "A small window that stays in sight",
              "Ctrl+M: every agent at a glance, always on top, as a list or as a strip along the edge of a wide screen. A question can be asked there too.", "fleet"),
    Highlight("4.27.0", "stop", "A stop that is watched",
              "Ctrl+Shift+S from any page. Claudia then looks whether Zapp and Meowth really stopped, and says so loudly if one did not.", "fleet"),
    Highlight("4.1.0", "proposals", "See a change before you switch it on",
              "Which files, which settings and what risk, one click before \"Switch on\". Afterwards a chart shows whether it helped, with the way back beside it.", "proposals"),
    Highlight("4.57.0", "ask", "Your note about an agent",
              "\"Leave the shopping list as it is\": say it once, and it goes along with every answer, every idea and every build for that agent.", "fleet"),
    Highlight("4.15.0", "log", "What keeps going wrong",
              "Problems that come back are counted over two weeks from every log, each with a request for a fix already written.", "logs"),
    Highlight("4.17.0", "changes", "Today, the week, the month",
              "When each agent should have run and did, what got better or worse, and habits only a month shows. The week can come to you as one message.", "history", "today"),
    Highlight("4.72.0", "spending", "What it can cost at most",
              "Under your money limits stands what they allow together in one month, and it moves while you change them.", "settings", "Money limits"),
    Highlight("4.0.0", "builder", "Build an agent in a conversation",
              "Write what it should do, see the price, then watch each step. Practice mode costs nothing.", "builder"),
    Highlight("4.8.0", "ask", "Her words from your own Oracle",
              "Claudia's answers can come from Oracle on your Mac mini: free and private. She never falls back to a paid model.", "settings", "Who writes Claudia's words"),
    Highlight("4.53.0", "tools", "Is this computer ready?",
              "\"Check this computer\" finds what is in Claudia's way. \"Help file about her\" puts her own trouble on one page, without keys, to give to Claude.", "tools"),
    Highlight("4.0.0", "keys", "Everything from the keyboard",
              "Ctrl+K goes anywhere, and finds what happened by any word of it: a version, an idea, something said. F1 lists the rest.", "", "shortcuts"),
)


def since(version: str | None) -> list[Highlight]:
    """The ones that came after this version; all of them when it cannot be read as one."""
    floor = parse_version(version or "")
    return [h for h in ALL if floor is None or (parse_version(h.since) or (0, 0, 0)) > floor]
