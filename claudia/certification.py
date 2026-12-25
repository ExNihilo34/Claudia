"""Cross-agent certification of proposals aimed at another agent.

A proposal whose author is a fleet agent other than the target must be certified
by the two fleet agents not involved before triage; uncertified after 48 h it expires.
"""

from __future__ import annotations

import logging
import os
import re
from datetime import datetime, timedelta
from typing import Any

from .proposals import Proposal, parse_ts, utcnow
from .safety import redact

log = logging.getLogger(__name__)

EXPIRY = timedelta(hours=48)


def hours(settings: Any = None) -> float:
    """How long the other agents have to answer: [schedule] certification_hours (4.20.0: until then it had no effect)."""
    try:
        return min(720.0, max(1.0, float(settings.certification_hours)))
    except (AttributeError, TypeError, ValueError):
        return EXPIRY.total_seconds() / 3600
ANSWER_RE = re.compile(r"\bcertif\w*\s+([A-Za-z0-9_.:-]+)\s*[:,-]?\s*(yes|no|y|n)\b", re.IGNORECASE)


def _same(a: Any, b: Any) -> bool:
    return str(a or "").strip().lower() == str(b or "").strip().lower()


def needs_certification(p: Proposal, registry: Any) -> bool:
    author = str(p.author or "").strip()
    if not author or author.lower() == "owner" or _same(author, p.target_agent):
        return False
    try:
        return bool(registry.has(author)) and bool(registry.has(p.target_agent))
    except Exception:  # noqa: BLE001
        return False


def certifiers(p: Proposal, registry: Any) -> list[str]:
    """The (up to) two fleet agents that are neither the author nor the target. Claudia herself is never a
    certifier (she drops her own messages, so she could never answer); with three agents that leaves one."""
    me = registry.self_entry()
    me_name = me.name if me is not None else ""
    out = [n for n in registry.fleet()
           if not _same(n, p.author) and not _same(n, p.target_agent) and not _same(n, me_name)]
    return out[:2]


def _cert_map(p: Proposal) -> dict:
    current = getattr(p, "certifications", None)
    if isinstance(current, dict):
        return current
    result: dict = {}
    if isinstance(current, list):
        for entry in current:
            if isinstance(entry, dict) and entry.get("agent"):
                result[str(entry["agent"])] = entry.get("yes")
            elif isinstance(entry, str):
                result[entry] = True
    p.certifications = result
    return result


def _safe_for_discord(text: str) -> str:
    return redact(text).replace("@", "@\u200b")


def request(
    p: Proposal,
    registry: Any,
    messenger: Any,
    store: Any,
    channel_id: int | None = None,
    now: datetime | None = None,
    hours_left: float = 48.0,
) -> None:
    """Mark the proposal awaiting_certification and ask the two uninvolved agents in #break-room."""
    now = now or utcnow()
    names = certifiers(p, registry)
    certs = _cert_map(p)
    for name in names:
        certs.setdefault(name, None)
    p.set_status(
        "awaiting_certification",
        f"certification requested from {', '.join(names) or 'nobody available'}",
        now=now,
    )
    store.save(p)
    if channel_id is None:
        raw = os.environ.get("BREAK_ROOM_CHANNEL_ID", "").strip()
        channel_id = int(raw) if raw.isdigit() else None
    mentions = []
    for name in names:
        try:
            bot_id = getattr(registry.get(name), "bot_user_id", None)
        except Exception:  # noqa: BLE001
            bot_id = None
        mentions.append(f"<@{int(bot_id)}>" if str(bot_id or "").isdigit() else name)
    text = (
        f"Certification request {p.id}: {p.author} proposes for {p.target_agent}: "
        f"{_safe_for_discord(str(p.change))[:300]} (metric: {_safe_for_discord(str(p.metric))[:120]}). "
        f"{' and '.join(mentions)}: please reply 'certify {p.id} yes' or 'certify {p.id} no' within {hours_left:g} h."
    )
    if messenger is not None:
        messenger.send(channel_id, text, key=f"cert-{p.id}")


def record_answer(p: Proposal, agent: str, yes: bool, store: Any, now: datetime | None = None) -> None:
    """Record one certifier's answer. Both yes -> triaged; any no -> rejected."""
    if p.status != "awaiting_certification":
        return
    certs = _cert_map(p)
    match = next((k for k in certs if _same(k, agent)), None)
    if match is None:
        log.info("Ignored certification answer from %s for %s (not a certifier).", agent, p.id)
        return
    certs[match] = bool(yes)
    now = now or utcnow()
    if not yes:
        p.set_status("rejected", f"certification declined by {match}", now=now)
    elif certs and all(v is True for v in certs.values()):   # every uninvolved agent said yes
        p.set_status("triaged", "certified by " + " and ".join(certs), now=now)
    store.save(p)


def handle_message(text: str, author_id: Any, registry: Any, store: Any, now: datetime | None = None) -> Proposal | None:
    """Parse a #break-room reply from a registered agent bot; returns the updated proposal if any."""
    agent = registry.by_bot_id(author_id) if author_id is not None else None
    if not agent:
        return None
    match = ANSWER_RE.search(text or "")
    if not match:
        return None
    pid = match.group(1)
    if not store.exists(pid):
        return None
    p = store.load(pid)
    record_answer(p, agent, match.group(2).lower().startswith("y"), store, now=now)
    return p


def _requested_at(p: Proposal) -> datetime | None:
    history = getattr(p, "history", None)
    if isinstance(history, list):
        for entry in reversed(history):
            if isinstance(entry, dict) and (entry.get("to") == "awaiting_certification"
                                            or entry.get("status") == "awaiting_certification"):
                ts = parse_ts(entry.get("ts") or entry.get("at") or entry.get("time"))
                if ts is not None:
                    return ts
    return parse_ts(p.created_at)


def expire_stale(store: Any, now: datetime, wait: float = 48.0) -> list[Proposal]:
    """Expire proposals that have waited longer for certification than they may."""
    expired: list[Proposal] = []
    for p in store.by_status("awaiting_certification"):
        since = _requested_at(p)
        if since is None:
            continue
        try:
            stale = now - since >= timedelta(hours=wait)
        except TypeError:
            continue
        if stale:
            p.set_status("expired", f"not certified within {wait:g} h", now=now)
            store.save(p)
            expired.append(p)
    return expired
