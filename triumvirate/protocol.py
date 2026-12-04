"""Parsing model output: file blocks, search/replace edits, named sections, and JSON.

File protocol (chosen over JSON because code needs no escaping, which saves tokens):

    <<<FILE path/to/file.py>>>
    ...full file content...
    <<<END>>>

    <<<EDIT path/to/file.py>>>
    <<<SEARCH>>>
    exact existing text
    <<<REPLACE>>>
    new text
    <<<END>>>

    <<<DELETE path/to/file.py>>>

    <<<NOTES>>>            (any named section: NOTES, DISPOSITIONS, HYPOTHESIS ...)
    free text or JSON
    <<<END>>>
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from pathlib import PurePosixPath

# Tolerant markers: optional bold, indentation, spaces inside the brackets, a colon after the keyword,
# a trailing comment, and "<<<END FILE>>>"-style endings all count. Real models produce all of these.
_WRAP = r"^\s*(?:\*\*|`)?\s*<<<\s*{body}\s*>>>\s*(?:\*\*|`)?\s*(?:#.*)?$"
_HEADER = re.compile(_WRAP.format(body=r"(FILE|EDIT|DELETE)\s*:?\s+(.+?)"))
_SECTION = re.compile(_WRAP.format(body=r"([A-Z][A-Z_]*)"))
_END_RE = re.compile(_WRAP.format(body=r"END(?:\s+[A-Z_]+)?"))
_SEARCH_RE = re.compile(_WRAP.format(body=r"SEARCH"))
_REPLACE_RE = re.compile(_WRAP.format(body=r"REPLACE"))
_END = "<<<END>>>"
_SEARCH = "<<<SEARCH>>>"
_REPLACE = "<<<REPLACE>>>"


def _is_end(line: str) -> bool:
    return bool(_END_RE.match(line))


def _section_name(line: str) -> str | None:
    m = _SECTION.match(line)
    if not m:
        return None
    name = m.group(1)
    if name == "END" or name.startswith("END ") or name in {"SEARCH", "REPLACE"}:
        return None
    return name


class ProtocolError(Exception):
    pass


def prompt_json(value: object) -> str:
    """Lossless JSON for model input: no formatting whitespace or ASCII expansion."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


@dataclass
class FileWrite:
    path: str
    content: str


@dataclass
class FileEdit:
    path: str
    pairs: list[tuple[str, str]]


@dataclass
class ParsedOutput:
    writes: list[FileWrite] = field(default_factory=list)
    edits: list[FileEdit] = field(default_factory=list)
    deletes: list[str] = field(default_factory=list)
    sections: dict[str, str] = field(default_factory=dict)
    incomplete: list[str] = field(default_factory=list)  # blocks cut off (e.g. by max tokens)

    @property
    def touched(self) -> list[str]:
        return [w.path for w in self.writes] + [e.path for e in self.edits] + list(self.deletes)


_ATTR_PREFIX = re.compile(r"^(?:path|file|filename|name)\s*[=:]\s*", re.I)
_WINDOWS_FORBIDDEN = re.compile(r'[<>:"|?*\x00-\x1f]')


def normalize_path(raw: str) -> str:
    """Return a safe, relative, forward-slash path or raise ProtocolError.

    Tolerates the ways models decorate a path - `path="x.py"`, `file: x.py`, quotes, backticks, a trailing
    comment - and refuses anything Windows cannot create (a quote, colon, `<>|?*`), so a malformed header
    becomes a recorded error instead of a crash in the middle of a stage (seen on November 1, 2026)."""
    p = raw.strip()
    p = re.split(r"\s+#", p, maxsplit=1)[0].strip()          # a trailing "# comment"
    p = _ATTR_PREFIX.sub("", p)
    p = p.strip().strip("`\"'").strip()
    p = _ATTR_PREFIX.sub("", p).strip().strip("`\"'").strip()   # `path="..."` with quotes inside too
    p = p.replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    if not p or p.startswith("/") or re.match(r"^[A-Za-z]:", p):
        raise ProtocolError(f"Absolute or empty path not allowed: {raw!r}")
    if _WINDOWS_FORBIDDEN.search(p) or " " in p and p.endswith(" "):
        raise ProtocolError(f"Path contains characters a file name cannot have: {raw!r}")
    parts = PurePosixPath(p).parts
    if any(part in ("..", "") or part.rstrip(". ") == "" for part in parts):
        raise ProtocolError(f"Path escapes the project: {raw!r}")
    return "/".join(parts)


def _strip_fence(lines: list[str]) -> list[str]:
    """Remove a Markdown code fence wrapped around a block (blank lines around the fence are tolerated)."""
    start, end = 0, len(lines)
    while start < end and not lines[start].strip():
        start += 1
    while end > start and not lines[end - 1].strip():
        end -= 1
    body = lines[start:end]
    if len(body) >= 2 and body[0].lstrip().startswith("```") and body[-1].strip() == "```":
        return body[1:-1]
    return lines


