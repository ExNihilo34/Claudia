"""Google Gemini adapter (google-genai SDK; implicit prefix caching)."""

from __future__ import annotations

import os

from triumvirate.providers.base import Completion, Message, ProviderError, Usage, with_retries


class GeminiProvider:
    name = "gemini"

    def __init__(self) -> None:
        try:
            from google import genai
            from google.genai import types
        except ImportError as exc:  # pragma: no cover
            raise ProviderError("The 'google-genai' package is not installed. Run: pip install google-genai") from exc
        key = os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        if not key:
            raise ProviderError("GEMINI_API_KEY is not set (add it to your .env file).")
        self._types = types
        self._client = genai.Client(api_key=key)

    def complete(self, *, model: str, system: str, context: str, prompt: str,
                 history: list[Message] | None, max_output_tokens: int,
                 effort: str | None = None, cache_key: str | None = None) -> Completion:
        t = self._types
        contents = []
        if context:
            contents.append(t.Content(role="user", parts=[t.Part(text=context)]))
            # Gemini requires alternating roles; acknowledge the context block.
            contents.append(t.Content(role="model", parts=[t.Part(text="Context received.")]))
        for m in history or []:
            contents.append(t.Content(role="model" if m.role == "assistant" else "user",
                                      parts=[t.Part(text=m.content)]))
        contents.append(t.Content(role="user", parts=[t.Part(text=prompt)]))

        cfg_kwargs: dict = {"system_instruction": system, "max_output_tokens": max_output_tokens}
        if effort:
            # Gemini 4 / 3.8 accept low, medium, high ("minimal" is not accepted; use low).
            cfg_kwargs["thinking_config"] = t.ThinkingConfig(thinking_level="low" if effort == "minimal" else effort)
        config = t.GenerateContentConfig(**cfg_kwargs)

        resp = with_retries(lambda: self._client.models.generate_content(
            model=model, contents=contents, config=config))
        text = getattr(resp, "text", None) or ""
        um = getattr(resp, "usage_metadata", None)
        prompt_tokens = int(getattr(um, "prompt_token_count", 0) or 0)
        cached = int(getattr(um, "cached_content_token_count", 0) or 0)
        out_tokens = int(getattr(um, "candidates_token_count", 0) or 0) + \
            int(getattr(um, "thoughts_token_count", 0) or 0)
        usage = Usage(input_tokens=max(0, prompt_tokens - cached), output_tokens=out_tokens,
                      cached_input_tokens=cached)
        truncated = False
        cands = getattr(resp, "candidates", None) or []
        if cands:
            reason = str(getattr(cands[0], "finish_reason", "") or "")
            truncated = "MAX_TOKENS" in reason.upper()
        return Completion(text=text, usage=usage, model=model, truncated=truncated)
