"""What takes the room on the disk: for each agent its versions, backups, logs and records. No AI, no cost. 4.56.0.

Every new version is a whole new folder, and nothing ever takes the old ones away. This counts them and says which ones do not
run any more, and whether a backup of each one opens. It only looks: no file is opened but the backups, and nothing is deleted.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterable

from . import vault
from .fleet import release_folders, version_key, version_of

SECONDS = 60.0                     # a look stops after this long, and then says "at least"
_LINK = 0x400                      # Windows: this folder is a pointer to another place, so what is in it is counted there


@dataclass
class Version:
    path: Path
    version: str
    kind: str                      # running, before (the way back), older, newer
    size: int
    kept: bool = False             # a backup of it opens


@dataclass
class Share:
    """One agent's part of the disk."""
    agent: str
    home: Path
    versions: list[Version] = field(default_factory=list)          # newest first
    backups: int = 0
    logs: int = 0
    records: int = 0

    def of(self, kind: str) -> int:
        return sum(v.size for v in self.versions if v.kind == kind)

    @property
    def total(self) -> int:
        return sum(v.size for v in self.versions) + self.backups + self.logs + self.records

    @property
    def unused(self) -> list[Version]:
        """Older than the one to go back to. The newest backup and the version before stay the way back."""
        return [v for v in self.versions if v.kind == "older"]

    def parts(self) -> list[tuple[str, int]]:
        rows = [("The running version", self.of("running")), ("The version before it", self.of("before")), ("Older versions", self.of("older")),
                ("Newer, not switched on", self.of("newer")), ("Backups", self.backups), ("Logs", self.logs), ("Records and settings", self.records)]
        return [(k, v) for k, v in rows if v]

    def words(self) -> str:
        n = len(self.unused)
        return f"{n} old version{'s' if n != 1 else ''}, {vault.size_text(self.of('older'))}" if n else "No old versions"


@dataclass
class Room:
    shares: list[Share]                                            # the largest first
    others: list[tuple[str, int]] = field(default_factory=list)    # what else lies in the same folder, the largest first
    disk: tuple[int, int] | None = None                            # (free, total) bytes
    whole: bool = True                                             # False: the time was up before everything was counted
    closed: int = 0                                                # folders that could not be looked into

    @property
    def total(self) -> int:
        return sum(s.total for s in self.shares) + sum(n for _, n in self.others)

    @property
    def unused(self) -> int:
        return sum(s.of("older") for s in self.shares)

    @property
    def count(self) -> int:
        return sum(len(s.unused) for s in self.shares)

    def verdict(self) -> str:
        least = "" if self.whole else "at least "
        if not self.count:
            return f"No old versions lie about. Everything together takes {least}{vault.size_text(self.total)}."
        return f"{self.count} old version{'s that do not run any more take' if self.count != 1 else ' that does not run any more takes'} {least}{vault.size_text(self.unused)} of {vault.size_text(self.total)}."


class _Scale:
    """Adds up sizes. A folder that was counted once is not counted again."""

    def __init__(self, seconds: float, clock: Callable[[], float]):
        self.clock, self.until = clock, clock() + seconds
        self.whole, self.closed = True, 0
        self.done: set[str] = set()

    def weigh(self, root: Path) -> tuple[int, int]:
        """(bytes, bytes of these that are logs) under a folder."""
        total = logs = 0
        key = os.path.normcase(str(root))
        if key in self.done:
            return 0, 0
        self.done.add(key)
        todo = [(str(root), False)]
        while todo:
            if self.clock() > self.until:
                self.whole = False
                break
            folder, is_log = todo.pop()
            try:
                with os.scandir(folder) as found:
                    for e in found:
                        try:
                            if e.is_symlink():
                                continue
                            st = e.stat(follow_symlinks=False)
                            if e.is_dir(follow_symlinks=False):
                                if not getattr(st, "st_file_attributes", 0) & _LINK and os.path.normcase(e.path) not in self.done:
                                    todo.append((e.path, is_log or e.name.lower() in ("log", "logs")))
                            else:
                                total += st.st_size
                                if is_log or ".log" in e.name.lower():
                                    logs += st.st_size
                        except OSError:
                            continue
            except FileNotFoundError:
                continue
            except OSError:
                self.closed += 1
        return total, logs


def _kind(folder: Path, code: Path, version: str, running: str, before: str) -> str:
    if folder == code:
        return "running"
    if not running:
        return "older" if version != before else "before"
    return "newer" if version_key(version) > version_key(running) else "before" if version == before else "older"


def look(agents: Iterable[tuple[str, Path, Path]], root: Path, backups: Path, seconds: float = SECONDS, clock: Callable[[], float] = time.monotonic) -> Room:
    """`agents` as (name, home, code). `root` is the folder that holds them all."""
    scale, shares = _Scale(seconds, clock), []
    agents = [(name, Path(home), Path(code)) for name, home, code in agents]
    for name, home, code in agents:                                # first every version, so that none is counted as a part of something else
        share = Share(name, home)
        folders = release_folders(home)
        running = version_of(code)
        older = [version_of(f) for f in folders if f != code and (not running or version_key(version_of(f)) < version_key(running))]
        good = {b.version for b in vault.shelf(name, Path(backups) / name, read=True).backups if b.good}
        for f in reversed(folders):
            v = version_of(f)
            size, logs = scale.weigh(f)
            share.logs += logs
            share.versions.append(Version(f, v, _kind(f, code, v, running, older[-1] if older else ""), size - logs, v in good))
        shares.append(share)
    for share, (name, home, code) in zip(shares, agents):
        share.backups = scale.weigh(Path(backups) / name)[0]
        if home.is_dir():
            size, logs = scale.weigh(home)
            share.logs += logs
            if code == home:                                       # an agent without version folders: its folder is the program
                share.versions.append(Version(home, version_of(home), "running", size - logs))
            else:
                share.records = size - logs
    others = []
    try:
        rest = sorted(p for p in Path(root).iterdir() if p.is_dir() and not p.is_symlink())
    except OSError:
        rest = []
    for p in rest:
        size = scale.weigh(p)[0]
        if size:
            others.append((p.name, size))
    return Room(sorted(shares, key=lambda s: -s.total), sorted(others, key=lambda o: -o[1]), vault.room(root), scale.whole, scale.closed)


def text(r: Room) -> str:
    """For the command line."""
    out = [r.verdict()]
    for s in r.shares:
        out.append(f"{s.agent}: {vault.size_text(s.total)}. {s.words()}." + "".join(f"\n    {v.version}  {vault.size_text(v.size)}  {'a backup of it opens' if v.kept else 'NO good backup'}" for v in s.unused))
    if r.others:
        out.append("Also there: " + ", ".join(f"{name} {vault.size_text(size)}" for name, size in r.others[:8]))
    if r.disk:
        out.append(f"{vault.size_text(r.disk[0])} of {vault.size_text(r.disk[1])} free on that disk.")
    if r.closed:
        out.append(f"{r.closed} folder{'s' if r.closed != 1 else ''} could not be looked into.")
    return "\n".join(out)
