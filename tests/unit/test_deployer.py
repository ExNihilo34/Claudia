"""R10/R11 heartbeat logic and R12 write allowlist."""

from __future__ import annotations

import zipfile
from datetime import timedelta
from pathlib import Path

import pytest

from claudia.deployer import heartbeat_fresh
from claudia.heartbeat import write_once
from claudia.proposals import utcnow
from claudia.safety import FileGuard, WriteRefused


def test_heartbeat_freshness(tmp_path: Path) -> None:
    health = tmp_path / "health.json"
    assert not heartbeat_fresh(health, utcnow())
    before = utcnow() - timedelta(minutes=1)
    write_once(health, "1.0.0")
    assert heartbeat_fresh(health, before)
    assert not heartbeat_fresh(health, utcnow() + timedelta(hours=1))


def test_guard_refuses_outside_paths(tmp_path: Path) -> None:
    base = tmp_path / "Claudia"
    base.mkdir()
    backups = tmp_path / "backups"
    guard = FileGuard(base, backups)
    guard.write_text(base / "logs" / "a.log", "ok")
    assert (base / "logs" / "a.log").read_text(encoding="utf-8") == "ok"
    outside = tmp_path / "elsewhere" / "x.txt"
    with pytest.raises(WriteRefused):
        guard.write_text(outside, "no")
    assert not outside.exists()


def test_backup_zip_excludes_secrets(tmp_path: Path) -> None:
    base = tmp_path / "Claudia"
    base.mkdir()
    backups = tmp_path / "backups"
    src = tmp_path / "Key"
    src.mkdir()
    (src / "main.py").write_text("print(1)", encoding="utf-8")
    (src / "api_token.txt").write_text("SECRET=1", encoding="utf-8")
    guard = FileGuard(base, backups)
    dest = backups / "Key" / "Key_v1.0.0_2026-01-01.zip"
    guard.zip_folder(src, dest)
    with zipfile.ZipFile(dest) as zf:
        names = [Path(n).name for n in zf.namelist()]
    assert "main.py" in names and "api_token.txt" not in names
