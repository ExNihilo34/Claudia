"""Proposals: the dataclass and the on-disk queue (proposals/queue/<id>.json)."""

from __future__ import annotations

import json
import os
import re
import secrets
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

STATUSES: tuple[str, ...] = (
    "new", "awaiting_certification", "triaged", "awaiting_approval", "approved",
    "rejected", "expired", "refused", "building", "escalated", "built",
    "deploying", "shipped", "rolled_back", "measured",
)

DEDUP_DAYS = 30
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
# Kept in step with claudia.provider_mode.PROVIDER_MODES (literal here so this module stays import-light).
_PROVIDER_MODES: tuple[str, ...] = ("anthropic_only", "tri_provider")


def _opt_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and number not in (float("inf"), float("-inf")) else None


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def parse_ts(value: str | datetime | None) -> datetime | None:
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        dt = value
    else:
        try:
            dt = datetime.fromisoformat(str(value))
        except ValueError:
            return None
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


def normalise_change(text: str) -> str:
    t = re.sub(r"[^a-z0-9 ]+", " ", str(text).lower())
    return re.sub(r"\s+", " ", t).strip()


def valid_id(pid: str) -> bool:
    return bool(_ID_RE.match(str(pid)))


@dataclass
class Proposal:
    id: str
    created_at: str
    author: str
    target_agent: str
    problem: str
    change: str
    expected_gain: str
    metric: str
    source_message_ids: list[str] = field(default_factory=list)
    certifications: dict[str, bool] = field(default_factory=dict)
    impact: int | None = None
    effort: int | None = None
    tier: int | None = None
    status: str = "new"
    run_id: str | None = None
    version_folder: str | None = None
    measurement: dict | None = None
    # Extra bookkeeping (not part of the minimum contract fields).
    tier_reason: str = ""
    measure_note: str = ""   # 3.2.0-public.2: set at triage when the metric has no data source (shown on the card)
    touched_paths: list[str] = field(default_factory=list)
    card_message_id: str | None = None
    deployed_at: str | None = None
    previous_folder: str | None = None
    auto_approve_after: str | None = None
    history: list[dict] = field(default_factory=list)
    # 3.3.0: provider mode (None = the configured default when approved) and escalation bookkeeping.
    provider_mode: str | None = None
    approval: dict | None = None
    original_cap: float | None = None
    topped_up: float = 0.0
    escalation_thread: str | None = None
    last_reminder: str | None = None
    early: dict | None = None            # 4.4.0: the latest look before the 7 days are over (claudia/measure.py)

    def set_status(self, status: str, note: str = "", now: datetime | None = None) -> None:
        if status not in STATUSES:
            raise ValueError(f"unknown status '{status}'")
        self.history.append({
            "ts": (now or utcnow()).isoformat(),
            "from": self.status, "to": status, "note": note,
        })
        self.status = status

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> "Proposal":
        known = {f.name for f in fields(cls)}
        kw = {k: v for k, v in data.items() if k in known}
        for req in ("id", "created_at", "author", "target_agent", "problem",
                    "change", "expected_gain", "metric"):
            kw.setdefault(req, "")
        p = cls(**kw)
        if p.status not in STATUSES:
            p.status = "new"
        p.source_message_ids = [str(x) for x in (p.source_message_ids or [])]
        p.certifications = {str(k): bool(v) for k, v in (p.certifications or {}).items()}
        if p.provider_mode is not None and str(p.provider_mode) not in _PROVIDER_MODES:
            p.provider_mode = None
        if p.approval is not None and not isinstance(p.approval, dict):
            p.approval = None
        if p.early is not None and not isinstance(p.early, dict):
            p.early = None
        p.original_cap = _opt_float(p.original_cap)
        topped = _opt_float(p.topped_up)
        p.topped_up = topped if topped is not None and topped >= 0 else 0.0
        if p.escalation_thread is not None:
            p.escalation_thread = str(p.escalation_thread)
        return p

    def to_markdown(self) -> str:
        lines = [
            f"# Proposal {self.id}",
            "",
            f"- Target agent: {self.target_agent}",
            f"- Author: {self.author}",
            f"- Created: {self.created_at}",
            f"- Tier: {self.tier if self.tier is not None else 'unscored'}"
            + (f" ({self.tier_reason})" if self.tier_reason else ""),
            f"- Impact/effort: {self.impact}/{self.effort}",
            f"- Provider mode: {self.provider_mode or 'default'}",
            "",
            "## Problem", "", self.problem or "(none)", "",
            "## Proposed change", "", self.change or "(none)", "",
            "## Expected gain", "", self.expected_gain or "(none)", "",
            "## Metric that proves it", "", self.metric or "(none)", "",
        ]
        if self.touched_paths:
            lines += ["## Files expected to change", ""]
            lines += [f"- {p}" for p in self.touched_paths]
            lines.append("")
        return "\n".join(lines)


