"""Which settings Claudia works with right now. 4.76.0.

She reads claudia.toml and .env once, when she starts. A limit that is changed afterwards stands in the file but does not
hold yet, and nothing said so once the settings page was closed. So she writes down what she started with, and the window
compares that with the files: "One build is still $8.00 for her, not $5.00".

logs/in_use.json: {"pid", "ts", "toml": {section: {name: value}}, "env": when .env was last written}. Only the names below
are written, never a line of .env.
"""

from __future__ import annotations

import json
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

FILE = "in_use.json"
NAMES = {
    "limits": ("job_cap_usd", "weekly_evolve_budget_usd", "monthly_model_cap_usd", "evolves_per_agent_per_week"),
    "evolve": ("provider_mode", "monthly_topup_allowance_usd", "monthly_topup_allowance"),
    "model": ("name", "max_tokens"),
    "schedule": ("scribe_hour", "reminder_hours", "measure_days", "certification_hours"),
    "deploy": ("heartbeat_timeout_s", "backups_keep"),
}
# Read from the file each time they matter, so a change holds at once.
AT_ONCE = ("schedule.quiet_from", "schedule.quiet_to", "schedule.week_message", "evolve.auto_approve_tier0")


@dataclass
class InUse:
    toml: dict[str, dict[str, Any]] = field(default_factory=dict)
    env: int = 0


def _env_at(home: Path) -> int:
    try:
        return (Path(home) / ".env").stat().st_mtime_ns
    except OSError:
        return 0


def write(home: Path, settings: Any, guard: Any = None, pid: int | None = None) -> None:
    """At her start, from what she has just read. Only a note: nothing depends on it."""
    data = getattr(settings, "extra", None) or {}
    toml = {s: {n: data[s][n] for n in names if isinstance(data[s].get(n), (int, float, str))}
            for s, names in NAMES.items() if isinstance(data.get(s), dict)}
    path = Path(home) / "logs" / FILE
    try:
        text = json.dumps({"pid": pid or os.getpid(), "ts": datetime.now(timezone.utc).isoformat(), "toml": toml, "env": _env_at(home)})
        if guard is not None:
            guard.write_text(path, text)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
    except Exception:  # noqa: BLE001
        log.exception("could not write %s", FILE)


def read(home: Path) -> InUse | None:
    """What the Claudia that is running now started with; None when that is not known (an older one, or the note is damaged)."""
    from . import files
    home = Path(home)
    try:
        note, health = json.loads(files.text(home / "logs" / FILE)), json.loads(files.text(home / "health.json"))
        if note["pid"] != health["pid"] or not isinstance(note["toml"], dict):
            return None
        return InUse({str(s): {n: x for n, x in dict(v).items() if isinstance(x, (int, float, str))} for s, v in note["toml"].items()}, int(note["env"]))
    except (OSError, ValueError, KeyError, TypeError, OverflowError):
        return None


def env_changed(home: Path, used: InUse) -> bool:
    return _env_at(home) != used.env
