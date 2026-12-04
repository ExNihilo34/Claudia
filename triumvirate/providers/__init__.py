"""LLM provider adapters."""

from triumvirate.providers.base import Completion, Message, Provider, ProviderError, Usage

__all__ = ["Completion", "Message", "Provider", "ProviderError", "Usage", "build_providers"]


def build_providers(names: set[str], *, mock: bool = False,
                    claude_code: dict | None = None) -> dict[str, "Provider"]:
    """Create provider instances for the given vendor names.

    `claude_code` (the [claude_code] settings, already resolved by runtime.claude_code_settings) with
    enabled=True fills the Anthropic seat with the Claude Code CLI (Claude plan) instead of the API key.
    """
    if mock:
        from triumvirate.providers.mock import MockProvider

        return {n: MockProvider(n) for n in names}
    out: dict[str, Provider] = {}
    for n in names:
        if n == "anthropic" and claude_code and claude_code.get("enabled"):
            from triumvirate.providers.claude_code_provider import ClaudeCodeProvider

            out[n] = ClaudeCodeProvider(executable=claude_code.get("executable") or None,
                                        timeout=claude_code.get("timeout_seconds") or None)
        elif n == "anthropic":
            from triumvirate.providers.anthropic_provider import AnthropicProvider

            out[n] = AnthropicProvider()
        elif n == "openai":
            from triumvirate.providers.openai_provider import OpenAIProvider

            out[n] = OpenAIProvider()
        elif n == "gemini":
            from triumvirate.providers.gemini_provider import GeminiProvider

            out[n] = GeminiProvider()
        else:
            raise ValueError(f"Unknown provider: {n}")
    return out
