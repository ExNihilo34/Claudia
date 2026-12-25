"""The app inbox: how the Claudia app talks to the running Claudia without Discord (3.1.0).

The desktop app drops a small request file into <home>/inbox/. The running bot picks it up within a
couple of seconds, runs it through exactly the same command handler as a message in #claudia, and
writes the reply to <home>/inbox/done/. Nothing here adds a new power: every request is one of the
existing ! commands (or a plain question), with the same limits, tiers, freeze and budget checks.

Rules kept on purpose:
- Requests come from files on the owner's own PC, in Claudia's own folder, so they run as the owner.
- A request older than MAX_AGE is refused, never run late (so a build cannot start hours after the
  click because Claudia happened to be off).
- Restarting or changing a setting of a trading agent is refused here: that stays in the agent's own app.
  The emergency stop is the one exception, as before.
- Every request and reply is written to logs/said.jsonl and echoed to #claudia, so there is one record.

This module is also the app's side of the conversation (submit / read_reply / said); it needs nothing
but the standard library so the app can load it without Claudia's other parts.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable

from . import files

log = logging.getLogger(__name__)

INBOX_DIR = "inbox"
DONE_DIR = "done"
WORKING_DIR = "working"              # what she has begun: 4.44.0
SAID_FILE = "said.jsonl"
OWNER = "owner"                     # how the owner is called in said.jsonl; an edition may use a name
MAX_AGE = timedelta(minutes=10)
MAX_TEXT = 4000
KEEP_DONE = 300
POLL_SECONDS = 2.0
SAID_MAX_BYTES = 2_000_000
OWN_APP_ONLY = ("zapp", "meowth")            # normal stop/restart/settings live in their own apps
OWN_APP_COMMANDS = ("restart", "set")
_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,64}$")
_LOCK = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def inbox_dir(home: Path) -> Path:
    return Path(home) / INBOX_DIR


def said_path(home: Path) -> Path:
    return Path(home) / "logs" / SAID_FILE


def _write_json(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    files.swap(tmp, path)


def _parse(ts: Any) -> datetime | None:
    try:
        d = datetime.fromisoformat(str(ts))
    except (TypeError, ValueError):
        return None
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


# ---------------------------------------------------------------------------- the shared record
def record(home: Path, who: str, text: str, *, via: str = "", kind: str = "message",
           req: str | None = None, usd: float | None = None, by: str = "", now: datetime | None = None,
           device: str = "") -> None:
    """Append one line to logs/said.jsonl (who = 'owner' or 'claudia'). Never raises."""
    try:
        from .safety import redact
        text = redact(text)
    except Exception:  # noqa: BLE001 - the app may load this file on its own
        pass
    if who == "owner":
        try:
            from . import quiet
            quiet.heard_owner(now)
        except ImportError:                 # the app may load this file on its own
            pass
    row = {"ts": (now or _now()).isoformat(), "who": OWNER if who == "owner" else who, "via": via, "kind": kind, "text": str(text)}
    if req:
        row["req"] = req
    if usd:
        row["usd"] = round(usd, 6)
    if by:
        row["by"] = by
    if device:
        row["device"] = device
    path = said_path(home)
    try:
        with _LOCK:
            path.parent.mkdir(parents=True, exist_ok=True)
            if path.is_file() and path.stat().st_size > SAID_MAX_BYTES:
                files.swap(path, path.with_name(SAID_FILE + ".1"))
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        log.exception("could not write %s", path)


def _row(line: str) -> dict | None:
    """One line of the record as it was written; None when it is damaged."""
    try:
        row = json.loads(line)
    except ValueError:
        return None
    return row if isinstance(row, dict) and isinstance(row.get("text"), str) else None


def _plain(row: dict) -> dict:
    return {**row, "who": "owner"} if row.get("who") == OWNER else row


def lately(home: Path, limit: int = 200) -> list[dict]:
    """What said() gives, with the owner always called "owner"."""
    return [_plain(row) for row in said(home, limit)]


def said(home: Path, limit: int = 200) -> list[dict]:
    """The last `limit` things said, oldest first, word for word as recorded. The Claudia app in Fleet Apps reads this one,
    and it knows the owner by the word in OWNER."""
    path = said_path(home)
    try:
        with path.open("rb") as fh:
            fh.seek(0, os.SEEK_END)
            size = fh.tell()
            fh.seek(max(0, size - 400_000))
            raw = fh.read().decode("utf-8", "replace")
    except OSError:
        return []
    rows = [row for row in map(_row, raw.splitlines()) if row]
    return rows[-limit:]


def search(home: Path, words: str, *, shown: Any = None, limit: int = 120, most: int = 8_000_000) -> tuple[list[dict], int]:
    """Everything said that holds all of `words`, in any order and case: (the newest `limit`, oldest first; how many there are).
    shown(row) gives the text as the owner sees it; without it the words are looked for in the text as it was typed."""
    want = str(words or "").lower().split()
    out = []
    for row in everything(home, most) if want else ():
        text = f"{row['text']}\n{shown(row) if shown else ''}".lower()
        if all(w in text for w in want):
            out.append(row)
    return out[-limit:], len(out)


def everything(home: Path, most: int = 8_000_000) -> list[dict]:
    """All that the owner and Claudia said, oldest first, as far back as the last `most` bytes of the record go."""
    try:
        with said_path(home).open("rb") as fh:
            size = fh.seek(0, os.SEEK_END)
            fh.seek(max(0, size - most))
            raw = fh.read().decode("utf-8", "replace")
    except OSError:
        return []
    return [_plain(row) for row in map(_row, raw.splitlines()) if row and row.get("who") in (OWNER, "owner", "claudia")]


# ---------------------------------------------------------------------------- the app's side
def submit(home: Path, text: str, *, source: str = "app", now: datetime | None = None, tail: str | None = None) -> str:
    """Drop one request for the running Claudia. Returns its id, which ends in `tail` if one is given."""
    text = (text or "").strip()
    if not text:
        raise ValueError("Nothing to send.")
    if len(text) > MAX_TEXT:
        raise ValueError(f"That is too long ({len(text)} characters; the limit is {MAX_TEXT}).")
    rid = (now or _now()).strftime("%Y%m%d-%H%M%S-") + (tail or uuid.uuid4().hex[:8])
    _write_json(inbox_dir(home) / f"{rid}.json",
                {"id": rid, "text": text, "created_at": (now or _now()).isoformat(), "source": source})
    return rid


def read_reply(home: Path, rid: str) -> dict | None:
    """The reply to request `rid`, or None while Claudia has not answered yet."""
    if not _ID_RE.match(rid or ""):
        return None
    try:
        data = json.loads((inbox_dir(home) / DONE_DIR / f"{rid}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def cancel(home: Path, rid: str) -> bool:
    """Take back a request Claudia has not picked up yet. True when it was removed in time."""
    if not _ID_RE.match(rid or ""):
        return False
    try:
        (inbox_dir(home) / f"{rid}.json").unlink()
        return True
    except OSError:
        return False


def pending(home: Path) -> list[Path]:
    try:
        return sorted(p for p in inbox_dir(home).glob("*.json") if p.is_file())
    except OSError:
        return []


# ---------------------------------------------------------------------------- Claudia's side
def own_app_refusal(text: str) -> str | None:
    """Normal restart / settings of a trading agent stay in that agent's own app."""
    body = text.strip()
    if not body.startswith("!"):
        return None
    name, _, args = body[1:].partition(" ")
    if name.lower() not in OWN_APP_COMMANDS:
        return None
    target = (args.split() or [""])[0].lower().strip(":")
    if target in OWN_APP_ONLY:
        return (f"Not from here: restarting {target.title()} or changing its settings is done in {target.title()}'s "
                f"own app. The emergency stop is the only {target.title()} control I carry.")
    return None


