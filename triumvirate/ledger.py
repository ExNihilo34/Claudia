"""Per-run ledger of model calls and stage outcomes."""

from __future__ import annotations

import csv
import json
import threading
from pathlib import Path

from triumvirate.usage import UsageRecord


class Ledger:
    def __init__(self, run_dir: Path):
        self.calls_file = run_dir / "ledger.jsonl"
        self.events_file = run_dir / "events.jsonl"
        run_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def record_call(self, rec: UsageRecord) -> None:
        with self._lock, self.calls_file.open("a", encoding="utf-8") as fh:
            fh.write(rec.to_json() + "\n")

    def event(self, stage: str, kind: str, **data) -> None:
        from datetime import datetime

        row = {"ts": datetime.now().isoformat(timespec="seconds"), "stage": stage, "kind": kind, **data}
        with self._lock, self.events_file.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, default=str) + "\n")

    def calls(self) -> list[UsageRecord]:
        """Every recorded call; a line cut short by a crash mid-write is skipped rather than fatal."""
        if not self.calls_file.exists():
            return []
        out = []
        for line in self.calls_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if not line.strip():
                continue
            try:
                out.append(UsageRecord.from_json(line))
            except (json.JSONDecodeError, KeyError, ValueError):
                continue
        return out

    def events(self) -> list[dict]:
        if not self.events_file.exists():
            return []
        out = []
        for x in self.events_file.read_text(encoding="utf-8", errors="replace").splitlines():
            if not x.strip():
                continue
            try:
                row = json.loads(x)
            except ValueError:
                continue
            if isinstance(row, dict):
                out.append(row)
        return out

    def truncated_calls(self) -> list[UsageRecord]:
        return [c for c in self.calls() if c.truncated]

    def total_cost(self) -> float:
        return sum(c.cost_usd for c in self.calls())

    def write_csv(self, dest: Path) -> None:
        rows = self.calls()
        with dest.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["timestamp", "stage", "role", "provider", "model", "input_tokens",
                        "cached_input_tokens", "cache_write_tokens", "output_tokens", "cost_usd", "truncated"])
            for r in rows:
                u = r.usage
                w.writerow([r.ts, r.stage, r.role, r.provider, r.model, u.input_tokens,
                            u.cached_input_tokens, u.cache_write_tokens, u.output_tokens,
                            f"{r.cost_usd:.6f}", "yes" if r.truncated else ""])
