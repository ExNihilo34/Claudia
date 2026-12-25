"""4.1.0: what a new version changes, before the owner switches it on."""

import json
import shutil
from pathlib import Path

import pytest

from claudia import compare as C

CONFIG = Path(__file__).resolve().parents[2] / "config"


def write(root: Path, files: dict[str, str]) -> Path:
    for name, text in files.items():
        p = root / name
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text, encoding="utf-8")
    return root


@pytest.fixture
def pair(tmp_path):
    old = write(tmp_path / "Bot_v1.0.0", {
        "bot/reply.py": "def reply():\n    return 'hi'\n", "bot/orders.py": "LIMIT = 5\n", "settings.toml": "[a]\nlines = 5\napi_key = 'x1'\n",
        "requirements.txt": "requests>=2\n", "tests/test_a.py": "def test_one():\n    pass\n\ndef test_two():\n    pass\n",
        "logs/run.log": "old", "data/trades.json": "{}", ".env": "TOKEN=abc", "health.json": "{}"})
    new = tmp_path / "Bot_v1.1.0"
    shutil.copytree(old, new)
    return old, new


def test_the_same_code_is_no_change_and_live_files_do_not_count(pair):
    old, new = pair
    write(new, {"logs/run.log": "new", "data/trades.json": "[1]", ".env": "TOKEN=other", "health.json": "[]"})
    c = C.compare(old, new, config_dir=CONFIG)
    assert not c.files and c.headline() == "Nothing is different."
    assert "abc" not in C.text(c) and "other" not in C.text(c)


def test_line_endings_alone_are_no_change(pair):
    old, new = pair
    (new / "bot/reply.py").write_bytes((old / "bot/reply.py").read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    (old / "bot/reply.py").write_bytes((old / "bot/reply.py").read_bytes().replace(b"\r\n", b"\n"))
    assert not C.compare(old, new, config_dir=CONFIG).files


def test_it_warns_about_what_matters(pair):
    old, new = pair
    write(new, {"bot/orders.py": "LIMIT = 50\n", "bot/reply.py": "import requests\nrequests.get('https://example.org/x')\n",
                "requirements.txt": "requests>=2\nNew_Package==1\n", "tests/test_a.py": "def test_one():\n    pass\n"})
    c = C.compare(old, new, agent="Bot", expected=["bot/reply.py"], config_dir=CONFIG)
    words = " ".join(c.warnings)
    assert "money or orders: bot/orders.py" in words and "did not name: bot/orders.py" in words
    assert "1 test of the old version is gone: test_two" in words
    assert "1 new package: new-package" in words and "example.org" in words


def test_settings_are_named_and_keys_hidden(pair):
    old, new = pair
    write(new, {"settings.toml": "[a]\nlines = 9\napi_key = 'supersecret'\n"})
    c = C.compare(old, new, config_dir=CONFIG)
    assert ("settings.toml", "a.lines", "5", "9") in c.settings
    assert ("settings.toml", "a.api_key", "(hidden)", "(hidden)") in c.settings
    assert "supersecret" not in C.text(c) and "supersecret" not in repr(c.files)


def test_binary_and_broken_files_do_not_stop_it(pair):
    old, new = pair
    (new / "pic.txt").write_bytes(b"a\0b")
    write(new, {"settings.toml": "[[[ not toml"})
    c = C.compare(old, new, config_dir=CONFIG)
    assert {f.path: bool(f.note) for f in c.files} == {"pic.txt": True, "settings.toml": False}


def test_wrong_folders_say_so(pair):
    old, _ = pair
    with pytest.raises(ValueError, match="same folder"):
        C.compare(old, old)
    with pytest.raises(ValueError, match="no folder"):
        C.compare(old, old / "nope")


def test_versions_are_found_without_naming_the_old_one(tmp_path):
    for v in ("1.0.0", "1.9.0", "1.10.0"):
        (tmp_path / f"Bot_v{v}").mkdir()
    (tmp_path / "Bot").mkdir()
    old, new = C.folders_of(tmp_path / "Bot", "", "1.10.0")
    assert (old.name, new.name) == ("Bot_v1.9.0", "Bot_v1.10.0")
    with pytest.raises(ValueError, match="nothing to compare"):
        C.folders_of(tmp_path / "Bot", "", "1.0.0")


def test_discord_command_and_long_summaries(monkeypatch, tmp_path):
    pytest.importorskip("discord", reason="only for the command context")
    from claudia import commands
    from claudia_desktop import demo
    import os
    before = dict(os.environ)
    try:
        home = demo.build(tmp_path / "Fleet")
        ctx = demo.Engine(home).ctx
        built = next(p for p in (json.loads(f.read_text("utf-8")) for f in (home / "proposals/queue").glob("*.json")) if p["status"] == "built")
        text = commands.handle_command(f"!diff {built['id']}", 2, ctx)
        assert "Key_v2.3.0 -> Key_v2.4.0" in text and "shopping.write_handoff: false -> true" in text and len(text) <= 1900
        waiting = next(p for p in (json.loads(f.read_text("utf-8")) for f in (home / "proposals/queue").glob("*.json")) if p["status"] == "awaiting_approval")
        assert "no finished build" in commands.handle_command(f"!diff {waiting['id']}", 1, ctx)
    finally:
        os.environ.clear()
        os.environ.update(before)
