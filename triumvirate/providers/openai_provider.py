"""OpenAI adapter (Responses API; automatic prefix caching)."""

from __future__ import annotations

import os

from triumvirate.providers.base import Completion, Message, ProviderError, Usage, with_retries


class OpenAIProvider:
    name = "openai"

    def __init__(self) -> None:
        try:
            import openai
        except ImportError as exc:  # pragma: no cover
            raise ProviderError("The 'openai' package is not installed. Run: pip install openai") from exc
        key = os.environ.get("OPENAI_API_KEY")
        if not key:
            raise ProviderError("OPENAI_API_KEY is not set (add it to your .env file).")
        self._client = openai.OpenAI(api_key=key, max_retries=3, timeout=900)

    def complete(self, *, model: str, system: str, context: str, prompt: str,
                 history: list[Message] | None, max_output_tokens: int,
                 effort: str | None = None, cache_key: str | None = None) -> Completion:
        items: list[dict] = []
        # Stable context first so repeated calls share a cacheable prefix.
        if context:
            items.append({"role": "user", "content": context})
        for m in history or []:
            items.append({"role": m.role, "content": m.content})
        items.append({"role": "user", "content": prompt})

        kwargs: dict = {
            "model": model,
            "instructions": system,
            "input": items,
            "max_output_tokens": max_output_tokens,
            "store": False,
        }
        if effort:
            kwargs["reasoning"] = {"effort": effort}
        if cache_key:
            kwargs["prompt_cache_key"] = cache_key[:64]

        resp = with_retries(lambda: self._client.responses.create(**kwargs))
        text = getattr(resp, "output_text", "") or ""
        u = getattr(resp, "usage", None)
        total_in = int(getattr(u, "input_tokens", 0) or 0)
        details = getattr(u, "input_tokens_details", None)
        cached = int(getattr(details, "cached_tokens", 0) or 0)
        usage = Usage(
            input_tokens=max(0, total_in - cached),
            output_tokens=int(getattr(u, "output_tokens", 0) or 0),
            cached_input_tokens=cached,
        )
        incomplete = getattr(resp, "incomplete_details", None)
        truncated = getattr(resp, "status", "") == "incomplete" and \
            getattr(incomplete, "reason", "") == "max_output_tokens"
        return Completion(text=text, usage=usage, model=model, truncated=truncated)
