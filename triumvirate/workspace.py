"""Project workspace: file I/O with locked paths, snapshots, diffs, and API summaries."""

from __future__ import annotations

import ast
import difflib
import hashlib
import os
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from triumvirate.protocol import ParsedOutput, ProtocolError, apply_pairs, normalize_path

IGNORED_DIRS = {".venv", "venv", "__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache",
                ".git", ".triumvirate", "node_modules", ".tox"}
IGNORED_SUFFIXES = {".pyc", ".pyo", ".log"}
# Never listed, rendered to a model, hashed, diffed or copied to a release: the sandbox's sentinel
# .env, the sandbox audit log, and pytest's junit output.
IGNORED_NAMES = {".env", ".sandbox_audit.jsonl", "junit.xml"}
MAX_FILE_BYTES = 2_000_000


def atomic_write_text(path: Path, text: str) -> None:
    """Write via a temporary file and an atomic replace, so a crash mid-write never leaves a half file."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    for attempt in range(1, 11):        # Windows refuses the replace while somebody (the window, a virus scanner) reads the file
        try:
            tmp.replace(path)
            return
        except PermissionError:
            if attempt == 10:
                raise
            time.sleep(0.02 * attempt)


class LockedPathError(Exception):
    pass


@dataclass
class ApplyResult:
    written: list[str] = field(default_factory=list)
    edited: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)

    @property
    def changed(self) -> list[str]:
        return self.written + self.edited + self.deleted

    def summary(self) -> str:
        parts = []
        if self.written:
            parts.append(f"wrote {len(self.written)}")
        if self.edited:
            parts.append(f"edited {len(self.edited)}")
        if self.deleted:
            parts.append(f"deleted {len(self.deleted)}")
        if self.errors:
            parts.append(f"{len(self.errors)} errors")
        return ", ".join(parts) or "no changes"


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


class Workspace:
    def __init__(self, root: Path, locked_prefixes: tuple[str, ...] = ()):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.locked_prefixes = tuple(locked_prefixes)

    # ---------------------------------------------------------------- basic I/O
    def _abs(self, rel: str) -> Path:
        rel = normalize_path(rel)
        p = (self.root / rel).resolve()
        if self.root.resolve() not in p.parents and p != self.root.resolve():
            raise ProtocolError(f"Path escapes the workspace: {rel}")
        return p

    def is_locked(self, rel: str) -> bool:
        # Resolve first so aliases on Windows cannot evade the same path's lock.
        target = self._abs(rel)
        return any(target == self._abs(pre) or self._abs(pre) in target.parents
                   for pre in self.locked_prefixes)

    def exists(self, rel: str) -> bool:
        return self._abs(rel).exists()

    def read(self, rel: str) -> str:
        return self._abs(rel).read_text(encoding="utf-8", errors="replace")

    def write(self, rel: str, content: str, *, force: bool = False) -> None:
        if not force and self.is_locked(rel):
            raise LockedPathError(f"{rel} is locked and cannot be changed by this stage")
        p = self._abs(rel)
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(content, encoding="utf-8", newline="\n")

    def delete(self, rel: str) -> None:
        if self.is_locked(rel):
            raise LockedPathError(f"{rel} is locked and cannot be deleted")
        p = self._abs(rel)
        if p.exists():
            p.unlink()

    def list_files(self, *, exclude_prefixes: tuple[str, ...] = ()) -> list[str]:
        out: list[str] = []
        # Prune dependencies before walking them; these inventories run at every stage.
        for base, dirs, files in os.walk(self.root):
            dirs[:] = [d for d in dirs if d not in IGNORED_DIRS]
            for name in files:
                p = Path(base) / name
                if not p.is_file() or p.suffix in IGNORED_SUFFIXES or name in IGNORED_NAMES:
                    continue
                rel = p.relative_to(self.root).as_posix()
                if not any(rel.startswith(x) for x in exclude_prefixes):
                    out.append(rel)
        return sorted(out)

    def python_files(self, *, exclude_prefixes: tuple[str, ...] = ()) -> list[str]:
        return [f for f in self.list_files(exclude_prefixes=exclude_prefixes) if f.endswith(".py")]

    # ---------------------------------------------------------------- model edits
    def apply(self, parsed: ParsedOutput, *, allowed_prefixes: tuple[str, ...] | None = None,
              summarised: set[str] | frozenset[str] | None = None) -> ApplyResult:
        """Apply a model's file blocks. `summarised` names files the model saw only as signature summaries in
        this round: a whole-file rewrite of one of those would replace real code with a reconstruction, so it
        is refused (EDIT blocks against it are refused too, since the exact text was not shown); the error
        names the file and the next round sends it in full."""
        res = ApplyResult()
        summarised = set(summarised or ())

        def allowed(path: str) -> bool:
            if allowed_prefixes is None:
                return True
            return any(path == a or path.startswith(a) for a in allowed_prefixes)

        for w in parsed.writes:
            try:
                if not allowed(w.path):
                    res.errors.append(f"{w.path}: outside the paths this stage may write")
                    continue
                if normalize_path(w.path) in summarised:
                    res.errors.append(f"{w.path}: you saw this file as a signature summary only, so it was not "
                                      "replaced; it will be sent in full next round - then use EDIT blocks")
                    continue
                if len(w.content.encode("utf-8")) > MAX_FILE_BYTES:
                    res.errors.append(f"{w.path}: file too large")
                    continue
                self.write(w.path, w.content)
                res.written.append(w.path)
            except (LockedPathError, ProtocolError) as exc:
                res.errors.append(str(exc))
            except OSError as exc:
                res.errors.append(f"{w.path}: could not be written ({exc.strerror or exc}); check the path")
        for e in parsed.edits:
            try:
                if not allowed(e.path):
                    res.errors.append(f"{e.path}: outside the paths this stage may write")
                    continue
                if self.is_locked(e.path):
                    raise LockedPathError(f"{e.path} is locked and cannot be changed by this stage")
                if not self.exists(e.path):
                    res.errors.append(f"{e.path}: cannot edit a file that does not exist")
                    continue
                if normalize_path(e.path) in summarised:
                    res.errors.append(f"{e.path}: you saw this file as a signature summary only, so the edit was "
                                      "not applied; it will be sent in full next round")
                    continue
                new, errs = apply_pairs(self.read(e.path), e.pairs)
                res.errors.extend(f"{e.path}: {x}" for x in errs)
                if errs:
                    # all or nothing: a half-applied edit leaves the file in a state no model has seen
                    res.errors.append(f"{e.path}: none of its {len(e.pairs)} edit(s) was applied because "
                                      f"{len(errs)} did not match; resend the whole file or exact search text")
                    continue
                if new != self.read(e.path):
                    self.write(e.path, new)
                    res.edited.append(e.path)
            except (LockedPathError, ProtocolError) as exc:
                res.errors.append(str(exc))
            except OSError as exc:
                res.errors.append(f"{e.path}: could not be edited ({exc.strerror or exc})")
        for d in parsed.deletes:
            try:
                if not allowed(d):
                    res.errors.append(f"{d}: outside the paths this stage may write")
                    continue
                if normalize_path(d) in summarised:
                    res.errors.append(f"{d}: you saw this file as a signature summary only, so it was not deleted; "
                                      "it will be sent in full next round")
                    continue
                self.delete(d)
                res.deleted.append(d)
            except (LockedPathError, ProtocolError) as exc:
                res.errors.append(str(exc))
            except OSError as exc:
                res.errors.append(f"{d}: could not be deleted ({exc.strerror or exc})")
        for inc in parsed.incomplete:
            res.errors.append(f"{inc}: block was incomplete or had an invalid path and was skipped")
        return res

    # ---------------------------------------------------------------- snapshots
    def snapshot(self, *, exclude_prefixes: tuple[str, ...] = ()) -> dict[str, str]:
        snap: dict[str, str] = {}
        for rel in self.list_files(exclude_prefixes=exclude_prefixes):
            try:
                snap[rel] = self.read(rel)
            except OSError:
                continue
        return snap

    def hashes(self, paths: list[str]) -> dict[str, str]:
        return {p: sha256_text(self.read(p)) for p in paths if self.exists(p)}

    def diff_since(self, snap: dict[str, str], *, exclude_prefixes: tuple[str, ...] = (),
                   max_chars: int = 60000) -> str:
        now = self.snapshot(exclude_prefixes=exclude_prefixes)
        chunks: list[str] = []
        for rel in sorted(set(snap) | set(now)):
            before, after = snap.get(rel), now.get(rel)
            if before == after:
                continue
            diff = difflib.unified_diff(
                (before or "").splitlines(keepends=True), (after or "").splitlines(keepends=True),
                fromfile=f"a/{rel}" if before is not None else "/dev/null",
                tofile=f"b/{rel}" if after is not None else "/dev/null", n=3)
            chunks.append("".join(diff))
        text = "\n".join(chunks)
        if len(text) > max_chars:
            text = text[:max_chars] + "\n... (diff truncated)\n"
        return text

    def changed_since(self, snap: dict[str, str]) -> list[str]:
        now = self.snapshot()
        return sorted(p for p in set(snap) | set(now) if snap.get(p) != now.get(p))

    # ---------------------------------------------------------------- context helpers
    def render_files(self, paths: list[str], *, max_chars: int = 160000) -> str:
        parts: list[str] = []
        total = 0
        for rel in paths:
            if not self.exists(rel):
                continue
            body = self.read(rel)
            block = f"### FILE: {rel}\n{body}\n"
            if total + len(block) > max_chars:
                parts.append(f"### FILE: {rel}\n(omitted to save space; summary below)\n{summarize_python(body) if rel.endswith('.py') else ''}\n")
                continue
            parts.append(block)
            total += len(block)
        return "\n".join(parts)

    def summaries(self, paths: list[str]) -> str:
        lines = []
        for rel in paths:
            if rel.endswith(".py") and self.exists(rel):
                lines.append(f"# {rel}\n{summarize_python(self.read(rel))}")
            elif self.exists(rel):
                lines.append(f"# {rel} ({len(self.read(rel))} chars)")
        return "\n".join(lines)

    def copy_to(self, dest: Path, *, exclude_prefixes: tuple[str, ...] = ()) -> None:
        for rel in self.list_files(exclude_prefixes=exclude_prefixes):
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(self.root / rel, target)


def summarize_python(source: str) -> str:
    """One line per public class/function with its signature and first docstring line."""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return f"(syntax error: {exc.msg} at line {exc.lineno})"
    out: list[str] = []

    def sig(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
        try:
            args = ast.unparse(node.args)
        except Exception:  # noqa: BLE001
            args = "..."
        ret = f" -> {ast.unparse(node.returns)}" if node.returns else ""
        prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
        return f"{prefix} {node.name}({args}){ret}"

    def doc(node) -> str:
        d = ast.get_docstring(node)
        return f"  # {d.strip().splitlines()[0][:100]}" if d else ""

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
            out.append(sig(node) + doc(node))
        elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
            out.append(f"class {node.name}:" + doc(node))
            for sub in node.body:
                if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)) and \
                        (not sub.name.startswith("_") or sub.name == "__init__"):
                    out.append("    " + sig(sub) + doc(sub))
        elif isinstance(node, ast.Assign) and all(isinstance(t, ast.Name) and t.id.isupper() for t in node.targets):
            out.append(f"{', '.join(t.id for t in node.targets)} = ...")
    return "\n".join(out) or "(no public definitions)"


def python_imports(source: str, *, module: str = "") -> set[str]:
    """Dotted module names a Python source imports, absolute and relative.

    `module` is the importing file's own dotted name ('pkg.sub.core'); relative imports are resolved against
    its package, so `from .util import clean` in pkg/core.py yields {'pkg.util', 'pkg.util.clean'} and
    `from . import helpers` yields {'pkg', 'pkg.helpers'}. Used to pull a failing file's direct neighbours into
    a fix prompt in full while the rest of the project is sent as signatures only (v1.2 token economy)."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return set()
    package_parts = module.split(".")[:-1] if module else []
    out: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                out.add(alias.name)
        elif isinstance(node, ast.ImportFrom):
            mod = node.module or ""
            if node.level:
                base = package_parts[:max(0, len(package_parts) - (node.level - 1))]
                mod = ".".join(base + ([mod] if mod else []))
            if mod:
                out.add(mod)
            for alias in node.names:
                out.add(f"{mod}.{alias.name}" if mod else alias.name)
    return out


def module_name(rel_path: str) -> str:
    """'pkg/sub/mod.py' -> 'pkg.sub.mod'; 'pkg/__init__.py' -> 'pkg'."""
    parts = rel_path[:-3].split("/") if rel_path.endswith(".py") else rel_path.split("/")
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts)


def list_test_cases(source: str) -> list[str]:
    """Names and first docstring lines of test functions in a test module."""
    try:
        tree = ast.parse(source)
    except SyntaxError as exc:
        return [f"(syntax error: {exc.msg} at line {exc.lineno})"]
    items = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            if _is_fixture(node):
                continue   # a fixture named test_* (e.g. 'test_environment') is never collected by pytest
            d = ast.get_docstring(node)
            items.append(node.name + (f": {d.strip().splitlines()[0][:120]}" if d else ""))
    return items


def _is_fixture(node: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    """True when the function carries a pytest fixture decorator (@pytest.fixture, @fixture(...))."""
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        name = target.attr if isinstance(target, ast.Attribute) else getattr(target, "id", "")
        if name == "fixture":
            return True
    return False
