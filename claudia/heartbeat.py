"""Heartbeat helper for fleet agents (Zapp, Key, NineS, Claudia).

Self-contained on purpose: an agent may copy this single file into its own folder.
It writes <folder>/health.json every 60 s with an ISO timestamp so Claudia's
Deployer can tell the agent is up.

Usage inside an agent (see docs/HEARTBEAT_PATCH.md):

    from heartbeat import start
    start(Path(__file__).resolve().parent, "1.2.0")
"""

from __future__ import annotations

import json
import logging
import math
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

HEALTH_FILE = "health.json"
DEFAULT_INTERVAL = 60.0
# Revision 2 (2026-12-11): Windows refuses to swap health.json for the instant another program has it open to read
# it (the desktop apps, Smith, Claudia, Tank and Pocket all look at it), and the beat was lost with "Access is
# denied". The swap is now tried a few times before giving up, at most about half a second in all.
REPLACE_TRIES = 5
REPLACE_WAIT_S = 0.05


def write_once(path: Path, version: str) -> None:
    """Write one heartbeat (atomic replace) to path."""
    path = Path(path)
    now = datetime.now(timezone.utc).isoformat()
    payload = {
        "ts": now,
        "timestamp": now,
        "version": str(version),
        "pid": os.getpid(),
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(payload), encoding="utf-8")
    for attempt in range(1, REPLACE_TRIES + 1):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == REPLACE_TRIES:
                raise
            time.sleep(REPLACE_WAIT_S * attempt)


def start(
    folder: Path,
    version: str,
    interval: float = DEFAULT_INTERVAL,
    on_start: Callable[[str], None] | None = None,
    stop_event: threading.Event | None = None,
) -> threading.Thread:
    """Start a daemon thread that writes <folder>/health.json every `interval` seconds.

    on_start, if given, is called once with "vX.Y.Z up" text so the agent can post it
    in its own channel. stop_event (optional) ends the loop when set.
    """
    try:
        interval = float(interval)
    except (TypeError, ValueError) as exc:
        raise ValueError("interval must be a number of seconds") from exc
    if not math.isfinite(interval) or interval <= 0:
        raise ValueError("interval must be a finite number of seconds above zero")

    path = Path(folder) / HEALTH_FILE
    stopper = stop_event or threading.Event()

    def _loop() -> None:
        first = True
        while not stopper.is_set():
            try:
                write_once(path, version)
            except OSError as exc:
                log.warning("Heartbeat write failed: %s", exc)
            if first:
                first = False
                if on_start is not None:
                    try:
                        on_start(f"v{version} up")
                    except Exception as exc:  # the agent's own posting must not kill the heartbeat
                        log.warning("Heartbeat 'up' callback failed: %s", exc)
            stopper.wait(interval)

    thread = threading.Thread(target=_loop, name="heartbeat", daemon=True)
    thread.stop_event = stopper  # type: ignore[attr-defined]
    thread.start()
    return thread
