"""Anthropic adapter (cheapest Claude model). Only the UsageLedger calls it."""

from __future__ import annotations

import logging
import os
import time
from typing import Any

from claudia.config import DEFAULT_MODEL, actions_blocked, writer_name

log = logging.getLogger(__name__)

DRY_RUN_REPLY = "(dry-run: no model call was made)"


class LLMError(Exception):
    """A model call failed after bounded retries."""


def writer(model: str | None = None) -> Any:
    """Who writes Claudia's own words: Claude, or the owner's Oracle server when the owner has chosen it.
    Never both: an Oracle that does not answer is not replaced by a paid model."""
    if writer_name() == "oracle":
        from .oracle import OracleAdapter
        return OracleAdapter()
    return LLMAdapter(model)


class LLMAdapter:
    def __init__(
        self,
        model: str | None = None,
        *,
        api_key: str | None = None,
        timeout: float = 30.0,
        retries: int = 2,
        backoff: float = 2.0,
        client: Any = None,
        blocked: bool | None = None,
        sleep: Any = time.sleep,
    ) -> None:
        self.model = model or os.environ.get("CLAUDIA_MODEL") or DEFAULT_MODEL
        self._api_key = api_key
        self.timeout = float(timeout)
        self.retries = max(0, int(retries))
        self.backoff = max(0.0, float(backoff))
        self._client = client
        self._blocked = blocked
        self._sleep = sleep

    def _is_blocked(self) -> bool:
        return actions_blocked() if self._blocked is None else bool(self._blocked)

    def _get_client(self) -> Any:
        if self._client is not None:
            return self._client
        key = self._api_key or os.environ.get("ANTHROPIC_API_KEY", "")
        if not key:
            raise LLMError("ANTHROPIC_API_KEY is not set in .env, so I can't use the model.")
        try:
            import anthropic
        except ImportError as exc:
            raise LLMError("The 'anthropic' package is not installed (pip install -r requirements.txt).") from exc
        self._client = anthropic.Anthropic(api_key=key, timeout=self.timeout, max_retries=0)
        return self._client

    @staticmethod
    def _retryable(exc: Exception) -> bool:
        try:
            import anthropic
        except ImportError:
            return isinstance(exc, (TimeoutError, ConnectionError))
        kinds = tuple(
            k
            for k in (
                getattr(anthropic, "APITimeoutError", None),
                getattr(anthropic, "APIConnectionError", None),
                getattr(anthropic, "RateLimitError", None),
                getattr(anthropic, "InternalServerError", None),
            )
            if isinstance(k, type)
        )
        return isinstance(exc, kinds + (TimeoutError, ConnectionError))

    def complete(self, system: str, prompt: str, max_tokens: int) -> tuple[str, int, int]:
        """Return (text, input_tokens, output_tokens). Refuses real calls in dry-run/sandbox."""
        if self._is_blocked():
            log.info("Dry-run/sandbox: model call refused (would use %s, %d max tokens)", self.model, max_tokens)
            return DRY_RUN_REPLY, 0, 0
        client = self._get_client()
        attempt = 0
        while True:
            try:
                kwargs: dict[str, Any] = {
                    "model": self.model,
                    "max_tokens": int(max_tokens),
                    "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
                    "messages": [{"role": "user", "content": prompt}],
                    "timeout": self.timeout,
                }
                # Claude 5.5 models think before answering and the thinking is billed as output tokens
                # INSIDE max_tokens. At the default (high) effort Sonnet can spend the whole budget
                # thinking and return no visible text, so keep the effort low for these short answers.
                effort = os.environ.get("CLAUDIA_EFFORT", "low").strip().lower()
                if effort in ("low", "medium", "high"):
                    kwargs["output_config"] = {"effort": effort}
                try:
                    resp = client.messages.create(**kwargs)
                except TypeError:
                    kwargs.pop("output_config", None)  # older SDK without output_config
                    resp = client.messages.create(**kwargs)
                break
            except Exception as exc:
                if attempt < self.retries and self._retryable(exc):
                    delay = self.backoff * (2**attempt)
                    attempt += 1
                    log.warning("Model call failed (%s); retry %d in %.1fs", type(exc).__name__, attempt, delay)
                    self._sleep(delay)
                    continue
                log.error("Model call failed: %s", type(exc).__name__)
                raise LLMError(f"The model call failed ({type(exc).__name__}); please try again later.") from exc
        parts = []
        for block in getattr(resp, "content", []) or []:
            text = getattr(block, "text", None)
            if text is None and isinstance(block, dict):
                text = block.get("text")
            if text:
                parts.append(text)
        usage = getattr(resp, "usage", None)

        def _u(name: str) -> int:
            value = getattr(usage, name, 0) if usage is not None else 0
            try:
                return int(value or 0)
            except (TypeError, ValueError):
                return 0

        in_tokens = _u("input_tokens") + _u("cache_creation_input_tokens") + _u("cache_read_input_tokens")
        text = "".join(parts)
        if not text.strip():
            reason = getattr(resp, "stop_reason", None)
            log.warning("Model returned no text (stop_reason=%s, max_tokens=%d)", reason, max_tokens)
            if reason == "max_tokens":
                text = ("(I ran out of room before answering; the owner can raise CLAUDIA_MAX_TOKENS "
                        "in .env or lower CLAUDIA_EFFORT.)")
        return text, in_tokens, _u("output_tokens")
