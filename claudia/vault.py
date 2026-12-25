"""The backups: which there are, whether each one opens, and room for the next. No AI, no cost. 4.21.0.

Before a version is replaced it is packed into a zip, `backups/<agent>/<agent>_v1.2.3_<date>.zip`. Nobody ever opened one
to see whether it was any good. This reads every file in every zip against the checksum stored beside it, which finds a
zip that was cut short or has gone bad on the disk. A zip that has not changed is read once and not again.

A backup is the version's own folder: keys (.env) are always left out, and so is anything an agent keeps outside that folder,
such as its records. A copy taken out of a zip therefore needs its keys before it can run.
"""

from __future__ import annotations

import logging
import re
import shutil
import zipfile
import zlib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

log = logging.getLogger(__name__)

GB = 1024 ** 3
LOW = 5 * GB                       # less room than this is worth a word
UNPACKED = "unpacked"              # copies taken out of a zip to look at
_VERSION = re.compile(r"_v(\d+(?:\.\d+)+)")
_DATE = re.compile(r"_(\d{4}-\d\d-\d\d)_(\d{6})")
_known: dict[str, tuple[tuple, str, int]] = {}         # path -> (size and time, what is wrong with it, files)


@dataclass
class Backup:
    path: Path
    version: str
    made: datetime
    size: int
    files: int = 0
    wrong: str | None = None       # "" = every file opens; None = not read yet

    @property
    def good(self) -> bool:
        return self.wrong == ""


@dataclass
class Shelf:
    """One agent's backups, newest first."""
    agent: str
    running: str = ""
    backups: list[Backup] = field(default_factory=list)

    @property
    def damaged(self) -> list[Backup]:
        return [b for b in self.backups if b.wrong]

    @property
    def safe(self) -> bool:
        """There is a good backup of the version that runs now, or nothing runs."""
        return not self.running.strip("?") or any(b.good and b.version == self.running for b in self.backups)

    @property
    def size(self) -> int:
        return sum(b.size for b in self.backups)

    @property
    def tone(self) -> str:
        if not self.backups:
            return "muted"
        return "bad" if not any(b.good or b.wrong is None for b in self.backups) else "warn" if self.damaged else "good"

    def words(self) -> str:
        n, hurt = len(self.backups), len(self.damaged)
        if not n:
            return "No backup yet. One is made before a version is replaced."
        if hurt == n:
            return "The only backup is damaged." if n == 1 else f"All {n} backups are damaged."
        have = f"{n} backup{'s' if n != 1 else ''}"
        return f"{have}, {hurt} damaged" if hurt else f"{have}, {'it opens' if n == 1 else 'all open'}" if all(b.good for b in self.backups) else have


def test(path: Path) -> tuple[str, int]:
    """(what is wrong with this zip, how many files it holds). "" means that every file in it was read and is whole."""
    path = Path(path)
    try:
        st = path.stat()
    except OSError:
        return "It is gone.", 0
    mark, had = (st.st_size, st.st_mtime_ns), _known.get(str(path))
    if had and had[0] == mark:
        return had[1], had[2]
    wrong, files = "", 0
    try:
        with zipfile.ZipFile(path) as z:
            files = sum(1 for i in z.infolist() if not i.is_dir())
            first = z.testzip()
            wrong = f"{first} in it is damaged." if first else "" if files else "There is nothing in it."
    except zipfile.BadZipFile as exc:
        wrong = "It was cut short." if "not a zip" in str(exc).lower() else "It is damaged."
    except (zlib.error, EOFError, RuntimeError, NotImplementedError, ValueError):
        wrong = "It is damaged."
    except OSError as exc:
        return f"It could not be read ({exc.__class__.__name__}).", files          # may be locked for a moment: not remembered
    _known[str(path)] = (mark, wrong, files)
    return wrong, files


def _backup(path: Path, read: bool) -> Backup | None:
    try:
        st = path.stat()
    except OSError:
        return None
    made = datetime.fromtimestamp(st.st_mtime, timezone.utc)
    m = _DATE.search(path.name)
    if m:                          # the name says when it was made, also after it was copied to another disk
        try:
            made = datetime.strptime(f"{m[1]} {m[2]}", "%Y-%m-%d %H%M%S").replace(tzinfo=timezone.utc)
        except ValueError:
            pass
    v = _VERSION.search(path.name)
    out = Backup(path, v[1] if v else "", made, st.st_size)
    if read:
        out.wrong, out.files = test(path)
    return out


