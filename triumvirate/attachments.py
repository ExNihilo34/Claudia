"""Files attached to the planning conversation.

Supports:
  * existing agent folders or scripts (a previous build to improve - becomes the starting code),
  * documents (.md .txt .pdf .docx .html ...) used as reference material,
  * data files (.csv .json .jsonl ...) copied into the new agent's data/ folder,
  * other code used as reference.

Token economy: the council sees a short digest every turn; the full text is read once by a
cheap long-context model (the attachment analyst), and later stages get only bounded excerpts.

Safety: secret files (.env, keys, certificates) are never read, and anything that looks like an
API key or webhook URL is redacted before text leaves your computer.
"""

from __future__ import annotations

import json
import re
import shutil
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from triumvirate.workspace import IGNORED_DIRS, summarize_python

CODE_SUFFIXES = {".py", ".pyi", ".js", ".ts", ".ps1", ".bat", ".cmd", ".sh", ".sql", ".ipynb"}
CONFIG_SUFFIXES = {".toml", ".yaml", ".yml", ".ini", ".cfg", ".conf", ".example", ".sample"}
DATA_SUFFIXES = {".csv", ".tsv", ".json", ".jsonl", ".parquet", ".xlsx", ".xls", ".feather"}
DOC_SUFFIXES = {".md", ".txt", ".rst", ".pdf", ".docx", ".html", ".htm", ".log"}
BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".gif", ".bmp", ".ico", ".zip", ".exe", ".dll", ".pyd",
                   ".so", ".whl", ".gz", ".7z", ".mp3", ".mp4", ".wav", ".db", ".sqlite"}
SKIP_DIRS = IGNORED_DIRS | {"runs", "dist", "build", "site-packages", ".idea", ".vscode"}

_SAFE_SECRET_SUFFIXES = (".example", ".sample", ".template")
_SECRET_NAME = re.compile(
    r"(^\.env($|\.)|^secrets?\b|credential|password|^id_rsa|^id_ed25519|\.pem$|\.key$|\.pfx$|\.p12$|"
    r"^token(s)?(\.|$)|service[-_]?account.*\.json$|\.(pickle|pkl|netrc|pypirc|npmrc)$|^_?netrc$|^auth\.json$|"
    r"^\.?(aws|azure|gcloud)[-_]?(credentials|config)$|\.session$|cookies\.(txt|json)$)", re.I)

_KEY_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]{10,}"),
    re.compile(r"sk-(?:proj-)?[A-Za-z0-9_\-]{20,}"),
    re.compile(r"AIza[0-9A-Za-z_\-]{30,}"),
    re.compile(r"xox[abprs]-[A-Za-z0-9\-]{10,}"),
    re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/\S+"),
    re.compile(r"https://hooks\.slack\.com/services/\S+"),
    re.compile(r"(?i)\b((?:api[_-]?key|secret|token|password|passwd|bearer)\s*[=:]\s*['\"]?)([A-Za-z0-9_\-\.\/+]{16,})"),
]


def is_secret_file(path: Path) -> bool:
    name = path.name
    if name.lower().endswith(_SAFE_SECRET_SUFFIXES):
        return False
    return bool(_SECRET_NAME.search(name))


def redact(text: str) -> str:
    for pat in _KEY_PATTERNS[:-1]:
        text = pat.sub("[REDACTED]", text)
    return _KEY_PATTERNS[-1].sub(lambda m: m.group(1) + "[REDACTED]", text)


def classify(path: Path) -> str:
    suf = path.suffix.lower()
    if path.name.lower() in {"requirements.txt", "dockerfile", "makefile"}:
        return "config"
    if suf in CODE_SUFFIXES:
        return "code"
    if suf in DATA_SUFFIXES:
        return "data"
    if suf in DOC_SUFFIXES:
        return "doc"
    if suf in CONFIG_SUFFIXES or path.name.startswith(".env."):
        return "config"
    if suf in BINARY_SUFFIXES:
        return "binary"
    return "other"