def _claim(home: Path, path: Path) -> Path | None:
    """4.44.0: take a request out of the inbox before anything is done with it. The apps see it leave and wait for the reply;
    until then they may take it back. None: it was taken back just now, or it cannot be moved yet and is tried again."""
    mine = inbox_dir(home) / WORKING_DIR / path.name
    try:
        mine.parent.mkdir(parents=True, exist_ok=True)
        files.swap(path, mine)
        return mine
    except OSError as exc:
        if not isinstance(exc, FileNotFoundError):
            log.warning("could not take %s yet: %s", path.name, exc)
        return None


def working(home: Path) -> bool:
    """Is a request being worked on right now?"""
    try:
        return any((inbox_dir(home) / WORKING_DIR).glob("*.json"))
    except OSError:
        return False


def settle(home: Path, now: datetime | None = None) -> list[dict]:
    """At the start: what was being worked on when Claudia ended. It is never run again, because it may have been done."""
    out = []
    try:
        left = sorted((inbox_dir(home) / WORKING_DIR).glob("*.json"))
    except OSError:
        return out
    for path in left:
        rid, when = path.stem, now or _now()
        data = None
        try:
            data = json.loads(files.text(path))
        except (OSError, ValueError):
            pass
        if not _ID_RE.match(rid) or (inbox_dir(home) / DONE_DIR / path.name).is_file():
            path.unlink(missing_ok=True)
            continue
        text = str(data.get("text") or "") if isinstance(data, dict) else ""
        reply = "I was restarted while I worked on this, so it may be done, half done or not done. Look first, then send it again if it is needed."
        record(home, "claudia", f"{text[:120]}: {reply}" if text else reply, via="app", kind="reply", req=rid, now=when)
        out.append(_finish(home, path, rid, text, reply, False, when))
    return out