def shelf(agent: str, folder: Path, running: str = "", read: bool = True) -> Shelf:
    try:
        zips = [p for p in Path(folder).glob("*.zip") if p.is_file()]
    except OSError:
        zips = []
    found = [b for b in (_backup(p, read) for p in zips) if b]
    return Shelf(agent, running, sorted(found, key=lambda b: (b.made, b.path.name), reverse=True))


def shelves(agents: Iterable[tuple[str, str]], folder: Path, read: bool = True) -> list[Shelf]:
    """One shelf for every agent, given as (name, running version)."""
    return [shelf(name, Path(folder) / name, version, read) for name, version in agents]


def everyone(agents: Iterable[tuple[str, str]], folder: Path) -> list[tuple[str, str]]:
    """The fleet, and after it who left but still has backups."""
    out = list(agents)
    have = {n.lower() for n, _ in out}
    try:
        old = sorted((p.name for p in Path(folder).iterdir() if p.is_dir() and p.name.lower() not in have and next(p.glob("*.zip"), None)), key=str.lower)
    except OSError:
        old = []
    return out + [(n, "") for n in old]


def make_missing(agents: Iterable[tuple[str, str, Path]], folder: Path, guard: Any, now: datetime) -> str:
    """4.67.0: pack every agent whose running version has no good backup yet. agents: (name, running version, code folder).
    One that fails does not keep the next from being packed; a nearly full disk ends it."""
    made, had, failed = [], 0, []
    for name, version, code in agents:
        if shelf(name, Path(folder) / name, version).safe:
            had += 1
            continue
        if tight(room(folder)):
            failed.append(f"{name}: only {size_text(room(folder)[0])} free on that disk, so I stopped here.")
            break
        try:
            got = make(name, version, code, folder, guard, now)
        except (OSError, ValueError) as exc:
            failed.append(f"{name}: " + (str(exc) if isinstance(exc, ValueError) else f"{exc.strerror or exc.__class__.__name__}. Nothing was changed."))
            continue
        made.append(f"{name} {version}" + (f", {size_text(got.size)}" if got else ""))
    dry = "[DRY RUN] Would pack" if getattr(guard, "dry_run", False) else "Packed"
    hurt = f" {len(failed)} could not be packed." if failed else ""
    out = [f"{dry} {len(made)}, and {'it opens' if len(made) == 1 else 'each one opens'}. Keys are left out.{hurt}" if dry == "Packed" else f"{dry} {len(made)}; nothing was written."] if made else []
    out += [f"- {x}" for x in made]
    if had:
        out.append(f"{had} agent{' has' if had == 1 else 's have'} a good backup of what runs now already.")
    if failed:
        out += ["No backup of:", *(f"- {x}" for x in failed)]
    return "\n".join(out)[:1900] or "There is no agent here to pack."


def room(folder: Path) -> tuple[int, int] | None:
    """(free, total) bytes on the disk that holds this folder, or the nearest one above it that exists."""
    for p in (Path(folder), *Path(folder).parents):
        try:
            u = shutil.disk_usage(p)
            return u.free, u.total
        except OSError:
            continue
    return None


def size_text(n: float) -> str:
    for unit, step in (("TB", 1024 ** 4), ("GB", GB), ("MB", 1024 ** 2), ("KB", 1024)):
        if n >= step:
            v = n / step
            return f"{v:.1f} {unit}" if v < 10 else f"{v:,.0f} {unit}"
    return f"{int(n)} bytes"


def tight(space: tuple[int, int] | None) -> bool:
    return bool(space) and space[0] < LOW


# --------------------------------------------------------------------------------------- making and opening one
def make(agent: str, version: str, code: Path, folder: Path, guard: Any, now: datetime) -> Backup | None:
    """Pack an agent's running version now, and read it back. None in a rehearsal. Raises ValueError when it is no good."""
    code = Path(code)
    if not code.is_dir():
        raise ValueError(f"{agent}'s folder is not there: {code}")
    if not any(p.is_file() for p in code.rglob("*")):           # an empty zip would only look like a backup
        raise ValueError(f"There is nothing in {agent}'s folder to pack.")
    stamp = now.astimezone(timezone.utc)
    dest = Path(folder) / agent / f"{agent}_v{version or '0.0.0'}_{stamp:%Y-%m-%d_%H%M%S}.zip"
    guard.zip_folder(code, dest)
    if getattr(guard, "dry_run", False) or not dest.is_file():
        return None
    out = _backup(dest, True)
    if out is None or out.wrong:
        raise ValueError(f"{agent}'s backup is no good. {out.wrong if out else 'It is gone.'}")
    return out