def _read_pdf(path: Path) -> tuple[str | None, str]:
    try:
        from pypdf import PdfReader  # optional dependency
    except ImportError:
        return None, "PDF text needs the optional package pypdf (pip install pypdf)"
    try:
        reader = PdfReader(str(path))
        text = "\n".join((p.extract_text() or "") for p in reader.pages[:200])
        return text, f"{len(reader.pages)} pages"
    except Exception as exc:  # noqa: BLE001
        return None, f"could not read PDF: {exc}"


def _read_docx(path: Path) -> tuple[str | None, str]:
    try:
        with zipfile.ZipFile(path) as zf:
            xml = zf.read("word/document.xml").decode("utf-8", "replace")
    except (KeyError, zipfile.BadZipFile, OSError) as exc:
        return None, f"could not read Word file: {exc}"
    xml = re.sub(r"</w:p>", "\n", xml)
    text = re.sub(r"<[^>]+>", "", xml)
    return re.sub(r"\n{3,}", "\n\n", text), "Word document"


def _read_text(path: Path) -> tuple[str | None, str]:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        return None, f"could not read: {exc}"
    if b"\x00" in raw[:4096]:
        return None, "binary file"
    return raw.decode("utf-8", errors="replace"), ""


@dataclass
class AttachedFile:
    rel: str
    path: Path
    kind: str
    size: int
    text: str | None = None
    note: str = ""


@dataclass
class Attachment:
    source: Path
    label: str
    files: list[AttachedFile] = field(default_factory=list)
    is_agent: bool = False
    spec: dict | None = None
    package: str | None = None
    skipped_secrets: list[str] = field(default_factory=list)

    @property
    def heldout_dir(self) -> Path | None:
        d = self.source / "evals" / "heldout"
        return d if self.source.is_dir() and d.is_dir() else None

    def total_chars(self) -> int:
        return sum(len(f.text or "") for f in self.files)


class AttachmentError(Exception):
    pass


