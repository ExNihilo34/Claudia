"""Hotfix 11 (2026-11-12): agents Claudia starts no longer inherit the values of her own .env.

Key 2.0.1 logged in to Discord as Claudia after its deploy: Popen passed Claudia's environment on, and Key's
.env loader does not override a variable that is already set, so her DISCORD_BOT_TOKEN won over Key's own.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from claudia import config
from claudia.process import ProcessControl


@pytest.fixture
def clean_record(monkeypatch):
    """A fresh record of what Claudia's .env added, and no test sandbox (it skips reading the .env)."""
    monkeypatch.setattr(config, "_FROM_ENV_FILE", set())
    monkeypatch.delenv("TRIUMVIRATE_SANDBOX", raising=False)
    for name in ("DISCORD_BOT_TOKEN", "OWNER_DISCORD_ID", "CLAUDIA_CHANNEL_ID", "HOTFIX11_PRESET", "hotfix11_lower"):
        monkeypatch.delenv(name, raising=False)


def _env_file(tmp_path, text):
    (tmp_path / ".env").write_text(text, encoding="utf-8")
    return tmp_path


def test_agent_env_leaves_out_what_claudias_env_added(tmp_path, monkeypatch, clean_record):
    monkeypatch.setenv("HOTFIX11_PRESET", "set-before-claudia")
    folder = _env_file(tmp_path, "DISCORD_BOT_TOKEN=claudia-token\nOWNER_DISCORD_ID=42\n"
                                 "HOTFIX11_PRESET=from-claudias-env\n# comment\n")
    config.load_env(folder)
    env = config.agent_env()
    assert "DISCORD_BOT_TOKEN" not in env and "OWNER_DISCORD_ID" not in env
    assert env["HOTFIX11_PRESET"] == "set-before-claudia"          # not Claudia's to take away
    # Claudia herself still has her values
    import os
    assert os.environ["DISCORD_BOT_TOKEN"] == "claudia-token" and os.environ["OWNER_DISCORD_ID"] == "42"


def test_second_load_keeps_the_record(tmp_path, clean_record):
    folder = _env_file(tmp_path, "DISCORD_BOT_TOKEN=claudia-token\n")
    config.load_env(folder)
    config.load_env(folder)        # build_context() loads it again: sets nothing new, forgets nothing
    assert "DISCORD_BOT_TOKEN" not in config.agent_env()


def test_names_are_compared_without_case(tmp_path, clean_record):
    folder = _env_file(tmp_path, "hotfix11_lower=x\n")
    config.load_env(folder)
    assert not any(k.upper() == "HOTFIX11_LOWER" for k in config.agent_env())
    assert config.agent_env({"Hotfix11_Lower": "y", "PATH": "p"}) == {"PATH": "p"}


def test_started_agent_gets_the_clean_environment(tmp_path, monkeypatch, clean_record):
    monkeypatch.setenv("PATH", "keep-me")
    folder = _env_file(tmp_path, "DISCORD_BOT_TOKEN=claudia-token\nCLAUDIA_CHANNEL_ID=7\n")
    config.load_env(folder)
    seen = {}

    def fake_popen(args, **kw):
        seen.update(kw, args=args)
        return SimpleNamespace(pid=1234)

    agent = SimpleNamespace(name="Key", start_command=[str(tmp_path / "restart_key.bat")], folder=str(tmp_path),
                            current_folder=lambda: tmp_path)
    ProcessControl(dry_run=False, popen=fake_popen).start(agent)
    assert seen["args"][-1].endswith("restart_key.bat")
    assert "DISCORD_BOT_TOKEN" not in seen["env"] and "CLAUDIA_CHANNEL_ID" not in seen["env"]
    assert seen["env"]["PATH"] == "keep-me"


def test_without_an_env_file_nothing_is_left_out(tmp_path, monkeypatch, clean_record):
    monkeypatch.setenv("HOTFIX11_PRESET", "v")
    config.load_env(tmp_path)      # no .env in this folder
    assert config.agent_env()["HOTFIX11_PRESET"] == "v"
