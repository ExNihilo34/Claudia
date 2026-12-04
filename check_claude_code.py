"""One tiny call per Anthropic model through the Claude Code provider (the owner's Claude plan).

Run by check_claude_code.bat. Prints what was found; makes no change to any setting.
"""
from __future__ import annotations

import sys

from triumvirate.config import load_config
from triumvirate.providers.claude_code_provider import ClaudeCodeProvider, find_executable
from triumvirate.runtime import claude_code_settings


def main() -> int:
    cfg = load_config()
    cc = claude_code_settings(cfg)
    exe = find_executable(cc["executable"] or None)
    print(f"[claude_code] enabled in config: {cc['enabled']}")
    print(f"claude program: {exe or 'NOT FOUND'}")
    if not exe:
        print("RESULT: NOT READY - install Claude Code (https://claude.com/claude-code), then run 'claude' once "
              "and sign in with /login.")
        return 1
    provider = ClaudeCodeProvider(executable=cc["executable"] or None, timeout=180)
    models = sorted({r.model for r in cfg.roles.values() if r.provider == "anthropic"})
    bad = 0
    for model in models:
        try:
            c = provider.complete(model=model, system="Reply with exactly: OK", context="", prompt="Say OK.",
                                  history=None, max_output_tokens=2000, effort="low")
            ok = "OK" in c.text.upper()
            u = c.usage
            print(f"  {'ok    ' if ok else 'ODD   '} {model:22} reply={c.text.strip()[:30]!r} "
                  f"in={u.input_tokens + u.cached_input_tokens + u.cache_write_tokens} out={u.output_tokens}")
            bad += 0 if ok else 1
        except Exception as exc:  # noqa: BLE001 - report plainly
            print(f"  FAILED {model:22} {str(exc)[:400]}")
            bad += 1
    print("RESULT: READY - the Claude plan answers for every Anthropic model." if bad == 0
          else f"RESULT: NOT READY - {bad} model(s) failed, see above.")
    return 0 if bad == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
