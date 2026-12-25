"""!set handling: only registry-editable keys, bounds checked, written through FileGuard.

3.3.0: !settings edits Claudia's own config/claudia.toml, but only the keys in CLAUDIA_EDITABLE.
Tier floors, backtest gates and locked settings can never be changed from Discord.
"""

from __future__ import annotations

import json
import logging
import math
import re
import tomllib
from pathlib import Path
from typing import Any

from claudia import files

log = logging.getLogger(__name__)


class SetError(Exception):
    """A !set request was refused. The message is meant for the owner."""


def _editable(entry: Any) -> dict:
    data = getattr(entry, "editable", None) or {}
    return data if isinstance(data, dict) else {}


def _settings_path(entry: Any, spec: dict) -> Path:
    raw = spec.get("file")
    if not raw:
        raise SetError("this setting has no file in config/agents.toml")
    path = Path(str(raw))
    if not path.is_absolute():
        path = Path(entry.current_folder()) / path
    return path


def parse_value(raw: str, spec: dict) -> object:
    kind = str(spec.get("type", "float")).lower()
    text = raw.strip()
    if kind == "bool":
        low = text.lower()
        if low in ("true", "yes", "on", "1"):
            return True
        if low in ("false", "no", "off", "0"):
            return False
        raise SetError(f"'{raw}' is not true/false")
    if kind in ("str", "string"):
        allowed = spec.get("choices")
        if allowed and text not in [str(a) for a in allowed]:
            raise SetError(f"'{text}' is not one of: {', '.join(map(str, allowed))}")
        if len(text) > 200:
            raise SetError("value is too long")
        return text
    try:
        value: float | int = int(text) if kind == "int" else float(text)
    except ValueError:
        raise SetError(f"'{raw}' is not a valid {kind}") from None
    if not math.isfinite(float(value)):
        raise SetError("value must be a finite number")
    lo, hi = spec.get("min"), spec.get("max")
    for bound, name in ((lo, "min"), (hi, "max")):
        if bound is not None and not (isinstance(bound, (int, float)) and math.isfinite(float(bound))):
            raise SetError(f"the {name} bound in config/agents.toml is not a finite number")
    if lo is not None and value < lo:
        raise SetError(f"{value} is below the minimum {lo}")
    if hi is not None and value > hi:
        raise SetError(f"{value} is above the maximum {hi}")
    return value


def _json_get(data: dict, dotted: str) -> tuple[dict, str]:
    parts = dotted.split(".")
    cur = data
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    return cur, parts[-1]


def _toml_literal(value: object) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    return json.dumps(str(value))


def set_value(agent: str, key: str, raw: str, registry: Any, guard: Any) -> tuple[object, object]:
    """Change one editable setting. Returns (old, new). Raises SetError with the reason."""
    try:
        entry = registry.get(agent)
    except Exception:
        raise SetError(f"unknown agent '{agent}'") from None
    editable = _editable(entry)
    spec = editable.get(key)
    if not isinstance(spec, dict):
        listed = ", ".join(sorted(editable)) or "none"
        raise SetError(f"'{key}' is not marked editable for {entry.name} (editable: {listed})")
    new = parse_value(raw, spec)
    path = _settings_path(entry, spec)
    if not path.exists():
        raise SetError(f"settings file {path.name} does not exist")
    text = path.read_text(encoding="utf-8")
    field = str(spec.get("key", key))
    if path.suffix.lower() == ".json":
        try:
            data = json.loads(text) if text.strip() else {}
        except json.JSONDecodeError:
            raise SetError(f"{path.name} is not valid JSON") from None
        if not isinstance(data, dict):
            raise SetError(f"{path.name} does not hold a JSON object")
        holder, last = _json_get(data, field)
        old = holder.get(last)
        holder[last] = new
        out = json.dumps(data, indent=2, ensure_ascii=False) + "\n"
    elif path.suffix.lower() == ".toml":
        last = field.split(".")[-1]
        pattern = re.compile(rf"^(\s*{re.escape(last)}\s*=\s*)([^#\r\n]*?)(\s*(#.*)?)$", re.MULTILINE)
        match = pattern.search(text)
        if not match:
            raise SetError(f"'{last}' was not found in {path.name}")
        old_raw = match.group(2).strip()
        try:
            old = json.loads(old_raw.replace("'", '"')) if old_raw not in ("true", "false") else old_raw == "true"
        except json.JSONDecodeError:
            old = old_raw
        out = text[: match.start()] + match.group(1) + _toml_literal(new) + match.group(3) + text[match.end():]
    else:
        raise SetError(f"unsupported settings file type {path.suffix}")
    guard.write_text(path, out)
    log.info("set %s.%s: %r -> %r (%s)", entry.name, key, old, new, path.name)
    return old, new


