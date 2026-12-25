"""Messaging adapters.

Callers (sync code: triage, certification, deployer) use the Messenger interface. DiscordMessenger
only queues messages in a thread-safe Outbox; the bot's event loop delivers them with pump(),
retrying with backoff for up to 10 minutes, or 12 hours while there is no line at all. Cards are keyed by proposal id and their message ids are
persisted, so a card is never posted twice. An uncertain send (timeout) is reconciled against the
channel history before any retry.
"""

from __future__ import annotations

import asyncio
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Protocol

from claudia.config import is_dry_run, is_sandbox
from claudia.safety import redact

log = logging.getLogger(__name__)

MAX_LEN = 1900
OUTBOX_MAX_AGE = 600.0
OFFLINE_MAX_AGE = 12 * 3600.0        # 4.16.0: while Discord cannot be reached at all, news is kept this long
LATE_AFTER = 300.0                   # and says when it was meant to arrive
SEND_TIMEOUT = 15.0
LATE = "\n-# Meant for "


class Messenger(Protocol):
    def send(self, channel_id: int | None, text: str, key: str | None = None) -> bool: ...

    def post_card(self, proposal_id: str, text: str, channel_id: int | None = None) -> bool: ...

    def update_card(self, proposal_id: str, text: str, final: bool = False) -> bool: ...


def split_text(text: str, limit: int = MAX_LEN) -> list[str]:
    text = text or ""
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    rest = text
    while rest:
        if len(rest) <= limit:
            chunks.append(rest)
            break
        cut = rest.rfind("\n", 0, limit)
        if cut <= 0:
            cut = limit
        chunks.append(rest[:cut])
        rest = rest[cut:].lstrip("\n")
    return chunks


@dataclass
class OutItem:
    kind: str  # "send" | "card" | "edit"
    channel_id: int | None
    text: str
    key: str | None = None
    card_id: str | None = None
    final: bool = False
    created: float = 0.0
    attempts: int = 0
    next_try: float = 0.0
    uncertain: bool = False
    last_error: str = ""


