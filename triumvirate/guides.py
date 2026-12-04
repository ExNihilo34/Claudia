"""Deterministic (zero-token) user guides, startup instructions, and required-keys lists."""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from triumvirate.spec import TIER_NAMES, AgentSpec

ENV_PATTERNS = [
    re.compile(r"os\.environ\[\s*['\"]([A-Z][A-Z0-9_]{2,})['\"]\s*\]"),
    re.compile(r"os\.environ\.get\(\s*['\"]([A-Z][A-Z0-9_]{2,})['\"]"),
    re.compile(r"os\.getenv\(\s*['\"]([A-Z][A-Z0-9_]{2,})['\"]"),
    re.compile(r"(?:getenv|env|setting|config)\w*\(\s*['\"]([A-Z][A-Z0-9_]{2,})['\"]"),
]
IGNORE_ENV = {"PATH", "HOME", "TEMP", "TMP", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PYTHONPATH",
              "TRIUMVIRATE_SANDBOX", "PYTHONIOENCODING", "PYTHONUTF8"}

WHERE_TO_GET = {
    "ANTHROPIC_API_KEY": "https://console.anthropic.com/settings/keys",
    "OPENAI_API_KEY": "https://platform.openai.com/api-keys",
    "GEMINI_API_KEY": "https://aistudio.google.com/apikey",
    "GOOGLE_API_KEY": "https://aistudio.google.com/apikey",
    "DISCORD_BOT_TOKEN": "https://discord.com/developers/applications (Bot > Reset Token)",
    "DISCORD_WEBHOOK_URL": "Discord channel > Edit Channel > Integrations > Webhooks > New Webhook > Copy URL",
    "SLACK_BOT_TOKEN": "https://api.slack.com/apps (OAuth & Permissions)",
    "SLACK_WEBHOOK_URL": "https://api.slack.com/messaging/webhooks",
    "TELEGRAM_BOT_TOKEN": "Telegram app: message @BotFather, send /newbot",
}


@dataclass
class KeyItem:
    name: str
    kind: str
    purpose: str
    where_to_get: str
    required: bool
    found_in_code: bool


def scan_env_vars(agent_dir: Path) -> set[str]:
    found: set[str] = set()
    for py in agent_dir.rglob("*.py"):
        if any(p in {".venv", "venv", "__pycache__", "evals"} for p in py.parts):
            continue
        text = py.read_text(encoding="utf-8", errors="replace")
        for pat in ENV_PATTERNS:
            found.update(pat.findall(text))
    env_example = agent_dir / ".env.example"
    if env_example.exists():
        for line in env_example.read_text(encoding="utf-8", errors="replace").splitlines():
            m = re.match(r"^\s*([A-Z][A-Z0-9_]{2,})\s*=", line)
            if m:
                found.add(m.group(1))
    return {x for x in found if x not in IGNORE_ENV}


def _kind_for(name: str) -> str:
    n = name.upper()
    if "WEBHOOK" in n:
        return "webhook"
    if any(x in n for x in ("CLIENT_ID", "CLIENT_SECRET", "REFRESH_TOKEN", "OAUTH")):
        return "oauth"
    if any(x in n for x in ("KEY", "TOKEN", "SECRET", "PASSWORD")):
        return "api_key"
    return "setting"


def required_keys(spec: AgentSpec, agent_dir: Path) -> list[KeyItem]:
    scanned = scan_env_vars(agent_dir)
    items: dict[str, KeyItem] = {}
    for c in spec.credentials:
        items[c.name] = KeyItem(c.name, c.kind, c.purpose, c.where_to_get or WHERE_TO_GET.get(c.name, ""),
                                c.required, c.name in scanned)
    for name in sorted(scanned):
        if name not in items:
            items[name] = KeyItem(name, _kind_for(name), "used by the code (see .env.example)",
                                  WHERE_TO_GET.get(name, ""), False, True)
    return list(items.values())


def keys_text(keys: list[KeyItem]) -> str:
    if not keys:
        return "None. This agent needs no API keys, webhooks, or connectors."
    order = {"api_key": 0, "webhook": 1, "oauth": 2, "connector": 3, "setting": 4}
    lines = []
    for k in sorted(keys, key=lambda x: (order.get(x.kind, 5), x.name)):
        label = {"api_key": "API key", "webhook": "Webhook", "oauth": "OAuth credential",
                 "connector": "Connector", "setting": "Setting"}.get(k.kind, k.kind)
        need = "REQUIRED" if k.required else "optional"
        lines.append(f"- {k.name}  [{label}, {need}]")
        if k.purpose:
            lines.append(f"    What it is for: {k.purpose}")
        if k.where_to_get:
            lines.append(f"    Where to get it: {k.where_to_get}")
    return "\n".join(lines)


