"""4.69.0: errors in full, and a page about Claudia herself."""

from datetime import datetime, timedelta, timezone

import pytest

from claudia import computer, helpfile

NOW = datetime(2026, 12, 20, 18, 0, tzinfo=timezone.utc)


def _t(hours: float) -> str:
    return f"{(NOW - timedelta(hours=hours)).astimezone():%Y-%m-%d %H:%M:%S,000}"


def _trace(hours, file, last):
    return [f"{_t(hours)} ERROR app: it broke", "Traceback (most recent call last):", f'  File "/srv/{file}", line 3, in go', "    go()", last]


def _page(tmp_path, lines, name="Key", **card):
    home = tmp_path / name
    (home / "logs").mkdir(parents=True)
    (home / "logs" / "a.log").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return helpfile.make({"name": name, "home": str(home), "state": "running", **card}, {}, [], NOW, config_dir=home / "config")


def test_an_old_error_is_there_in_full_and_a_repeated_one_once(tmp_path):
    rows = _trace(60, "old.py", "ValueError: no recipe")
    for h in (50, 40, 30):
        rows += _trace(h, "plan.py", f"KeyError: 'day {h}'")
    rows += [f"{_t(20 - i / 60)} INFO app: step {i}" for i in range(400)]
    parts = dict(helpfile.sections(_page(tmp_path, rows)))
    full = parts["Its last errors in full"]
    assert "plan.py" not in parts["The end of its log"]
    assert full.count("Traceback") == 2 and "(this error 3 times)" in full and "day 30" in full and "day 40" not in full
    assert full.index("plan.py") < full.index("old.py"), "the newest first"


def test_four_different_ones_are_three_and_a_deep_one_is_cut_in_the_middle(tmp_path):
    rows = [x for i in range(4) for x in _trace(10 - i, f"f{i}.py", "OSError: x")]
    rows += [f"{_t(1)} ERROR app: deep", "Traceback (most recent call last):"] + [f'  File "/srv/d{i}.py", line 1, in f' for i in range(80)] + ["RecursionError: too deep"]
    full = dict(helpfile.sections(_page(tmp_path, rows)))["Its last errors in full"]
    assert full.count("Traceback") == 3 and "f0.py" not in full and "f1.py" not in full and "RecursionError" in full and "d10.py" not in full


def test_no_error_no_part(tmp_path):
    assert "in full" not in _page(tmp_path, [f"{_t(1)} ERROR app: the server said 500"])


@pytest.fixture
def hers(tmp_path, monkeypatch):
    for k, _ in helpfile.KEYS:
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setattr(computer, "look", lambda home, checks=None: [computer.Finding("Disk", computer.GOOD, "300 GB free."), computer.Finding("Tailscale", computer.WARN, "It is off.")])
    (tmp_path / "Claudia" / "config").mkdir(parents=True)
    return tmp_path / "Claudia"


def test_her_own_page(hers):
    (hers / "config" / "claudia.toml").write_text('[limits]\njob_cap_usd = 8.0\n[model]\nname = "claude-x"\n[schedule]\nquiet_from = ""\n')
    (hers / ".env").write_text("ANTHROPIC_API_KEY=sk-ant-abcdefghijklmnop123456\nOPENAI_API_KEY=\nOWNER_DISCORD_ID=123456789012345678\n")
    text = helpfile.make({"name": "Claudia", "home": str(hers), "state": "running"}, {}, [], NOW, config_dir=hers / "config",
                         cards=[{"name": "Claudia"}, {"name": "Zapp", "version": "6.2.0", "state": "down"}])
    parts = dict(helpfile.sections(text))
    assert "- Disk: 300 GB free.\n- Tailscale: It is off. <- needs a look" in parts["This computer"]
    assert "Keys that are there: Anthropic. Not there: Discord bot, OpenAI, Gemini, Oracle." in parts["How she is set up"]
    assert "- model: name claude-x" in parts["How she is set up"] and "quiet_from blank" in parts["How she is set up"]
    assert parts["The agents she looks after"].strip().endswith("- Zapp 6.2.0: down")
    assert "sk-ant" not in text and "123456789012345678" not in text


def test_damaged_settings_are_said_and_others_get_no_such_page(hers, tmp_path):
    (hers / "config" / "claudia.toml").write_text("[limits\njob = ")
    text = helpfile.make({"name": "Claudia", "home": str(hers)}, {}, [], NOW, config_dir=hers / "config")
    assert "claudia.toml cannot be read" in text and "Keys that are there: none" in text
    assert "This computer" not in _page(tmp_path, [f"{_t(1)} INFO app: fine"])