def _detect_agent(root: Path, files: list[AttachedFile]) -> tuple[bool, str | None, dict | None]:
    spec = None
    spec_file = root / "docs" / "spec.json"
    if root.is_dir() and spec_file.exists():
        try:
            spec = json.loads(spec_file.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            spec = None
    if root.is_file():
        text = (files[0].text or "") if files else ""
        is_agent = root.suffix == ".py" and ("__main__" in text or "def main" in text)
        return is_agent, None, None
    py = [f for f in files if f.rel.endswith(".py")]
    packages = sorted({f.rel.split("/")[0] for f in py if f.rel.endswith("/__init__.py") and f.rel.count("/") == 1})
    package = (spec or {}).get("package") or (packages[0] if packages else None)
    has_markers = any(f.rel in {"requirements.txt", "README.md", "pyproject.toml", "main.py"} for f in files) \
        or any(f.rel.endswith("__main__.py") for f in py)
    return bool(py) and (bool(spec) or bool(packages) or has_markers), package, spec


def load_attachment(path: Path, *, max_file_bytes: int = 1_500_000, max_files: int = 400) -> Attachment:
    path = Path(path).expanduser()
    if not path.exists():
        raise AttachmentError(f"Not found: {path}")
    path = path.resolve()
    att = Attachment(source=path, label=path.name)
    candidates: list[Path]
    if path.is_file():
        candidates = [path]
        base = path.parent
    else:
        base = path
        candidates = []
        for p in sorted(path.rglob("*")):
            if p.is_file() and not any(part in SKIP_DIRS for part in p.relative_to(path).parts):
                candidates.append(p)
    for p in candidates:
        rel = p.relative_to(base).as_posix()
        if is_secret_file(p):
            att.skipped_secrets.append(rel)
            continue
        if len(att.files) >= max_files:
            att.files.append(AttachedFile(rel="...", path=p, kind="other", size=0,
                                          note=f"more files not read (limit {max_files})"))
            break
        size = p.stat().st_size
        kind = classify(p)
        af = AttachedFile(rel=rel, path=p, kind=kind, size=size)
        if kind == "binary":
            af.note = "binary file (not read)"
        elif size > max_file_bytes:
            af.note = f"too large to read ({size:,} bytes)"
        else:
            if p.suffix.lower() == ".pdf":
                text, note = _read_pdf(p)
            elif p.suffix.lower() == ".docx":
                text, note = _read_docx(p)
            elif p.suffix.lower() in {".xlsx", ".xls", ".parquet", ".feather"}:
                text, note = None, "spreadsheet/columnar data (copied, not read)"
            else:
                text, note = _read_text(p)
            af.text = redact(text) if text is not None else None
            af.note = note
        att.files.append(af)
    att.is_agent, att.package, att.spec = _detect_agent(path, att.files)
    return att


def _excerpt(af: AttachedFile, chars: int) -> str:
    if af.text is None:
        return f"({af.note})" if af.note else ""
    if af.rel.endswith(".py"):
        return summarize_python(af.text)
    if af.kind == "data":
        if af.rel.endswith((".csv", ".tsv")):
            return "\n".join(af.text.splitlines()[:6])
        if af.rel.endswith(".json"):
            try:
                obj = json.loads(af.text)
                if isinstance(obj, dict):
                    return "JSON object with keys: " + ", ".join(list(obj)[:30])
                if isinstance(obj, list):
                    return f"JSON list of {len(obj)} items; first: {json.dumps(obj[0])[:300] if obj else ''}"
            except json.JSONDecodeError:
                pass
        return af.text[:300]
    return af.text[:chars].strip()


class AttachmentSet:
    def __init__(self, *, max_file_bytes: int = 1_500_000, max_files: int = 400):
        self.items: list[Attachment] = []
        self.analysis: dict | None = None
        self.base_index: int | None = None  # which attachment is the agent being improved
        self.note: str = ""
        self.dropped: list[str] = []   # attachment paths that could not be found again on resume
        self.max_file_bytes = max_file_bytes
        self.max_files = max_files

    def add(self, path: str | Path) -> Attachment:
        att = load_attachment(Path(str(path).strip().strip('"')), max_file_bytes=self.max_file_bytes,
                              max_files=self.max_files)
        if any(a.source == att.source for a in self.items):
            raise AttachmentError(f"Already attached: {att.source}")
        self.items.append(att)
        if att.is_agent and self.base_index is None:
            self.base_index = len(self.items) - 1
        self.analysis = None  # needs re-analysis
        return att

    def remove(self, index: int) -> Attachment:
        att = self.items.pop(index)
        if self.base_index is not None:
            if self.base_index == index:
                self.base_index = next((i for i, a in enumerate(self.items) if a.is_agent), None)
            elif self.base_index > index:
                self.base_index -= 1
        self.analysis = None
        return att

    def set_base(self, index: int | None) -> None:
        if index is not None and not 0 <= index < len(self.items):
            raise AttachmentError("No attachment with that number")
        self.base_index = index

    @property
    def base(self) -> Attachment | None:
        return self.items[self.base_index] if self.base_index is not None else None

    def __bool__(self) -> bool:
        return bool(self.items)

    # ------------------------------------------------------------------ views
    def listing(self) -> str:
        if not self.items:
            return "No files attached."
        lines = []
        for i, a in enumerate(self.items, start=1):
            role = "EXISTING AGENT TO IMPROVE" if (i - 1) == self.base_index else (
                "agent (reference only)" if a.is_agent else "reference")
            kinds: dict[str, int] = {}
            for f in a.files:
                kinds[f.kind] = kinds.get(f.kind, 0) + 1
            kind_txt = ", ".join(f"{n} {k}" for k, n in sorted(kinds.items()))
            lines.append(f"  [{i}] {a.source}  - {role}; {len(a.files)} files ({kind_txt})")
            if a.skipped_secrets:
                lines.append(f"      skipped (secret files, never read): {', '.join(a.skipped_secrets[:6])}")
        return "\n".join(lines)

    def digest(self, max_chars: int = 6000) -> str:
        if not self.items:
            return "(none)"
        parts = []
        if self.analysis and self.analysis.get("briefing"):
            parts.append("ANALYST BRIEFING: " + str(self.analysis["briefing"]))
            ea = self.analysis.get("existing_agent") or {}
            if ea.get("present"):
                parts.append("EXISTING AGENT: " + json.dumps(ea, ensure_ascii=False))
        for i, a in enumerate(self.items):
            tag = "EXISTING AGENT TO IMPROVE" if i == self.base_index else "REFERENCE"
            parts.append(f"[{tag}] {a.label}: " + ", ".join(f.rel for f in a.files[:40]))
            if a.spec:
                parts.append(f"  previous spec: {a.spec.get('name')} v{a.spec.get('version')} - {a.spec.get('summary', '')}")
        text = "\n".join(parts)
        if len(text) < max_chars and not self.analysis:
            for a in self.items:
                for f in a.files:
                    ex = _excerpt(f, 400)
                    if ex:
                        text += f"\n--- {a.label}/{f.rel}\n{ex}"
                    if len(text) > max_chars:
                        break
        return text[:max_chars]

    def analysis_input(self, max_chars: int = 400_000) -> str:
        """Full text for the one-time analysis, most important files first."""
        order = sorted(range(len(self.items)), key=lambda i: 0 if i == self.base_index else 1)
        chunks: list[str] = []
        total = 0

        def priority(f: AttachedFile) -> int:
            if f.rel.lower() in {"readme.md", "docs/spec.json", "requirements.txt"}:
                return 0
            return {"code": 1, "doc": 2, "config": 3, "data": 4}.get(f.kind, 5)

        for i in order:
            a = self.items[i]
            for f in sorted(a.files, key=priority):
                body = f.text if f.kind != "data" else _excerpt(f, 400)
                if body is None:
                    body = f"({f.note})"
                block = f"\n### {a.label}/{f.rel}\n{body}\n"
                if total + len(block) > max_chars:
                    chunks.append(f"\n### {a.label}/{f.rel}\n(not included: size limit)\n")
                    continue
                chunks.append(block)
                total += len(block)
        return "".join(chunks)

    def reference_text(self, max_chars: int = 40_000) -> str:
        """Documents and reference code (not the base agent) for planner/builder context."""
        chunks, total = [], 0
        for i, a in enumerate(self.items):
            if i == self.base_index:
                continue
            for f in a.files:
                if f.kind not in {"doc", "code", "config"} or not f.text:
                    continue
                block = f"\n### REFERENCE {a.label}/{f.rel}\n{f.text}\n"
                if total + len(block) > max_chars:
                    block = block[: max(0, max_chars - total)] + "\n(truncated)\n"
                chunks.append(block)
                total += len(block)
                if total >= max_chars:
                    return "".join(chunks)
        return "".join(chunks)

    def data_files(self) -> list[AttachedFile]:
        out = []
        for i, a in enumerate(self.items):
            if i == self.base_index:
                continue
            out.extend(f for f in a.files if f.kind == "data")
        return out

    def copy_base_to(self, dest: Path) -> list[str]:
        """Copy the base agent's code (no secrets, docs, evals, caches) into dest."""
        base = self.base
        if base is None:
            return []
        copied = []
        root = base.source if base.source.is_dir() else base.source.parent
        for f in base.files:
            if f.rel == "..." or f.rel.startswith(("docs/", "evals/")) or f.rel in {"backtest_report.json", "STOP"}:
                continue
            target = dest / f.rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(root / f.rel, target)
            copied.append(f.rel)
        return copied

    def to_state(self) -> dict:
        return {"paths": [str(a.source) for a in self.items], "base_index": self.base_index,
                "analysis": self.analysis, "note": self.note}

    @classmethod
    def from_state(cls, data: dict, **kwargs) -> "AttachmentSet":
        s = cls(**kwargs)
        paths = list(data.get("paths", []))
        kept: list[int] = []
        for i, p in enumerate(paths):
            try:
                s.add(p)
                kept.append(i)
            except AttachmentError as exc:
                s.dropped.append(f"{p} ({exc})")
                continue
        base = data.get("base_index")
        if base is not None and base in kept:
            s.base_index = kept.index(base)
        elif base is not None:
            s.dropped.append(f"the agent being improved (attachment {base + 1}) could not be loaded")
        s.analysis = data.get("analysis")
        s.note = data.get("note", "")
        return s
