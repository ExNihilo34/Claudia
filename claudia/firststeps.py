"""The first steps on an empty computer: what is set up already, in the order a person would do it.
Reads .env's key names only, never a value, and never writes anything."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from . import files


@dataclass(frozen=True)
class Step:
    name: str
    done: bool
    words: str


def _env(home: Path) -> tuple[set[str], str]:
    """(names in .env that have something after '=', CLAUDIA_WRITER's own word if it is set). Never a secret value."""
    env_path = home / ".env"
    if not env_path.is_file():
        return set(), ""
    try:
        text = files.text(env_path)
    except (OSError, ValueError):
        return set(), ""
    names, writer = set(), ""
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.lower().startswith("export "):
            line = line[7:].strip()
        key, _, value = line.partition("=")
        key, value = key.strip().upper(), value.strip().strip("\"'")
        if not value:
            continue
        names.add(key)
        if key == "CLAUDIA_WRITER":
            writer = value.lower()
    return names, writer


def steps(home: Path, *, has_agents: bool, claudia_ready: bool) -> list[Step]:
    """What a fresh computer still needs, in the order a person would do it."""
    home = Path(home)
    names, writer = _env(home)
    settings_ok = (home / "config" / "claudia.toml").is_file()
    oracle = writer == "oracle"
    key_ok = "ORACLE_API_KEY" in names if oracle else "ANTHROPIC_API_KEY" in names
    discord_ok = {"DISCORD_BOT_TOKEN", "OWNER_DISCORD_ID", "CLAUDIA_CHANNEL_ID", "BREAK_ROOM_CHANNEL_ID"} <= names
    return [
        Step("Settings", settings_ok, "config/claudia.toml is here." if settings_ok else "Save anything in Settings and config/claudia.toml is made. Until then she uses the standard limits."),
        Step("A key to think with", key_ok, "An AI key is set in .env." if key_ok else "Add the Anthropic key in Settings, or choose Oracle there and add its key."),
        Step("Discord", discord_ok, "The bot token and the three ids are set." if discord_ok else "Add the bot token, your user id and the two channel ids in Settings. She cannot start without the token."),
        Step("An agent to watch", has_agents, "Found on this computer." if has_agents else "Any folder beside Claudia's with a CURRENT file or health.json shows up here on its own."),
        Step("Claudia herself", claudia_ready, "She is running." if claudia_ready else "Not started yet. Tools, then Start Claudia."),
    ]
