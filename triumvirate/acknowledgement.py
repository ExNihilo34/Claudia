"""The one-time notice before the first paid build (advisory council, Round 2, question G6).

The owner seat asked for five plain-language points shown once on screen, before the first paid
call of the first paid build, as a prompt that needs a typed "yes"; the acceptance is recorded under
memory/ with the date so it is not asked every build. The first time an agent that spends money or
takes irreversible actions (tier 2) is built, one reminder line is shown again. Simulated (mock)
runs never show it: nothing is charged and nothing runs outside the sandbox.

Sentences that become false when a fix lands must be removed, not left (owner seat): the text below
already assumes run folders outside the Triumvirate folder, the placeholder .env, and the
process-tree timeout, all of which ship in version 1.1.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path

ACK_VERSION = 1
ACK_FILE = "acknowledgement.json"


def acknowledgement_text(*, run_cap: float, weekly_total: float) -> str:
    return "\n".join([
        "Before your first paid build, five things you should know.",
        "",
        "1. COST. The estimate on the next screen has been checked against 0 real builds. It is",
        "   probably low for the Claude parts. The numbers that actually stop a build are the run",
        f"   cap (${run_cap:,.2f} unless you change it) and the weekly caps (${weekly_total:,.2f} in total).",
        "   You will see \"estimated vs actual\" when the build finishes.",
        "2. YOUR KEYS AND YOUR PC. Code written by the AI runs on this PC as you while it is being",
        "   tested. Your API keys are removed from its environment, but it can read files outside",
        "   Triumvirate's run folder and use your internet connection. Triumvirate blocks the common",
        "   accidents and three companies' models check each other; nothing stops code that is",
        "   written to misbehave. Keep any trading agent's passwords outside the folder tree your",
        "   agents live in. A second Windows user account for Triumvirate is the only real wall",
        "   Windows offers; it is optional.",
        "3. PACKAGES. The AI chooses Python packages and installs them from the public internet into",
        "   a folder for each agent.",
        "4. WHEN A BUILD STOPS FOR QUALITY REASONS (findings remain, tests still fail), the screen",
        "   will give you evidence you cannot judge alone. Paste ESCALATION.md to your AI assistant.",
        "   Money, key and limit stops you can fix yourself; the screen names the file and line.",
        "5. WINDOWS. Your PC is not the one Triumvirate was tested on. Run demo_offline.bat",
        "   first (free). Progress is saved after every stage, so closing the window is safe.",
    ])


TIER2_REMINDER = ("Reminder: this agent can spend money or take actions that cannot be undone. Its tests run "
                  "with the network blocked, it starts in dry-run mode with small limits, and nothing stops "
                  "code written to misbehave; keep real credentials outside the folder tree until you have "
                  "watched it run.")


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def is_acknowledged(memory_dir: Path) -> bool:
    f = Path(memory_dir) / ACK_FILE
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        return int(data.get("version", 0)) >= ACK_VERSION and bool(data.get("accepted_at"))
    except (OSError, ValueError, TypeError):
        return False


def record_acknowledgement(memory_dir: Path, text: str) -> None:
    Path(memory_dir).mkdir(parents=True, exist_ok=True)
    (Path(memory_dir) / ACK_FILE).write_text(json.dumps({
        "version": ACK_VERSION, "accepted_at": datetime.now().isoformat(timespec="seconds"),
        "text_sha256_16": _digest(text)}, indent=2), encoding="utf-8")


def require_acknowledgement(memory_dir: Path, ui, *, mock: bool, tier: int, run_cap: float,
                            weekly_total: float, interactive: bool = True) -> bool:
    """Show the notice once (real builds only) and require a typed "yes". Returns False to stop.
    `interactive=False` (the --yes flag) cannot accept on the owner's behalf: it refuses until the
    owner has accepted once in person."""
    if mock:
        return True
    if is_acknowledged(memory_dir):
        if tier >= 2:
            ui.say("\n" + TIER2_REMINDER)
        return True
    if not interactive:
        ui.say("\nBefore the first paid build Triumvirate shows a one-time notice that needs a typed \"yes\". "
               "Run one build without --yes (for example run_pilot.bat), accept it there, and try again.")
        return False
    text = acknowledgement_text(run_cap=run_cap, weekly_total=weekly_total)
    ui.say("\n" + text + "\n")
    answer = ui.ask("Type yes to continue, or anything else to stop: ").strip().lower()
    if answer != "yes":
        ui.say("Stopped. Nothing was built and nothing was charged.")
        return False
    record_acknowledgement(memory_dir, text)
    if tier >= 2:
        ui.say("\n" + TIER2_REMINDER)
    return True
