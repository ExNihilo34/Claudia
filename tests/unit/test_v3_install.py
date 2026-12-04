"""3.0.0: the switch-over and the rollback, on a made-up copy of the folder layout."""

from __future__ import annotations

import json
import zipfile
from pathlib import Path

import pytest

from claudia import install

REPO = Path(install.__file__).resolve().parent.parent
OLD_LAUNCHER = "@echo off\nrem old v2 launcher\n"


@pytest.fixture()
def pc(tmp_path: Path):
    root = tmp_path / "AI Agent"
    home = root / "Claudia"
    for d in ("config", "claudia", "logs", ".venv"):
        (home / d).mkdir(parents=True)
    (home / "claudia" / "__init__.py").write_text('__version__ = "2.0.0"\n', encoding="utf-8")
    (home / "config" / "agents.toml").write_text("", encoding="utf-8")
    (home / "start_claudia.bat").write_text(OLD_LAUNCHER, encoding="utf-8")
    (home / ".env").write_text("DISCORD_BOT_TOKEN=claudia-token-value\nANTHROPIC_API_KEY=claudia-anthropic\nTRIUMVIRATE_DIR=C:\\AI Agent\\Triumvirate\n", encoding="utf-8")
    (home / ".venv" / "big.bin").write_text("x", encoding="utf-8")
    old = root / "Triumvirate"
    for d in ("config", "triumvirate", "memory"):
        (old / d).mkdir(parents=True)
    (old / "triumvirate" / "__init__.py").write_text('__version__ = "1.2.3"\n', encoding="utf-8")
    (old / "config" / "triumvirate.toml").write_text('[weekly_limits_usd]\n"m" = 7.0\n', encoding="utf-8")
    (old / "memory" / "lessons.json").write_text("[]", encoding="utf-8")
    (old / "memory" / "usage.jsonl").write_text("{}\n", encoding="utf-8")
    (old / ".env").write_text("ANTHROPIC_API_KEY=tri-anthropic\nOPENAI_API_KEY=tri-openai-value\nGEMINI_API_KEY=tri-gemini-value\n"
                              "TRIUMVIRATE_CLAUDE_CODE=1\nTRIUMVIRATE_SANDBOX=1\nUNRELATED=zzz\n", encoding="utf-8")
    code = root / "Claudia_v3.0.0"
    for d in ("claudia", "triumvirate", "config"):
        (code / d).mkdir(parents=True)
    (code / "claudia" / "__main__.py").write_text("", encoding="utf-8")
    (code / "claudia" / "__init__.py").write_text('__version__ = "3.0.0"\n', encoding="utf-8")
    (code / "triumvirate" / "__init__.py").write_text("", encoding="utf-8")
    (code / "config" / "triumvirate.toml").write_text("# defaults\n", encoding="utf-8")
    apps = root / "Apps"
    (apps / "FleetApps_v1.0.0" / "claudia_app").mkdir(parents=True)
    (apps / "FleetApps_v1.1.0" / "claudia_app").mkdir(parents=True)
    (apps / "CURRENT").write_text("FleetApps_v1.0.0\n", encoding="utf-8")
    return root, home, old, code


