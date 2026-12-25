"""1.2.2: Claude Code provider (Anthropic roles on the owner's Claude plan)."""
import json
import subprocess
import types

import pytest

from triumvirate.providers import claude_code_provider as ccp
from triumvirate.providers.base import ProviderError
from triumvirate.runtime import SetupError, claude_code_settings, make_router


def _proc(payload, code=0, err=""):
    out = payload if isinstance(payload, str) else json.dumps(payload)
    return types.SimpleNamespace(stdout=out, stderr=err, returncode=code)


def _provider(monkeypatch, runner):
    monkeypatch.setattr(ccp, "find_executable", lambda configured=None: "claude")
    return ccp.ClaudeCodeProvider(runner=runner)


OK = {"type": "result", "is_error": False, "result": "OK", "stop_reason": "end_turn", "total_cost_usd": 0.01,
      "usage": {"input_tokens": 10, "output_tokens": 3, "cache_read_input_tokens": 5,
                "cache_creation_input_tokens": 2}}


def test_command_env_and_usage(monkeypatch):
    seen = {}

    def runner(cmd, **kw):
        seen["cmd"], seen["kw"] = cmd, kw
        return _proc(OK)

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-should-not-leak")
    p = _provider(monkeypatch, runner)
    c = p.complete(model="claude-opus-5-5", system="SYS", context="CTX", prompt="DO", history=None,
                   max_output_tokens=4000, effort="minimal")
    cmd, kw = seen["cmd"], seen["kw"]
    assert cmd[1] == "-p" and cmd[cmd.index("--model") + 1] == "claude-opus-5-5"
    assert cmd[cmd.index("--tools") + 1] == "" and cmd[cmd.index("--max-turns") + 1] == "1"
    assert "--no-session-persistence" in cmd and "--strict-mcp-config" in cmd
    assert cmd[cmd.index("--effort") + 1] == "low"
    assert "ANTHROPIC_API_KEY" not in kw["env"] and kw["env"]["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] == "4000"
    assert kw["input"] == "CTX\n\nDO" and "sk-ant" not in " ".join(cmd)
    assert c.text == "OK" and not c.truncated and c.meta["billing"] == "subscription"
    assert (c.usage.input_tokens, c.usage.output_tokens, c.usage.cached_input_tokens,
            c.usage.cache_write_tokens) == (10, 3, 5, 2)


def test_truncation_and_event_array(monkeypatch):
    events = [{"type": "system"}, dict(OK, stop_reason="max_tokens", result="partial")]
    p = _provider(monkeypatch, lambda cmd, **kw: _proc(events))
    c = p.complete(model="m", system="", context="", prompt="x", history=None, max_output_tokens=10)
    assert c.truncated and c.text == "partial"


def test_plan_limit_is_not_retried(monkeypatch):
    calls = []

    def runner(cmd, **kw):
        calls.append(1)
        return _proc({"type": "result", "is_error": True, "result": "Claude usage limit reached. Resets 5pm"}, code=1)

    p = _provider(monkeypatch, runner)
    with pytest.raises(ccp.ClaudeCodeLimit, match="resume"):
        p.complete(model="m", system="", context="", prompt="x", history=None, max_output_tokens=10)
    assert len(calls) == 1


def test_not_signed_in_and_plain_failure(monkeypatch):
    p = _provider(monkeypatch, lambda cmd, **kw: _proc("", code=1, err="Invalid API key - Please run /login"))
    with pytest.raises(ProviderError, match="/login"):
        p.complete(model="m", system="", context="", prompt="x", history=None, max_output_tokens=10)
    p = _provider(monkeypatch, lambda cmd, **kw: _proc("not json", code=2, err="boom"))
    with pytest.raises(ProviderError, match="exit code 2"):
        p.complete(model="m", system="", context="", prompt="x", history=None, max_output_tokens=10)


def test_timeout_becomes_provider_error(monkeypatch):
    def runner(cmd, **kw):
        raise subprocess.TimeoutExpired(cmd, 1)

    monkeypatch.setattr("triumvirate.providers.base.time.sleep", lambda s: None)
    p = _provider(monkeypatch, runner)
    with pytest.raises(ProviderError, match="timed out"):
        p.complete(model="m", system="", context="", prompt="x", history=None, max_output_tokens=10)


def test_missing_program_is_a_setup_error(cfg, monkeypatch):
    monkeypatch.setattr(ccp, "find_executable", lambda configured=None: None)
    monkeypatch.setenv("TRIUMVIRATE_CLAUDE_CODE", "1")
    for k in ("OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(k, "x")
    with pytest.raises(SetupError, match="claude"):
        make_router(cfg, mock=False)


def test_settings_default_off_and_env_override(cfg, monkeypatch):
    monkeypatch.delenv("TRIUMVIRATE_CLAUDE_CODE", raising=False)
    assert claude_code_settings(cfg)["enabled"] is False
    cfg.raw["claude_code"] = {"enabled": True}
    assert claude_code_settings(cfg)["enabled"] is True
    monkeypatch.setenv("TRIUMVIRATE_CLAUDE_CODE", "0")
    assert claude_code_settings(cfg)["enabled"] is False


def test_router_uses_plan_at_zero_cost_without_anthropic_key(cfg, tmp_path, monkeypatch):
    monkeypatch.setattr(ccp, "find_executable", lambda configured=None: "claude")
    monkeypatch.setattr(ccp.subprocess, "run", lambda cmd, **kw: _proc(OK))
    monkeypatch.setattr("triumvirate.runtime.load_keys", lambda cfg: None)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    cfg.raw["claude_code"] = {"enabled": True}
    router = make_router(cfg, mock=False, run_dir=tmp_path / "r", run_id="cc1")
    assert router.providers["anthropic"].billing == "subscription"
    c = router.call("builder", "build", files_to_write="", current_files="", written="")
    assert c.cost_usd == 0 and c.meta["api_equivalent_usd"] > 0 and c.text == "OK"
    assert router.usage.week_spend().get("claude-opus-5-5", 0) == 0
    assert router.ledger.calls()[0].cost_usd == 0


# ---------------------------------------------------------------------------------------------------------
# Hand patch 2026-11-30 (run 20261129-213440-session): an answer longer than the cap is continued by the CLI
# in a further turn and `result` then holds only the last piece. That fragment must never pass as the answer.
# ---------------------------------------------------------------------------------------------------------
def test_answer_continued_by_the_cli_counts_as_cut_off(monkeypatch):
    # the real numbers: a 136k-token fix against the 128k maximum arrived as its last 17,598 characters
    split = dict(OK, result="<<<FILE tests/unit/test_tail.py>>>\nx = 1\n<<<END>>>", num_turns=2,
                 usage={"input_tokens": 6, "output_tokens": 135939, "cache_read_input_tokens": 77544,
                        "cache_creation_input_tokens": 205609})
    p = _provider(monkeypatch, lambda cmd, **kw: _proc(split))
    c = p.complete(model="m", system="", context="", prompt="x", history=None, max_output_tokens=128000)
    assert c.truncated and c.meta["split_answer"] == 2 and c.usage.output_tokens == 135939


def test_answer_in_one_turn_is_whole(monkeypatch):
    p = _provider(monkeypatch, lambda cmd, **kw: _proc(dict(OK, num_turns=1)))
    c = p.complete(model="m", system="", context="", prompt="x", history=None, max_output_tokens=4000)
    assert not c.truncated and "split_answer" not in c.meta and c.text == "OK"


def test_cli_without_a_turn_count_is_judged_by_the_token_count(monkeypatch):
    # the planner of the same run: 11,440 output tokens against a cap of 8,000 can only be several pieces
    over = dict(OK, usage=dict(OK["usage"], output_tokens=11440))
    p = _provider(monkeypatch, lambda cmd, **kw: _proc(over))
    assert p.complete(model="m", system="", context="", prompt="x", history=None, max_output_tokens=8000).truncated
    assert not p.complete(model="m", system="", context="", prompt="x", history=None,
                          max_output_tokens=16000).truncated
    # a reported turn count wins over the token count (a CLI that raised a tiny cap by itself is not a split)
    one_turn = dict(over, num_turns=1)
    p = _provider(monkeypatch, lambda cmd, **kw: _proc(one_turn))
    assert not p.complete(model="m", system="", context="", prompt="x", history=None,
                          max_output_tokens=8000).truncated


def test_output_maximum_error_is_a_cut_off_not_a_vendor_failure(monkeypatch):
    calls = []

    def runner(cmd, **kw):
        calls.append(1)
        return _proc({"type": "result", "is_error": True, "num_turns": 4,
                      "usage": {"input_tokens": 5, "output_tokens": 64000},
                      "result": "API Error: Claude's response exceeded the 16000 output token maximum. To "
                                "configure this behavior, set the CLAUDE_CODE_MAX_OUTPUT_TOKENS environment "
                                "variable."}, code=1)

    p = _provider(monkeypatch, runner)
    c = p.complete(model="m", system="", context="", prompt="x", history=None, max_output_tokens=16000)
    assert c.truncated and c.text == "" and c.usage.output_tokens == 64000 and len(calls) == 1
    assert "output token maximum" in c.meta["cut_off_detail"]


def test_router_never_builds_from_a_fragment(cfg, tmp_path, monkeypatch):
    from triumvirate.llm import OutputCutOff

    caps = []

    def run(cmd, **kw):
        caps.append(int(kw["env"]["CLAUDE_CODE_MAX_OUTPUT_TOKENS"]))
        return _proc(dict(OK, result="<<<FILE b.py>>>\nx = 1\n<<<END>>>", num_turns=2))

    monkeypatch.setattr(ccp, "find_executable", lambda configured=None: "claude")
    monkeypatch.setattr(ccp.subprocess, "run", run)
    monkeypatch.setattr("triumvirate.runtime.load_keys", lambda cfg: None)
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    cfg.raw["claude_code"] = {"enabled": True}
    router = make_router(cfg, mock=False, run_dir=tmp_path / "r", run_id="cc2")
    with pytest.raises(OutputCutOff, match="cut off"):
        router.call("builder", "build", files_to_write="", current_files="", written="")
    assert len(caps) == 2 and caps[1] >= caps[0]      # asked once more with at least as much room, then stopped
    assert not list((tmp_path / "r" / "cache").glob("*.json"))   # the fragment is never cached or replayed
    assert all(c.truncated for c in router.ledger.calls())       # and the ledger says so


def test_switch_in_env_file_counts_for_builds(cfg, monkeypatch):
    # TRIUMVIRATE_CLAUDE_CODE=0 in .env must switch Claude Code off for builds too, not only for doctor.
    monkeypatch.setattr(ccp, "find_executable", lambda configured=None: None)
    monkeypatch.setenv("TRIUMVIRATE_CLAUDE_CODE", "")  # restored after the test; .env fills it in
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY"):
        monkeypatch.setenv(k, "x")
    (cfg.app_root / ".env").write_text("TRIUMVIRATE_CLAUDE_CODE=0\n", encoding="utf-8")
    cfg.raw["claude_code"] = {"enabled": True}
    router = make_router(cfg, mock=False)
    assert getattr(router.providers["anthropic"], "billing", "") != "subscription"
