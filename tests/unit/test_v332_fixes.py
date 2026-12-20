"""3.3.2, the review pass of 2026-12-11. Three fixes found in Claudia's live log:
the card index is saved, a heartbeat write Windows refused is tried again, and background jobs are kept and heard."""
import asyncio
import json
import logging
import os
from pathlib import Path

import pytest

from claudia import bot, heartbeat, safety
from claudia.discord_io import CardIndex

REPO = Path(__file__).resolve().parents[2]


def _guard(tmp_path):
    home = tmp_path / "Claudia"
    (home / "config").mkdir(parents=True)
    for name in os.listdir(REPO / "config"):                       # the real rules, so locked paths count too
        src = REPO / "config" / name
        if src.is_file():
            (home / "config" / name).write_bytes(src.read_bytes())
    return home, safety.FileGuard(home, tmp_path / "backups")


# ------------------------------------------------------------------ the card index
def test_the_card_index_is_one_of_claudias_own_files():
    assert safety.OWN_FILES == ("state.json", "state_cards.json")           # one name added, nothing else


def test_the_card_index_is_saved_and_survives_a_restart(tmp_path, caplog):
    home, guard = _guard(tmp_path)
    path = home / "state_cards.json"
    with caplog.at_level(logging.ERROR):
        CardIndex(path, guard=guard).set("P20261211-650cab", 111, 222)
    assert "Could not save card index" not in caplog.text                    # 3.3.1 logged exactly this, every time
    assert json.loads(path.read_text(encoding="utf-8")) == {"P20261211-650cab": {"channel_id": 111, "message_id": 222}}
    again = CardIndex(path, guard=guard)                                     # what a restarted Claudia does
    assert again.get("P20261211-650cab") == {"channel_id": 111, "message_id": 222}


@pytest.mark.parametrize("name", ["state_cards.json.bak", "cards.json", "config/claudia.toml", ".env"])
def test_the_guard_still_refuses_everything_else_in_her_home(tmp_path, name):
    home, guard = _guard(tmp_path)
    with pytest.raises(safety.WriteRefused):
        guard.write_text(home / name, "x")
    assert not (home / name).exists() or (home / name).read_text(encoding="utf-8") != "x"


def test_no_other_folder_gets_a_card_index(tmp_path):
    home, guard = _guard(tmp_path)
    with pytest.raises(safety.WriteRefused):
        guard.write_text(tmp_path / "Zapp" / "state_cards.json", "x")


# ------------------------------------------------------------------ the heartbeat (shared helper, revision 2)
def test_a_refused_swap_is_tried_again(tmp_path, monkeypatch):
    real, calls = os.replace, []

    def flaky(src, dst):
        calls.append(1)
        if len(calls) < 3:
            raise PermissionError(5, "Access is denied")                     # what Windows says while a reader has it
        return real(src, dst)

    monkeypatch.setattr(heartbeat.os, "replace", flaky)
    monkeypatch.setattr(heartbeat.time, "sleep", lambda s: None)
    heartbeat.write_once(tmp_path / "health.json", "3.3.2")
    assert len(calls) == 3
    assert json.loads((tmp_path / "health.json").read_text(encoding="utf-8"))["version"] == "3.3.2"


def test_a_swap_that_never_works_still_fails_loudly_and_soon(tmp_path, monkeypatch):
    waits = []
    monkeypatch.setattr(heartbeat.os, "replace", lambda s, d: (_ for _ in ()).throw(PermissionError(5, "denied")))
    monkeypatch.setattr(heartbeat.time, "sleep", waits.append)
    with pytest.raises(PermissionError):
        heartbeat.write_once(tmp_path / "health.json", "3.3.2")
    assert len(waits) == heartbeat.REPLACE_TRIES - 1 and sum(waits) <= 0.75   # never holds the beat thread up for long


def test_other_errors_are_not_retried(tmp_path, monkeypatch):
    calls = []

    def full(src, dst):
        calls.append(1)
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(heartbeat.os, "replace", full)
    with pytest.raises(OSError):
        heartbeat.write_once(tmp_path / "health.json", "3.3.2")
    assert len(calls) == 1


# ------------------------------------------------------------------ background jobs
def test_a_background_job_is_kept_and_let_go_when_done():
    async def main():
        async def work():
            await asyncio.sleep(0)
            return 7
        task = bot._keep(work(), "test job")
        assert task in bot._BACKGROUND                                       # a reference is held while it runs
        assert await task == 7
        await asyncio.sleep(0)
        assert task not in bot._BACKGROUND
    asyncio.run(main())


def test_a_background_job_that_dies_says_so_in_the_log(caplog):
    async def main():
        async def work():
            raise RuntimeError("the pump broke")
        task = bot._keep(work(), "message pump")
        with pytest.raises(RuntimeError):
            await task
        await asyncio.sleep(0)
    with caplog.at_level(logging.ERROR, logger="claudia.bot"):
        asyncio.run(main())
    assert "message pump stopped with an error" in caplog.text and "the pump broke" in caplog.text


def test_a_cancelled_background_job_is_quiet(caplog):
    async def main():
        task = bot._keep(asyncio.sleep(60), "scheduler")
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await asyncio.sleep(0)
        assert task not in bot._BACKGROUND
    with caplog.at_level(logging.ERROR, logger="claudia.bot"):
        asyncio.run(main())
    assert "stopped with an error" not in caplog.text
