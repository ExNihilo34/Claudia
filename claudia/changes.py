"""Change tracker: every change to every agent, wherever it was made (new in 3.0.0).

The owner decides case by case whether a change goes through Claudia. Most do not: they are built in a
Claude chat, Claude Code or a project thread, installed with a .bat, edited in an agent's own app, or made
by the trading agents themselves inside their allowed ranges. Claudia 2 only knew about her own builds.
Claudia 3 does not ask anyone to report to her; she reads the traces every change leaves behind:

1. each agent's CHANGELOG.md            (releases, settings changes, measurements; says where it was built)
2. CURRENT + the heartbeat's version    (what is switched on, what is really running)
3. the versioned code folders on disk   (built but never written up, or built and not switched on)
4. evolve\\deploys.json in my home       (what I deployed myself)
5. fleet\\partners\\changes.jsonl         (settings the trading agents changed on their own, with their reason)
6. backups\\<agent>\\settings             (settings edited in an agent's app leave a dated backup here)

Read-only towards the agents. The only file written is my own evolve\\changes_seen.json, which remembers
what I have already reported so I announce each change once.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from claudia.fleet import AgentLive, parse_ts, read_json, read_text, release_folders, utcnow, version_key, version_of

_LINE_RE = re.compile(r"^\s*-\s*(?P<kind>[^|]+?)\s*\|\s*(?P<date>\d{4}-\d{2}-\d{2})\s*\|\s*(?P<rest>.*)$")
_PID_RE = re.compile(r"^(?P<pid>(?:P\d{8}-[0-9a-f]{4,}|[a-z][a-z0-9]*(?:-[\w.]+)+))\s*\|\s*(?P<text>.*)$", re.S)
_VERSION_KIND_RE = re.compile(r"^v(\d+\.\d+\.\d+)$", re.I)
_STAMP_RE = re.compile(r"(\d{4})-(\d{2})-(\d{2})[_ T](\d{2})(\d{2})(\d{2})")

WHERE_WORDS = (
    ("claude code", "Claude Code"), ("project thread", "a Claude project thread"),
    ("claude chat", "a Claude chat"), ("built in claude", "Claude"), ("not run by claude", "a helper script"),
)


@dataclass
class Change:
    when: datetime
    agent: str
    kind: str            # release | settings | own-tweak | app-edit | measurement | deploy | undocumented | note
    title: str
    where: str = ""      # plain words: where the change was made
    version: str = ""
    ref: str = ""        # proposal id / file name
    detail: str = ""
    status: str = ""     # "running now" / "built, not switched on": worked out from the disk, not the changelog

    @property
    def key(self) -> str:
        return f"{self.agent}|{self.kind}|{self.version}|{self.ref}|{self.when.date().isoformat()}|{self.title[:60]}"

    def line(self) -> str:
        v = f" {self.version}" if self.version else ""
        w = f" [{self.where}]" if self.where else ""
        title = self.title if len(self.title) <= 120 else self.title[:117].rstrip() + "..."
        st = f"({self.status}) " if self.status else ""
        return f"{self.when.date().isoformat()} {self.agent}{v}: {st}{title}{w}"


def _where(text: str, pid: str, claudia_pids: set[str]) -> str:
    low = text.lower()
    if pid.startswith("project-thread"):
        return "a Claude project thread"
    for word, label in WHERE_WORDS:
        if word in low:
            return label
    if pid.startswith("chat-"):
        return "a Claude chat"
    if "by claude" in low:
        return "Claude"
    if pid and pid in claudia_pids:
        return "Claudia (Evolve)"
    if pid.startswith("P"):
        return "Claudia (Evolve)"
    return "not stated"


def _short(text: str, limit: int = 150) -> str:
    text = " ".join(text.split())
    m = re.search(r"\(built in [^;]*?;\s*(.*)$", text)   # skip the provenance bracket, keep what changed
    if m:
        text = m.group(1).rstrip()
        if text.endswith(")") and text.count(")") > text.count("("):
            text = text[:-1].rstrip()                     # the bracket's own closing mark
    return text[:limit].rstrip() + ("..." if len(text) > limit else "")


def from_changelog(agent: str, path: Path, claudia_pids: set[str] = frozenset()) -> list[Change]:
    out: list[Change] = []
    try:
        lines = Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return out
    for raw in lines:
        m = _LINE_RE.match(raw)
        if not m:
            continue
        when = parse_ts(m.group("date") + "T12:00:00+00:00")
        if when is None:
            continue
        kind_raw, rest = m.group("kind").strip(), m.group("rest").strip()
        pid = ""
        pm = _PID_RE.match(rest)
        if pm:
            pid, rest = pm.group("pid"), pm.group("text")
        vm = _VERSION_KIND_RE.match(kind_raw)
        if vm:
            title = _short(rest)
            out.append(Change(when, agent, "release", title, _where(rest, pid, claudia_pids), vm.group(1), pid, rest))
        elif kind_raw.lower().startswith("measurement"):
            out.append(Change(when, agent, "measurement", _short(rest), "Claudia", "", pid, rest))
        else:
            out.append(Change(when, agent, "settings", f"{kind_raw}: {_short(rest)}", _where(rest, pid, claudia_pids) if _where(rest, pid, claudia_pids) != "not stated" else "a Claude chat or the owner", "", pid, rest))
    return out


def from_partner_tweaks(path: Path) -> list[Change]:
    out: list[Change] = []
    try:
        lines = Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines()
    except OSError:
        return out
    for raw in lines:
        try:
            row = json.loads(raw)
        except ValueError:
            continue
        when = parse_ts(row.get("time")) if isinstance(row, dict) else None
        if when is None or not isinstance(row.get("changes"), dict):
            continue
        before = row.get("before") or {}
        parts = [f"{k} {before.get(k, '?')} -> {v}" for k, v in row["changes"].items()]
        out.append(Change(when, str(row.get("agent", "?")), "own-tweak", "changed its own setting: " + ", ".join(parts),
                          "the agent itself (partner layer)", "", "changes.jsonl", str(row.get("why", ""))[:400]))
    return out


def from_settings_backups(agent: str, folder: Path) -> list[Change]:
    out: list[Change] = []
    try:
        files = [f for f in Path(folder).iterdir() if f.is_file()]
    except OSError:
        return out
    for f in files:
        m = _STAMP_RE.search(f.name)
        try:
            when = (datetime(*(int(x) for x in m.groups()), tzinfo=timezone.utc) if m
                    else datetime.fromtimestamp(f.stat().st_mtime, timezone.utc))
        except (OSError, ValueError):
            continue
        out.append(Change(when, agent, "app-edit", f"settings edited (backup kept: {f.name})",
                          "the agent's own app", "", f.name))
    return out


def from_disk(agent: AgentLive, documented: set[str]) -> list[Change]:
    """Versioned folders that exist but are not in the changelog: built somewhere and never written up."""
    out: list[Change] = []
    for folder in release_folders(agent.home):
        v = version_of(folder)
        if v in documented:
            continue
        try:
            when = datetime.fromtimestamp(folder.stat().st_mtime, timezone.utc)
        except OSError:
            continue
        note = "is running" if v == agent.version and agent.running else (
            "newer than what is running" if version_key(v) > version_key(agent.version or "0") else "older folder")
        out.append(Change(when, agent.name, "undocumented", f"code folder {folder.name} exists with no changelog entry ({note})",
                          "not recorded anywhere", v, folder.name))
    return out


def claudia_deploys(claudia_home: Path) -> tuple[set[str], list[Change]]:
    data = read_json(Path(claudia_home) / "evolve" / "deploys.json", {})
    pids: set[str] = set()
    out: list[Change] = []
    rows = data.items() if isinstance(data, dict) else []
    for agent, rec in rows:
        for r in (rec if isinstance(rec, list) else [rec]):
            if not isinstance(r, dict):
                continue
            pid = str(r.get("proposal_id") or "")
            if pid:
                pids.add(pid)
            when = parse_ts(r.get("deployed_at") or r.get("ts"))
            if when:
                out.append(Change(when, str(agent), "deploy", f"switched on by Claudia ({r.get('old_version', '?')} -> {r.get('new_version', '?')})",
                                  "Claudia (deploy)", str(r.get("new_version") or ""), pid))
    return pids, out


def collect(agents: list[AgentLive], fleet_root: Path, claudia_home: Path, *, backups_dir: Path | None = None) -> list[Change]:
    """Everything, newest first."""
    fleet_root = Path(fleet_root)
    backups_dir = Path(backups_dir) if backups_dir else fleet_root / "backups"
    pids, out = claudia_deploys(claudia_home)
    known = {a.name.lower(): a.name for a in agents}
    for a in agents:
        logged = from_changelog(a.name, a.home / "CHANGELOG.md", pids)
        for c in logged:                      # the changelog often says "not deployed"; the disk knows better
            if c.kind != "release":
                continue
            if a.running and c.version == a.version:
                c.status = "running now"
            elif version_key(c.version) > version_key(a.current_version or a.version or "0"):
                c.status = "built, not switched on"
        out.extend(logged)
        out.extend(from_disk(a, {c.version for c in logged if c.kind == "release"}))
        out.extend(from_settings_backups(a.name, backups_dir / a.name / "settings"))
    for c in from_partner_tweaks(fleet_root / "fleet" / "partners" / "changes.jsonl"):
        c.agent = known.get(c.agent.lower(), c.agent)
        out.append(c)
    out.sort(key=lambda c: c.when, reverse=True)
    return out


def summary(changes: list[Change], *, days: int = 30, now: datetime | None = None) -> dict:
    now = now or utcnow()
    recent = [c for c in changes if now - c.when <= timedelta(days=days)]
    by_where: dict[str, int] = {}
    by_agent: dict[str, int] = {}
    for c in recent:
        if c.kind in ("deploy", "measurement"):
            continue
        by_where[c.where or "not stated"] = by_where.get(c.where or "not stated", 0) + 1
        by_agent[c.agent] = by_agent.get(c.agent, 0) + 1
    return {"days": days, "total": sum(by_agent.values()), "by_where": by_where, "by_agent": by_agent,
            "releases": sum(1 for c in recent if c.kind == "release")}


def discord_text(changes: list[Change], *, agent: str = "", limit: int = 12, now: datetime | None = None) -> str:
    rows = [c for c in changes if c.kind not in ("deploy", "measurement")
            and (not agent or c.agent.lower() == agent.lower())]
    if not rows:
        return f"No changes found for {agent}." if agent else "No changes found."
    s = summary(rows, now=now)
    where = ", ".join(f"{w} {n}" for w, n in sorted(s["by_where"].items(), key=lambda kv: -kv[1]))
    lines = [f"**Changes{' to ' + agent if agent else ''}, last {s['days']} days: {s['total']}** (made in: {where})"]
    lines += [c.line()[:230] for c in rows[:limit]]
    return "\n".join(lines)[:1900]


class SeenStore:
    """Remembers which changes were already announced (my own evolve\\changes_seen.json)."""

    def __init__(self, path: Path, writer=None) -> None:
        self.path = Path(path)
        self._write = writer            # FileGuard.write_text when run inside Claudia
        data = read_json(self.path, {})
        self.keys: set[str] = set(data.get("seen", [])) if isinstance(data, dict) else set()
        self.primed: bool = bool(isinstance(data, dict) and data.get("primed"))

    def new(self, changes: list[Change]) -> list[Change]:
        """Changes not announced yet, oldest first. The very first run only memorises (no flood of old news)."""
        fresh = [c for c in changes if c.key not in self.keys and c.kind not in ("deploy", "measurement")]
        if not self.primed:
            self.mark(changes)
            return []
        return sorted(fresh, key=lambda c: c.when)

    def mark(self, changes: list[Change]) -> None:
        self.keys.update(c.key for c in changes)
        self.primed = True
        text = json.dumps({"primed": True, "seen": sorted(self.keys)[-5000:]}, indent=1)
        if self._write is not None:
            self._write(self.path, text)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(text, encoding="utf-8")
