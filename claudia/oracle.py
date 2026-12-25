"""Oracle: the owner's own AI server, as the one that writes Claudia's words. 4.8.0.

Off unless the owner chooses it (CLAUDIA_WRITER=oracle in .env, or Settings in the window). It covers everything
Claudia writes herself: answers, reading the break room, scoring ideas, the meeting room. The builder is separate and
keeps the models it is set to.

Oracle speaks the OpenAI chat format:  POST <address>/chat/completions   GET <address>/models
    ORACLE_URL      for example https://my-mac.my-tailnet.ts.net/v1 (default: this computer, port 8484)
    ORACLE_API_KEY  Claudia's own key, made on the computer that runs Oracle

Three rules:
- It costs nothing per word, so these calls count as $0 and the monthly limit does not stop them.
- There is never a paid fallback. When Oracle does not answer, Claudia says so.
- No model is named, so Oracle writes with the one it has loaded and is never made to swap it.
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import socket
import threading
import time
import urllib.error
import urllib.request
from typing import Any, Callable
from urllib.parse import urlsplit

from .config import actions_blocked
from .llm import DRY_RUN_REPLY, LLMError

log = logging.getLogger(__name__)

DEFAULT_URL = "http://127.0.0.1:8484/v1"
WINDOW_TOKENS = 16384            # what Oracle's models can read and write at once
CHARS_PER_TOKEN = 3.3            # cautious: real text runs nearer 4
MAX_REPLY_BYTES = 4_000_000
_THINK = re.compile(r"<think>.*?(?:</think>\s*|\Z)", re.S)
_BUSY = {408, 409, 425, 429, 500, 502, 503, 504}


class OracleError(LLMError):
    """Oracle did not write anything. The message is for the owner, in plain words."""


def address_problem(url: str) -> str:
    """'' or why this address will not be used. The key travels with every question, so an address that is not
    encrypted is only allowed inside the owner's own network."""
    try:
        u = urlsplit(url.strip())
        host, _ = u.hostname or "", u.port
    except ValueError:
        return "Oracle's address is not a web address."
    if u.scheme not in ("http", "https") or not host:
        return "Oracle's address starts with http:// or https://, for example https://my-mac.my-tailnet.ts.net/v1"
    if u.username or u.password or u.query or u.fragment:
        return "Oracle's address must not have a password or a question mark in it. The key has its own place."
    if u.scheme == "https" or host == "localhost" or host.endswith((".ts.net", ".local")):
        return ""
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return "" if "." not in host else "That address is not encrypted. Use https:// so nobody can read the key on the way."
    home = ip.is_loopback or ip.is_private or ip in ipaddress.ip_network("100.64.0.0/10")
    return "" if home else "That address is not encrypted. Use https:// so nobody can read the key on the way."


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the key to another address."""

    def redirect_request(self, *_a: Any, **_k: Any) -> None:
        return None


def fit(prompt: str, room_tokens: int) -> str:
    """Cut the middle out of a question that is too long for the model, and say so in its place."""
    room = max(400, int(room_tokens * CHARS_PER_TOKEN))
    if len(prompt) <= room:
        return prompt
    note = "\n…(shortened to fit)…\n"
    half = (room - len(note)) // 2
    return prompt[:half] + note + prompt[-half:]


class OracleAdapter:
    """Same shape as LLMAdapter. Only the UsageLedger calls it."""

    free = True
    provider = "oracle"

    def __init__(self, url: str | None = None, *, api_key: str | None = None, timeout: float = 120.0, retry_wait: float = 3.0,
                 blocked: bool | None = None, sleep: Callable[[float], None] = time.sleep) -> None:
        self.url = (url or os.environ.get("ORACLE_URL", "").strip() or DEFAULT_URL).rstrip("/")
        self._api_key = api_key
        self.timeout, self.retry_wait = float(timeout), max(0.0, float(retry_wait))
        self._blocked, self._sleep = blocked, sleep
        self._one = threading.Lock()                      # one question at a time: it is one computer at home
        self._open = urllib.request.build_opener(_NoRedirect()).open
        self.loaded = ""

    def __repr__(self) -> str:                            # never shows the key
        return f"OracleAdapter({self.url}, key {'set' if self._key() else 'missing'})"

    @property
    def model(self) -> str:
        return "oracle/" + (self.loaded or "loaded model")

    def _key(self) -> str:
        return (self._api_key or os.environ.get("ORACLE_API_KEY", "")).strip()

    # ------------------------------------------------------------------ the wire
    def _request(self, path: str, body: dict | None, timeout: float) -> dict:
        wrong = address_problem(self.url)
        if wrong:
            raise OracleError(wrong)
        key = self._key()
        if not key:
            raise OracleError("Oracle needs a key of Claudia's own. Make one in Oracle and add it in Settings.")
        req = urllib.request.Request(self.url + path, data=None if body is None else json.dumps(body).encode("utf-8"),
                                     headers={"Accept": "application/json", "Content-Type": "application/json",
                                              "User-Agent": "claudia", "Authorization": "Bearer " + key})
        try:
            with self._open(req, timeout=timeout) as r:
                raw = r.read(MAX_REPLY_BYTES + 1)
        except urllib.error.HTTPError as exc:
            code = exc.code
            exc.close()
            if code in (401, 403):
                raise OracleError("Oracle refused Claudia's key. Make a new one in Oracle and add it in Settings.") from None
            if code in _BUSY:
                raise _Again(f"it is busy or restarting (HTTP {code})") from None
            if 300 <= code < 400:
                raise OracleError("Oracle's address sends Claudia somewhere else. Use its final address in Settings.") from None
            if code == 404:
                raise OracleError("Something answered at that address, but it is not Oracle. The address usually ends in /v1.") from None
            raise OracleError(f"Oracle could not do that (HTTP {code}).") from None
        except (socket.timeout, TimeoutError):
            raise OracleError("Oracle took too long to answer.") from None
        except (urllib.error.URLError, ConnectionError, OSError) as exc:
            reason = getattr(exc, "reason", exc)
            if isinstance(reason, (socket.timeout, TimeoutError)):
                raise OracleError("Oracle took too long to answer.") from None
            raise _Again("the computer it runs on may be off or asleep") from None
        try:
            if len(raw) > MAX_REPLY_BYTES:
                raise ValueError
            out = json.loads(raw.decode("utf-8"))
            if not isinstance(out, dict):
                raise ValueError
        except ValueError:                                 # also a bad UTF-8 byte
            raise OracleError("Something answered at that address, but it is not Oracle. The address usually ends in /v1.") from None
        return out

    def _ask(self, path: str, body: dict | None, timeout: float, tries: int = 2) -> dict:
        for left in range(tries - 1, -1, -1):
            try:
                return self._request(path, body, timeout)
            except _Again as exc:
                if not left:
                    raise OracleError(f"Oracle is not answering: {exc}.") from None
                self._sleep(self.retry_wait)
        raise OracleError("Oracle is not answering.")       # pragma: no cover

    # ------------------------------------------------------------------ what Claudia uses
    def complete(self, system: str, prompt: str, max_tokens: int) -> tuple[str, int, int]:
        """(text, tokens read, tokens written). Refuses real calls in a rehearsal, like LLMAdapter."""
        if actions_blocked() if self._blocked is None else self._blocked:
            return DRY_RUN_REPLY, 0, 0
        prompt = fit(prompt, WINDOW_TOKENS - int(max_tokens) - int(len(system) / CHARS_PER_TOKEN) - 256)
        body = {"messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}], "stream": False,
                "max_tokens": int(max_tokens), "temperature": 0.3, "chat_template_kwargs": {"enable_thinking": False}}
        with self._one:
            out = self._ask("/chat/completions", body, self.timeout)
        try:
            text = out["choices"][0]["message"].get("content") or ""
        except (KeyError, IndexError, TypeError, AttributeError):
            raise OracleError("Oracle's answer had no words in it.") from None
        if isinstance(text, list):
            text = "".join(str(x.get("text") or "") for x in text if isinstance(x, dict))
        text = _THINK.sub("", str(text)).strip()
        if not text:
            raise OracleError("Oracle's answer had no words in it.")
        self.loaded = _short(out.get("model")) or self.loaded
        usage = out.get("usage") if isinstance(out.get("usage"), dict) else {}
        return text, _whole(usage.get("prompt_tokens")), _whole(usage.get("completion_tokens"))

    def check(self) -> str:
        """One tiny question, to see that the address, the key and the model work. Returns what to tell the owner;
        raises OracleError with the reason when it does not work."""
        began = time.monotonic()
        self.complete("Answer with one word.", "Say: ready", 16)
        return f"Oracle answered in {time.monotonic() - began:.1f} seconds" + (f", with {self.loaded}." if self.loaded else ".")


class _Again(Exception):
    """Worth one more try."""


def _short(model: Any) -> str:
    return re.sub(r"[^\w.:+ -]", "", str(model or "").replace("\\", "/").rsplit("/", 1)[-1])[:60].removesuffix(".gguf")


def _whole(value: Any) -> int:
    return int(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 1e9 else 0
