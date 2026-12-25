"""Switch-over to Claudia 3, and the way back (new in 3.0.0). Run by switch_to_v3.bat / rollback_to_v2.bat.

Public copy: this is the original migration helper for a two-folder layout (a Claudia home folder next to
a versioned code folder). Those .bat files are not part of the public copy and a fresh setup does not need
this module; it is kept because the update and status code paths are tested.

Layout after the switch (nothing is deleted, nothing old is edited except one launcher, which is kept as a copy):

    C:\\AI Agent\\Claudia            home: settings, keys (.env), state, logs, proposals + the old v2 code (untouched)
    C:\\AI Agent\\Claudia\\CURRENT    one line naming the code folder, e.g. Claudia_v3.0.0
    C:\\AI Agent\\Claudia_v3.0.0     the code: claudia + the builder (the former Triumvirate)
    C:\\AI Agent\\Triumvirate        retired, left exactly as it is

What the switch does, in order:
1. zips Claudia v2 and Triumvirate into the backups folder (no key files, no .venv);
2. copies the builder's settings, lessons and weekly spend ledger into Claudia's home (never overwriting);
3. adds the builder's keys (OpenAI, Gemini) to Claudia's .env if she does not have them - values are never shown;
4. keeps the old launcher as start_claudia.v2.bat and writes one that follows CURRENT;
5. writes CURRENT, and points the desktop apps at the new app version if it is installed.

Rollback removes CURRENT and puts the old launcher and app pointer back. Standard library only.
"""

from __future__ import annotations

import json
import re
import shutil
import sys
import zipfile
from datetime import datetime
from pathlib import Path

HOME_NAME = "Claudia"
OLD_BUILDER = "Triumvirate"
BUILDER_ENV_KEYS = ("OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY")
BUILDER_ENV_PREFIX = "TRIUMVIRATE_"
NEVER_COPY_ENV = {"TRIUMVIRATE_DIR", "TRIUMVIRATE_SANDBOX"}
_SECRET_NAME_RE = re.compile(r"(^\.env($|\.)|token|secret|\.pem$|\.key$|\.pfx$|\.p12$|\.crt$|cookie|session|"
                             r"\.pickle$|\.pkl$|auth.*\.json$|credential)", re.I)
_SKIP_DIRS = {".venv", "__pycache__", ".git", ".pytest_cache"}

LAUNCHER = r"""@echo off
rem Claudia launcher (v3 layout, written by switch_to_v3). Settings, keys, state and logs stay in THIS folder.
rem The file CURRENT names the code folder beside this one (for example Claudia_v3.0.0).
rem No CURRENT file = the old Claudia 2 code in this folder runs, exactly as before.
rem 4.45.0: Claudia ends with code 75 when she wants to be started again ("Restart Claudia"), and with 3 when she already runs.
setlocal
set "HERE=%~dp0"
set "CLAUDIA_LAUNCHER=2"
:again
cd /d "%HERE%"
if not exist "logs" mkdir "logs"
set "CODE="
if exist CURRENT set /p CODE=<CURRENT
if not defined CODE goto v2
if not exist "%HERE%..\%CODE%\claudia\__main__.py" (
    echo CURRENT names "%CODE%" but that folder was not found. Starting Claudia 2 instead.
    goto v2
)
set "CLAUDIA_HOME=%CD%"
set "PY=%HERE%..\%CODE%\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
cd /d "%HERE%..\%CODE%"
echo Starting Claudia from %CODE% ...
"%PY%" -m claudia bot
goto done
:v2
if exist ".venv\Scripts\python.exe" (set "PY=.venv\Scripts\python.exe") else (set "PY=python")
echo Starting Claudia...
"%PY%" -m claudia bot
:done
set "RC=%ERRORLEVEL%"
if "%RC%"=="75" echo Claudia restarts ... & goto again
if "%RC%"=="3" timeout /t 15 & goto end
if not "%RC%"=="0" echo Claudia stopped with an error (code %RC%). See logs\claudia.log for details.
:end
endlocal & exit /b %RC%
"""