def _snapshot(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def test_switch_backs_up_copies_settings_and_points_claudia_at_v3(pc, capsys):
    root, home, old, code = pc
    old_before = _snapshot(old)
    lines = install.switch(root, code, stamp="2026-11-26_120000")
    assert (home / "CURRENT").read_text(encoding="utf-8").strip() == "Claudia_v3.0.0"
    assert (home / "config" / "triumvirate.toml").read_text(encoding="utf-8").startswith("[weekly_limits_usd]")
    assert (home / "memory" / "usage.jsonl").is_file() and (home / "memory" / "lessons.json").is_file()
    assert (home / "start_claudia.v2.bat").read_text(encoding="utf-8") == OLD_LAUNCHER
    launcher = (home / "start_claudia.bat").read_text(encoding="utf-8")
    assert "set /p CODE=<CURRENT" in launcher and "CLAUDIA_HOME=%CD%" in launcher and launcher.count("(") == launcher.count(")")
    assert (root / "Apps" / "CURRENT").read_text(encoding="utf-8").strip() == "FleetApps_v1.1.0"
    assert _snapshot(old) == old_before                                   # the old Triumvirate folder is never changed
    assert "- v3.0.0 | 2026-11-26 | Claudia 3.0.0 (switched over from Claudia 2" in (home / "CHANGELOG.md").read_text(encoding="utf-8")
    # zipped backups, versioned names, separate folder, no keys and no .venv inside
    cz = root / "backups" / "Claudia" / "Claudia_v2.0.0_2026-11-26_120000.zip"
    tz = root / "backups" / "Triumvirate" / "Triumvirate_v1.2.3_2026-11-26_120000.zip"
    for z in (cz, tz):
        names = zipfile.ZipFile(z).namelist()
        assert names and not any(n.startswith(".venv") or n == ".env" for n in names)
    assert "claudia/__init__.py" in zipfile.ZipFile(cz).namelist()
    # keys: only the builder's, only missing ones, and no value is ever printed
    env = (home / ".env").read_text(encoding="utf-8")
    assert "OPENAI_API_KEY=tri-openai-value" in env and "GEMINI_API_KEY=tri-gemini-value" in env and "TRIUMVIRATE_CLAUDE_CODE=1" in env
    assert "tri-anthropic" not in env and "UNRELATED" not in env and env.count("TRIUMVIRATE_SANDBOX") == 0
    assert env.startswith("DISCORD_BOT_TOKEN=claudia-token-value\nANTHROPIC_API_KEY=claudia-anthropic\n")
    text = "\n".join(lines)
    assert "OPENAI_API_KEY, GEMINI_API_KEY, TRIUMVIRATE_CLAUDE_CODE" in text
    for secret in ("tri-openai-value", "tri-gemini-value", "claudia-token-value"):
        assert secret not in text


def test_switch_twice_changes_nothing_more_and_never_overwrites(pc):
    root, home, old, code = pc
    install.switch(root, code, stamp="a")
    (home / "config" / "triumvirate.toml").write_text("# my edits\n", encoding="utf-8")
    env_after_first = (home / ".env").read_text(encoding="utf-8")
    install.switch(root, code, stamp="b")
    assert (home / "config" / "triumvirate.toml").read_text(encoding="utf-8") == "# my edits\n"
    assert (home / ".env").read_text(encoding="utf-8") == env_after_first
    assert (home / "start_claudia.v2.bat").read_text(encoding="utf-8") == OLD_LAUNCHER      # still the true original


def test_rollback_puts_claudia_2_back(pc):
    root, home, old, code = pc
    install.switch(root, code, stamp="a")
    lines = install.rollback(root)
    assert not (home / "CURRENT").exists()
    assert (home / "start_claudia.bat").read_text(encoding="utf-8") == OLD_LAUNCHER
    assert (root / "Apps" / "CURRENT").read_text(encoding="utf-8").strip() == "FleetApps_v1.0.0"
    assert code.is_dir() and any("Claudia 2" in ln for ln in lines)
    assert "her own folder" in install.status(root)[0]


def test_switch_refuses_an_incomplete_code_folder_and_changes_nothing(pc):
    root, home, old, code = pc
    (code / "triumvirate" / "__init__.py").unlink()
    before = _snapshot(root)
    with pytest.raises(SystemExit):
        install.switch(root, code, stamp="a")
    assert _snapshot(root) == before


def test_shipped_launchers_are_well_formed():
    for name in ("setup_and_test.bat", "start_claudia.bat", "claudia_doctor.bat"):
        text = (REPO / name).read_text(encoding="utf-8")
        assert text.count("(") == text.count(")"), name
        assert "%~dp0" in text, name
        if name == "start_claudia.bat":       # also run hidden at logon: it must be able to close by itself
            assert "pause" not in text.lower().replace("no \"pause\"", "") and "timeout /t" in text, name
        else:
            assert "pause" in text.lower(), name
