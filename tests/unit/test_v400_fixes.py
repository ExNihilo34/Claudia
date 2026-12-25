"""4.0.0: defects found while the window was built."""

from types import SimpleNamespace

import pytest

from claudia import commands
from claudia.changes import _short
from claudia.config import load_settings
from claudia.limits import LimitError


@pytest.mark.parametrize("lines,expect", [
    ("monthly_topup_allowance_usd = 4.0", 4.0),                                  # the name in the shipped file; was ignored
    ("monthly_topup_allowance = 6.0", 6.0),                                      # the name the code read
    ("monthly_topup_allowance_usd = 4.0\nmonthly_topup_allowance = 6.0", 4.0),   # both: the lower one
    ("", 10.0),
])
def test_top_up_allowance_is_read_under_both_names(tmp_path, monkeypatch, lines, expect):
    monkeypatch.setenv("CLAUDIA_HOME", str(tmp_path))
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "claudia.toml").write_text(f"[evolve]\n{lines}\n", encoding="utf-8")
    assert load_settings(tmp_path).monthly_topup_allowance == expect


def test_a_refusal_says_refused_once(monkeypatch):
    def refuse(_name):
        raise LimitError("Refused: Claudia is frozen.")
    ctx = SimpleNamespace(limits=SimpleNamespace(check_action=refuse), settings=SimpleNamespace(owner_id=1), owner_id=1)
    monkeypatch.setattr(commands, "is_owner", lambda *a, **k: True, raising=False)
    text = commands.handle_command("!approve P1", 1, ctx)
    assert text.count("Refused") <= 1


def test_history_titles_lose_the_brackets_own_closing_mark():
    assert _short("Zapp 6.2.0 (built in Claude chat; calmer entries after a losing day)") == "calmer entries after a losing day"
    assert _short("Zapp 6.2.0 (built in Claude chat; calmer entries (again))") == "calmer entries (again)"
    assert _short("plain words (with a note)") == "plain words (with a note)"