def startup_instructions(spec: AgentSpec, agent_dir: Path) -> str:
    pkg = spec.package
    cli = [c.get("command") for c in spec.interface.get("cli", []) or [] if isinstance(c, dict) and c.get("command")]
    first_cmd = cli[0] if cli else f"python -m {pkg}"
    dry = " --dry-run" if spec.side_effect_tier >= 1 and "--dry-run" not in first_cmd else ""
    steps = [
        "Install Python 3.11 or newer from https://www.python.org/downloads/ (on the first installer "
        "screen tick 'Add python.exe to PATH').",
        f"Open the folder {agent_dir} in File Explorer and double-click setup_and_test.bat. It creates a private "
        "Python environment (.venv), installs the requirements, creates your .env file, and runs the tests in "
        "dry-run mode with your keys hidden from them. It says plainly at the end whether the tests passed.",
        ("Open the new .env file in Notepad and paste each key listed under 'Keys, webhooks and connectors' "
         "after its = sign. Save the file. Never share it.") if spec.credentials or scan_env_vars(agent_dir) else
        "This agent needs no API keys, so there is nothing to put in the .env file.",
        "Open a command window in the agent folder (in File Explorer, click the address bar, type cmd, press "
        "Enter) and type:  .venv\\Scripts\\activate.bat   (use the .bat file; PowerShell blocks the other "
        "activate script on a standard Windows setup).",
    ]
    if spec.side_effect_tier >= 1:
        steps.append(f"Do a safe first run in dry-run mode (no real actions are taken): {first_cmd}{dry}")
        steps.append("Read the dry-run log. When it looks right, run without --dry-run.")
    else:
        steps.append(f"Run the agent: {first_cmd}")
    if spec.backtest.get("enabled"):
        steps.append(f"Run a backtest any time: {spec.backtest_command()}  (results go to backtest_report.json)")
    if spec.side_effect_tier >= 2:
        steps.append("Emergency stop: create an empty file named STOP in the agent folder; the agent stops "
                     "taking new actions. Delete the file to resume.")
    return "\n".join(f"{i}. {s}" for i, s in enumerate(steps, start=1))


def setup_bat(spec: AgentSpec) -> str:
    """One-click setup for a released agent. Tests run in dry-run mode with the agent's keys removed from the
    environment AND the agent's .env parked (renamed to .env.parked, an empty .env in its place) for the
    duration of the tests, so a test, or a .env loader in the code, can never see your real credentials.
    The file is put back afterwards, and at the start of the next run if a window was closed early."""
    return "\r\n".join([
        "@echo off",
        f"REM First-time setup for {spec.name}. Safe to run again: tests run in dry-run mode with your keys removed.",
        "cd /d \"%~dp0\"",
        "where python >nul 2>nul || (echo Python not found. Install Python 3.11+ from python.org and tick 'Add python.exe to PATH'. & pause & exit /b 1)",
        "if not exist .venv (python -m venv .venv || (echo Could not create .venv & pause & exit /b 1))",
        "call .venv\\Scripts\\activate.bat",
        "python -m pip install --upgrade pip >nul",
        "if exist requirements.txt python -m pip install -r requirements.txt",
        "python -m pip install pytest >nul",
        "REM A previous run that was closed early may have left the keys file parked: put it back first.",
        "REM (no .env: restore; an empty .env left by that run: replace it; an edited .env: keep it, save the old copy)",
        "if exist .env.parked if not exist .env ren .env.parked .env",
        "if exist .env.parked for %%A in (.env) do if %%~zA==0 (del .env & ren .env.parked .env)",
        "if exist .env.parked (ren .env.parked .env.previous & echo Found .env and a parked copy from an interrupted run: kept .env and saved the older copy as .env.previous.)",
        "if not exist .env if exist .env.example (copy .env.example .env >nul & echo Created .env - open it in Notepad and add your keys.)",
        "echo Running the agent's tests in DRY-RUN mode (no real actions; your .env is parked and your keys are not visible to the tests)...",
        "setlocal",
        "set DRY_RUN=1",
        "set TRIUMVIRATE_SANDBOX=1",
        "for /f \"tokens=1 delims==\" %%k in ('set') do (echo %%k | findstr /i \"KEY TOKEN SECRET PASSWORD CREDENTIAL WEBHOOK\" >nul && set \"%%k=\")",
        "REM Park the real .env while the tests run and leave an empty one, so a .env loader in the code finds nothing.",
        "if exist .env ren .env .env.parked",
        "type nul > .env",
        "REM --import-mode=importlib: the same way Triumvirate ran them; two test files may share a name (tests\\acceptance\\test_core.py and tests\\unit\\test_core.py)",
        "python -m pytest tests --import-mode=importlib -p no:cacheprovider",
        "if errorlevel 1 (echo. & echo SOME TESTS FAILED. The agent may still run, but show this window to your assistant before relying on it. & set RESULT=1) else (set RESULT=0)",
        "if exist evals\\heldout (",
        "  python -m pytest evals\\heldout --import-mode=importlib -p no:cacheprovider",
        "  if errorlevel 1 (echo. & echo SOME HIDDEN CHECKS FAILED. Show this window to your assistant. & set RESULT=1)",
        ")",
        "del .env",
        "if exist .env.parked ren .env.parked .env",
        "endlocal & set RESULT=%RESULT%",
        "echo.",
        "if \"%RESULT%\"==\"0\" (echo Setup finished: all tests passed.) else (echo Setup finished with test failures - see above.)",
        "echo To run commands later, open a command window in this folder and type:  .venv\\Scripts\\activate.bat",
        "pause",
        "",
    ])


