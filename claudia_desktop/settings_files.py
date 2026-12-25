"""Claudia's settings as a form: what can be changed, checked before it is written, with a zipped copy kept first.

Only the lines that change are rewritten, so comments and anything unknown stay as they are. A candidate is loaded
with Claudia's own loader in a throwaway folder before the real files are touched: a value she would refuse to start
with is refused here, in words. Keys and tokens are never read back out: the form only knows "set" or "not set".
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import tomllib
import zipfile
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from claudia import files, inuse, week
from claudia.settings_edit import _replace_in_section


class SettingsError(ValueError):
    """Nothing was saved. The message says why, in plain words."""


@dataclass(frozen=True)
class Field:
    where: str                 # "limits.job_cap_usd" in claudia.toml, or "env:NAME" in .env
    label: str
    help: str
    kind: str = "text"         # text | int | float | bool | choice | secret | id
    low: float = 0
    high: float = 0
    default: Any = ""
    unit: str = ""
    choices: tuple[tuple[str, str], ...] = ()

    @property
    def env(self) -> str:
        return self.where[4:] if self.where.startswith("env:") else ""


MODELS = (("anthropic_only", "Claude models only"), ("tri_provider", "Claude, OpenAI and Gemini"))
HOURS = tuple((str(h), f"{h % 12 or 12} {'AM' if h < 12 else 'PM'}") for h in range(24))
GROUPS: list[tuple[str, str, list[Field]]] = [
    ("Money limits", "The most Claudia may spend. Zero means nothing is allowed.", [
        Field("limits.job_cap_usd", "One build", "The most a single build may cost.", "float", 0, 1000, 8.0, "$"),
        Field("limits.weekly_evolve_budget_usd", "All builds in a week", "Builds started through Claudia, together, over 7 days.", "float", 0, 10000, 15.0, "$"),
        Field("limits.monthly_model_cap_usd", "Claudia's own answers in a month", "Chat, reading the break room and scoring ideas.", "float", 0.01, 1000, 10.0, "$"),
        Field("evolve.monthly_topup_allowance_usd", "Extra budget in a month", "What you may add in total to builds that stopped.", "float", 0, 10000, 10.0, "$"),
        Field("limits.evolves_per_agent_per_week", "Builds per agent in a week", "The code allows 2 at most.", "int", 0, 2, 2),
    ]),
    ("How Claudia works", "", [
        Field("evolve.provider_mode", "Models that build", "Used unless you choose otherwise on a proposal.", "choice", default="anthropic_only", choices=MODELS),
        Field("evolve.auto_approve_tier0", "Build cosmetic changes without asking", "Tier 0 only. Everything else always waits for you.", "bool", default=False),
        Field("model.name", "Claude model for answers", "A model name from Anthropic. CLAUDIA_MODEL in the .env file wins over this.", "text", default="claude-haiku-4-5"),
        Field("model.max_tokens", "Longest answer", "In tokens; 1,000 tokens is about 750 words.", "int", 16, 8192, 1024),
        Field("schedule.scribe_hour", "Hour to read the break room", "0 to 23, this PC's time.", "int", 0, 23, 6),
        Field("schedule.reminder_hours", "Hours between reminders", "For proposals still waiting for you.", "float", 1, 168, 24.0),
        Field("schedule.week_message", "The week in one message", "What History, \"The week\" shows, sent to #claudia by itself.", "choice", default="", choices=(("", "Never"), *((k, f"Every {v}") for k, v in week.TIMES.items()))),
        Field("schedule.measure_days", "Days before a change is measured", "Before and after are the same length.", "int", 1, 90, 7),
        Field("schedule.certification_hours", "Hours to wait for the other agents", "Then the proposal expires.", "float", 1, 720, 48.0),
        Field("deploy.heartbeat_timeout_s", "Seconds to wait after switching on", "No sign of life by then: Claudia goes back to the old version.", "float", 10, 900, 900.0),
        Field("deploy.backups_keep", "Backups kept per agent", "The oldest is removed when a newer one is made.", "int", 1, 100, 10),
    ]),
    ("Quiet hours", "At night Claudia collects her news for one message in the morning. An agent with real money going down, or a switch that went wrong, is said at once. "
     "If you write to her, she answers. This window always shows everything.", [
        Field("schedule.quiet_from", "Quiet from", "", "choice", default="", choices=(("", "Never quiet"), *HOURS)),
        Field("schedule.quiet_to", "Until", "Then the message comes.", "choice", default="7", choices=HOURS),
    ]),
    ("Who writes Claudia's words", "Her answers, reading the break room, scoring ideas and the meeting room. The builder keeps its own models.", [
        Field("env:CLAUDIA_WRITER", "Written by", "Oracle is your own AI server: free, and private. If it does not answer, Claudia says so. She never uses a paid model instead.", "choice",
              default="claude", choices=(("claude", "Claude (paid)"), ("oracle", "Oracle (free)"))),
        Field("env:ORACLE_URL", "Oracle's address", "For example https://my-mac.my-tailnet.ts.net/v1. Blank means this computer.", "url"),
        Field("env:ORACLE_API_KEY", "Oracle key", "One of Claudia's own, made in Oracle.", "secret"),
    ]),
    ("Discord", "Who may command Claudia, and where she talks.", [
        Field("env:OWNER_DISCORD_ID", "Your Discord user id", "The only person whose commands count.", "id"),
        Field("env:CLAUDIA_CHANNEL_ID", "#claudia channel id", "Where you talk to her.", "id"),
        Field("env:BREAK_ROOM_CHANNEL_ID", "#break-room channel id", "Where the agents chat.", "id"),
        Field("env:CLAUDIA_MEETING_ROOM", "Take part in the agents' meeting room", "", "bool", default=True),
    ]),
    ("Keys", "Shown only as set or not set. Replacing one never shows the old one.", [
        Field("env:DISCORD_BOT_TOKEN", "Discord bot token", "Claudia cannot start without it. This window works either way.", "secret"),
        Field("env:ANTHROPIC_API_KEY", "Anthropic key", "Claudia's own answers, and Claude builds.", "secret"),
        Field("env:OPENAI_API_KEY", "OpenAI key", "Only for builds with all three companies' models.", "secret"),
        Field("env:GEMINI_API_KEY", "Gemini key", "Only for builds with all three companies' models.", "secret"),
    ]),
    ("Safety", "", [
        Field("env:DRY_RUN", "Rehearsal", "On: Claudia writes down what she would do and does nothing. Emergency stops in this window always work.", "bool", default=False),
    ]),
]
FIELDS = {f.where: f for _, _, fields in GROUPS for f in fields}
MONEY = tuple(w for w, f in FIELDS.items() if f.unit == "$")
_TRUE = {"1", "true", "yes", "on"}
_ENV_LINE = re.compile(r"^\s*(?:export\s+)?([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*?)\s*$")


def _read(path: Path) -> str:
    try:
        return files.text(path)                 # with the file's own line endings
    except FileNotFoundError:
        return ""
    except (OSError, UnicodeDecodeError) as exc:
        raise SettingsError(f"{path.name} is damaged: it is not text any more." if isinstance(exc, ValueError) else
                            f"Could not read {path.name} ({exc.__class__.__name__}).") from exc


def _env_values(text: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in text.splitlines():
        m = _ENV_LINE.match(line)
        if m:
            v = m.group(2)
            if len(v) >= 2 and v[0] == v[-1] and v[0] in "\"'":
                v = v[1:-1]
            out.setdefault(m.group(1), v)              # Claudia keeps the first one she meets
    return out


@dataclass(frozen=True)
class Kept:
    """A saved copy of claudia.toml that works."""
    path: Path
    when: datetime
    toml: str
    before: tuple[str, ...]              # what was changed right after this copy was made
    money: dict[str, Any]                # the money limits in it, by the words the page uses


@dataclass(frozen=True)
class Older:
    """The settings as they were before one of the changes made in this window."""
    path: Path
    when: datetime
    values: dict[str, Any]               # every field but the keys, which are never copied


def _dig(data: dict, where: str) -> Any:
    section, _, name = where.partition(".")
    part = data.get(section)
    return part.get(name) if isinstance(part, dict) else None


class SettingsFiles:
    def __init__(self, home: Path, backups: Path):
        self.home = Path(home)
        self.toml = self.home / "config" / "claudia.toml"
        self.env = self.home / ".env"
        self.backups = Path(backups) / "Claudia" / "settings"

    # ------------------------------------------------------------------ reading
    def values(self) -> dict[str, Any]:
        """Every field's value. A secret is only ever True (set) or False."""
        try:
            text = _read(self.toml)
            if not text.strip() and self.toml.exists():
                raise SettingsError("claudia.toml is empty. That happens when the PC loses power while a file is being written.")
            data = tomllib.loads(text)
        except tomllib.TOMLDecodeError as exc:
            raise SettingsError(f"claudia.toml has a mistake in it: {exc}. Open the file to correct it.") from exc
        return self._values(data, _env_values(_read(self.env)))

    @staticmethod
    def _values(data: dict, env: dict[str, str]) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for where, f in FIELDS.items():
            if f.env:
                raw = env.get(f.env, "")
                out[where] = bool(raw) if f.kind == "secret" else (raw.lower() in _TRUE if raw else f.default) if f.kind == "bool" else raw or f.default
            else:
                section, _, name = where.partition(".")
                holder = data.get(section) if isinstance(data.get(section), dict) else {}
                value = holder.get(name, f.default)
                if where == "evolve.monthly_topup_allowance_usd" and "monthly_topup_allowance" in holder:
                    value = min(holder.get(name, 10000.0), holder["monthly_topup_allowance"])      # the one in force
                out[where] = str(value) if f.kind == "choice" else value
        return out

    def not_yet(self) -> tuple[list[tuple[str, Any, Any]], bool] | None:
        """What the running Claudia does not use yet, because she reads her settings when she starts: (field, what she uses, what
        the file says), and whether .env was changed since. None when it is not known what she started with."""
        used = inuse.read(self.home)
        if used is None:
            return None
        now = self.values()
        old = self._values(used.toml, {})
        return ([(w, old[w], now[w]) for w, f in FIELDS.items() if not f.env and w not in inuse.AT_ONCE and old[w] != now[w]],
                inuse.env_changed(self.home, used))

    def older(self, most: int = 20) -> list[Older]:
        """The copies made before each change, newest first; one that cannot be read or is the same as the one after it is left out."""
        try:
            found = sorted(self.backups.glob("claudia_settings_*.zip"), key=lambda p: (p.stat().st_mtime, p.name), reverse=True)[:4 * most]
        except OSError:
            return []
        out: list[Older] = []
        for path in found:
            try:
                with zipfile.ZipFile(path) as z:
                    data = tomllib.loads(files.decode(z.read("claudia.toml")))
                    env = _env_values(files.decode(z.read("env_without_keys.txt")))
                values = {w: v for w, v in self._values(data, env).items() if FIELDS[w].kind != "secret" and not self.check(w, v)}
                when = datetime.fromtimestamp(path.stat().st_mtime)
            except (OSError, KeyError, ValueError, TypeError, zipfile.BadZipFile):
                continue
            if data and (not out or out[-1].values != values):
                out.append(Older(path, when, values))
        return out[:most]

    def oracle(self) -> Any:
        """Oracle as it is saved now, to try it from this window. The key goes to Oracle and nowhere else."""
        from claudia.oracle import DEFAULT_URL, OracleAdapter
        env = _env_values(_read(self.env))
        return OracleAdapter(env.get("ORACLE_URL") or DEFAULT_URL, api_key=env.get("ORACLE_API_KEY") or " ", timeout=60, retry_wait=1, blocked=False)

    # ------------------------------------------------------------------ checking
    @staticmethod
    def check(where: str, value: Any) -> str:
        """'' or what is wrong with it."""
        f = FIELDS[where]
        if f.kind in ("int", "float"):
            try:
                n = float(value)
            except (TypeError, ValueError):
                return f"{f.label}: write a number."
            if n != n or not f.low <= n <= f.high:
                return f"{f.label}: choose from {f.low:g} to {f.high:g}."
            if f.kind == "int" and n != int(n):
                return f"{f.label}: write a whole number."
        elif f.kind == "id" and str(value).strip() and not re.fullmatch(r"\d{15,21}", str(value).strip()):
            return f"{f.label}: a Discord id is 15 to 21 digits."
        elif f.kind == "choice" and value not in dict(f.choices):
            return f"{f.label}: choose one from the list."
        elif f.kind == "url" and str(value).strip():
            from claudia.oracle import address_problem
            return address_problem(str(value))
        elif f.kind == "text" and (not str(value).strip() or not re.fullmatch(r"[\w.:/@-]{1,120}", str(value).strip())):
            return f"{f.label}: write a name without spaces."
        elif f.kind == "secret" and (not str(value).strip() or re.search(r"[\s\"'#]", str(value).strip())):
            return f"{f.label}: paste the whole key, with no spaces or quotes."
        return ""

    # ------------------------------------------------------------------ writing
    def _candidate(self, changes: dict[str, Any]) -> tuple[str, str]:
        toml, env = _read(self.toml), _read(self.env)
        for where, value in changes.items():
            f = FIELDS[where]
            if f.env:
                text = ("1" if value else "0") if f.kind == "bool" else str(value).strip()
                env = _set_env(env, f.env, text)
            else:
                section, _, name = where.partition(".")
                value = int(float(value)) if f.kind == "int" else float(value) if f.kind == "float" else bool(value) if f.kind == "bool" else str(value).strip()
                literal = ("true" if value else "false") if isinstance(value, bool) else json.dumps(value)
                toml = _replace_in_section(toml, section, name, literal)
                if where == "evolve.monthly_topup_allowance_usd" and re.search(r"(?m)^\s*monthly_topup_allowance\s*=", toml):
                    toml = _replace_in_section(toml, section, "monthly_topup_allowance", literal)
        return toml, env

    def save(self, changes: dict[str, Any], now: datetime | None = None) -> Path | None:
        """Write the changes. Returns the backup made first (None when there was nothing to back up)."""
        wrong = [w for w in (self.check(k, v) for k, v in changes.items()) if w]
        if wrong:
            raise SettingsError("\n".join(wrong))
        old_toml, old_env = _read(self.toml), _read(self.env)
        toml, env = self._candidate(changes)
        after = _env_values(env)
        if after.get("CLAUDIA_WRITER") == "oracle" and not after.get("ORACLE_API_KEY"):
            raise SettingsError("Oracle needs a key before it can write for Claudia. Add the key, then save both together. Nothing was saved.")
        self._try(toml)
        backup = self._backup(old_toml, old_env, changes, now or datetime.now())
        try:
            if toml != old_toml:
                _write(self.toml, toml)
            if env != old_env:
                _write(self.env, env)
        except OSError as exc:
            for path, text in ((self.toml, old_toml), (self.env, old_env)):
                try:
                    if _read(path) != text:
                        _write(path, text)
                except (OSError, SettingsError):
                    pass
            raise SettingsError(f"Could not save ({exc.__class__.__name__}). The settings are as they were.") from exc
        return backup

    @staticmethod
    def _try(toml: str) -> None:
        from claudia.config import ConfigError, load_settings
        with tempfile.TemporaryDirectory(prefix="claudia_settings_") as d:
            (Path(d) / "config").mkdir()
            (Path(d) / "config" / "claudia.toml").write_text(toml, encoding="utf-8", newline="")      # as it is: Windows would double each \r
            try:
                load_settings(Path(d))
            except (ConfigError, tomllib.TOMLDecodeError) as exc:
                raise SettingsError(f"Claudia could not start with that: {exc} Nothing was saved.") from exc

    # ------------------------------------------------------------------ putting back
    def last_good(self) -> Kept | None:
        """The newest saved copy of claudia.toml that she could start with. Only looked for when the file itself is damaged."""
        try:
            found = sorted(self.backups.glob("claudia_settings_*.zip"), key=lambda p: p.stat().st_mtime, reverse=True)[:40]
        except OSError:
            return None
        for path in found:
            try:
                with zipfile.ZipFile(path) as z:
                    toml = files.decode(z.read("claudia.toml"))
                    before = files.decode(z.read("changed.txt")).split("\n") if "changed.txt" in z.namelist() else []
                data = tomllib.loads(toml)
                if not data:
                    continue
                self._try(toml)
                when = datetime.fromtimestamp(path.stat().st_mtime)
            except (OSError, KeyError, ValueError, SettingsError, zipfile.BadZipFile):
                continue
            return Kept(path, when, toml, tuple(b for b in before if b.strip()),
                        {f.label: _dig(data, w) for w, f in FIELDS.items() if w in MONEY and _dig(data, w) is not None})
        return None

    def put_back(self, kept: Kept) -> Path | None:
        """Use a saved copy again. What is there now is kept beside it, whatever state it is in. Returns where."""
        aside = None
        try:
            if self.toml.exists():
                n = 0
                while aside is None or aside.exists():
                    n += 1
                    aside = self.toml.with_name(f"{self.toml.name}.damaged-{datetime.now():%Y-%m-%d_%H%M%S}" + (f"_{n}" if n > 1 else ""))
                aside.write_bytes(self.toml.read_bytes())
            _write(self.toml, kept.toml)
        except OSError as exc:
            raise SettingsError(f"Could not put the settings back ({exc.__class__.__name__}). The file is as it was.") from exc
        return aside

    def _backup(self, toml: str, env: str, changes: dict[str, Any], now: datetime) -> Path | None:
        if not toml and not env:
            return None
        env_values = _env_values(env)
        plain = "\n".join(f"{f.env}={env_values.get(f.env, '')}" for f in FIELDS.values() if f.env and f.kind != "secret")
        try:
            self.backups.mkdir(parents=True, exist_ok=True)
            n, path = 1, self.backups / f"claudia_settings_{now:%Y-%m-%d_%H%M%S}.zip"
            while path.exists():
                n, path = n + 1, self.backups / f"claudia_settings_{now:%Y-%m-%d_%H%M%S}_{n}.zip"
            with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as z:
                z.writestr("claudia.toml", toml)
                z.writestr("env_without_keys.txt", plain + "\n")
                z.writestr("changed.txt", "\n".join(FIELDS[k].label for k in changes) + "\n")
            with zipfile.ZipFile(path) as z:
                if z.testzip() is not None or z.read("claudia.toml").decode("utf-8") != toml:
                    raise OSError("the backup does not read back")
        except (OSError, zipfile.BadZipFile) as exc:
            raise SettingsError(f"Could not make the backup first ({exc}). Nothing was saved.") from exc
        return path


def _set_env(text: str, name: str, value: str) -> str:
    nl = "\r\n" if "\r\n" in text else "\n"
    out, done = [], False
    for line in text.splitlines():
        m = _ENV_LINE.match(line)
        if m and m.group(1) == name:
            if not done:
                out.append(f"{name}={value}")
                done = True
            continue
        out.append(line)
    if not done:
        out.append(f"{name}={value}")
    return nl.join(out) + nl


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)
    if path.exists():
        try:
            os.chmod(tmp, path.stat().st_mode & 0o777)
        except OSError:
            pass
    files.swap(tmp, path)
