"""3.1.0: the app inbox, the said.jsonl record and the update path between Claudia 3 versions."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from claudia import inbox, install
from claudia.discord_io import FakeMessenger

OWNER = "111111111111111111"
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)


@pytest.fixture()
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("OWNER_DISCORD_ID", OWNER)
    return tmp_path / "Claudia"


def _ctx() -> SimpleNamespace:
    return SimpleNamespace(messenger=FakeMessenger(), claudia_channel_id=5)


def test_command_runs_as_owner_and_reply_comes_back(home: Path) -> None:
    seen = []

    def run(text, user, ctx):
        seen.append((text, user))
        return "Frozen."

    ctx = _ctx()
    rid = inbox.submit(home, "!freeze", now=NOW)
    assert inbox.read_reply(home, rid) is None
    out = inbox.process(ctx, home, now=NOW + timedelta(seconds=2), run_command=run)
    assert seen == [("!freeze", OWNER)]
    reply = inbox.read_reply(home, rid)
    assert reply["reply"] == "Frozen." and reply["ok"] is True and out[0]["id"] == rid
    assert inbox.pending(home) == []
    rows = inbox.said(home)
    assert [(r["who"], r["via"]) for r in rows] == [("owner", "app"), ("claudia", "app")]
    assert "From the Claudia app: !freeze" in ctx.messenger.texts()[0]      # echoed to #claudia for the record
    assert inbox.process(ctx, home, run_command=run) == []                  # and never run twice


def test_old_request_is_never_run_late(home: Path) -> None:
    ran = []
    rid = inbox.submit(home, "!evolve Key: something", now=NOW)
    inbox.process(_ctx(), home, now=NOW + timedelta(minutes=11), run_command=lambda *a: ran.append(a) or "x")
    assert ran == []
    reply = inbox.read_reply(home, rid)
    assert reply["ok"] is False and "too old" in reply["reply"]


@pytest.mark.parametrize("text", ["!restart zapp", "!restart Meowth", "!set zapp max_daily_loss 5", "!SET meowth: a b"])
def test_trading_agents_normal_controls_stay_in_their_own_apps(home: Path, text: str) -> None:
    ran = []
    rid = inbox.submit(home, text, now=NOW)
    inbox.process(_ctx(), home, now=NOW, run_command=lambda *a: ran.append(a) or "x")
    assert ran == []
    assert "own app" in inbox.read_reply(home, rid)["reply"]


@pytest.mark.parametrize("text", ["!restart key", "!estop zapp", "!fleet zapp", "!rollback nines"])
def test_other_commands_pass_through(home: Path, text: str) -> None:
    assert inbox.own_app_refusal(text) is None


def test_no_owner_configured_fails_closed(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("OWNER_DISCORD_ID")
    ran = []
    rid = inbox.submit(home, "!freeze", now=NOW)
    inbox.process(_ctx(), home, now=NOW, run_command=lambda *a: ran.append(a) or "x")
    assert ran == [] and inbox.read_reply(home, rid)["ok"] is False


def test_question_goes_to_answers_and_failure_is_contained(home: Path) -> None:
    rid = inbox.submit(home, "how is Key doing?", now=NOW)
    inbox.process(_ctx(), home, now=NOW, run_question=lambda q, c: "Key is fine.")
    assert inbox.read_reply(home, rid)["reply"] == "Key is fine."

    def boom(q, c):
        raise RuntimeError("no model")

    rid = inbox.submit(home, "and Zapp?", now=NOW)
    inbox.process(_ctx(), home, now=NOW, run_question=boom)
    assert inbox.read_reply(home, rid)["ok"] is False


def test_malformed_files_are_dropped_not_run(home: Path) -> None:
    box = inbox.inbox_dir(home)
    box.mkdir(parents=True)
    (box / "bad.json").write_text("{not json", encoding="utf-8")
    (box / "20261126-120000-aaaaaaaa.json").write_text(json.dumps({"id": "other-id-123", "text": "!freeze",
                                                                  "created_at": NOW.isoformat()}), encoding="utf-8")
    ran = []
    assert inbox.process(_ctx(), home, now=NOW, run_command=lambda *a: ran.append(a) or "x") == []
    assert ran == [] and inbox.pending(home) == []


def test_submit_limits_and_cancel(home: Path) -> None:
    with pytest.raises(ValueError):
        inbox.submit(home, "   ")
    with pytest.raises(ValueError):
        inbox.submit(home, "x" * (inbox.MAX_TEXT + 1))
    rid = inbox.submit(home, "!status", now=NOW)
    assert inbox.cancel(home, rid) is True and inbox.cancel(home, rid) is False
    assert inbox.read_reply(home, "../../etc/passwd") is None


def test_real_handler_end_to_end(home: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Through the real command handler: an owner-only command works from the inbox."""
    from claudia.commands import handle_command

    state = SimpleNamespace(frozen=False, set_frozen=lambda v: setattr(state, "frozen", v), save=lambda: None)
    limits = SimpleNamespace(check_action=lambda name: None, stopped=lambda: False)
    ctx = SimpleNamespace(messenger=FakeMessenger(), claudia_channel_id=5, state=state, limits=limits)
    rid = inbox.submit(home, "!freeze")
    inbox.process(ctx, home, run_command=handle_command)
    assert state.frozen is True and inbox.read_reply(home, rid)["reply"].startswith("Frozen")