def new_id(now: datetime | None = None) -> str:
    n = now or utcnow()
    return f"P{n.strftime('%Y%m%d')}-{secrets.token_hex(3)}"


class ProposalStore:
    """JSON files in proposals/queue/. Writes go through a FileGuard when one is given."""

    def __init__(self, queue_dir: Path, guard: Any = None) -> None:
        self.queue_dir = Path(queue_dir)
        self.guard = guard

    def path_for(self, pid: str) -> Path:
        if not valid_id(pid):
            raise ValueError(f"invalid proposal id '{pid}'")
        return self.queue_dir / f"{pid}.json"

    def new_id(self, now: datetime | None = None) -> str:
        while True:
            pid = new_id(now)
            if not self.path_for(pid).exists():
                return pid

    def save(self, p: Proposal) -> Path:
        path = self.path_for(p.id)
        text = json.dumps(p.to_dict(), indent=2, ensure_ascii=False)
        if self.guard is not None:
            self.guard.write_text(path, text)
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.__dict__.get("_texts", {}).pop(path.name, None)   # never trust a cached copy of what we just wrote
        return path

    def exists(self, pid: str) -> bool:
        return valid_id(pid) and self.path_for(pid).is_file()

    def load(self, pid: str) -> Proposal:
        path = self.path_for(pid)
        if not path.is_file():
            raise KeyError(f"no proposal '{pid}'")
        return Proposal.from_dict(json.loads(path.read_text(encoding="utf-8")))

    def _scan(self) -> list[tuple[str, str]]:
        """(status, file text) of every proposal file. 3.2.0-public.2: a file is only opened again when its size
        or modified time changed, so the every-minute scheduler pass (which asks several times) costs one
        folder listing instead of re-reading and re-parsing the whole queue each time."""
        if not self.queue_dir.is_dir():
            return []
        cache: dict[str, tuple[tuple[int, int], str, str]] = self.__dict__.setdefault("_texts", {})
        seen: set[str] = set()
        out: list[tuple[str, str]] = []
        try:
            entries = sorted((e for e in os.scandir(self.queue_dir) if e.name.endswith(".json")),
                             key=lambda e: e.name)
        except OSError:
            return []
        for e in entries:
            try:
                st = e.stat()
                stamp = (st.st_mtime_ns, st.st_size)
                hit = cache.get(e.name)
                if hit is None or hit[0] != stamp:
                    text = Path(e.path).read_text(encoding="utf-8")
                    status = Proposal.from_dict(json.loads(text)).status
                    hit = cache[e.name] = (stamp, status, text)
                seen.add(e.name)
                out.append((hit[1], hit[2]))
            except (OSError, ValueError, TypeError, AttributeError):
                continue
        for name in [n for n in cache if n not in seen]:
            del cache[name]
        return out

    def _build(self, texts: list[str]) -> list[Proposal]:
        out = [Proposal.from_dict(json.loads(t)) for t in texts]   # fresh objects for every caller
        out.sort(key=lambda p: p.created_at)
        return out

    def all(self) -> list[Proposal]:
        return self._build([text for _, text in self._scan()])

    def by_status(self, *statuses: str) -> list[Proposal]:
        return self._build([text for status, text in self._scan() if status in statuses])

    def find_duplicate(self, target: str, change: str, now: datetime,
                       exclude_id: str | None = None) -> Proposal | None:
        norm = normalise_change(change)
        if not norm:
            return None
        cutoff = (parse_ts(now) or utcnow()) - timedelta(days=DEDUP_DAYS)
        for p in self.all():
            if exclude_id and p.id == exclude_id:
                continue
            created = parse_ts(p.created_at)
            if created is not None and created < cutoff:
                continue
            if p.target_agent.lower() == str(target).lower() and normalise_change(p.change) == norm:
                return p
        return None

    def is_duplicate(self, target: str, change: str, now: datetime,
                     exclude_id: str | None = None) -> bool:
        return self.find_duplicate(target, change, now, exclude_id) is not None
