"""Self-improvement memory: lessons distilled from past builds, injected into future prompts."""

from __future__ import annotations

import difflib
import json
import re
from datetime import datetime
from pathlib import Path
from triumvirate.workspace import atomic_write_text


class LessonStore:
    def __init__(self, path: Path, *, max_lessons: int = 200):
        self.path = path
        self.max_lessons = max_lessons

    def load(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            return [x for x in data if isinstance(x, dict)] if isinstance(data, list) else []
        except ValueError:
            return []

    def save(self, lessons: list[dict]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(self.path, json.dumps(lessons, indent=2, ensure_ascii=False))

    def add(self, texts: list[str], *, source: str = "") -> int:
        lessons = self.load()
        now = datetime.now().isoformat(timespec="seconds")
        added = 0
        for raw in texts:
            text = " ".join(str(raw).split())[:240]
            if len(text) < 8:
                continue
            match = None
            for item in lessons:
                if difflib.SequenceMatcher(None, item["text"].lower(), text.lower()).ratio() > 0.8:
                    match = item
                    break
            if match:
                match["count"] = int(match.get("count", 1)) + 1
                match["last_seen"] = now
            else:
                lessons.append({"text": text, "count": 1, "first_seen": now, "last_seen": now, "source": source})
                added += 1
        lessons.sort(key=lambda x: (int(x.get("count", 1)), x.get("last_seen", "")), reverse=True)
        self.save(lessons[: self.max_lessons])
        return added

    def top(self, k: int, query: str = "") -> list[str]:
        lessons = self.load()
        if not lessons or k <= 0:
            return []
        words = set(re.findall(r"[a-z]{4,}", query.lower()))

        def score(item: dict) -> float:
            overlap = len(words & set(re.findall(r"[a-z]{4,}", item["text"].lower())))
            return int(item.get("count", 1)) * (1 + overlap)

        return [x["text"] for x in sorted(lessons, key=score, reverse=True)[:k]]

    def render(self, k: int, query: str = "") -> str:
        items = self.top(k, query)
        return "\n".join(f"- {x}" for x in items) if items else "(none yet)"
