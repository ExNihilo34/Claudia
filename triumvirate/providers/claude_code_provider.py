"""Claude Code adapter: runs Anthropic roles through the Claude Code CLI signed in with a Claude plan.

Used instead of the Anthropic API adapter when ``[claude_code] enabled = true`` (config/triumvirate.toml)
or the environment variable ``TRIUMVIRATE_CLAUDE_CODE=1`` is set. Each call is one non-interactive
``claude -p`` run with every tool switched off, so the model only answers with text, exactly like an API
call. Usage is drawn from the plan's limits, not billed per token, so Triumvirate records these calls at
$0 and keeps the API-equivalent price for information (``meta["api_equivalent_usd"]``).

Safety: the child process never receives ANTHROPIC_API_KEY / ANTHROPIC_AUTH_TOKEN (otherwise the CLI
would bill the API key instead of the plan), runs in an empty temporary folder (no CLAUDE.md, no project
settings), has no tools and no MCP servers, and does not save a session.

Answers longer than the output cap (hand patch 2026-11-30, found on run 20261129-213440-session): the CLI
does not return such an answer shortened. It tells the model "Output token limit hit. Resume directly" and
lets it continue in a further turn, and the final ``result`` then holds ONLY THE LAST PIECE while the call
still reports success. A plan arrived as its last five files that way, and a 136,000-token fix as two test
files. So an answer that took more than one turn is reported as cut off (``truncated``), never passed on as
if it were whole; the Router then asks once more with a larger cap and otherwise stops with a plain
"cut off" message. Joining the pieces is not done on purpose: a line break at the seam can be lost.
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from triumvirate.providers.base import Completion, Message, ProviderError, Usage, with_retries

# Never handed to the CLI: with one of these set it would use (and bill) the API key instead of the plan.
STRIPPED_ENV = ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "CLAUDE_CODE_USE_BEDROCK", "CLAUDE_CODE_USE_VERTEX")
LIMIT_MARKERS = ("usage limit", "limit reached", "rate limit", "out of extra usage", "weekly limit",
                 "session limit", "5-hour limit")
LOGIN_MARKERS = ("/login", "not logged in", "please run", "invalid api key", "authentication", "oauth")
# The CLI's own message when even its continuation turns were not enough ("Claude's response exceeded the
# 16000 output token maximum"): the answer ran out of room, the vendor did not fail.
CUT_OFF_MARKERS = ("output token maximum",)
DEFAULT_TIMEOUT = 1800  # seconds; a large builder answer can take many minutes


class ClaudeCodeLimit(ProviderError):
    """The Claude plan's usage limit was reached; the run can be resumed after the limit resets."""


def find_executable(configured: str | None = None) -> str | None:
    """Full path of the Claude Code CLI, or None when it is not installed / not on PATH."""
    if configured:
        p = Path(configured).expanduser()
        if p.is_file():
            return str(p)
        return shutil.which(configured)
    for name in ("claude", "claude.exe", "claude.cmd"):
        found = shutil.which(name)
        if found:
            return found
    home = Path.home()
    for candidate in (home / ".local" / "bin" / "claude.exe", home / ".local" / "bin" / "claude",
                      home / "AppData" / "Roaming" / "npm" / "claude.cmd"):
        if candidate.is_file():
            return str(candidate)
    return None


