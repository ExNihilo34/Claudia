"""Minimal .env loader (no third-party dependency)."""

from __future__ import annotations

import os
from pathlib import Path


def load_env_file(path: Path, *, override: bool = False) -> dict[str, str]:
    """Load KEY=VALUE lines into os.environ. Returns the keys found (values not echoed)."""
    found: dict[str, str] = {}
    if not path.exists():
        return found
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        elif " #" in value:
            value = value.split(" #", 1)[0].rstrip()
        if not key:
            continue
        found[key] = value
        if override or not os.environ.get(key):
            if value:
                os.environ[key] = value
    return found


PROVIDER_KEYS = {
    "anthropic": ["ANTHROPIC_API_KEY"],
    "openai": ["OPENAI_API_KEY"],
    "gemini": ["GEMINI_API_KEY", "GOOGLE_API_KEY"],
}


def missing_keys(providers: set[str]) -> list[str]:
    missing = []
    for p in sorted(providers):
        names = PROVIDER_KEYS.get(p, [])
        if names and not any(os.environ.get(n) for n in names):
            missing.append(names[0])
    return missing
