"""Settings are checked, backed up without keys, and written so that nothing else in the file changes."""

import zipfile

import pytest

from claudia.config import load_settings
from claudia_desktop.settings_files import FIELDS, SettingsError, SettingsFiles

CAP = "evolve.monthly_topup_allowance_usd"


@pytest.fixture
def files(home, tmp_path):
    return SettingsFiles(home, tmp_path / "backups")


def test_save_changes_one_line_and_keeps_a_zip(files, home):
    before = files.toml.read_text(encoding="utf-8")
    backup = files.save({CAP: 4.0})
    after = files.toml.read_text(encoding="utf-8")
    changed = [(a, b) for a, b in zip(before.splitlines(), after.splitlines()) if a != b]
    assert len(before.splitlines()) == len(after.splitlines()) and len(changed) == 1
    assert load_settings(home).monthly_topup_allowance == 4.0 and files.values()[CAP] == 4.0
    with zipfile.ZipFile(backup) as z:
        assert z.read("claudia.toml").decode() == before


def test_a_key_is_never_read_back_nor_backed_up(files):
    secret = next(k for k, f in FIELDS.items() if f.kind == "secret")
    env = FIELDS[secret].env
    files.save({secret: "pretend-value-111"})
    backup = files.save({secret: "pretend-value-222"})
    assert files.values()[secret] is True and f"{env}=pretend-value-222" in files.env.read_text(encoding="utf-8")
    with zipfile.ZipFile(backup) as z:
        assert not any(b"pretend-value" in z.read(n) for n in z.namelist())


def test_bad_values_change_nothing(files):
    before = files.toml.read_bytes(), files.env.read_bytes()
    for bad in (-1, "abc", float("nan"), 1e9):
        with pytest.raises(SettingsError):
            files.save({CAP: bad})
    assert (files.toml.read_bytes(), files.env.read_bytes()) == before


def test_no_backup_no_save(files, tmp_path):
    (tmp_path / "backups").write_text("a file where the folder should be")
    before = files.toml.read_bytes()
    with pytest.raises(SettingsError, match="Nothing was saved"):
        files.save({CAP: 1.0})
    assert files.toml.read_bytes() == before
