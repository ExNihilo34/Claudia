"""state.json: freeze flag, in-flight job, evolve history, graduation, job clocks."""

from __future__ import annotations

import json
import logging
import math
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import files

log = logging.getLogger(__name__)

GRADUATION_THRESHOLD = 10


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def _parse(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return _aware(datetime.fromisoformat(str(value)))
    except ValueError:
        return None


def _defaults() -> dict:
    return {
        "frozen": False,
        "frozen_why": "",            # 4.24.0: set when she paused herself, in words for the owner
        "in_flight": None,
        "evolve_history": [],
        "graduation": {},
        "last_run": {},
        "deploys_in_progress": [],
        "blocked_agents": [],
        "graduated_pending": {},
    }


class State:
    def __init__(self, path: Path, data: dict | None = None, guard: Any = None) -> None:
        self.path = Path(path)
        self.guard = guard
        self.data = _defaults()
        if data:
            for k, v in data.items():
                if k in self.data and isinstance(v, type(self.data[k])) or k == "in_flight":
                    self.data[k] = v

    @classmethod
    def load(cls, path: Path, guard: Any = None) -> "State":
        p = Path(path)
        """Read her memory. 4.24.0: a memory that cannot be read used to start as an empty one, not paused, with no agent
        on hold and no build money spent this week. Now the copy of the last good one is taken, and she starts paused."""
        p, spare = Path(path), Path(path).with_name(Path(path).name + ".good")
        if not p.is_file():
            return cls(p, None, guard)
        data = cls._read(p)
        if data is not None:
            cls._keep(p, spare)
            return cls(p, data, guard)
        old = cls._read(spare)
        if not any(q.stat().st_size == p.stat().st_size for q in p.parent.glob(p.name + ".damaged-*")):       # one copy is enough
            cls._keep(p, p.with_name(f"{p.name}.damaged-{datetime.now():%Y-%m-%d_%H%M%S}"))
        out = cls(p, old, guard)
        out.data["frozen"] = True
        out.data["frozen_why"] = ("Her own memory (state.json) was damaged, so she paused herself. " + (
            f"She went back to the last good copy, from {datetime.fromtimestamp(spare.stat().st_mtime):%b %d, %H:%M}." if old is not None else
            "There was no good copy, so which agents were on hold and what builds cost this week are forgotten.") + " Look at both, then resume her.")
        log.error("%s could not be read. %s", p, out.data["frozen_why"])
        return out

    @staticmethod
    def _read(path: Path) -> dict | None:
        try:
            got = json.loads(files.read(path))
        except (OSError, ValueError):
            return None
        return got if isinstance(got, dict) else None

    @staticmethod
    def _keep(src: Path, dest: Path) -> None:
        try:
            shutil.copyfile(src, dest)
        except OSError:
            log.warning("could not keep a copy of %s", src)

    def save(self) -> None:
        spare = self.path.with_name(self.path.name + ".good")
        try:
            if time.time() - spare.stat().st_mtime > 3600 and self._read(self.path) is not None:      # once an hour is plenty
                self._keep(self.path, spare)
        except OSError:
            pass
        text = json.dumps(self.data, indent=2, ensure_ascii=False)
        if self.guard is not None:
            self.guard.write_text(self.path, text)
        else:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_name(self.path.name + ".tmp")
            tmp.write_text(text, encoding="utf-8")
            files.swap(tmp, self.path)

    # ---------------------------------------------------------------- freeze
    @property
    def frozen(self) -> bool:
        return bool(self.data.get("frozen"))

    def set_frozen(self, value: bool) -> None:
        self.data["frozen"] = bool(value)
        self.data["frozen_why"] = ""
        self.save()

    # ---------------------------------------------------------------- jobs
    @property
    def in_flight(self) -> dict | None:
        v = self.data.get("in_flight")
        return v if isinstance(v, dict) else None

    def set_in_flight(self, job: dict | None) -> None:
        self.data["in_flight"] = job
        self.save()

    def record_evolve(self, agent: str, cost: float, when: datetime | None = None,
                      key: str = "") -> None:
        c = float(cost)
        if not math.isfinite(c) or c < 0:
            c = 0.0
        self.data["evolve_history"].append({
            "agent": agent, "ts": _aware(when or _now()).isoformat(), "cost": c, "key": key,
        })
        self.save()

    def evolves_since(self, since: datetime, agent: str | None = None) -> list[dict]:
        s = _aware(since)
        out = []
        for e in self.data["evolve_history"]:
            ts = _parse(e.get("ts"))
            if ts is None or ts < s:
                continue
            if agent is None or str(e.get("agent", "")).lower() == agent.lower():
                out.append(e)
        return out

    def spent_since(self, since: datetime) -> float:
        total = 0.0
        for e in self.evolves_since(since):
            try:
                c = float(e.get("cost", 0))
            except (TypeError, ValueError):
                continue
            if math.isfinite(c) and c > 0:
                total += c
        return total

    # ---------------------------------------------------------------- graduation
    def graduation(self, agent: str) -> dict:
        g = self.data["graduation"].get(agent.lower())
        if not isinstance(g, dict):
            g = {"count": 0, "graduated": False}
        return {"count": int(g.get("count", 0) or 0), "graduated": bool(g.get("graduated"))}

    def record_graduation_event(self, agent: str, clean: bool) -> None:
        g = self.graduation(agent)
        if clean:
            g["count"] += 1
            if g["count"] >= max(GRADUATION_THRESHOLD, int(getattr(self, "graduation_threshold", None) or 0)):      # stricter is possible, looser is not
                g["graduated"] = True
        else:
            g = {"count": 0, "graduated": False}
        self.data["graduation"][agent.lower()] = g
        self.save()

    def graduated(self, agent: str) -> bool:
        return self.graduation(agent)["graduated"]

    # ---------------------------------------------------------------- schedules
    def due(self, job: str, now: datetime, period_hours: float) -> bool:
        ph = float(period_hours)
        if not math.isfinite(ph) or ph <= 0:
            raise ValueError("period_hours must be a finite positive number")
        last = _parse(self.data["last_run"].get(job))
        return last is None or _aware(now) - last >= timedelta(hours=ph)

    def mark_run(self, job: str, now: datetime) -> None:
        self.data["last_run"][job] = _aware(now).isoformat()
        self.save()

    # ---------------------------------------------------------------- deploys
    def deploys_in_progress(self) -> list[str]:
        return list(self.data["deploys_in_progress"])

    def reset_transient(self) -> str:
        """Forget a job or deploys that were in progress when the previous process stopped (nothing in this
        process can finish them). Returns a short description of what was cleared, or ""."""
        notes = []
        job = self.data.get("in_flight")
        if isinstance(job, dict) and job:
            notes.append(f"Evolve job {job.get('key', '?')} for {job.get('agent', '?')} was in flight.")
        if self.data.get("deploys_in_progress"):
            notes.append("Deploy(s) in progress for " + ", ".join(self.data["deploys_in_progress"]) + ".")
        if not notes:
            return ""
        self.data["in_flight"] = None
        self.data["deploys_in_progress"] = []
        self.save()
        return " ".join(notes)

    def start_deploy(self, agent: str) -> None:
        if agent not in self.data["deploys_in_progress"]:
            self.data["deploys_in_progress"].append(agent)
            self.save()

    def finish_deploy(self, agent: str) -> None:
        self.data["deploys_in_progress"] = [
            a for a in self.data["deploys_in_progress"] if a != agent]
        self.save()

    def block_agent(self, agent: str) -> None:
        if agent.lower() not in self.data["blocked_agents"]:
            self.data["blocked_agents"].append(agent.lower())
            self.save()

    def unblock_agent(self, agent: str) -> None:
        self.data["blocked_agents"] = [
            a for a in self.data["blocked_agents"] if a != agent.lower()]
        self.save()

    def is_blocked(self, agent: str) -> bool:
        return agent.lower() in self.data["blocked_agents"]