def _finish(home: Path, path: Path, rid: str, text: str, reply: str, ok: bool, now: datetime) -> dict:
    result = {"id": rid, "text": text, "reply": reply, "ok": ok, "answered_at": now.isoformat()}
    try:
        _write_json(inbox_dir(home) / DONE_DIR / f"{rid}.json", result)
    except OSError:
        log.exception("could not write the reply to %s", rid)
    try:
        path.unlink()
    except OSError:
        pass
    return result


def _prune(home: Path) -> None:
    try:
        done = sorted((inbox_dir(home) / DONE_DIR).glob("*.json"))
    except OSError:
        return
    for old in done[:-KEEP_DONE]:
        try:
            old.unlink()
        except OSError:
            pass


def _echo(ctx: Any, text: str) -> None:
    """Post to #claudia without writing said.jsonl a second time."""
    messenger = getattr(ctx, "messenger", None)
    messenger = getattr(messenger, "inner", messenger)
    if messenger is None:
        return
    try:
        messenger.send(getattr(ctx, "claudia_channel_id", None), text)
    except Exception:  # noqa: BLE001
        log.exception("could not echo an app request to #claudia")


def process(ctx: Any, home: Path, *, now: datetime | None = None,
            run_command: Callable[[str, Any, Any], str] | None = None,
            run_question: Callable[[str, Any], str] | None = None) -> list[dict]:
    """Answer every waiting request once. Returns the replies written."""
    from . import auth

    out: list[dict] = []
    for path in pending(home):
        when = now or _now()
        rid = path.stem
        path = _claim(home, path)
        if path is None:
            continue
        try:
            data = json.loads(files.text(path))
        except (OSError, ValueError):
            data = None
        if not _ID_RE.match(rid) or not isinstance(data, dict) or data.get("id") != rid:
            log.warning("ignored a malformed inbox file: %s", path.name)
            try:
                path.unlink()
            except OSError:
                pass
            continue
        text = str(data.get("text") or "").strip()
        created = _parse(data.get("created_at"))
        if not text or len(text) > MAX_TEXT:
            out.append(_finish(home, path, rid, text[:200], "Refused: empty or too long.", False, when))
            continue
        if created is None or when - created > MAX_AGE or created - when > timedelta(minutes=2):
            out.append(_finish(home, path, rid, text,
                               "Not run: this was sent while I was not listening and is now too old. "
                               "Nothing happened. Send it again if you still want it.", False, when))
            record(home, "claudia", f"Skipped an old request from the app: {text[:120]}", via="app", req=rid, now=when)
            continue
        record(home, "owner", text, via="app", req=rid, now=when, device="iPhone" if data.get("source") == "phone" else "")
        refusal, usd, by = own_app_refusal(text), None, ""
        ok = True
        if refusal:
            reply, ok = refusal, False
        elif text.startswith("!"):
            if run_command is None:
                from .commands import handle_command as run_command  # type: ignore[no-redef]
            owner = auth.owner_id()
            if owner is None:
                reply, ok = "Refused: OWNER_DISCORD_ID is not set in my .env, so I cannot tell who the owner is.", False
            else:
                reply = run_command(text, owner, ctx)
        else:
            try:
                if run_question is None:
                    from .answers import answer as run_question  # type: ignore[no-redef]
                take = getattr(getattr(ctx, "ledger", None), "take_cost", None)
                if take:
                    take()
                reply = run_question(text, ctx)
                usd = take() if take else None
                by = "oracle" if getattr(getattr(ctx, "ledger", None), "take_free", bool)() is True else ""
            except Exception as exc:  # noqa: BLE001
                log.exception("answering an app question failed")
                reply, ok = f"I could not answer that ({type(exc).__name__}); details are in logs/claudia.log.", False
        reply = str(reply or "(no reply)")
        record(home, "claudia", reply, via="app", kind="reply", req=rid, usd=usd, by=by, now=when)
        _echo(ctx, f"From the Claudia app{' on the iPhone' if data.get('source') == 'phone' else ''}: {text}\n{reply}")
        out.append(_finish(home, path, rid, text, reply, ok, when))
    if out:
        _prune(home)
    return out


