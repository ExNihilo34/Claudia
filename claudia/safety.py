"""Write allowlist (FileGuard) and secret redaction.

Every file write Claudia makes goes through FileGuard. Allowed:
- Claudia's own folder: state.json, logs/, proposals/, evolve/
- the backups folder
- each registered agent's CURRENT file and CHANGELOG.md
- files that an agent's registry entry marks as editable
- extra internal folders given explicitly, such as the Triumvirate specs folder

Never allowed:
- config/locked.toml itself
- any path matching a locked pattern. Claudia's own state, logs, proposals and evolve
  folders and the backups folder are exempt from this rule.

Under dry-run, writes outside Claudia's own folder and the internal folders are only
reported to on_intent and are not performed.
"""

from __future__ import annotations

import logging
import os
import re
import tempfile
import zipfile
from collections import deque
from pathlib import Path
from typing import Any, Callable, Iterable

from claudia import files, tiers

log = logging.getLogger(__name__)

OWN_SUBDIRS = ("logs", "proposals", "evolve", "notes")
# 3.3.2: state_cards.json joins the list. It is Claudia's own note of which Discord message carries which proposal's
# buttons (claudia.discord_io.CardIndex, in her home folder next to state.json). It was never on the list, so every
# save since 3.0.0 was refused ("outside Claudia's allowed write paths") and the note was lost at each restart.
OWN_FILES = ("state.json", "state_cards.json")

_SECRET_NAME_RE = re.compile(
    r"(^\.env($|\.)|token|secret|\.pem$|\.key$|\.pfx$|\.p12$|\.crt$|cookie|session|"
    r"\.pickle$|\.pkl$|auth.*\.json$|credential)", re.I)

_REDACT_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{16,}"),
    re.compile(r"\b[MN][A-Za-z\d_-]{20,}\.[A-Za-z\d_-]{5,}\.[A-Za-z\d_-]{20,}\b"),
    re.compile(r"https://(?:\w+\.)?discord(?:app)?\.com/api/webhooks/\S+", re.I),
    re.compile(r"\b(?:AKIA|AIza)[A-Za-z0-9_\-]{16,}"),
    re.compile(r"(?i)\b((?:api[_-]?key|token|secret|password|passwd|bearer)\s*[:=]\s*)(\S+)"),
    re.compile(r"\b[A-Fa-f0-9]{40,}\b"),
]


def redact(text: str) -> str:
    """Replace anything that looks like a key, token or webhook with [REDACTED]."""
    out = str(text)
    # 4.7.0: first the shapes the builder knows, which include keys kept the way settings files keep them ("api_key": "...",
    # broker_token: ..., API_KEY: str = "...") and whole private-key blocks. One list,
    # so a new shape helps both. First, because the loose pattern below would blank only the "str" in API_KEY: str = "...".
    from triumvirate.attachments import redact as settings_redact
    out = settings_redact(out)
    for pat in _REDACT_PATTERNS:
        if pat.groups:
            out = pat.sub(lambda m: m.group(1) + "[REDACTED]", out)
        else:
            out = pat.sub("[REDACTED]", out)
    for value in _own_keys():
        out = out.replace(value, "[REDACTED]")
    return out


_env_seen: tuple[dict, list[str]] | None = None


def _own_keys() -> list[str]:
    """The keys in this program's own environment. 4.28.0: looked for again only when the environment has changed; a log has
    thousands of lines and each one comes through here."""
    global _env_seen
    raw = getattr(os.environ, "_data", None)          # the plain dictionary behind os.environ: comparing it costs almost nothing
    seen = _env_seen
    if seen is not None and raw is not None and seen[0] == raw:
        return seen[1]
    kept = dict(raw) if raw is not None else {}
    keys = [v for n, v in os.environ.items() if v and len(v) >= 12 and any(k in n.upper() for k in ("KEY", "TOKEN", "SECRET"))]
    if raw is not None:
        _env_seen = (kept, keys)
    return keys


def is_secret_file(path: Path) -> bool:
    return bool(_SECRET_NAME_RE.search(Path(path).name))


class WriteRefused(Exception):
    """A write outside the allowlist or onto a locked path was attempted."""


def _res(p: Path) -> Path:
    return Path(os.path.abspath(Path(p)))