def _wrap_numbered(text: str) -> str:
    out = []
    for line in text.split("\n"):
        m = re.match(r"^(\d+\.\s)", line)
        hang = " " * len(m.group(1)) if m else ""
        out.append(textwrap.fill(line, width=78, subsequent_indent=hang))
    return "\n".join(out)


def _wrap(text: str, indent: str = "") -> str:
    return "\n".join(textwrap.fill(p, width=78, initial_indent=indent, subsequent_indent=indent)
                     if p.strip() else "" for p in text.split("\n"))


def user_guide(spec: AgentSpec, agent_dir: Path, keys: list[KeyItem], *, guide_path: Path,
               run_id: str, cost_line: str = "") -> str:
    bar = "=" * 78
    sec = lambda title: f"\n{bar}\n{title}\n{bar}\n"  # noqa: E731
    parts = [bar, f"{spec.name.upper()} - USER GUIDE".center(78), f"Version {spec.version}".center(78),
             f"Built by Triumvirate on {datetime.now():%B %d, %Y} (run {run_id})".center(78), bar, ""]
    parts.append(sec("1. WHAT THIS AGENT DOES"))
    parts.append(_wrap(spec.summary))
    if spec.purpose and spec.purpose != spec.summary:
        parts.append("\n" + _wrap(spec.purpose))
    if spec.functions:
        parts.append("\nFunctions:")
        parts += [_wrap(f"- {f}", "  ") for f in spec.functions]
    if spec.capabilities:
        parts.append("\nCapabilities:")
        parts += [_wrap(f"- {c}", "  ") for c in spec.capabilities]
    if spec.exclusions:
        parts.append("\nWhat it does NOT do:")
        parts += [_wrap(f"- {x}", "  ") for x in spec.exclusions]

    parts.append(sec("2. WHERE THE FILES ARE"))
    parts.append(_wrap(f"Agent folder: {agent_dir}"))
    parts.append(_wrap(f"This guide:   {guide_path}"))
    parts.append(_wrap("Inside the agent folder: the code (" + spec.package + "\\), tests\\ (automated checks), "
                       "evals\\heldout\\ (hidden checks used during the build), docs\\ (contract, review, "
                       "verification and cost records), .env.example (template for your keys), "
                       "setup_and_test.bat (one-click setup)."))

    parts.append(sec("3. WHAT YOU NEED BEFORE STARTING"))
    parts.append(_wrap(f"- {spec.runtime}"))
    parts.append(_wrap("- An internet connection for installing packages" +
                       (" and for the services below" if keys else "")))
    parts.append("\nKeys, webhooks and connectors:")
    parts.append(keys_text(keys))

    parts.append(sec("4. FIRST-TIME STARTUP (step by step)"))
    parts.append(_wrap_numbered(startup_instructions(spec, agent_dir)))

    parts.append(sec("5. HOW TO USE IT"))
    cli = [c for c in spec.interface.get("cli", []) or [] if isinstance(c, dict)]
    if cli:
        parts.append("Commands (run in a command window inside the agent folder, after .venv\\Scripts\\activate.bat):")
        for c in cli:
            parts.append(_wrap(f"- {c.get('command', '')}", "  "))
            if c.get("behavior"):
                parts.append(_wrap(f"{c.get('behavior')}", "      "))
    api = [a for a in spec.interface.get("public_api", []) or [] if isinstance(a, dict)]
    if api:
        parts.append("\nFor Python users (functions you can call from your own scripts):")
        for a in api:
            parts.append(_wrap(f"- {a.get('signature', '')}", "  "))
            if a.get("behavior"):
                parts.append(_wrap(f"{a.get('behavior')}", "      "))
    parts.append("\nSee README.md in the agent folder for examples.")

    parts.append(sec("6. SAFETY AND CONDITIONS OF USE"))
    parts.append(_wrap(f"- {TIER_NAMES.get(spec.side_effect_tier, '')}"))
    for x in spec.conditions_of_use:
        parts.append(_wrap(f"- {x}"))
    for title, items in [("Allowed", spec.permissions), ("Never allowed", spec.prohibited_actions),
                         ("Needs your approval", spec.approvals), ("Data handling", spec.data_handling)]:
        if items:
            parts.append(f"\n{title}:")
            parts += [_wrap(f"- {i}", "  ") for i in items]
    parts.append("\n" + _wrap("Keep your .env file private. Start with small limits and watch the first runs. "
                              "You are responsible for following the terms of service of every connected service."))
    parts.append("\n" + _wrap("How this agent was checked: its tests and hidden checks were run with the keys "
                              "removed from the environment, in dry-run mode, with every attempt to reach the "
                              "internet recorded in docs/SANDBOX_AUDIT.jsonl (refused, for agents that spend money "
                              "or act irreversibly); three "
                              "different companies' models wrote, reviewed and verified it. That catches the common "
                              "mistakes. It does not make the code incapable of misbehaving: it runs as you, on your "
                              "PC. Read the dry-run log before the first real run."))

    if spec.backtest.get("enabled"):
        parts.append(sec("7. BACKTESTING"))
        parts.append(_wrap(str(spec.backtest.get("description", ""))))
        parts.append(_wrap(f"Run: {spec.backtest_command()}"))
        for k, v in (spec.backtest.get("metrics") or {}).items():
            parts.append(_wrap(f"- Target: {k} {v}", "  "))
        parts.append(_wrap("To re-check this agent against its original results, run from the Triumvirate "
                           f"folder:  python -m triumvirate backtest \"{agent_dir}\"   (it copies the agent to a "
                           "work folder without your .env and runs the checks there under the network guard, "
                           "so nothing real can happen)."))

    parts.append(sec("8. TROUBLESHOOTING"))
    tips = [
        "'python' is not recognized: reinstall Python and tick 'Add python.exe to PATH', then open a new window.",
        "ModuleNotFoundError: activate the environment first (.venv\\Scripts\\activate.bat), then run "
        "pip install -r requirements.txt.",
        "Authentication / 401 errors: a key in .env is missing, mistyped, or expired.",
        "429 / rate limit errors: the service is busy or your plan's limit was reached; wait and retry.",
        "Re-run all checks safely: double-click setup_and_test.bat again (dry-run, keys hidden). Running "
        "pytest yourself in this folder would run the tests with your real .env present; set DRY_RUN=1 first "
        "and use: python -m pytest tests --import-mode=importlib (two test files may share a name).",
        "'import file mismatch' from pytest: run it with --import-mode=importlib, as setup_and_test.bat does.",
    ]
    if spec.failure_handling:
        tips += [f"Built-in failure handling: {x}" for x in spec.failure_handling]
    parts += [_wrap(f"- {t}") for t in tips]

    parts.append(sec("9. IMPROVING THIS AGENT LATER"))
    parts.append(_wrap("Start Triumvirate and attach this folder: python -m triumvirate upgrade "
                       f"\"{agent_dir}\". Triumvirate builds a new version in a separate folder, re-runs all "
                       "the old checks so nothing regresses, and writes a new guide."))
    if cost_line:
        parts.append(sec("10. BUILD COST"))
        parts.append(_wrap(cost_line))
    parts.append("\n" + bar)
    return "\n".join(parts) + "\n"