class Tee:
    """Wraps the Discord messenger so everything Claudia posts in #claudia also lands in said.jsonl."""

    def __init__(self, inner: Any, home: Path, claudia_channel_id: Any = None) -> None:
        self.inner = inner
        self.home = Path(home)
        self.claudia_channel_id = claudia_channel_id
        self._keys: set[str] = set()
        self._cards: dict[str, str] = {}

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def _mine(self, channel_id: Any) -> bool:
        return not channel_id or self.claudia_channel_id is None or channel_id == self.claudia_channel_id

    def send(self, channel_id: Any, text: str, key: str | None = None) -> bool:
        sent = self.inner.send(channel_id, text, key)
        repeat = key is not None and key in self._keys
        if key is not None:
            self._keys.add(key)
        if not repeat and self._mine(channel_id):
            record(self.home, "claudia", text, via="discord")
        return sent

    def _card(self, proposal_id: str, text: str) -> None:
        if self._cards.get(proposal_id) != text:
            self._cards[proposal_id] = text
            record(self.home, "claudia", text, via="discord", kind="card", req=proposal_id)

    def post_card(self, proposal_id: str, text: str, channel_id: Any = None) -> bool:
        done = self.inner.post_card(proposal_id, text, channel_id)
        if self._mine(channel_id):
            self._card(proposal_id, text)
        return done

    def update_card(self, proposal_id: str, text: str, final: bool = False) -> bool:
        done = self.inner.update_card(proposal_id, text, final)
        self._card(proposal_id, text)
        return done


def start(ctx: Any, home: Path, *, interval: float = POLL_SECONDS,
          stop_event: threading.Event | None = None) -> threading.Thread:
    """Start the daemon thread that answers app requests. It runs whether or not Discord is connected."""
    home = Path(home)
    (inbox_dir(home) / DONE_DIR).mkdir(parents=True, exist_ok=True)
    try:
        settle(home)
    except Exception:  # noqa: BLE001 - listening matters more
        log.exception("could not settle what was left in the inbox")
    stop_event = stop_event or threading.Event()

    def loop() -> None:
        while not stop_event.is_set():
            try:
                process(ctx, home)
            except Exception:  # noqa: BLE001
                log.exception("inbox pass failed")
            stop_event.wait(interval)

    thread = threading.Thread(target=loop, name="claudia-inbox", daemon=True)
    thread.start()
    return thread


__all__ = ["settle", "submit", "read_reply", "cancel", "pending", "process", "record", "said", "start", "Tee",
           "own_app_refusal", "MAX_AGE", "MAX_TEXT"]
_ = time  # kept for callers that patch time in tests
