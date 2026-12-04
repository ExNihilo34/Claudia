"""Versioned prompt templates.

Each template file has a system part and a user part separated by a line '---USER---'.
Placeholders use $name syntax. A file of the same name in <memory>/prompts/ overrides the
packaged template (that is how prompt improvements are adopted and rolled back).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from string import Template

PACKAGE_DIR = Path(__file__).resolve().parent
SEPARATOR = "---USER---"


@dataclass
class RenderedPrompt:
    name: str
    version: str
    system: str
    user: str


class PromptLibrary:
    def __init__(self, override_dir: Path | None = None):
        self.override_dir = override_dir

    def _source(self, name: str) -> str:
        if self.override_dir:
            candidate = self.override_dir / f"{name}.md"
            if candidate.exists():
                return candidate.read_text(encoding="utf-8")
        path = PACKAGE_DIR / f"{name}.md"
        if not path.exists():
            raise FileNotFoundError(f"Prompt template not found: {name}")
        return path.read_text(encoding="utf-8")

    def render(self, name: str, **variables: object) -> RenderedPrompt:
        source = self._source(name)
        version = hashlib.sha256(source.encode("utf-8")).hexdigest()[:10]
        system, sep, user = source.partition(SEPARATOR)
        if not sep:
            system, user = "", source
        vals = {k: ("" if v is None else str(v)) for k, v in variables.items()}
        return RenderedPrompt(
            name=name,
            version=version,
            system=Template(system.strip()).safe_substitute(vals),
            user=Template(user.strip()).safe_substitute(vals),
        )
