"""Provider-neutral request/response types."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Callable, Protocol, TypeVar

T = TypeVar("T")


@dataclass
class Usage:
    input_tokens: int = 0          # uncached input tokens
    output_tokens: int = 0         # output tokens, including any reasoning/thinking tokens
    cached_input_tokens: int = 0   # input tokens served from a prompt cache
    cache_write_tokens: int = 0    # input tokens written to a prompt cache

    def __add__(self, other: "Usage") -> "Usage":
        return Usage(
            self.input_tokens + other.input_tokens,
            self.output_tokens + other.output_tokens,
            self.cached_input_tokens + other.cached_input_tokens,
            self.cache_write_tokens + other.cache_write_tokens,
        )

    def to_dict(self) -> dict[str, int]:
        return {
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "cached_input_tokens": self.cached_input_tokens,
            "cache_write_tokens": self.cache_write_tokens,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Usage":
        return cls(
            int(d.get("input_tokens", 0)),
            int(d.get("output_tokens", 0)),
            int(d.get("cached_input_tokens", 0)),
            int(d.get("cache_write_tokens", 0)),
        )


@dataclass
class Message:
    role: str      # "user" | "assistant"
    content: str


@dataclass
class Completion:
    text: str
    usage: Usage
    model: str
    truncated: bool = False
    cost_usd: float = 0.0
    cached_response: bool = False
    meta: dict = field(default_factory=dict)


class ProviderError(Exception):
    """A provider call failed after retries."""


class Provider(Protocol):
    name: str

    def complete(
        self,
        *,
        model: str,
        system: str,
        context: str,
        prompt: str,
        history: list[Message] | None,
        max_output_tokens: int,
        effort: str | None = None,
        cache_key: str | None = None,
    ) -> Completion:
        """Run one completion.

        `context` is a large, stable prefix (contract, tests, plan) that the provider should
        place first and mark cacheable; `prompt` is the variable instruction for this call.
        """
        ...


TRANSIENT_MARKERS = ("429", "500", "502", "503", "504", "rate", "overloaded", "unavailable",
                     "resource_exhausted", "timeout", "timed out", "connection")
AUTH_MARKERS = ("401", "403", "authentication", "invalid x-api-key", "invalid api key", "incorrect api key",
                "api key not valid", "permission denied", "unauthorized")
REQUEST_MARKERS = ("400", "404", "422", "not found", "does not exist", "unsupported", "invalid_request",
                   "unknown parameter", "unrecognized", "invalid argument", "not supported", "model_not_found",
                   "unexpected keyword", "bad request")


def is_transient(exc: Exception) -> bool:
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if isinstance(status, int):
        return status in (408, 429) or 500 <= status < 600
    text = f"{type(exc).__name__} {exc}".lower()
    return any(m in text for m in TRANSIENT_MARKERS)


def classify_provider_error(text: str) -> tuple[str, str]:
    """Sort a vendor error into (kind, what to do), in plain words.

    kind: 'key' (your key was rejected), 'request' (the vendor rejected the model name or a request setting;
    this needs your assistant, not a key check), 'busy' (temporary), or 'unknown'."""
    low = text.lower()
    if any(m in low for m in AUTH_MARKERS):
        return "key", ("The vendor rejected your API key (wrong, expired, or for a different account). Check the "
                       "key in .env, run 'python -m triumvirate doctor --ping', then resume.")
    if any(m in low for m in ("400", "404", "422", "badrequest", "bad request", "notfound", "not found",
                              "invalid_request", "unknown parameter", "invalid argument", "model_not_found")):
        return "request", ("The vendor rejected the request itself: usually a model name or a request setting it "
                           "does not accept, not your key or connection. This needs your assistant: give it the "
                           "vendor's message from ESCALATION.md. A quick check: 'python -m triumvirate doctor "
                           "--ping' tests every configured model.")
    if any(m in low for m in TRANSIENT_MARKERS):
        return "busy", ("The vendor was busy, rate-limited, or unreachable even after retries. Check your internet "
                        "connection, wait a few minutes, then resume. If it keeps happening, check the vendor's "
                        "status page or your plan's rate limits.")
    if any(m in low for m in REQUEST_MARKERS):
        return "request", ("The vendor rejected the request itself: usually a model name or a request setting it "
                           "does not accept, not your key or connection. This needs your assistant: give it the "
                           "vendor's message from ESCALATION.md. A quick check: 'python -m triumvirate doctor "
                           "--ping' tests every configured model.")
    return "unknown", ("The vendor's message is in ESCALATION.md. Check your internet connection and keys with "
                       "'python -m triumvirate doctor --ping'; if both are fine, give the message to your assistant.")


def with_retries(fn: Callable[[], T], *, attempts: int = 4, base_delay: float = 2.0,
                 sleep: Callable[[float], None] = time.sleep) -> T:
    last: Exception | None = None
    for i in range(attempts):
        try:
            return fn()
        except Exception as exc:  # noqa: BLE001 - classify then re-raise
            last = exc
            if not is_transient(exc) or i == attempts - 1:
                break
            sleep(base_delay * (2 ** i))
    raise ProviderError(f"{type(last).__name__}: {last}") from last
