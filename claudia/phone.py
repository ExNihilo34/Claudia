"""The line to Claudia's app on the iPhone. 4.46.0. Standard library only; the contract is docs/PHONE_API.md.

Off until the owner switches it on in her window. It listens on this computer's own Tailscale address and nowhere else, so
the home network and the internet never see it, and Tailscale encrypts what goes over it. A phone is let in once with a
code that the window shows (as a QR code), and from then on with a token of which only a hash is kept here.

What the phone asks for goes through the same inbox as the window's buttons, with the same limits, tiers and refusals. There
is deliberately no way to change settings, money limits or keys, to add budget, or to start or restart Zapp or Meowth.

Two files, one writer each: `phone.json` (the window: on or off, the code, phones to remove) and `logs/phone_state.json`
(Claudia: where she listens, the phones that are in).
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import logging
import os
import re
import secrets
import socket
import subprocess
import threading
import time
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, Callable
from urllib.parse import parse_qs, quote, unquote, urlsplit

from . import emergency, files, fleet, inbox, restarts, saying

log = logging.getLogger(__name__)

API = 1
PORT = 8496                                               # 8484 to 8487 are used by other agents of the fleet
PORTS = 10                                                # that many are tried, as long as no phone knows one
RULE = "Claudia iPhone"                                   # her rule in the Windows firewall
WANTED, STATE = "phone.json", "phone_state.json"
TAILSCALE = ipaddress.ip_network("100.64.0.0/10")
CODE_LETTERS = "23456789ABCDEFGHJKMNPQRSTVWXYZ"          # nothing that looks like something else
CODE_LIVES = timedelta(minutes=5)
CODE_TRIES = 5
MAX_BODY = 16_384
MAX_PHONES = 8
MAX_CALLS = 12                                            # at the same time
LOOK_S = 2.0
FRESH_S = 1.5                                             # a snapshot is good for this long
OWN_APP_ONLY = inbox.OWN_APP_ONLY
FROM_PHONE = ("approve", "reject", "deploy", "resume", "measure", "why")
FIRST_ACTIONS = ("approve", "reject", "deploy")           # what every version of the app knows by name; `choices` holds all of them, with their words
_one = threading.Lock()


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "replace")).hexdigest()


def _bare(code: str) -> str:
    return re.sub(r"[^0-9A-Z]", "", str(code or "").upper())


def _read(path: Path) -> dict:
    try:
        data = json.loads(files.read(path))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    files.swap(tmp, path)


def tailscale_address() -> str | None:
    """This computer's address in the owner's Tailscale network. Nothing is sent to find it out."""
    found = []
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("100.100.100.100", 9))                 # Tailscale's own address: which of ours would be used for it?
        found.append(s.getsockname()[0])
    except OSError:
        pass
    finally:
        s.close()
    try:
        found += [x[4][0] for x in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)]
    except OSError:
        pass
    return next((a for a in found if ipaddress.ip_address(a) in TAILSCALE), None)


def taken(address: str, port: int) -> bool:
    """Does a program answer there already? Windows would let us open the same port next to one that listens on all
    addresses, and quietly take away what Tailscale sends it, so this is asked first."""
    for host in {address, "127.0.0.1"}:
        try:
            socket.create_connection((host, port), timeout=0.4).close()
            return True
        except OSError:
            continue
    return False


def firewall_command(port: int) -> str:
    """Lets in this port only, and only from Tailscale. Written so that asking twice leaves one rule."""
    netsh = "netsh advfirewall firewall"
    return f'{netsh} delete rule name="{RULE}" & {netsh} add rule name="{RULE}" dir=in action=allow protocol=TCP localport={int(port)} remoteip={TAILSCALE} profile=any'


def let_through(port: int) -> bool:
    """Ask Windows, with its own question ("Do you want to allow this app to make changes?"), to add the rule. False: it was not allowed to."""
    import ctypes
    ctypes.windll.shell32.ShellExecuteW.restype = ctypes.c_void_p
    got = ctypes.windll.shell32.ShellExecuteW(None, "runas", "cmd.exe", f"/c {firewall_command(port)}", None, 0)
    return (got or 0) > 32


def rule_there(port: int) -> bool:
    """Is her rule in the Windows firewall, for this port? Reading it needs no permission."""
    try:
        got = subprocess.run(["netsh", "advfirewall", "firewall", "show", "rule", f"name={RULE}"], capture_output=True, text=True, errors="replace", timeout=10,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError):
        return False
    return got.returncode == 0 and re.search(rf"\b{int(port)}\b", got.stdout) is not None


# ------------------------------------------------------------------------------------------------ the window's side
def wanted(home: Path) -> dict:
    return _read(Path(home) / WANTED)


def state(home: Path) -> dict:
    """Where Claudia listens, or why not, and the phones that are in (without anything secret)."""
    data = _read(Path(home) / "logs" / STATE)
    gone = set(wanted(home).get("gone") or [])
    data["phones"] = [{k: p.get(k) for k in ("id", "name", "added", "seen")} for p in _phones(data) if p["id"] not in gone]
    return data


def _phones(data: dict) -> list[dict]:
    rows = data.get("phones")
    return [p for p in rows if isinstance(p, dict) and isinstance(p.get("id"), str) and p["id"]] if isinstance(rows, list) else []


def _want(home: Path, **change: Any) -> None:
    with _one:
        _write(Path(home) / WANTED, {**wanted(home), **change})


def switch(home: Path, on: bool) -> None:
    _want(home, on=bool(on), pair=None)


def new_code(home: Path, now: datetime | None = None) -> tuple[str, datetime]:
    """A code for one phone, and until when it works. Only its hash is written down."""
    code = "".join(secrets.choice(CODE_LETTERS) for _ in range(8))
    until = (now or _now()) + CODE_LIVES
    _want(home, on=True, pair={"hash": _hash(code), "until": until.isoformat()})
    return f"{code[:4]}-{code[4:]}", until


def no_code(home: Path) -> None:
    if wanted(home).get("pair"):
        _want(home, pair=None)


def remove(home: Path, phone_id: str) -> None:
    _want(home, gone=sorted({*(wanted(home).get("gone") or []), phone_id})[-50:])


def link_text(address: str, port: int, code: str, name: str) -> str:
    """What the QR code says."""
    return f"claudia://pair?host={address}&port={port}&code={code}&name={quote(name[:24])}"


# ------------------------------------------------------------------------------------------------ what the phone sees
def _heartbeat(card: dict) -> str:
    text = str(card.get("heartbeat") or "")
    return "just now" if re.fullmatch(r"\d+ s ago", text) else text          # so that nothing changes while nothing happens


def _again(x: restarts.Seen | None) -> dict | None:
    return None if x is None else {"state": x.state, "words": x.words, "seconds": x.seconds}


def _agent(card: dict, s: Any) -> dict:
    from claudia_desktop import core
    name, away = card["name"], card["state"] == "elsewhere"
    again = s.restarts.get(name)
    return {"name": name, "version": str(card["version"]).strip("?"), "state": f"on {card.get('place') or 'another computer'}" if away else card["state"],
            "tone": "busy" if again and again.state == restarts.WAITING else card["tone"] if card["tone"] in ("good", "warn", "bad") else "muted",
            "headline": str(card["headline"]).replace(" | ", ", "), "heartbeat": "" if away else _heartbeat(card), "alerts": [str(a) for a in card["alerts"]],
            "can_restart": not away and name.lower() not in OWN_APP_ONLY, "can_stop": bool(card["can_estop"]) and not away,
            "stopped": bool(card["can_estop"]) and core.is_stopped(card), "restart": _again(again)}


def _proposal(p: dict, s: Any) -> dict:
    from claudia_desktop import core
    tier = p.get("tier")
    status, agent = str(p.get("status") or ""), str(p.get("target_agent") or "?")
    offered, note = [a for a in core.actions(p, s.job_cap) if a.key in FROM_PHONE], ""
    if agent.lower() in OWN_APP_ONLY and any(a.key == "deploy" for a in offered):
        offered, note = [a for a in offered if a.key != "deploy"], f"{agent} handles real money, so it is switched on in Claudia's window on the PC."
    note = note or core.ahead(p, s).warn
    return {"id": str(p.get("id")), "agent": agent, "change": str(p.get("change") or ""), "problem": str(p.get("problem") or ""),
            "gain": str(p.get("expected_gain") or ""), "tier": tier if isinstance(tier, int) and not isinstance(tier, bool) else None, "tier_words": core.TIER_WORDS.get(p.get("tier"), "Not scored yet"),
            "status": status, "status_words": core.status_words(p, s), "tone": core.STATUS_TONE.get(status, "muted"),
            "created": str(p.get("created") or p.get("created_at") or ""), "note": note, "actions": [a.key for a in offered if a.key in FIRST_ACTIONS],
            "choices": [{"key": a.key, "label": a.label, "says": a.says, "primary": a.primary, "danger": a.danger} for a in offered]}


def view(s: Any) -> dict:
    """The first screen, from the same snapshot the window draws."""
    from claudia_desktop import core
    c, waiting = s.claudia, next((x for x in s.restarts.values() if x.state == restarts.WAITING), None)
    done = [p for p in s.proposals if p.get("status") in core.FINISHED]
    return {"api": API, "claudia": {
                "running": True, "version": c.version, "paused": bool(c.frozen or c.stopped), "words": c.why if c.frozen and c.why else c.reason,
                "discord": c.discord, "quiet": c.quiet,
                "doing": {"what": f"Restart {waiting.agent}", "how": waiting.words} if waiting else None},
            "needs": [{"kind": a.kind, "target": a.target, "title": a.title, "detail": a.detail, "tone": a.tone} for a in core.attention(s)],
            "agents": [_agent(x, s) for x in s.cards],
            "proposals": [_proposal(p, s) for p in [p for p in s.proposals if p.get("status") not in core.FINISHED] + done[:20]],
            "spending": {"month_usd": round(s.month_usd, 4), "month_cap": s.month_cap or 0, "builds_week_usd": round(s.evolve_week_usd, 4), "builds_week_cap": s.evolve_cap or 0,
                         "days": [[day, round(usd, 4)] for day, usd in s.days[-30:]]}}


def view_agent(s: Any, name: str) -> dict | None:
    from . import uptime
    card = s.card(name)
    if card is None:
        return None
    spans = [] if card["state"] == "elsewhere" else s.uptime.get(card["name"], [])
    return {**_agent(card, s), "facts": [[str(k), str(v)] for k, v in card["rows"] if k != "The note"],
            "week": {"words": uptime.words(spans) if spans else "", "spans": [{"kind": "off" if x.kind == uptime.REST else x.kind, "start": x.start.isoformat(), "end": x.end.isoformat()} for x in spans]},
            "changes": [{"when": x.when.isoformat(), "version": x.version, "title": x.title} for x in s.changes if x.agent == card["name"] and x.kind != "undocumented"][:20]}


def view_messages(home: Path, limit: int, proposals: Any = ()) -> dict:
    return {"messages": [{"key": f"{r.get('ts')}-{_hash(str(r['text']))[:8]}", "at": str(r.get("ts") or ""), "who": str(r.get("who") or "claudia"), "text": (saying.in_words if r.get("who") == "owner" else saying.with_names)(r["text"], proposals)}
                         for r in inbox.lately(home, limit)]}


def view_stops(home: Path, now: datetime) -> dict:
    out = []
    for agent, where, sent, _told in emergency.recent(Path(home) / "logs", now, 3600.0):
        name = agent.capitalize()
        try:
            f = emergency.follow(name, where, sent, now, fleet.inspect(where, now=now, name=name).heartbeat)
        except Exception as exc:  # noqa: BLE001 - say that it is not known, never that it worked
            f = emergency.Follow(agent, emergency.UNKNOWN, f"I cannot tell ({type(exc).__name__}). Look in the {name} app.")
        out.append({"agent": name, "state": "stopping" if f.state == emergency.WAITING else f.state, "title": emergency.title(name, f.state), "words": f.words, "sent": sent.isoformat()})
    return {"stops": out}


# ------------------------------------------------------------------------------------------------ Claudia's side
class No(Exception):
    """An answer that is not a yes: (code, a sentence to show)."""

    def __init__(self, code: int, words: str):
        super().__init__(words)
        self.code, self.words = code, words


class Link:
    """Runs inside Claudia. `look` follows what the window wants, every two seconds."""

    def __init__(self, ctx: Any, home: Path, *, address: Callable[[], str | None] = tailscale_address, clock: Callable[[], datetime] = _now,
                 inside: Callable[[str], bool] | None = None, reader: Any = None, port: int = PORT):
        self.ctx, self.home, self.address, self.clock = ctx, Path(home), address, clock
        self.inside = inside or (lambda ip: ipaddress.ip_address(ip) in TAILSCALE)
        self.server: _Server | None = None
        self.bound: tuple = (None, 0)
        self.why, self._reader, self._snap, self._taken = "", reader, None, 0.0
        self.lock, self.read_lock = threading.RLock(), threading.Lock()
        self.tries: dict[str, int] = {}
        self.bad: list[float] = []                       # when somebody came with a wrong token
        self.port = port
        saved = _read(self.home / "logs" / STATE)
        self.phones, self.used = _phones(saved), [str(x) for x in saved.get("used") or []][-20:]
        self.last = saved["last"] if isinstance(saved.get("last"), int) and 0 < saved["last"] < 65536 else 0        # the port the phones know
        self.knock = str(saved.get("knock") or "")                                                                  # when somebody last came to the door

    # ------------------------------------------------------------ on and off
    def look(self) -> None:
        want = wanted(self.home)
        gone = set(want.get("gone") or [])
        with self.lock:
            if any(p["id"] in gone for p in self.phones):
                self.phones = [p for p in self.phones if p["id"] not in gone]
                self.save()
        try:
            fixed = min(65535, max(1024, int(want["port"]))) if "port" in want else 0
        except (TypeError, ValueError):
            fixed = 0
        port = fixed or self.port
        where = self.address() if want.get("on") else None
        if self.server and self.bound != (where, port):                     # switched off, or Tailscale gave this computer another address
            self.stop()
        why = "" if where else "Tailscale is not running on this computer." if want.get("on") else "off"
        if where and self.server is None:
            why = self._open(where, port, [port] if fixed or not port else [self.last] if self.last and self.phones else
                             [*([self.last] if self.last else []), *(p for p in range(port, min(port + PORTS, 65536)) if p != self.last)])
        if why != self.why or not (self.home / "logs" / STATE).is_file():
            self.why = why
            self.save()

    def _open(self, where: str, port: int, ports: list[int]) -> str:
        """Listen on the first of these that is free. Returns why not, or an empty string."""
        why = ""
        for p in ports:
            if p and taken(where, p):
                why = why or f"Another program on this computer uses port {p}."
                continue
            try:
                self.server = _Server((where, p), _Handler)
            except OSError as exc:
                why = why or f"Port {p} cannot be opened ({exc.strerror or type(exc).__name__})."
                continue
            self.bound, self.server.link, self.last = (where, port), self, self.server.server_address[1]
            threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.5}, name="claudia-phone", daemon=True).start()
            log.info("The line to the iPhone is open on %s:%s", where, self.last)
            return ""
        return f"{why} Your iPhone looks for Claudia there. Close that program, or remove the phone here and connect it again." if len(ports) == 1 and self.phones else why

    def knocked(self, ip: str) -> None:
        """Somebody from the Tailscale network got through to this computer: so the firewall lets phones in."""
        now, last = self.clock(), fleet.parse_ts(self.knock)
        if ip != self.bound[0] and (last is None or now - last > timedelta(seconds=5)):
            self.knock = now.isoformat()
            self.save()

    def stop(self) -> None:
        server, self.server = self.server, None
        if server:
            server.shutdown()
            server.server_close()
            self.why = "closed"
            self.save()

    def save(self) -> None:
        with self.lock:
            host, port = self.server.server_address[:2] if self.server else ("", 0)
            try:
                _write(self.home / "logs" / STATE, {"host": host, "port": port, "why": self.why, "at": self.clock().isoformat(), "last": self.last, "knock": self.knock, "phones": self.phones, "used": self.used[-20:]})
            except OSError as exc:
                log.warning("could not write down the phones: %s", exc)

    def run(self, stop_event: threading.Event | None = None) -> threading.Thread:
        stop_event = stop_event or threading.Event()

        def loop() -> None:
            while not stop_event.is_set():
                try:
                    self.look()
                except Exception:  # noqa: BLE001 - the line to the phone never takes Claudia down
                    log.exception("the line to the phone")
                stop_event.wait(LOOK_S)
            self.stop()
        t = threading.Thread(target=loop, name="claudia-phone-look", daemon=True)
        t.start()
        return t

    # ------------------------------------------------------------ who is it
    def _pairing(self) -> str:
        """The hash of the code that works right now, or an empty string."""
        pair = wanted(self.home).get("pair")
        pair = pair if isinstance(pair, dict) else {}
        until, code = fleet.parse_ts(pair.get("until")), str(pair.get("hash") or "")
        return code if code and until and self.clock() < until and code not in self.used and self.tries.get(code, 0) < CODE_TRIES else ""

    def pair(self, body: dict) -> dict:
        from . import __version__
        with self.lock:
            code = self._pairing()
            if not code:
                raise No(409, "There is no code to connect with right now. In Claudia's window, open Settings, iPhone, and choose Connect an iPhone.")
            if not hmac.compare_digest(_hash(_bare(body.get("code"))), code):
                self.tries[code] = self.tries.get(code, 0) + 1
                raise No(401, "That code is not right." if self.tries[code] < CODE_TRIES else "That was wrong too often. Ask Claudia's window for a new code.")
            if len(self.phones) >= MAX_PHONES:
                raise No(409, "Too many phones are connected. Remove one in Claudia's window first.")
            token = secrets.token_urlsafe(32)
            name = " ".join("".join(c if c.isprintable() else " " for c in str(body.get("device") or "")).split())[:40] or "iPhone"
            now = self.clock().isoformat()
            self.phones.append({"id": secrets.token_hex(6), "name": name, "hash": _hash(token), "added": now, "seen": now})
            self.used.append(code)
            self.save()
        log.warning("A phone was connected: %s", name)
        self.ctx.say(f"\"{name}\" is now connected to me. If that was not you, remove it in my window: Settings, iPhone.", key=f"phone:{now}")
        return {"token": token, "computer": socket.gethostname()[:40], "version": __version__}

    def who(self, header: str | None) -> dict:
        kind, _, token = str(header or "").partition(" ")
        now = time.monotonic()
        with self.lock:
            self.bad = [t for t in self.bad if now - t < 60]
            if len(self.bad) >= 20:
                raise No(429, "Too many wrong tries. Wait a minute.")
            mine = _hash(token.strip()) if kind.lower() == "bearer" and token.strip() else ""
            gone = set(wanted(self.home).get("gone") or [])
            p = next((p for p in self.phones if mine and hmac.compare_digest(str(p.get("hash") or ""), mine) and p["id"] not in gone), None)
            if p is None:
                self.bad.append(now)
                raise No(401, "This phone is not connected to Claudia. Connect it again.")
            seen = fleet.parse_ts(p.get("seen"))
            if seen is None or self.clock() - seen > timedelta(seconds=60):
                p["seen"] = self.clock().isoformat()
                self.save()
            return p

    def leave(self, phone: dict) -> dict:
        with self.lock:
            self.phones = [p for p in self.phones if p["id"] != phone["id"]]
            self.save()
        return {"ok": True}

    # ------------------------------------------------------------ what is there
    def snapshot(self, fresh: bool = False) -> Any:
        with self.read_lock:
            if self._snap is None or fresh or time.monotonic() - self._taken > FRESH_S:
                if self._reader is None:
                    from claudia_desktop.core import Reader
                    self._reader = Reader(self.home)
                self._snap, self._taken = self._reader.read(), time.monotonic()
            return self._snap

    # ------------------------------------------------------------ what is asked
    def _tail(self, key: Any) -> str:
        key = str(key or "")
        if not re.fullmatch(r"[A-Za-z0-9-]{8,64}", key):
            raise No(400, "The request has no key.")
        return _hash(key)[:12]

    def _sent(self, tail: str) -> dict | None:
        """The request that was made with this key before. It wanders from the inbox to `working` to `done`, so look in that order."""
        box = inbox.inbox_dir(self.home)
        for folder in (box, box / inbox.WORKING_DIR, box / inbox.DONE_DIR):
            old = next(folder.glob(f"*-{tail}.json"), None)
            if old:
                return {"id": old.stem}
        return None

    def send(self, text: str, key: Any) -> dict:
        """Into the same inbox as the window's buttons. The same key gives the same request, however often it is sent."""
        tail = self._tail(key)
        with _one:
            try:
                return self._sent(tail) or {"id": inbox.submit(self.home, text, source="phone", tail=tail)}
            except ValueError as exc:
                raise No(400, str(exc)) from exc

    def ask(self, body: dict) -> dict:
        text = str(body.get("text") or "").strip()
        if text.startswith("!"):
            raise No(400, "Commands are not taken from here. Use the buttons.")
        return self.send(text, body.get("key"))

    def do(self, body: dict) -> dict:
        action, target = str(body.get("action") or ""), str(body.get("target") or "").strip()
        before = self._sent(self._tail(body.get("key")))
        if before:                                                          # the answer was lost: what it did may be why it is no longer offered
            return before
        if action == "pause" or action == "resume" and target.lower() in ("", "claudia"):
            return self.send("!freeze" if action == "pause" else "!unfreeze", body.get("key"))
        s = self.snapshot(fresh=True)
        if action == "restart":
            card = s.card(target)
            if card is None:
                raise No(404, "Claudia does not know that agent.")
            if not _agent(card, s)["can_restart"]:
                raise No(409, f"{card['name']} is not restarted from here." if card["state"] != "elsewhere" else f"{card['name']} lives on another computer.")
            return self.send(f"!restart {card['name']}", body.get("key"))
        if action not in FROM_PHONE:
            raise No(400, "Claudia does not take that from a phone.")
        p = s.proposal(target)
        if p is None:
            raise No(404, "That proposal is not there any more.")
        from claudia_desktop import core
        shown = _proposal(p, s)
        if action not in [a["key"] for a in shown["choices"]]:
            raise No(409, shown["note"] if action == "deploy" and shown["note"] else f"That is not possible any more. It is now: {shown['status_words']}.")
        return self.send(next(a.command for a in core.actions(p, s.job_cap) if a.key == action), body.get("key"))

    def reply(self, rid: str) -> dict:
        got = inbox.read_reply(self.home, rid)
        return {"state": "waiting"} if got is None else {"state": "answered", "ok": bool(got.get("ok")), "text": str(got.get("reply") or "")}

    def estop(self, body: dict, phone: dict) -> dict:
        """At once and by itself: not through the inbox, where it would wait for whatever Claudia is doing."""
        from claudia_desktop import core
        names = body.get("agents")
        names = [str(n).strip().lower() for n in names] if isinstance(names, list) else []
        if not names or any(n not in OWN_APP_ONLY for n in names):
            raise No(400, "Only Zapp and Meowth have an emergency stop.")
        try:
            cards = self.snapshot().cards
        except Exception:  # noqa: BLE001 - the stop does not wait for a page that cannot be drawn
            cards = []
        got = core.estop(sorted(set(names)), cards, self.home.parent, by=f"the owner on {phone['name']}", logs=self.home / "logs")
        self._taken = 0.0                                                   # the next look must show it
        self.ctx.say("🛑 Emergency stop from the iPhone. " + " ".join(words for _n, _ok, words in got))
        return {"results": [{"agent": n, "ok": ok, "words": words} for n, ok, words in got]}


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"               # on Windows it would let another program share the port
    link: Link

    def __init__(self, *a: Any) -> None:
        self.room = threading.BoundedSemaphore(MAX_CALLS)
        super().__init__(*a)

    def verify_request(self, request: Any, client_address: Any) -> bool:
        if not self.link.inside(client_address[0]):
            return False
        self.link.knocked(client_address[0])
        return True

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self.room.acquire(blocking=False):
            self.shutdown_request(request)
            return
        super().process_request(request, client_address)

    def process_request_thread(self, request: Any, client_address: Any) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self.room.release()

    def handle_error(self, request: Any, client_address: Any) -> None:
        log.debug("a call from the phone broke off", exc_info=True)


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"                       # one call, one line: nothing stays open
    server_version, sys_version = "Claudia", ""
    timeout = 15
    server: _Server

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        log.debug("phone: " + format, *args)

    def do_GET(self) -> None:  # noqa: N802
        self._answer("GET")

    def do_POST(self) -> None:  # noqa: N802
        self._answer("POST")

    def do_DELETE(self) -> None:  # noqa: N802
        self._answer("DELETE")

    def _answer(self, method: str) -> None:
        code, tag = 200, ""
        try:
            data = self._route(method)
            if method == "POST" and "id" in data:
                code = 202
        except No as exc:
            code, data = exc.code, {"error": exc.words}
        except Exception:  # noqa: BLE001
            log.exception("a call from the phone failed: %s %s", method, urlsplit(self.path).path)
            code, data = 500, {"error": "Something went wrong on Claudia's side. Her log says what."}
        if "claudia" in data and code == 200:
            tag = f'"{_hash(json.dumps(data, sort_keys=True))[:20]}"'
            if self.headers.get("If-None-Match") == tag:
                code, data = 304, {}
            else:
                data["at"] = self.server.link.clock().isoformat()
        raw = b"" if code == 304 else json.dumps(data, ensure_ascii=False).encode("utf-8", "replace")
        self.send_response(code)
        if tag:
            self.send_header("ETag", tag)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _body(self) -> dict:
        try:
            size = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            size = -1
        if size > MAX_BODY:
            raise No(413, "That is too long.")
        try:
            data = json.loads(self.rfile.read(size).decode("utf-8")) if size > 0 else {}
        except (ValueError, OSError):
            data = None
        if not isinstance(data, dict):
            raise No(400, "Claudia did not understand that.")
        return data

    def _route(self, method: str) -> dict:
        link, url = self.server.link, urlsplit(self.path)
        path = [unquote(x) for x in url.path.strip("/").split("/")]
        if path[:1] != ["v1"] or len(path) > 3 or len(path) < 2:
            raise No(404, "There is nothing there.")
        what, rest = path[1], path[2] if len(path) == 3 else None
        if (method, what, rest) == ("GET", "hello", None):
            return {"app": "Claudia", "api": API, "pairing": bool(link._pairing())}
        if (method, what, rest) == ("POST", "pair", None):
            return link.pair(self._body())
        phone = link.who(self.headers.get("Authorization"))
        if rest is None:
            if (method, what) == ("DELETE", "pair"):
                return link.leave(phone)
            if (method, what) == ("GET", "snapshot"):
                return view(link.snapshot())
            if (method, what) == ("GET", "messages"):
                try:
                    limit = int((parse_qs(url.query).get("limit") or ["60"])[0])
                except ValueError:
                    limit = 60
                return view_messages(link.home, min(200, max(1, limit)), link.snapshot().proposals)
            if (method, what) == ("GET", "stop"):
                return view_stops(link.home, link.clock())
            if method == "POST" and what in ("ask", "do"):
                return getattr(link, what)(self._body())
            if (method, what) == ("POST", "stop"):
                return link.estop(self._body(), phone)
        elif method == "GET" and what == "agents":
            got = view_agent(link.snapshot(), rest)
            if got is None:
                raise No(404, "Claudia does not know that agent.")
            return got
        elif method == "GET" and what == "replies":
            return link.reply(rest)
        raise No(404, "There is nothing there.")


def words(home: Path, running: bool) -> tuple[str, str]:
    """(tone, one sentence): can a phone reach her right now?"""
    if not wanted(home).get("on"):
        return "muted", "Off. No phone can reach Claudia."
    if not running:
        return "bad", "Claudia is not running, so no phone can reach her."
    s = state(home)
    if s.get("host") and not s.get("why"):
        return "good", f"Open on {s['host']}, port {s['port']}, for your own Tailscale devices only."
    if s.get("why") in (None, "", "off", "closed"):
        return "busy", "Opening…"
    return "bad", f"{s['why']} The phone reaches this computer through it." if "Tailscale" in s["why"] else str(s["why"])
