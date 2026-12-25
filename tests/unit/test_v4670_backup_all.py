"""4.67.0: one word packs every agent whose running version has no good backup."""

from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from claudia import commands, saying, vault
from claudia.safety import FileGuard

NOW = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)


@pytest.fixture
def fleet(tmp_path):
    agents = []
    for name, version in (("Key", "2.3.0"), ("NineS", "2.10.0"), ("Zapp", "6.2.0")):
        code = tmp_path / f"{name}_v{version}"
        code.mkdir()
        (code / "app.py").write_text(f"print('{name}')")
        (code / ".env").write_text("TOKEN=secret")
        agents.append((name, version, code))
    (tmp_path / "Claudia").mkdir()
    return SimpleNamespace(agents=agents, folder=tmp_path / "backups", guard=FileGuard(tmp_path / "Claudia", tmp_path / "backups"))


def every(f, **k):
    return vault.make_missing(f.agents, f.folder, k.get("guard", f.guard), NOW)


def test_only_what_is_missing_is_packed(fleet):
    vault.make("Key", "2.3.0", fleet.agents[0][2], fleet.folder, fleet.guard, NOW)
    said = every(fleet)
    assert said.startswith("Packed 2, and each one opens. Keys are left out.\n- NineS 2.10.0, ") and said.endswith("1 agent has a good backup of what runs now already.")
    shelves = vault.shelves([(n, v) for n, v, _ in fleet.agents], fleet.folder)
    assert all(s.safe and len(s.backups) == 1 for s in shelves)
    assert every(fleet) == "3 agents have a good backup of what runs now already."


def test_a_backup_of_an_older_version_or_a_damaged_one_does_not_count(fleet):
    vault.make("Key", "2.2.0", fleet.agents[0][2], fleet.folder, fleet.guard, NOW)
    got = vault.make("NineS", "2.10.0", fleet.agents[1][2], fleet.folder, fleet.guard, NOW)
    got.path.write_bytes(got.path.read_bytes()[:-30])
    key, nines = vault.shelves([("Key", "2.3.0"), ("NineS", "2.10.0")], fleet.folder)
    assert not key.safe and not nines.safe and vault.Shelf("Old", "").safe and vault.Shelf("New", "?").safe
    assert "No good backup of what runs now: Key 2.3.0, NineS 2.10.0. `!backup all` makes them." in vault.text([key, nines], None, NOW)


def test_one_that_fails_does_not_keep_the_next_from_being_packed(fleet):
    (fleet.agents[0][2] / "app.py").unlink()
    (fleet.agents[0][2] / ".env").unlink()
    fleet.agents.insert(0, ("Gone", "1.0", Path("/nowhere")))
    said = every(fleet)
    assert said.startswith("Packed 2, and each one opens. Keys are left out. 2 could not be packed.") and "- Gone: Gone's folder is not there" in said and "- Key: There is nothing in Key's folder to pack." in said
    assert not list((fleet.folder / "Key").glob("*.zip")), "no empty zip is left behind"


def test_a_nearly_full_disk_ends_it(fleet, monkeypatch):
    monkeypatch.setattr(vault, "room", lambda _p: (vault.GB, 500 * vault.GB))
    said = every(fleet)
    assert "Packed" not in said and said.count("so I stopped here") == 1 and "1.0 GB free" in said and not fleet.folder.exists()


def test_a_rehearsal_writes_nothing(fleet, tmp_path):
    said = every(fleet, guard=FileGuard(tmp_path / "Claudia", tmp_path / "backups", dry_run=True))
    assert said.startswith("[DRY RUN] Would pack 3; nothing was written.") and not list(tmp_path.glob("backups/**/*.zip"))


def test_the_command_leaves_out_agents_that_live_elsewhere(fleet, monkeypatch, tmp_path):
    live = [SimpleNamespace(name=n, version=v, code=c, moved=object() if n == "Zapp" else None) for n, v, c in fleet.agents] + [SimpleNamespace(name="New", version="?", code=tmp_path, moved=None)]
    monkeypatch.setattr(commands, "_backups", lambda ctx: (live, fleet.folder))
    said = commands._cmd_backup(SimpleNamespace(guard=fleet.guard, now=lambda: NOW), " ALL ")
    assert "Packed 2" in said and "Zapp" not in said and "New" not in said
    assert "!backup all" in commands._cmd_backup(SimpleNamespace(guard=fleet.guard, now=lambda: NOW), "")
    assert saying.in_words("!backup all", []) == "Back up every agent that has no backup of what runs now"
