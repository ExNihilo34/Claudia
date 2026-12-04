"""The real vendor adapters, exercised through each SDK against simulated HTTP responses."""

import importlib
import json

import pytest


def _http_lib(sdk_client):
    """The HTTP library this SDK client is built on (httpx or httpx2, depending on the SDK version installed),
    so the tests need no extra package of their own."""
    for cls in type(sdk_client._client).__mro__:
        root = cls.__module__.split(".")[0]
        if root in ("httpx", "httpx2"):
            return importlib.import_module(root)
    pytest.skip("this SDK version does not use httpx or httpx2")


def _sse(events):
    return "".join(f"event: {name}\ndata: {json.dumps(data)}\n\n" for name, data in events)


def test_anthropic_adapter_request_and_usage(monkeypatch):
    anthropic = pytest.importorskip("anthropic")
    hx = _http_lib(anthropic.Anthropic(api_key="test-key"))
    from triumvirate.providers.anthropic_provider import AnthropicProvider

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    captured = {}

    def handler(request):
        captured["body"] = json.loads(request.content)
        body = _sse([
            ("message_start", {"type": "message_start", "message": {
                "id": "msg_1", "type": "message", "role": "assistant", "model": "claude-opus-5-5", "content": [],
                "stop_reason": None, "stop_sequence": None,
                "usage": {"input_tokens": 50, "output_tokens": 1, "cache_read_input_tokens": 3000,
                          "cache_creation_input_tokens": 0}}}),
            ("content_block_start", {"type": "content_block_start", "index": 0,
                                     "content_block": {"type": "text", "text": ""}}),
            ("content_block_delta", {"type": "content_block_delta", "index": 0,
                                     "delta": {"type": "text_delta", "text": "hello world"}}),
            ("content_block_stop", {"type": "content_block_stop", "index": 0}),
            ("message_delta", {"type": "message_delta", "delta": {"stop_reason": "max_tokens", "stop_sequence": None},
                               "usage": {"output_tokens": 42}}),
            ("message_stop", {"type": "message_stop"}),
        ])
        return hx.Response(200, headers={"content-type": "text/event-stream"}, text=body)

    p = AnthropicProvider()
    p._client = anthropic.Anthropic(api_key="test-key", http_client=hx.Client(transport=hx.MockTransport(handler)))
    c = p.complete(model="claude-opus-5-5", system="sys", context="C" * 5000, prompt="do it", history=None,
                   max_output_tokens=1000, effort="high")
    assert c.text == "hello world" and c.truncated
    assert c.usage.cached_input_tokens == 3000 and c.usage.output_tokens == 42 and c.usage.input_tokens == 50
    body = captured["body"]
    assert body["model"] == "claude-opus-5-5" and body["max_tokens"] == 1000 and body["stream"] is True
    assert body["output_config"] == {"effort": "high"}      # Claude 5.5 thinking is controlled per role (council G3)
    blocks = body["messages"][-1]["content"]
    assert blocks[0]["cache_control"] == {"type": "ephemeral"} and blocks[1]["text"] == "do it"
    assert "cache_control" not in body["system"][0]  # short system prompt is not worth caching


def test_openai_adapter_request_and_usage(monkeypatch):
    openai = pytest.importorskip("openai")
    from triumvirate.providers.openai_provider import OpenAIProvider

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    captured = {}

    hx = _http_lib(openai.OpenAI(api_key="test-key"))

    def handler(request):
        captured["body"] = json.loads(request.content)
        return hx.Response(200, json={
            "id": "resp_1", "object": "response", "created_at": 0, "status": "completed", "model": "gpt-5.6-terra",
            "output": [{"type": "message", "id": "m1", "status": "completed", "role": "assistant",
                        "content": [{"type": "output_text", "text": "fixed", "annotations": []}]}],
            "usage": {"input_tokens": 1000, "input_tokens_details": {"cached_tokens": 600}, "output_tokens": 77,
                      "output_tokens_details": {"reasoning_tokens": 50}, "total_tokens": 1077},
            "parallel_tool_calls": True, "tool_choice": "auto", "tools": []})

    p = OpenAIProvider()
    p._client = openai.OpenAI(api_key="test-key", http_client=hx.Client(transport=hx.MockTransport(handler)))
    c = p.complete(model="gpt-5.6-terra", system="sys", context="ctx", prompt="go", history=None,
                   max_output_tokens=500, effort="medium", cache_key="tv-run-debugger")
    assert c.text == "fixed" and not c.truncated
    assert (c.usage.input_tokens, c.usage.cached_input_tokens, c.usage.output_tokens) == (400, 600, 77)
    b = captured["body"]
    assert b["instructions"] == "sys" and b["reasoning"] == {"effort": "medium"} and b["store"] is False
    assert b["input"][0]["content"] == "ctx" and b["input"][-1]["content"] == "go"
    assert b["prompt_cache_key"] == "tv-run-debugger" and b["max_output_tokens"] == 500


def test_gemini_adapter_request_and_usage(monkeypatch):
    pytest.importorskip("google.genai")
    from google.genai import types

    from triumvirate.providers.gemini_provider import GeminiProvider

    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    p = GeminiProvider()
    captured = {}

    def fake_generate(model, contents, config):
        captured.update(model=model, contents=contents, config=config)
        return types.GenerateContentResponse.model_validate({
            "candidates": [{"content": {"role": "model", "parts": [{"text": "{\"findings\": []}"}]},
                            "finish_reason": "STOP"}],
            "usage_metadata": {"prompt_token_count": 2000, "cached_content_token_count": 1500,
                               "candidates_token_count": 100, "thoughts_token_count": 300}})

    monkeypatch.setattr(p._client.models, "generate_content", fake_generate)
    c = p.complete(model="gemini-4-argon", system="review", context="contract", prompt="code", history=None,
                   max_output_tokens=4000, effort="medium")
    assert c.text == '{"findings": []}' and not c.truncated
    assert (c.usage.input_tokens, c.usage.cached_input_tokens, c.usage.output_tokens) == (500, 1500, 400)
    cfg = captured["config"]
    assert cfg.system_instruction == "review" and cfg.max_output_tokens == 4000
    assert cfg.thinking_config.thinking_level == types.ThinkingLevel.MEDIUM
    assert cfg.temperature is None  # newer Gemini models reject sampling parameters
    roles = [ct.role for ct in captured["contents"]]
    assert roles == ["user", "model", "user"]
