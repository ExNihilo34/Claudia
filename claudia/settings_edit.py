"""!set handling: only registry-editable keys, bounds checked, written through FileGuard."""

from __future__ import annotations

import json
import logging
import math
import re
from pathlib import Path
from typing import Any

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
