"""Owner authorisation for Discord messages, button presses and reactions.

Every owner-only action is checked against OWNER_DISCORD_ID in code before any
handler runs. Anyone else gets a polite refusal and the attempt is logged.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

OWNER_ACTIONS: frozenset[str] = frozenset(
    {"approve", "reject", "evolve", "set", "restart", "freeze", "unfreeze", "rollback", "deploy", "estop", "backup", "note", "find",
     # 3.3.0: provider-mode, edit and escalation controls
     "settings", "mode", "edit", "topup", "package", "resume"}
)


def _normalise_id(value: int | str | None) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    if text.startswith("<@") and text.endswith(">"):
        text = text[2:-1].lstrip("!")
    if not text.isdigit():
        return None
    return str(int(text))


def owner_id() -> str | None:
    """The configured owner id, or None when OWNER_DISCORD_ID is missing or malformed."""
    return _normalise_id(os.environ.get("OWNER_DISCORD_ID"))


def is_owner(user_id: int | str | None) -> bool:
    """True only when user_id equals the configured OWNER_DISCORD_ID."""
    configured = owner_id()
    candidate = _normalise_id(user_id)
    if configured is None or candidate is None:
        return False
    return configured == candidate


def requires_owner(action: str) -> bool:
    return str(action or "").strip().lower().lstrip("!") in OWNER_ACTIONS


def authorize(user_id: int | str | None, action: str) -> str | None:
    """Return None when the user may perform the action, else a polite refusal text.

    Used identically for typed commands, Approve/Deny buttons and check/cross reactions.
    """
    name = str(action or "").strip().lower().lstrip("!")
    if name not in OWNER_ACTIONS:
        return None
    if is_owner(user_id):
        return None
    if owner_id() is None:
        log.warning("Refused %r: OWNER_DISCORD_ID is not configured (user %s).", name, user_id)
        return (
            "Sorry, I can't do that: no owner is configured yet (OWNER_DISCORD_ID is missing). "
            "This attempt was logged."
        )
    log.warning("Refused owner-only action %r from non-owner user %s.", name, user_id)
    return f"Sorry, only the owner can use '{name}'. This attempt was logged."
