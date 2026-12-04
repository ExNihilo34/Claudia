"""Estimate-versus-actual history for real builds, so the estimate screen can say how far off it has been."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from triumvirate.workspace import atomic_write_text


class Calibration:
    def __init__(self, path: Path):
        self.path = Path(path)

    def load(self) -> list[dict]:
        if not self.path.exists():
            return []
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return []
        return data if isinstance(data, list) else []

    def record(self, *, run_id: str, expected: float, high: float, actual: float) -> None:
        if expected <= 0 or actual <= 0:
            return
        items = self.load()
        items.append({"run_id": run_id, "date": datetime.now().isoformat(timespec="seconds"),
                      "expected": round(expected, 4), "high": round(high, 4), "actual": round(actual, 4),
                      "ratio": round(actual / expected, 3)})
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(self.path, json.dumps(items[-200:], indent=2))

    def summary(self) -> str:
        """One plain sentence for the estimate screen."""
        items = self.load()
        if not items:
            return "not yet calibrated: no real build has been completed, so treat the range as a model, not a promise"
        ratios = sorted(x["ratio"] for x in items[-10:])
        lo, hi = ratios[0], ratios[-1]
        over = sum(1 for x in items[-10:] if x["actual"] > x["high"])
        return (f"calibration from the last {len(ratios)} real build(s): actual cost was {lo:.1f}x to {hi:.1f}x the "
                f"expected figure" + (f"; {over} exceeded the high figure" if over else "; none exceeded the high figure"))
