"""4.21.0: the backups are read, and a version is never replaced on the strength of one that does not open."""

from __future__ import annotations

import os
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from claudia import vault
from claudia.safety import FileGuard

NOW = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)


def pack(folder: Path, name: str, text: str = "x" * 5000) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(folder / name, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("app.py", text)
        z.writestr("deep/readme.md", os.urandom(3000).hex())
    return folder / name


def flip(path: Path, at: int) -> None:
    raw = bytearray(path.read_bytes())
    raw[at] ^= 0xFF
    path.write_bytes(bytes(raw))


def test_good_cut_flipped_empty_and_gone(tmp_path):
    good = pack(tmp_path, "Key_v1.0.0_2026-12-01_100000.zip")
    assert vault.test(good) == ("", 2)
    cut = pack(tmp_path, "cut.zip")
    cut.write_bytes(cut.read_bytes()[:-40])
    bad = pack(tmp_path, "bad.zip")
    flip(bad, 1500)
    none = tmp_path / "none.zip"
    zipfile.ZipFile(none, "w").close()
    (tmp_path / "zero.zip").write_bytes(b"")
    assert vault.test(cut)[0] and vault.test(bad)[0] and vault.test(tmp_path / "zero.zip")[0] and vault.test(tmp_path / "gone.zip")[0]
    assert vault.test(none) == ("There is nothing in it.", 0)


def test_an_unchanged_zip_is_read_once(tmp_path, monkeypatch):
    p = pack(tmp_path, "Key_v1.0.0_2026-12-01_100000.zip")
    vault.test(p)
    with monkeypatch.context() as m:
        m.setattr(vault.zipfile, "ZipFile", lambda *_a, **_k: pytest.fail("read again"))
        assert vault.test(p) == ("", 2)
    flip(p, 1500)
    os.utime(p, ns=(1, 1))
    assert vault.test(p)[0]


def test_shelves_are_newest_first_and_say_how_they_are(tmp_path):
    pack(tmp_path / "Key", "Key_v1.9.0_2026-12-01_100000.zip")
    pack(tmp_path / "Key", "Key_v1.10.0_2026-12-10_100000.zip")
    pack(tmp_path / "Old", "Old_v1.0.0_2026-10-10_100000.zip")
    (tmp_path / "Key" / "settings").mkdir()
    names = vault.everyone([("Key", "1.11.0"), ("Meowth", "1.0.0")], tmp_path)
    assert names == [("Key", "1.11.0"), ("Meowth", "1.0.0"), ("Old", "")]
    key, meowth, _old = vault.shelves(names, tmp_path)
    assert [b.version for b in key.backups] == ["1.10.0", "1.9.0"] and key.words() == "2 backups, all open" and key.tone == "good"
    assert meowth.tone == "muted" and meowth.words().startswith("No backup yet")
    flip(key.backups[0].path, 1500)
    os.utime(key.backups[0].path, ns=(1, 1))                          # the date comes from the name, not from the disk
    key = vault.shelves(names, tmp_path)[0]
    assert key.tone == "warn" and key.words() == "2 backups, 1 damaged" and key.backups[0].version == "1.10.0"
    said = vault.tick(names, tmp_path, NOW)
    said = [t for k, t in said if k.startswith("backup-bad")]
    assert len(said) == 1 and "1.10.0 is damaged" in said[0] and "1.9.0 from Dec 01 is good" in said[0]


def test_a_full_disk_gets_a_word_once_a_week(tmp_path, monkeypatch):
    monkeypatch.setattr(vault, "room", lambda _p: (vault.GB, 500 * vault.GB))
    a, b = (vault.tick([], tmp_path, NOW.replace(day=d)) for d in (15, 16))
    assert len(a) == 1 and a[0][0] == b[0][0] and "1.0 GB free" in a[0][1]
    assert "may not fit" in vault.text([], vault.room(tmp_path), NOW)
    monkeypatch.setattr(vault, "room", lambda _p: None)
    assert vault.tick([], tmp_path, NOW) == []


@pytest.fixture
def key(tmp_path):
    home, code = tmp_path / "Claudia", tmp_path / "Key_v1.0.0"
    for f, text in (("app.py", "print(1)"), (".env", "SECRET=1"), ("data/rows.json", "[]"), (".venv/x.py", "no")):
        (code / f).parent.mkdir(parents=True, exist_ok=True)
        (code / f).write_text(text)
    home.mkdir()
    return SimpleNamespace(code=code, folder=tmp_path / "backups", guard=FileGuard(home, tmp_path / "backups"))


def test_making_one_leaves_the_keys_out(key):
    b = vault.make("Key", "1.0.0", key.code, key.folder, key.guard, NOW)
    assert b.good and b.version == "1.0.0" and sorted(zipfile.ZipFile(b.path).namelist()) == ["app.py", "data/rows.json"]
    key.guard.dry_run = True
    assert vault.make("Key", "1.0.0", key.code, key.folder, key.guard, NOW.replace(hour=19)) is None
    with pytest.raises(ValueError):
        vault.make("Key", "1.0.0", key.code / "gone", key.folder, key.guard, NOW)


def test_a_copy_comes_out_beside_it_and_never_over_another(key, tmp_path):
    b = vault.make("Key", "1.0.0", key.code, key.folder, key.guard, NOW)
    one, two = vault.unpack(b.path), vault.unpack(b.path)
    assert one != two and one.parent.name == vault.UNPACKED and (one / "app.py").read_text() == "print(1)"
    assert len(vault.shelf("Key", key.folder / "Key").backups) == 1


@pytest.mark.parametrize("name", ["../out.py", "/etc/x", "a/../../b", "C:\\x.py"])
def test_a_name_that_climbs_out_is_refused(tmp_path, name):
    p = tmp_path / "Key" / "Key_v1.zip"
    p.parent.mkdir()
    with zipfile.ZipFile(p, "w") as z:
        z.writestr(name, "x")
    with pytest.raises(ValueError):
        vault.unpack(p)
    assert sorted(x.name for x in p.parent.iterdir()) == ["Key_v1.zip"]


def test_no_room_means_no_copy(key, monkeypatch):
    b = vault.make("Key", "1.0.0", key.code, key.folder, key.guard, NOW)
    monkeypatch.setattr(vault, "room", lambda _p: (10, 100))
    with pytest.raises(ValueError, match="Not enough room"):
        vault.unpack(b.path)


def test_only_the_owner_packs_and_everyone_may_look():
    from claudia import auth, limits
    assert "backup" in auth.OWNER_ACTIONS and "backups" not in auth.OWNER_ACTIONS
    assert "backups" in limits.READ_ONLY_ACTIONS and "backup" not in limits.READ_ONLY_ACTIONS and "backup" in limits.FROZEN_ALLOWED


def test_a_switch_stops_when_the_backup_does_not_open(key, tmp_path, monkeypatch):
    from claudia import deployer
    home, new = tmp_path / "Key", tmp_path / "Key_v1.1.0"
    home.mkdir()
    new.mkdir()
    (home / "CURRENT").write_text("Key_v1.0.0\n")
    entry = SimpleNamespace(name="Key", folder=home, channel_id=None, missing_fields=lambda: [], current_version=lambda: "1.0.0", current_folder=lambda: key.code,
                            health_file=lambda: home / "health.json")
    registry = SimpleNamespace(get=lambda _n: entry, fleet=lambda: ["Key"])
    guard = FileGuard(tmp_path / "Claudia", key.folder, registry)
    settings = SimpleNamespace(backups_dir=key.folder, evolve_dir=tmp_path / "Claudia" / "evolve", agents_toml=None, backups_keep=1)
    monkeypatch.setattr(deployer, "_agent_config", lambda *_a: {})
    monkeypatch.setenv("DRY_RUN", "0")
    old = vault.make("Key", "0.9.0", key.code, key.folder, key.guard, NOW)
    real, proc = guard.zip_folder, SimpleNamespace(restart=lambda _e: pytest.fail("restarted"))

    def cut(src, dest):
        n = real(src, dest)
        dest.write_bytes(dest.read_bytes()[:-30])
        return n
    monkeypatch.setattr(guard, "zip_folder", cut)
    with pytest.raises(deployer.DeployError, match="Nothing was switched"):
        deployer.deploy("Key", new, registry, guard=guard, proc=proc, settings=settings)
    assert (home / "CURRENT").read_text() == "Key_v1.0.0\n" and old.path.is_file()      # and the good one is not thrown out for it