def _under(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def _same(a: Path, b: Path) -> bool:
    return os.path.normcase(str(a)) == os.path.normcase(str(b))


class FileGuard:
    def __init__(self, base: Path, backups_dir: Path, registry: Any = None, *,
                 config_dir: Path | None = None, extra_dirs: Iterable[Path] = (),
                 dry_run: bool = False,
                 on_intent: Callable[[str, Path], None] | None = None) -> None:
        self.base = _res(base)
        self.backups_dir = _res(backups_dir)
        self.registry = registry
        self.config_dir = _res(config_dir) if config_dir else self.base / "config"
        self.extra_dirs = [_res(d) for d in extra_dirs]
        self.dry_run = dry_run
        self.on_intent = on_intent
        self.touched: deque[Path] = deque(maxlen=200)      # the last ones; it grew for as long as she ran until 4.76.1
        self._locked = tiers.locked_patterns(self.config_dir)

    # ---------------------------------------------------------------- policy
    def _own(self, p: Path) -> bool:
        if any(_same(p, self.base / f) for f in OWN_FILES):
            return True
        return any(_under(p, self.base / d) for d in OWN_SUBDIRS)

    def _internal(self, p: Path) -> bool:
        return self._own(p) or any(_under(p, d) for d in self.extra_dirs)

    def _agent_files(self) -> list[Path]:
        out: list[Path] = []
        if self.registry is None:
            return out
        for name in self.registry.fleet():
            try:
                e = self.registry.get(name)
            except Exception:  # noqa: BLE001 - incomplete entries contribute nothing
                continue
            folders = []
            folder = getattr(e, "folder", None)
            if folder:
                folders.append(_res(Path(folder)))
            try:
                folders.append(_res(e.current_folder()))
            except Exception:  # noqa: BLE001
                pass
            for f in folders:
                out.append(f / "CURRENT")
                out.append(f / "CHANGELOG.md")
            editable = getattr(e, "editable", None) or {}
            for spec in editable.values():
                fname = spec.get("file") if isinstance(spec, dict) else getattr(spec, "file", None)
                if not fname:
                    continue
                fp = Path(fname)
                if fp.is_absolute():
                    out.append(_res(fp))
                else:
                    out.extend(_res(f / fp) for f in folders)
        return out

    def check(self, path: Path) -> Path:
        p = _res(path)
        if _same(p, self.config_dir / "locked.toml") or p.name.lower() == "locked.toml":
            raise WriteRefused(f"refused: {p} is the locked list and is never modified")
        if self._internal(p):
            return p
        if _under(p, self.backups_dir):
            return p
        if not any(_same(p, a) for a in self._agent_files()):
            raise WriteRefused(f"refused: {p} is outside Claudia's allowed write paths")
        if _under(p, self.base):
            rel = p.relative_to(self.base).as_posix()
            pat = tiers.first_locked_match(rel, self._locked)
        else:
            pat = tiers.first_locked_match(str(p), self._locked)
        if pat is not None:
            raise WriteRefused(f"refused: {p} matches locked pattern '{pat}'")
        return p

    def _perform(self, kind: str, p: Path) -> bool:
        self.touched.append(p)
        if self.dry_run and not self._internal(p):
            log.info("DRY RUN: would %s %s", kind, p)
            if self.on_intent:
                self.on_intent(kind, p)
            return False
        return True

    # ---------------------------------------------------------------- writes
    def write_text(self, path: Path, text: str) -> None:
        p = self.check(path)
        if not self._perform("write", p):
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".tmp_", dir=str(p.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                fh.write(text)
            files.swap(tmp, p)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def append(self, path: Path, text: str) -> None:
        p = self.check(path)
        if not self._perform("append", p):
            return
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8", newline="") as fh:
            fh.write(text)

    def unlink(self, path: Path) -> None:
        p = self.check(path)
        if not self._perform("delete", p):
            return
        try:
            p.unlink()
        except FileNotFoundError:
            pass

    def zip_folder(self, src: Path, dest: Path) -> int:
        """Zip src into dest, skipping secret files and .venv. Returns the file count."""
        p = self.check(dest)
        src = _res(src)
        if not self._perform("zip", p):
            return 0
        p.parent.mkdir(parents=True, exist_ok=True)
        count = 0
        tmp = p.with_name(p.name + ".partial")
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
            if src.is_dir():
                for f in sorted(src.rglob("*")):
                    rel = f.relative_to(src)
                    if any(part in (".venv", "__pycache__", ".git") for part in rel.parts):
                        continue
                    if not f.is_file() or any(is_secret_file(Path(part)) for part in rel.parts):
                        continue
                    zf.write(f, rel.as_posix())
                    count += 1
        files.swap(tmp, p)
        return count