# ---------------------------------------------------------------------- Claudia's own settings (3.3.0)

CLAUDIA_EDITABLE: dict[str, dict] = {
    "evolve.provider_mode": {"type": "provider_mode", "choices": ["anthropic_only", "tri_provider"]},
    "evolve.auto_approve_tier0": {"type": "bool"},
}

# Words that mark a setting as a safety control that Discord may never change.
_PROTECTED_HINTS: tuple[tuple[str, str], ...] = (
    ("floor", "tier floors can only be changed by editing config files on the PC"),
    ("minimum_tier", "tier floors can only be changed by editing config files on the PC"),
    ("backtest", "backtest gates can't be changed from Discord"),
    ("locked", "locked settings can't be changed from Discord"),
    ("tier", "tier rules can't be changed from Discord"),
    ("cap", "caps and budgets can't be changed from Discord"),
    ("budget", "caps and budgets can't be changed from Discord"),
    ("allowance", "caps and budgets can't be changed from Discord"),
    ("key", "keys and secrets can't be changed from Discord"),
    ("token", "keys and secrets can't be changed from Discord"),
    ("secret", "keys and secrets can't be changed from Discord"),
)

_HEADER_RE = re.compile(r"^\s*\[\s*([^\[\]]+?)\s*\]\s*(#.*)?$")
_ARRAY_HEADER_RE = re.compile(r"^\s*\[\[")


def _parse_claudia_value(raw: str, spec: dict) -> object:
    kind = spec.get("type")
    if kind == "provider_mode":
        from .provider_mode import normalise_mode

        try:
            return normalise_mode(raw.strip())
        except ValueError as exc:
            raise SetError(str(exc)) from None
    return parse_value(raw, spec)


def _replace_in_section(text: str, section: str, name: str, literal: str) -> str:
    """Set `name = literal` inside [section], keeping every other line (and comments) as they are."""
    lines = text.splitlines(keepends=True)
    newline = "\r\n" if "\r\n" in text else "\n"
    key_re = re.compile(rf"^(\s*{re.escape(name)}\s*=\s*)([^#\r\n]*?)(\s*(#[^\r\n]*)?)(\r?\n)?$")
    current: str | None = None
    header_index: int | None = None
    for i, line in enumerate(lines):
        if _ARRAY_HEADER_RE.match(line):
            current = None
            continue
        header = _HEADER_RE.match(line)
        if header:
            current = header.group(1).strip()
            if current == section and header_index is None:
                header_index = i
            continue
        if current == section:
            match = key_re.match(line)
            if match:
                lines[i] = (match.group(1) + literal + (match.group(3) or "")
                            + (match.group(5) or ""))
                return "".join(lines)
    new_line = f"{name} = {literal}{newline}"
    if header_index is not None:
        lines.insert(header_index + 1, new_line)
        return "".join(lines)
    out = "".join(lines)
    if out and not out.endswith(("\n", "\r\n")):
        out += newline
    if out:
        out += newline
    return out + f"[{section}]{newline}" + new_line


def set_claudia_setting(key: str, raw: str, config_path: Path, guard: Any) -> tuple[object, object]:
    """Change one allowed key in Claudia's claudia.toml. Returns (old, new). Raises SetError."""
    wanted = str(key or "").strip().lower()
    spec = CLAUDIA_EDITABLE.get(wanted)
    if spec is None:
        for hint, reason in _PROTECTED_HINTS:
            if hint in wanted:
                raise SetError(f"'{key}' is protected: {reason}")
        allowed = ", ".join(sorted(CLAUDIA_EDITABLE))
        raise SetError(f"'{key}' can't be changed from Discord (allowed: {allowed})")
    new = _parse_claudia_value(str(raw or ""), spec)
    path = Path(config_path)
    try:
        text = files.text(path).replace("\r\n", "\n") if path.is_file() else ""
        before = tomllib.loads(text) if text.strip() else {}
    except ValueError:
        raise SetError(f"{path.name} is not valid TOML; fix it on the PC first") from None
    section, _, name = wanted.partition(".")
    holder = before.get(section)
    old = holder.get(name) if isinstance(holder, dict) else None
    out = _replace_in_section(text, section, name, _toml_literal(new))
    try:
        after = tomllib.loads(out)
    except tomllib.TOMLDecodeError:
        raise SetError(f"changing '{key}' would break {path.name}; nothing was written") from None
    if (after.get(section) or {}).get(name) != new:
        raise SetError(f"could not set '{key}' safely in {path.name}; nothing was written")
    if guard is not None:
        guard.write_text(path, out)
    else:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(out, encoding="utf-8")
    log.info("settings %s: %r -> %r (%s)", wanted, old, new, path.name)
    return old, new