def _version(package_dir: Path) -> str:
    try:
        m = re.search(r'__version__\s*=\s*["\']([^"\']+)', (package_dir / "__init__.py").read_text(encoding="utf-8"))
        return m.group(1) if m else "unknown"
    except OSError:
        return "unknown"


def zip_folder(src: Path, dest: Path) -> int:
    """Zip src to dest without key files, virtual environments or caches. Returns the number of files."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".partial")
    count = 0
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(src.rglob("*")):
            rel = f.relative_to(src)
            if any(part in _SKIP_DIRS for part in rel.parts) or not f.is_file():
                continue
            if any(_SECRET_NAME_RE.search(part) for part in rel.parts):
                continue
            try:
                zf.write(f, rel.as_posix())
                count += 1
            except OSError:
                continue          # a log file that is open right now: skip it rather than fail the backup
    tmp.replace(dest)
    return count


def backup(root: Path, stamp: str) -> list[str]:
    out = []
    home, old = root / HOME_NAME, root / OLD_BUILDER
    if (home / "claudia").is_dir():
        v = _version(home / "claudia")
        dest = root / "backups" / "Claudia" / f"Claudia_v{v}_{stamp}.zip"
        out.append(f"Backup: {dest} ({zip_folder(home, dest)} files)")
    if (old / "triumvirate").is_dir():
        v = _version(old / "triumvirate")
        dest = root / "backups" / "Triumvirate" / f"Triumvirate_v{v}_{stamp}.zip"
        out.append(f"Backup: {dest} ({zip_folder(old, dest)} files)")
    return out


def _env_keys(path: Path) -> dict[str, str]:
    found: dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return found
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        key, _, value = line.partition("=")
        found[key.strip()] = value.strip()
    return found


def merge_builder_keys(old_env: Path, home_env: Path) -> list[str]:
    """Add the builder's keys to Claudia's .env when she has none. Returns the NAMES added (never values)."""
    theirs, mine = _env_keys(old_env), _env_keys(home_env)
    add = [k for k, v in theirs.items()
           if v and (k in BUILDER_ENV_KEYS or (k.startswith(BUILDER_ENV_PREFIX) and k not in NEVER_COPY_ENV))
           and not mine.get(k)]
    if not add:
        return []
    with home_env.open("a", encoding="utf-8", newline="") as fh:
        fh.write("\n# Added by the switch to Claudia 3: the builder's keys and switches (from the old Triumvirate folder).\n")
        for k in add:
            fh.write(f"{k}={theirs[k]}\n")
    return add


def _copy_missing(src: Path, dest: Path) -> bool:
    if not src.is_file() or dest.exists():
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dest)
    return True


def switch(root: Path, code: Path, *, stamp: str | None = None) -> list[str]:
    root, code = Path(root), Path(code)
    home, old = root / HOME_NAME, root / OLD_BUILDER
    stamp = stamp or datetime.now().strftime("%Y-%m-%d_%H%M%S")
    if not (home / "config").is_dir():
        raise SystemExit(f"Claudia's home folder was not found at {home}. Nothing was changed.")
    if not (code / "claudia" / "__main__.py").is_file() or not (code / "triumvirate" / "__init__.py").is_file():
        raise SystemExit(f"{code} is not a complete Claudia 3 code folder. Nothing was changed.")
    if code.parent != root:
        raise SystemExit(f"The code folder must sit beside the Claudia folder, in {root}. Nothing was changed.")
    out = backup(root, stamp)

    if _copy_missing(old / "config" / "triumvirate.toml", home / "config" / "triumvirate.toml"):
        out.append("Builder settings: copied your Triumvirate settings (models, weekly caps) into Claudia's config folder.")
    elif _copy_missing(code / "config" / "triumvirate.toml", home / "config" / "triumvirate.toml"):
        out.append("Builder settings: no old settings found, installed the defaults.")
    else:
        out.append("Builder settings: already in Claudia's config folder, left as they are.")
    copied = 0
    if (old / "memory").is_dir():
        for f in sorted((old / "memory").rglob("*")):
            if f.is_file() and not _SECRET_NAME_RE.search(f.name):
                copied += _copy_missing(f, home / "memory" / f.relative_to(old / "memory"))
    (home / "memory").mkdir(exist_ok=True)
    out.append(f"Builder memory (lessons, weekly spend ledger): {copied} file(s) copied.")

    if (home / ".env").is_file():
        added = merge_builder_keys(old / ".env", home / ".env")
        out.append("Keys: added to Claudia's .env: " + ", ".join(added) if added
                   else "Keys: nothing to add (Claudia's .env already has the builder's keys, or the old folder has none).")
    else:
        out.append("Keys: Claudia has no .env file yet - copy .env.example from the code folder and fill it in.")

    launcher, kept = home / "start_claudia.bat", home / "start_claudia.v2.bat"
    if launcher.is_file() and not kept.exists():
        shutil.copy2(launcher, kept)
    launcher.write_text(LAUNCHER, encoding="utf-8", newline="\r\n")
    out.append("Launcher: start_claudia.bat now follows CURRENT (the old one is kept as start_claudia.v2.bat).")

    record = {"switched_at": stamp, "code": code.name, "apps_before": None}
    apps_current = root / "Apps" / "CURRENT"
    new_app = sorted((p for p in (root / "Apps").glob("FleetApps_v*") if (p / "claudia_app").is_dir()),
                     key=lambda p: tuple(int(x) for x in re.findall(r"\d+", p.name)[:3])) if (root / "Apps").is_dir() else []
    if new_app and apps_current.is_file():
        before = apps_current.read_text(encoding="utf-8").strip()
        if before != new_app[-1].name:
            record["apps_before"] = before
            apps_current.write_text(new_app[-1].name + "\n", encoding="utf-8")
            out.append(f"Apps: the desktop apps now open {new_app[-1].name} (was {before}).")
    (home / "evolve").mkdir(exist_ok=True)
    (home / "evolve" / "switch_v3.json").write_text(json.dumps(record, indent=1), encoding="utf-8")
    version = _version(code / "claudia")
    log_line = (f"- v{version} | {stamp[:10]} | Claudia {version} (switched over from Claudia 2; = 2.0.0 + the builder "
                f"(Triumvirate 1.2.3) inside her, live fleet view, change tracking from every source, emergency stop for "
                f"Zapp and Meowth, control panel in the Claudia app). Code in {code.name}; "
                f"rollback: python -m claudia.install rollback.\n")
    changelog = home / "CHANGELOG.md"
    try:
        existing = changelog.read_text(encoding="utf-8") if changelog.is_file() else ""
        if f"- v{version} |" not in existing and re.match(r"^\d{4}-\d{2}-\d{2}", stamp):
            with changelog.open("a", encoding="utf-8", newline="") as fh:
                fh.write(("" if existing.endswith("\n") or not existing else "\n") + log_line)
    except OSError:
        pass
    (home / "CURRENT").write_text(code.name + "\n", encoding="utf-8")
    out.append(f"CURRENT: Claudia now runs from {code.name}. Start her with start_claudia.bat in {home}.")
    return out


def rollback(root: Path) -> list[str]:
    root = Path(root)
    home = root / HOME_NAME
    out = []
    try:
        record = json.loads((home / "evolve" / "switch_v3.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        record = {}
    if (home / "CURRENT").exists():
        (home / "CURRENT").unlink()
        out.append("CURRENT removed: Claudia 2's own code in the Claudia folder runs again.")
    else:
        out.append("There was no CURRENT file: Claudia 2 was already the one that runs.")
    kept = home / "start_claudia.v2.bat"
    if kept.is_file():
        shutil.copy2(kept, home / "start_claudia.bat")
        out.append("Launcher: the original start_claudia.bat is back.")
    before = record.get("apps_before")
    if before and (root / "Apps" / before).is_dir():
        (root / "Apps" / "CURRENT").write_text(before + "\n", encoding="utf-8")
        out.append(f"Apps: the desktop apps open {before} again.")
    out.append("Left in place (harmless to Claudia 2): config\\triumvirate.toml, the memory folder, any keys added to .env, "
               "and the Claudia_v3 code folder. The old Triumvirate folder was never changed.")
    return out


# One line per Claudia 3 update for the home folder's CHANGELOG.md (3.2.0: was one fixed 3.1.0 sentence).
UPDATE_SUMMARIES = {
    "3.1.0": ("the Claudia app can now do everything the #claudia channel does (request a change, approve, deploy, "
              "roll back, freeze, ask a question), through an inbox the running Claudia reads"),
    "3.2.0": ("Claudia takes her seat in the agents' meeting room (#meeting_room): she talks, advises, plans and "
              "writes proposals for the owner there, with no settings to change and no commands reachable from the "
              "room; her talk counts against her monthly cap and the fleet's daily chat budget; !meeting shows the "
              "room (read-only); CLAUDIA_MEETING_ROOM=0 in .env keeps her out"),
    "3.2.1": ("Smith, the fleet's security agent, takes a seat in the agents' meeting room and Claudia hears him "
              "(shared room file REVISION 3); also everything 3.2.0 brought, if Claudia came from 3.1.0"),
    "3.3.1": ("Claudia reads the agents' schedule (_schedules\\agent_schedule.toml in the fleet folder): an agent that is off "
              "by its schedule is shown grey and calm, a missed window is one red alert, Morpheus may be quiet for "
              "30 minutes; also Smith's seat in the meeting room (shared room file REVISION 3)"),
    "3.3.2": ("the review pass of 2026-12-11: the buttons under a proposal card keep working after a restart (the "
              "note of which message carries which proposal is saved now), a lost heartbeat write is tried again, "
              "and a background job that stops says so in the log"),
    "3.4.0": ("the 7-day measurement only gives a verdict when the evidence is solid (the change's own metric, at least 5 readings each side, a real difference that holds with any one day left out); approval cards warn when a change cannot be measured; the proposal queue and usage file are re-read only when they change"),
    "3.4.1": ("Claudia's meeting-room desk shows what files on the PC already say: what Tank is and what it "
              "installed, since when each agent is on its version, and why a stopped Zapp waits for the owner"),
    "4.0.0": ("Claudia has a native window of her own (claudia_app.bat) for the fleet, proposals, the builder, history, "
              "spending, logs, tools and settings; the builder no longer opens in a browser; run setup_and_test.bat once, "
              "because the window needs one more package (PySide6-Essentials)"),
    "4.1.0": "before you switch a new version on you can see every file and setting it changes, with anything risky on top",
    "4.2.0": "the Fleet page says what changed since you last looked, and Windows tells you when something new needs you",
    "4.3.0": "answers send the model about a third of what they did, and the Ask Claudia page shows what each one cost",
    "4.4.0": "Claudia warns early when a new version clearly makes things worse, and results come with a before and after chart",
    "4.5.0": "the Builder page has a Workshop for agents that are still being made, with the steps each one still needs",
    "4.6.0": "a rejection can be undone for a few seconds, and a damaged record no longer empties a page",
    "4.7.0": "keys kept in settings files are recognised in every common form and stay on this computer",
    "4.8.0": "Oracle, your own free AI server, can write her answers if you choose it in Settings",
    "4.9.0": "proposals show how similar ideas went before, and can be sorted with the best first",
    "4.10.0": "a result is no longer spoiled by an outage of someone else",
    "4.11.0": "a 7-day picture of when each agent ran, rested or went down",
    "4.12.0": "what the builds cost per step and per finished version",
    "4.13.0": "what came before every outage, and a ready-written request to fix it",
    "4.14.0": "the first days of a new version are watched, with the way back beside the reason",
    "4.15.0": "the problems that keep coming back, counted from the logs",
    "4.16.0": "she keeps working when Discord cannot be reached",
    "4.17.0": "the week on one page, in the window and as !week",
    "4.18.0": "after a fix goes live, its problem is counted again",
    "4.19.0": "a restart during a build leaves nothing hanging",
    "4.20.0": "quiet hours; six settings that had no effect now work",
    "4.21.0": "backups are read back before a switch and once a day; back up now",
    "4.22.0": "a help file about an agent, without keys, to give to Claude",
    "4.23.0": "agents on another computer are shown as such and never started here",
    "4.24.0": "damaged files are named and handled safely, and damaged settings can be put back from the Settings page",
    "4.25.0": "History opens on today, hour by hour, with what comes next",
    "4.26.0": "two high contrast looks that follow the setting of Windows",
    "4.27.0": "after an emergency stop Claudia checks that the agent really stopped",
    "4.28.0": "a log is read once, and its last day is a bar that leads to the lines with trouble",
    "4.29.0": "a brand new home now gets a checklist of what is ready and what to do next",
    "4.30.0": "hovering a step of a build now explains what it is for",
    "4.31.0": "the window now opens in about a third of the time it used to",
    "4.32.0": "Settings can now be searched, so you do not have to read the whole page to find one thing",
    "4.33.0": "after an update, the window tells you what changed, in plain words",
    "4.34.0": "you can now ask Claudia what is new about her from Discord, with !whatsnew",
    "4.35.0": "hearing what a build step is for now also works from the keyboard",
    "4.36.0": "every chart in the window can now also be explored with the keyboard",
    "4.37.0": "today's hour-by-hour picture can now also be explored with the keyboard",
    "4.38.0": "Up arrow in Ask Claudia now brings back your last message",
    "4.39.0": "Ctrl+J now takes you straight to the next thing that needs you, from any page",
    "4.40.0": "you can now drag a folder straight onto a conversation with the builder to attach it",
    "4.41.0": "dropping several folders on the builder attaches them all after asking you once, and the first steps are easier to read",
    "4.42.0": "what is new since your old version is announced and listed, one line per version, with details a click away",
    "4.43.0": "an emergency stop is only called done when that was really seen, and tells you to look yourself when it cannot tell",
    "4.44.0": "a request from the window can no longer run twice, or be called undelivered while it runs",
    "4.45.0": "only one Claudia runs at a time, she can restart herself, and a restart is followed until the agent is really back",
    "4.46.0": "an iPhone pane in Settings: the Claudia app on the iPhone can see the agents, talk to her, decide and stop Zapp and Meowth, only over Tailscale and off until it is switched on",
    "4.47.0": "the iPhone line never uses a port of another program, and the window helps when the phone cannot get through",
    "4.48.0": "the conversation reads in plain words, and a broken number in an agent file spoils nothing",
    "4.49.0": "made for a wide screen: all settings in view at once, a proposal beside its history",
    "4.50.0": "a welcome with what is worth seeing first, and every setting one Ctrl+K away",
    "4.51.0": "a Builder that asks what you want and shows what is still lying there",
    "4.52.0": "answers with their next step under them, and a search through the whole conversation",
    "4.53.0": "a button that tells what on this computer is ready for her and what is not",
    "4.54.0": "a Later button for what can wait, back at once when it gets worse",
    "4.55.0": "the newest lines of the log on a wide screen, and a conversation in a readable column",
    "4.56.0": "a Disk tab that shows what each agent takes and which old versions do not run any more",
    "4.57.0": "your own note about each agent, which goes along with every answer, score and build",
    "4.58.0": "a small window with every agent at a glance, always on top, as a list or a strip",
    "4.59.0": "nothing is cut off in a small window or with large words",
    "4.60.0": "Ctrl+K finds what happened: any version, idea, message or note, by a word of it",
    "4.61.0": "before you approve, how long a build usually takes and what it usually costs; one that does not fit into the week waits for room",
    "4.62.0": "whether the emergency stop would work stands beside the red button, before you need it",
    "4.63.0": "the last 30 days of every agent, day by day, in History and as !month",
    "4.64.0": "a question can be asked in the small window, and the answer stands right under it",
    "4.65.0": "a habit of an agent, such as going down at the same hour, is told by itself with where to look",
    "4.66.0": "Spending shows what the second model found in each build, and whether that step was worth its money",
    "4.67.0": "one click packs every agent whose running version has no good backup",
    "4.68.0": "Settings say what each changed value was, with one click back to it",
    "4.69.0": "a help file about Claudia herself, and the window says when it trips over something",
    "4.70.0": "each build shows step by step what it cost and how long it took",
    "4.71.0": "the week in one message by itself, when you choose a time",
    "4.72.0": "Settings say what all money limits allow together in one month",
    "4.73.0": "a tour that walks through the new things one by one",
    "4.74.0": "older settings with their differences, put back in two clicks",
    "4.75.0": "the last 30 days on each agent's own page",
    "4.76.0": "Settings says which saved values do not hold until Claudia was restarted",
    "4.76.1": "the final review: settings can be saved on Windows, no notice pops up by itself, and smaller faults are gone",
}


def _newest_app(root: Path) -> Path | None:
    apps = root / "Apps"
    if not apps.is_dir():
        return None
    found = sorted((p for p in apps.glob("FleetApps_v*") if (p / "claudia_app").is_dir()),
                   key=lambda p: tuple(int(x) for x in re.findall(r"\d+", p.name)[:3]))
    return found[-1] if found else None


def update(root: Path, code: Path, *, stamp: str | None = None) -> list[str]:
    """Move an already-switched Claudia 3 to a newer Claudia 3 code folder (new in 3.1.0).

    Only two small text files change: Claudia\\CURRENT and Apps\\CURRENT. The code folder that was running
    is zipped into the backups folder first and is left on disk, so undo_update puts things back in seconds.
    """
    root, code = Path(root), Path(code)
    home = root / HOME_NAME
    stamp = stamp or datetime.now().strftime("%Y-%m-%d_%H%M%S")
    current = home / "CURRENT"
    if not (home / "config").is_dir() or not current.is_file():
        raise SystemExit(f"Claudia 3 is not the running version in {home}. Nothing was changed.")
    if not (code / "claudia" / "__main__.py").is_file() or not (code / "triumvirate" / "__init__.py").is_file():
        raise SystemExit(f"{code} is not a complete Claudia 3 code folder. Nothing was changed.")
    if code.parent != root:
        raise SystemExit(f"The code folder must sit beside the Claudia folder, in {root}. Nothing was changed.")
    before = current.read_text(encoding="utf-8").strip()
    version = _version(code / "claudia")
    out: list[str] = []
    if before == code.name:
        out.append(f"Claudia already runs from {code.name}.")
    else:
        old_code = root / before
        if (old_code / "claudia").is_dir():
            dest = root / "backups" / "Claudia" / f"{before}_{stamp}.zip"
            out.append(f"Backup: {dest} ({zip_folder(old_code, dest)} files). The folder {before} also stays where it is.")
    record = {"updated_at": stamp, "code": code.name, "code_before": before, "apps_before": None}
    apps_current = root / "Apps" / "CURRENT"
    new_app = _newest_app(root)
    if new_app is not None and apps_current.is_file():
        app_before = apps_current.read_text(encoding="utf-8").strip()
        if app_before != new_app.name:
            record["apps_before"] = app_before
            apps_current.write_text(new_app.name + "\n", encoding="utf-8")
            out.append(f"Apps: the desktop apps now open {new_app.name} (was {app_before}).")
    if before != code.name or record["apps_before"]:
        (home / "evolve").mkdir(exist_ok=True)
        history = home / "evolve" / "update_history.json"
        try:
            rows = json.loads(history.read_text(encoding="utf-8"))
            rows = rows if isinstance(rows, list) else []
        except (OSError, ValueError):
            rows = []
        rows.append(record)
        history.write_text(json.dumps(rows, indent=1), encoding="utf-8")
    if before != code.name:
        changelog = home / "CHANGELOG.md"
        what = UPDATE_SUMMARIES.get(version, "see CHANGELOG.md in the code folder")
        line = f"- v{version} | {stamp[:10]} | Claudia {version}: {what}. Code in {code.name}; was {before}; undo: undo_update.bat.\n"
        try:
            existing = changelog.read_text(encoding="utf-8") if changelog.is_file() else ""
            if f"- v{version} |" not in existing:
                with changelog.open("a", encoding="utf-8", newline="") as fh:
                    fh.write(("" if existing.endswith("\n") or not existing else "\n") + line)
        except OSError:
            pass
        current.write_text(code.name + "\n", encoding="utf-8")
        out.append(f"CURRENT: Claudia now runs from {code.name} (was {before}).")
    return out


def undo_update(root: Path) -> list[str]:
    """Put back the code folder and app version that ran before the last update."""
    root = Path(root)
    home = root / HOME_NAME
    history = home / "evolve" / "update_history.json"
    try:
        rows = json.loads(history.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rows = []
    if not isinstance(rows, list) or not rows:
        return ["There is no update on record to undo. Nothing was changed."]
    record = rows[-1]
    out = []
    before = str(record.get("code_before") or "")
    if before and (root / before / "claudia").is_dir():
        (home / "CURRENT").write_text(before + "\n", encoding="utf-8")
        out.append(f"CURRENT: Claudia runs from {before} again.")
    else:
        return [f"The earlier code folder ({before or 'unknown'}) is not there any more. Nothing was changed."]
    apps_before = record.get("apps_before")
    if apps_before and (root / "Apps" / apps_before).is_dir():
        (root / "Apps" / "CURRENT").write_text(apps_before + "\n", encoding="utf-8")
        out.append(f"Apps: the desktop apps open {apps_before} again.")
    history.write_text(json.dumps(rows[:-1], indent=1), encoding="utf-8")
    out.append("Nothing was deleted: the newer folders stay on disk and can be switched to again.")
    return out


def status(root: Path) -> list[str]:
    home = Path(root) / HOME_NAME
    cur = (home / "CURRENT").read_text(encoding="utf-8").strip() if (home / "CURRENT").is_file() else ""
    return [f"Claudia runs from: {cur or 'her own folder (Claudia 2)'}",
            f"Builder settings in home: {'yes' if (home / 'config' / 'triumvirate.toml').is_file() else 'no'}",
            f"Old launcher kept: {'yes' if (home / 'start_claudia.v2.bat').is_file() else 'no'}"]


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    code = Path(__file__).resolve().parent.parent
    root = code.parent
    what = argv[0] if argv else "status"
    if what == "switch":
        cur = root / HOME_NAME / "CURRENT"
        already_v3 = cur.is_file() and cur.read_text(encoding="utf-8").strip().startswith("Claudia_v3")
        lines = update(root, code) if already_v3 else switch(root, code)
    elif what == "update":
        lines = update(root, code)
    elif what == "undo-update":
        lines = undo_update(root)
    elif what == "rollback":
        lines = rollback(root)
    elif what == "backup":
        lines = backup(root, datetime.now().strftime("%Y-%m-%d_%H%M%S"))
    else:
        lines = status(root)
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
