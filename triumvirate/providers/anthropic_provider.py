"""Anthropic Claude adapter (Messages API with prompt caching)."""

from __future__ import annotations

import os

from triumvirate.providers.base import Completion, Message, ProviderError, Usage, with_retries

MIN_CACHE_CHARS = 4000  # below ~1k tokens caching is not worth the write premium


class AnthropicProvider:
    name = "anthropic"

    def __init__(self) -> None:
        try:
            import anthropic
        except ImportError as exc:  # pragma: no cover - depends on install
            raise ProviderError("The 'anthropic' package is not installed. Run: pip install anthropic") from exc
        key = os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise ProviderError("ANTHROPIC_API_KEY is not set (add it to your .env file).")
        self._client = anthropic.Anthropic(api_key=key, max_retries=3, timeout=600)

    def complete(self, *, model: str, system: str, context: str, prompt: str,
                 history: list[Message] | None, max_output_tokens: int,
                 effort: str | None = None, cache_key: str | None = None) -> Completion:
        system_blocks = [{"type": "text", "text": system}]
        if len(system) >= MIN_CACHE_CHARS:
            system_blocks[0]["cache_control"] = {"type": "ephemeral"}

        messages: list[dict] = [{"role": m.role, "content": m.content} for m in history or []]
        user_blocks: list[dict] = []
        if context:
            block = {"type": "text", "text": context}
            if len(context) >= MIN_CACHE_CHARS:
                block["cache_control"] = {"type": "ephemeral"}
            user_blocks.append(block)
        user_blocks.append({"type": "text", "text": prompt})
        messages.append({"role": "user", "content": user_blocks})

        kwargs: dict = {"model": model, "max_tokens": max_output_tokens, "system": system_blocks,
                        "messages": messages}
        if effort:
            # Claude 5.5 models think by default; the effort level controls how much (billed as output tokens
            # and counted inside max_tokens). "minimal" is mapped to "low" for vendors that lack it.
            kwargs["output_config"] = {"effort": "low" if effort == "minimal" else effort}

        def call():
            # Streaming avoids HTTP timeouts on long outputs (large builder responses).
            with self._client.messages.stream(**kwargs) as stream:
                return stream.get_final_message()

        resp = with_retries(call)
        text = "".join(getattr(b, "text", "") for b in resp.content if getattr(b, "type", "") == "text")
        u = resp.usage
        usage = Usage(
            input_tokens=int(getattr(u, "input_tokens", 0) or 0),
            output_tokens=int(getattr(u, "output_tokens", 0) or 0),
            cached_input_tokens=int(getattr(u, "cache_read_input_tokens", 0) or 0),
            cache_write_tokens=int(getattr(u, "cache_creation_input_tokens", 0) or 0),
        )
        return Completion(text=text, usage=usage, model=model,
                          truncated=(resp.stop_reason == "max_tokens"))