class Outbox:
    """Thread-safe queue with key de-duplication and exponential backoff."""

    def __init__(
        self,
        max_age: float = OUTBOX_MAX_AGE,
        base_delay: float = 5.0,
        max_delay: float = 120.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.max_age = max_age
        self.base_delay = base_delay
        self.max_delay = max_delay
        self._clock = clock
        self._items: list[OutItem] = []
        self._keys: set[str] = set()
        self._lock = threading.Lock()

    def __len__(self) -> int:
        with self._lock:
            return len(self._items)

    def enqueue(self, item: OutItem) -> bool:
        with self._lock:
            if item.key and item.key in self._keys:
                return False
            if item.kind == "edit":
                for queued in self._items:
                    if queued.card_id == item.card_id and queued.kind in ("card", "edit"):
                        queued.text = item.text
                        queued.final = queued.final or item.final
                        return True
            now = self._clock()
            item.created = item.created or now
            item.next_try = now
            if item.key:
                self._keys.add(item.key)
            self._items.append(item)
            return True

    def has_card(self, card_id: str) -> bool:
        with self._lock:
            return any(i.card_id == card_id and i.kind == "card" for i in self._items)

    def pop_due(self) -> list[OutItem]:
        now = self._clock()
        with self._lock:
            due = [i for i in self._items if i.next_try <= now]
            self._items = [i for i in self._items if i.next_try > now]
            return due

    def age(self, item: OutItem) -> float:
        return self._clock() - item.created

    def requeue(self, item: OutItem, error: str, uncertain: bool, offline: bool = False) -> bool:
        """Schedule a retry; returns False (and logs) when the 10-minute window (12 hours without a line) is over."""
        now = self._clock()
        item.attempts += 1
        item.last_error = error
        item.uncertain = item.uncertain or uncertain
        if now - item.created >= (max(self.max_age, OFFLINE_MAX_AGE) if offline else self.max_age):
            log.error("Gave up on a Discord message after %d attempts: %s", item.attempts, error)
            return False
        item.next_try = now + min(self.max_delay, self.base_delay * (2 ** (item.attempts - 1)))
        with self._lock:
            self._items.append(item)
        return True


class CardIndex:
    """proposal id -> {channel_id, message_id}, persisted so cards survive restarts."""

    def __init__(self, path: Path, guard: Any = None) -> None:
        self.path = Path(path)
        self.guard = guard
        self._lock = threading.Lock()
        self._data: dict[str, dict] = {}
        if self.path.exists():
            try:
                loaded = json.loads(self.path.read_text(encoding="utf-8"))
                if isinstance(loaded, dict):
                    self._data = {str(k): v for k, v in loaded.items() if isinstance(v, dict)}
            except (OSError, json.JSONDecodeError) as exc:
                log.error("Could not read card index %s: %s", self.path, exc)

    def get(self, proposal_id: str) -> dict | None:
        with self._lock:
            return self._data.get(proposal_id)

    def set(self, proposal_id: str, channel_id: int, message_id: int) -> None:
        with self._lock:
            self._data[proposal_id] = {"channel_id": int(channel_id), "message_id": int(message_id)}
            text = json.dumps(self._data, indent=1)
        try:
            if self.guard is not None:
                self.guard.write_text(self.path, text)
            else:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(text, encoding="utf-8")
        except Exception as exc:
            log.error("Could not save card index: %s", exc)


class DiscordMessenger:
    def __init__(
        self,
        client: Any,
        claudia_channel_id: int | None,
        *,
        cards: CardIndex,
        view_factory: Callable[[str], Any] | None = None,
        outbox: Outbox | None = None,
        blocked: bool | None = None,
        timeout: float = SEND_TIMEOUT,
    ) -> None:
        self.client = client
        self.claudia_channel_id = claudia_channel_id
        self.cards = cards
        self.view_factory = view_factory
        self.outbox = outbox if outbox is not None else Outbox()
        self._blocked = blocked
        self.timeout = timeout

    def _is_blocked(self) -> bool:
        """Discord output is blocked only in the test sandbox (or when a test says so).

        Dry-run no longer silences Claudia: the owner must be able to talk to her and see her cards
        while DRY_RUN=1; the actions themselves (builds, restarts, backups, file writes) are blocked
        in their own modules. Every message posted in dry-run is marked [DRY RUN] (R18).
        """
        if self._blocked is not None:
            return bool(self._blocked)
        return is_sandbox()

    @staticmethod
    def _mark(text: str) -> str:
        if is_dry_run() and not text.startswith("[DRY RUN]"):
            return "[DRY RUN] " + text
        return text

    # ------------------------------------------------------------------ sync interface
    def send(self, channel_id: int | None, text: str, key: str | None = None) -> bool:
        text = self._mark(redact(text))
        if not channel_id:
            # Callers that have no channel of their own (Evolve progress, deploy notices, measurement)
            # mean #claudia.
            channel_id = self.claudia_channel_id
        if not channel_id:
            log.warning("No channel configured; message not sent: %s", text[:120])
            return False
        if self._is_blocked():
            log.info("Sandbox: would post to channel %s: %s", channel_id, text[:300])
            return False
        ok = False
        for i, chunk in enumerate(split_text(text)):
            ok = self.outbox.enqueue(
                OutItem("send", int(channel_id), chunk, key=f"{key}:{i}" if key else None)
            ) or ok
        return ok

    def post_card(self, proposal_id: str, text: str, channel_id: int | None = None) -> bool:
        if self.cards.get(proposal_id) or self.outbox.has_card(proposal_id):
            return self.update_card(proposal_id, text)
        target = channel_id or self.claudia_channel_id
        text = self._mark(redact(text))[:MAX_LEN]
        if not target:
            log.warning("No #claudia channel configured; card %s not posted", proposal_id)
            return False
        if self._is_blocked():
            log.info("Sandbox: would post card %s: %s", proposal_id, text[:300])
            return False
        return self.outbox.enqueue(
            OutItem("card", int(target), text, key=f"card:{proposal_id}", card_id=proposal_id)
        )

    def update_card(self, proposal_id: str, text: str, final: bool = False) -> bool:
        text = self._mark(redact(text))[:MAX_LEN]
        if self._is_blocked():
            log.info("Sandbox: would update card %s: %s", proposal_id, text[:300])
            return False
        record = self.cards.get(proposal_id)
        channel_id = record["channel_id"] if record else self.claudia_channel_id
        if not record and not self.outbox.has_card(proposal_id):
            return self.post_card(proposal_id, text)
        return self.outbox.enqueue(
            OutItem("edit", int(channel_id) if channel_id else None, text, card_id=proposal_id, final=final)
        )

    # ------------------------------------------------------------------ async delivery
    async def run_pump(self, interval: float = 2.0) -> None:
        while not self.client.is_closed():
            await self.pump()
            await asyncio.sleep(interval)

    async def pump(self) -> int:
        delivered = 0
        for item in self.outbox.pop_due():
            if item.kind == "send" and self.outbox.age(item) > OFFLINE_MAX_AGE:
                log.warning("A message from more than 12 hours ago is not posted any more")
                continue
            try:
                await self._deliver(item)
                delivered += 1
            except Exception as exc:
                outcome = self._classify(exc)
                if outcome == "drop":
                    log.error("Discord refused a message (%s); not retrying", type(exc).__name__)
                else:
                    self.outbox.requeue(item, type(exc).__name__, uncertain=(outcome == "uncertain"),
                                        offline=isinstance(exc, OSError) and not isinstance(exc, TimeoutError))
        return delivered

    @staticmethod
    def _classify(exc: Exception) -> str:
        if isinstance(exc, (asyncio.TimeoutError, TimeoutError, ConnectionError, OSError)):
            return "uncertain"
        try:
            import discord
        except ImportError:
            return "drop"
        if isinstance(exc, (discord.Forbidden, discord.NotFound)):
            return "drop"
        if isinstance(exc, discord.HTTPException):
            status = getattr(exc, "status", 0) or 0
            return "uncertain" if status >= 500 or status == 429 else "drop"
        return "drop"

    async def _channel(self, channel_id: int) -> Any:
        channel = self.client.get_channel(channel_id)
        if channel is None:
            channel = await asyncio.wait_for(self.client.fetch_channel(channel_id), self.timeout)
        return channel

    async def _find_existing(self, channel: Any, item: OutItem) -> Any:
        me = getattr(self.client, "user", None)
        my_id = getattr(me, "id", None)
        async for msg in channel.history(limit=50):
            if my_id is not None and getattr(msg.author, "id", None) != my_id:
                continue
            content = msg.content or ""
            if item.kind == "card" and item.card_id and item.card_id in content:
                return msg
            if item.kind == "send" and content.split(LATE)[0] == item.text[:MAX_LEN - 60 if LATE in content else None]:
                return msg
        return None

    async def _deliver(self, item: OutItem) -> None:
        if item.channel_id is None:
            log.warning("Dropping message with no channel")
            return
        channel = await self._channel(item.channel_id)
        if item.kind == "edit":
            record = self.cards.get(item.card_id or "")
            if record is None:
                item.kind = "card"
            else:
                msg = await asyncio.wait_for(channel.fetch_message(record["message_id"]), self.timeout)
                kwargs: dict[str, Any] = {"content": item.text}
                if item.final:
                    kwargs["view"] = None
                elif self.view_factory is not None:
                    kwargs["view"] = self.view_factory(item.card_id or "")
                await asyncio.wait_for(msg.edit(**kwargs), self.timeout)
                return
        if item.uncertain:
            existing = await self._find_existing(channel, item)
            if existing is not None:
                log.info("Message already delivered earlier; not posting it again")
                if item.kind == "card" and item.card_id:
                    self.cards.set(item.card_id, channel.id, existing.id)
                return
        kwargs = {}
        if item.kind == "card" and self.view_factory is not None and item.card_id:
            kwargs["view"] = self.view_factory(item.card_id)
        text = item.text
        late = self.outbox.age(item)
        if item.kind == "send" and late > LATE_AFTER:
            meant = datetime.now().astimezone() - timedelta(seconds=late)
            text = f"{text[:MAX_LEN - 60]}{LATE}{meant:%b %d, %I:%M %p}; Discord could not be reached."
        msg = await asyncio.wait_for(channel.send(text, **kwargs), self.timeout)
        if item.kind == "card" and item.card_id:
            self.cards.set(item.card_id, channel.id, msg.id)


@dataclass
class FakeMessenger:
    """In-memory Messenger for tests."""

    sent: list[tuple[int | None, str]] = field(default_factory=list)
    cards: dict[str, str] = field(default_factory=dict)
    card_posts: dict[str, int] = field(default_factory=dict)
    final_cards: set[str] = field(default_factory=set)
    keys: set[str] = field(default_factory=set)

    def send(self, channel_id: int | None, text: str, key: str | None = None) -> bool:
        if key and key in self.keys:
            return False
        if key:
            self.keys.add(key)
        self.sent.append((channel_id, redact(text)))
        return True

    def post_card(self, proposal_id: str, text: str, channel_id: int | None = None) -> bool:
        if proposal_id in self.cards:
            return self.update_card(proposal_id, text)
        self.cards[proposal_id] = redact(text)
        self.card_posts[proposal_id] = self.card_posts.get(proposal_id, 0) + 1
        return True

    def update_card(self, proposal_id: str, text: str, final: bool = False) -> bool:
        if proposal_id not in self.cards:
            return self.post_card(proposal_id, text)
        self.cards[proposal_id] = redact(text)
        if final:
            self.final_cards.add(proposal_id)
        return True

    def texts(self) -> list[str]:
        return [t for _, t in self.sent]