def child_env(max_output_tokens: int) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if k not in STRIPPED_ENV}
    env["CLAUDE_CODE_MAX_OUTPUT_TOKENS"] = str(int(max_output_tokens))
    env["DISABLE_AUTOUPDATER"] = "1"
    env["DISABLE_TELEMETRY"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def render_prompt(context: str, prompt: str, history: list[Message] | None) -> str:
    parts: list[str] = []
    if context:
        parts.append(context)
    if history:
        lines = ["CONVERSATION SO FAR (oldest first):"]
        for m in history:
            lines.append(f"[{m.role.upper()}]\n{m.content}")
        parts.append("\n\n".join(lines))
    parts.append(prompt)
    return "\n\n".join(parts)


def parse_result(stdout: str) -> dict:
    """The CLI's final JSON object. Accepts a single object, a JSON array of events or JSON lines."""
    text = (stdout or "").strip()
    if not text:
        raise ValueError("empty output")
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        data = None
        for line in reversed(text.splitlines()):
            line = line.strip()
            if line.startswith("{") and line.endswith("}"):
                try:
                    data = json.loads(line)
                    break
                except json.JSONDecodeError:
                    continue
        if data is None:
            raise
    if isinstance(data, list):
        results = [d for d in data if isinstance(d, dict) and d.get("type") == "result"]
        if not results:
            raise ValueError("no result event in the output")
        data = results[-1]
    if not isinstance(data, dict):
        raise ValueError("unexpected output shape")
    return data


class ClaudeCodeProvider:
    name = "anthropic"          # it fills the Anthropic seat; the independence rules keep treating it as Anthropic
    billing = "subscription"    # the Router records these calls at $0 (no per-token charge)

    def __init__(self, executable: str | None = None, timeout: int | None = None, runner=None) -> None:
        self._exe = find_executable(executable)
        if not self._exe:
            raise ProviderError(
                "Claude Code is switched on ([claude_code] enabled = true) but the 'claude' program was not found. "
                "Install Claude Code, sign in once with your Claude plan (run: claude, then /login), or set "
                "[claude_code] executable to its full path. To go back to the API key, set enabled = false.")
        self._timeout = int(timeout or DEFAULT_TIMEOUT)
        self._run = runner or subprocess.run

    def complete(self, *, model: str, system: str, context: str, prompt: str,
                 history: list[Message] | None, max_output_tokens: int,
                 effort: str | None = None, cache_key: str | None = None) -> Completion:
        text_in = render_prompt(context, prompt, history)

        def call() -> Completion | None:
            with tempfile.TemporaryDirectory(prefix="triumvirate-cc-") as tmp:
                sys_file = Path(tmp) / "system.txt"
                sys_file.write_text(system or "You are a careful assistant.", encoding="utf-8")
                cmd = [self._exe, "-p", "--output-format", "json", "--model", model,
                       "--system-prompt-file", str(sys_file), "--tools", "", "--strict-mcp-config",
                       "--disable-slash-commands", "--no-session-persistence", "--max-turns", "1"]
                if effort:
                    cmd += ["--effort", "low" if effort == "minimal" else effort]
                try:
                    proc = self._run(cmd, input=text_in, capture_output=True, text=True, encoding="utf-8",
                                     errors="replace", cwd=tmp, env=child_env(max_output_tokens),
                                     timeout=self._timeout)
                except subprocess.TimeoutExpired as exc:
                    raise TimeoutError(f"Claude Code timed out after {self._timeout} s") from exc
                except OSError as exc:
                    raise ProviderError(f"Claude Code could not be started ({exc})") from exc
            try:
                return self._to_completion(proc, model, max_output_tokens)
            except ClaudeCodeLimit as exc:      # never retried: waiting a few seconds does not reset a plan limit
                limit.append(exc)
                return None

        limit: list[ClaudeCodeLimit] = []
        result = with_retries(call)
        if limit:
            raise limit[0]
        return result

    def _to_completion(self, proc, model: str, max_output_tokens: int = 0) -> Completion:
        out, err = proc.stdout or "", proc.stderr or ""
        try:
            data = parse_result(out)
        except (ValueError, json.JSONDecodeError):
            data = None
        if data is None or proc.returncode != 0 or data.get("is_error"):
            detail = ""
            if data is not None:
                detail = str(data.get("result") or data.get("error") or data.get("subtype") or "")
            detail = (detail or err or out).strip()[:600]
            low = detail.lower()
            if any(m in low for m in CUT_OFF_MARKERS):
                # Out of room even after the CLI's own continuation turns: a cut-off answer with no usable
                # text, so the Router's cut-off handling applies instead of "a vendor could not be used".
                cut = Completion(text="", usage=_usage(data), model=model, truncated=True)
                cut.meta.update({"billing": "subscription", "via": "claude_code", "cut_off_detail": detail[:200]})
                return cut
            if any(m in low for m in LIMIT_MARKERS):
                raise ClaudeCodeLimit(
                    f"Your Claude plan's usage limit was reached ({detail}). Nothing was lost: wait for the limit "
                    "to reset and resume this run, or set [claude_code] enabled = false to continue on the API key.")
            if any(m in low for m in LOGIN_MARKERS):
                raise PermissionError(
                    f"401 authentication: Claude Code is not signed in with your Claude plan ({detail}). "
                    "Open a terminal, run 'claude', type /login and choose your Claude account.")
            raise RuntimeError(f"Claude Code failed (exit code {proc.returncode}): {detail or 'no message'}")
        usage = _usage(data)
        stop = str(data.get("stop_reason") or "")
        # With no tools and --max-turns 1 a whole answer is exactly one turn. More turns mean the CLI
        # continued an answer that outgrew the cap, and `result` is only its last piece (see the module
        # note). A CLI too old to report num_turns is judged by the token count instead: one request can
        # never write more than the cap, so more output than the cap also means several pieces.
        turns = _whole_number(data.get("num_turns"))
        split = turns > 1 or (turns == 0 and 0 < int(max_output_tokens or 0) < usage.output_tokens)
        completion = Completion(text=str(data.get("result") or ""), usage=usage, model=model,
                                truncated=(stop == "max_tokens") or split)
        completion.meta["billing"] = "subscription"
        completion.meta["via"] = "claude_code"
        if split:
            completion.meta["split_answer"] = turns or True
        if data.get("total_cost_usd") is not None:
            completion.meta["cli_cost_estimate_usd"] = float(data["total_cost_usd"])
        return completion


def _whole_number(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _usage(data: dict | None) -> Usage:
    u = (data or {}).get("usage") or {}
    return Usage(
        input_tokens=_whole_number(u.get("input_tokens")),
        output_tokens=_whole_number(u.get("output_tokens")),
        cached_input_tokens=_whole_number(u.get("cache_read_input_tokens")),
        cache_write_tokens=_whole_number(u.get("cache_creation_input_tokens")),
    )