def parse_output(text: str) -> ParsedOutput:
    out = ParsedOutput()
    lines = text.replace("\r\n", "\n").split("\n")
    i, n = 0, len(lines)
    while i < n:
        line = lines[i].rstrip()
        m = _HEADER.match(line)
        if m:
            kind, raw_path = m.group(1), m.group(2)
            try:
                path = normalize_path(raw_path)
            except ProtocolError:
                out.incomplete.append(raw_path)
                i += 1
                continue
            if kind == "DELETE":
                out.deletes.append(path)
                i += 1
                continue
            body: list[str] = []
            i += 1
            closed = False
            while i < n:
                if _is_end(lines[i]):
                    closed = True
                    i += 1
                    break
                if _HEADER.match(lines[i].rstrip()):
                    break  # next block started without END: treat as cut off
                body.append(lines[i])
                i += 1
            if not closed:
                out.incomplete.append(path)
                continue
            if kind == "FILE":
                content = "\n".join(_strip_fence(body))
                if content and not content.endswith("\n"):
                    content += "\n"
                out.writes.append(FileWrite(path, content))
            else:
                pairs = _parse_pairs(body)
                if pairs:
                    out.edits.append(FileEdit(path, pairs))
                else:
                    out.incomplete.append(path)
            continue
        name = _section_name(line)
        if name:
            body = []
            i += 1
            while i < n and not _is_end(lines[i]):
                if _HEADER.match(lines[i].rstrip()) or (_section_name(lines[i]) is not None):
                    break
                body.append(lines[i])
                i += 1
            if i < n and _is_end(lines[i]):
                i += 1
            out.sections[name] = "\n".join(_strip_fence(body)).strip()
            continue
        i += 1
    return out


def _parse_pairs(body: list[str]) -> list[tuple[str, str]]:
    pairs: list[tuple[str, str]] = []
    mode = None
    search: list[str] = []
    replace: list[str] = []
    for line in body:
        if _SEARCH_RE.match(line):
            if mode == "replace":
                pairs.append(("\n".join(search), "\n".join(replace)))
            search, replace, mode = [], [], "search"
        elif _REPLACE_RE.match(line):
            mode = "replace"
        elif mode == "search":
            search.append(line)
        elif mode == "replace":
            replace.append(line)
    if mode == "replace":
        pairs.append(("\n".join(search), "\n".join(replace)))
    return [(s, r) for s, r in pairs if s.strip()]


def apply_pairs(original: str, pairs: list[tuple[str, str]]) -> tuple[str, list[str]]:
    """Apply search/replace pairs. Returns (new_text, errors)."""
    text = original
    errors: list[str] = []
    for search, replace in pairs:
        count = text.count(search)
        if count == 1:
            text = text.replace(search, replace, 1)
            continue
        if count > 1:
            errors.append(f"SEARCH text matches {count} places (must be unique): {search[:80]!r}")
            continue
        # Tolerate trailing-whitespace differences line by line.
        norm = lambda s: "\n".join(x.rstrip() for x in s.split("\n"))  # noqa: E731
        nt, ns = norm(text), norm(search)
        if nt.count(ns) == 1:
            text = nt.replace(ns, norm(replace), 1)
            if original.endswith("\n") and not text.endswith("\n"):
                text += "\n"
            continue
        errors.append(f"SEARCH text not found: {search[:80]!r}")
    return text, errors


# ---------------------------------------------------------------------------- JSON
_SMART_QUOTES = {"\u201c": '"', "\u201d": '"', "\u2018": "'", "\u2019": "'"}


def _repairs(c: str):
    """Variants of a candidate, cheapest first: as is, trailing commas removed, smart quotes straightened,
    //- and #-comments removed."""
    yield c
    yield re.sub(r",\s*([}\]])", r"\1", c)
    straight = "".join(_SMART_QUOTES.get(ch, ch) for ch in c)
    if straight != c:
        yield straight
        yield re.sub(r",\s*([}\]])", r"\1", straight)
    nocomment = re.sub(r"^\s*(//|#).*$", "", c, flags=re.M)
    if nocomment != c:
        yield re.sub(r",\s*([}\]])", r"\1", nocomment)


def extract_json(text: str):
    """Extract the first JSON object or array from model output. Raises ProtocolError.

    Tolerates fenced blocks, prose before and after the JSON (including prose that itself contains a
    bracket), literal newlines inside strings, trailing commas, smart quotes and comment lines."""
    def parse(c: str):
        for variant in _repairs(c):
            try:
                return json.loads(variant, strict=False)
            except (json.JSONDecodeError, ValueError):
                continue
        return _NOTHING

    # 1. A fenced block is explicit: take the first one that parses.
    for m in re.finditer(r"```(?:json|JSON)?\s*\n(.*?)```", text, re.S):
        value = parse(m.group(1))
        if value is not _NOTHING:
            return value
    # 2. Otherwise every bracket position is a candidate and the longest parseable one wins, so a stray
    #    "[1]" in the prose before the real answer does not win over the answer itself.
    best: tuple[int, object] | None = None
    positions = [m.start() for m in re.finditer(r"[\[{]", text)][:60]
    for start in positions:
        end = _matching_bracket(text, start)
        if end is None:
            continue
        value = parse(text[start:end + 1])
        if value is not _NOTHING and (best is None or end + 1 - start > best[0]):
            best = (end + 1 - start, value)
    if best is not None:
        return best[1]
    value = parse(text.strip())
    if value is not _NOTHING:
        return value
    raise ProtocolError("No valid JSON found in model output")


_NOTHING = object()


def _first_bracket(text: str) -> int | None:
    idx = [i for i in (text.find("{"), text.find("[")) if i != -1]
    return min(idx) if idx else None


def _matching_bracket(text: str, start: int) -> int | None:
    open_c = text[start]
    close_c = "}" if open_c == "{" else "]"
    depth = 0
    in_str = False
    esc = False
    for i in range(start, len(text)):
        ch = text[i]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == open_c:
            depth += 1
        elif ch == close_c:
            depth -= 1
            if depth == 0:
                return i
    return None