def unpack(path: Path) -> Path:
    """Take a copy out of a zip, beside it, to look at or to copy files from. Changes no agent. Returns the new folder."""
    path = Path(path)
    wrong, _ = test(path)
    if wrong:
        raise ValueError(wrong)
    base = path.parent / UNPACKED
    dest, n = base / path.stem, 1
    while dest.exists():
        n += 1
        dest = base / f"{path.stem} ({n})"
    with zipfile.ZipFile(path) as z:
        need = sum(i.file_size for i in z.infolist())
        space = room(path.parent)
        if space and space[0] < need + GB // 4:
            raise ValueError(f"Not enough room: it needs {size_text(need)}, and {size_text(space[0])} is free.")
        for i in z.infolist():             # a name that climbs out of the folder means that this is not one of her zips
            part = Path(i.filename.replace("\\", "/"))
            if part.is_absolute() or ".." in part.parts or ":" in i.filename:
                raise ValueError(f"It holds a file with a name that is not allowed: {i.filename[:80]}")
        dest.mkdir(parents=True)
        z.extractall(dest)
    return dest


# --------------------------------------------------------------------------------------- in words
def text(rows: list[Shelf], space: tuple[int, int] | None, now: datetime, name: str = "") -> str:
    """For Discord and the command line."""
    if name:
        s = rows[0]
        out = [f"**{s.agent}: {s.words()}**"]
        for b in s.backups[:15]:
            out.append(f"{b.version or b.path.stem}  {b.made.astimezone():%b %d, %Y}  {size_text(b.size)}" + (f"  damaged: {b.wrong}" if b.wrong else ""))
        if s.backups:
            out.append(f"`!rollback {s.agent} <version>` goes back to one.")
        return "\n".join(out)[:1900]
    n, hurt = sum(len(s.backups) for s in rows), sum(len(s.damaged) for s in rows)
    if not n:
        out = ["**No backups yet.** One is made before a version is replaced, or now with `!backup <agent>` or `!backup all`."]
    else:
        out = [f"**{n} backup{'s' if n != 1 else ''}, {f'{hurt} damaged' if hurt else 'it opens' if n == 1 else 'all of them open'}**, {size_text(sum(s.size for s in rows))} together."]
        for s in rows:
            new = next((b for b in s.backups if not b.wrong), None)
            out.append(f"{s.agent}: {s.words()}" + (f". Newest good one: {new.version or new.path.stem}, {new.made.astimezone():%b %d}." if new else ""))
        open_ = [f"{s.agent} {s.running}" for s in rows if not s.safe]
        if open_:
            out.append(f"No good backup of what runs now: {', '.join(open_)}. `!backup all` makes them.")
    if space:
        out.append(f"{size_text(space[0])} of {size_text(space[1])} free on that disk." + (" That is little: a backup or a build may not fit." if tight(space) else ""))
    return "\n".join(out)[:1900]


def tick(agents: Iterable[tuple[str, str]], folder: Path, now: datetime) -> list[tuple[str, str]]:
    """The daily look: (key, message) for what needs a word. Nothing to say when everything is fine."""
    out = []
    for s in shelves(agents, folder):
        for b in s.damaged:
            new = next((g for g in s.backups if g.good), None)
            out.append((f"backup-bad:{b.path.name}:{b.size}", f"🟡 {s.agent}'s backup of {b.version or b.path.name} is damaged. {b.wrong} " + (
                f"{new.version} from {new.made.astimezone():%b %d} is good." if new else f"There is no good one. `!backup {s.agent}` makes one now.")))
    space = room(folder)
    if tight(space):
        week = f"{now:%G-%V}"
        out.append((f"disk-low:{week}", f"🟡 Only {size_text(space[0])} free on the disk with the backups. A backup, a build or a log may stop fitting."))
    return out