def test_tee_records_what_claudia_says_once(home: Path) -> None:
    fake = FakeMessenger()
    tee = inbox.Tee(fake, home, 5)
    tee.send(5, "Key went quiet", key="k1")
    tee.send(5, "Key went quiet", key="k1")          # deduplicated by key
    tee.send(None, "api_key=abcdefghijklmnop1234")   # secrets never reach the record
    tee.send(99, "break room chatter")               # another channel: not Claudia's conversation
    tee.post_card("p1", "card text")
    tee.update_card("p1", "card text")
    rows = inbox.said(home)
    assert [r["text"] for r in rows][0] == "Key went quiet" and len(rows) == 3
    assert "abcdefghijklmnop1234" not in json.dumps(rows)
    assert tee.texts() == fake.texts()               # everything else passes straight through


@pytest.fixture()
def pc(tmp_path: Path):
    root = tmp_path / "AI Agent"
    home = root / "Claudia"
    (home / "config").mkdir(parents=True)
    (home / "CURRENT").write_text("Claudia_v3.0.1\n", encoding="utf-8")
    (home / "CHANGELOG.md").write_text("- v3.0.1 | x\n", encoding="utf-8")
    for name, ver in (("Claudia_v3.0.1", "3.0.1"), ("Claudia_v3.1.0", "3.1.0")):
        for d in ("claudia", "triumvirate", ".venv"):
            (root / name / d).mkdir(parents=True)
        (root / name / "claudia" / "__init__.py").write_text(f'__version__ = "{ver}"\n', encoding="utf-8")
        (root / name / "claudia" / "__main__.py").write_text("", encoding="utf-8")
        (root / name / "triumvirate" / "__init__.py").write_text("", encoding="utf-8")
        (root / name / ".env").write_text("SECRET=1", encoding="utf-8")
    for app in ("FleetApps_v1.3.1", "FleetApps_v1.4.0"):
        (root / "Apps" / app / "claudia_app").mkdir(parents=True)
    (root / "Apps" / "CURRENT").write_text("FleetApps_v1.3.1\n", encoding="utf-8")
    return root


def test_update_and_undo(pc: Path) -> None:
    import zipfile
    lines = install.update(pc, pc / "Claudia_v3.1.0", stamp="2026-11-26_120000")
    assert (pc / "Claudia" / "CURRENT").read_text().strip() == "Claudia_v3.1.0"
    assert (pc / "Apps" / "CURRENT").read_text().strip() == "FleetApps_v1.4.0"
    backup = pc / "backups" / "Claudia" / "Claudia_v3.0.1_2026-11-26_120000.zip"
    names = zipfile.ZipFile(backup).namelist()
    assert "claudia/__init__.py" in names and ".env" not in names
    assert "v3.1.0" in (pc / "Claudia" / "CHANGELOG.md").read_text()
    assert any("was Claudia_v3.0.1" in line for line in lines)
    assert install.update(pc, pc / "Claudia_v3.1.0")[0].startswith("Claudia already runs")
    install.undo_update(pc)
    assert (pc / "Claudia" / "CURRENT").read_text().strip() == "Claudia_v3.0.1"
    assert (pc / "Apps" / "CURRENT").read_text().strip() == "FleetApps_v1.3.1"
    assert (pc / "Claudia_v3.1.0").is_dir()
    assert "no update on record" in install.undo_update(pc)[0]


def test_update_refuses_when_claudia_3_is_not_running(pc: Path) -> None:
    (pc / "Claudia" / "CURRENT").unlink()
    with pytest.raises(SystemExit):
        install.update(pc, pc / "Claudia_v3.1.0")
