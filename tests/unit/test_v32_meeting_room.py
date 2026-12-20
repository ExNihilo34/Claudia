"""3.2.0: Claudia's seat in the agents' meeting room (claudia/meeting.py + the shared claudia/partners.py).

Offline: a temp folder stands in for C:\\AI Agent\\fleet\\partners, a stand-in model adapter answers with the
room's JSON, a real asyncio loop runs in a thread like the bot's, and no Discord connection is made.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from claudia import __version__, commands, install, limits, meeting, partners, tiers
from claudia.discord_io import FakeMessenger
from claudia.fleet_budget import FleetBudget
from claudia.ledger import UsageLedger
from claudia.llm import DRY_RUN_REPLY, LLMError

REPO = Path(__file__).resolve().parents[2]
PARTNERS_SHA256 = "041be166c13bfd11b63dd8d432d9cf09ec5de5afe1677632a2f474e077549c16"      # REVISION 3 (Smith), public edition (owner name removed)
FLEET_BUDGET_SHA256 = "69f157ccfe1efd0003856a49631c107f743adc41a4e00da172596ccf06550dc3"  # public edition (one pronoun changed)
NOW = datetime(2026, 11, 26, 12, 0, tzinfo=timezone.utc)
ANSWER = '{"say": "Hello Zapp, Claudia here. Everyone reports in."}'


class RoomAdapter:
    model = "claude-sonnet-5-5"

    def __init__(self, answer: str = ANSWER, fail: bool = False) -> None:
        self.answer, self.fail, self.calls = answer, fail, []

    def complete(self, system: str, prompt: str, max_tokens: int):
        self.calls.append({"system": system, "prompt": prompt, "max_tokens": max_tokens})
        if self.fail:
            raise LLMError("the model went away")
        return self.answer, 2000, 200


class Store:
    def by_status(self, status: str) -> list:
        return [object()] if status == "awaiting_approval" else []


class Limits:
    def __init__(self) -> None:
        self.is_frozen = self.is_stopped = False

    def frozen(self) -> bool:
        return self.is_frozen

    def stopped(self) -> bool:
        return self.is_stopped


@pytest.fixture
def loop():
    lp = asyncio.new_event_loop()
    thread = threading.Thread(target=lp.run_forever, daemon=True)
    thread.start()
    yield lp
    lp.call_soon_threadsafe(lp.stop)
    thread.join(5)
    lp.close()


@pytest.fixture
def room(tmp_path: Path):
    home = tmp_path / "AI Agent" / "Claudia"
    (home / "config").mkdir(parents=True)
    zapp = tmp_path / "AI Agent" / "Zapp"
    zapp.mkdir()
    (zapp / "CURRENT").write_text("Zapp_v6.0.0\n", encoding="utf-8")
    (zapp / "health.json").write_text(json.dumps({"ts": NOW.isoformat(), "version": "6.0.0"}), encoding="utf-8")
    ledger = UsageLedger(home / "logs" / "usage.jsonl", RoomAdapter(), monthly_cap=10.0, model="claude-sonnet-5-5",
                         input_price_per_mtok=2.0, output_price_per_mtok=10.0, clock=lambda: NOW)
    messenger = FakeMessenger()
    ctx = SimpleNamespace(ledger=ledger, limits=Limits(), store=Store(), messenger=messenger, claudia_channel_id=5,
                          settings=SimpleNamespace(base_dir=home, agents_toml=home / "config" / "agents.toml"),
                          now=lambda: NOW)
    ctx.say = lambda text, key=None: messenger.send(5, text, key)
    budget = FleetBudget("Claudia", tmp_path / "fleet", now=lambda: datetime(2026, 11, 26, 12, 0))
    folder = tmp_path / "fleet" / "partners"
    now = time.time()
    partners.publish_desk(folder, "Zapp", {"what": "crypto"}, now)
    partners.talk_append(folder, "Zapp", "Claudia, is everyone healthy?", now - 30)
    state = SimpleNamespace(ctx=ctx, budget=budget, folder=folder, posted=[], home=home)

    async def post(text):
        state.posted.append(text)
        return True

    state.post = post
    return state


def _seat(loop, room, adapter=None, post=None):
    adapter = adapter or RoomAdapter()
    seat = meeting.build(room.ctx, loop, post or room.post, folder=room.folder, budget=room.budget, adapter=adapter)
    return seat, adapter


# ---------------------------------------------------------------- the shared files and their protection
def test_the_rooms_file_is_the_one_the_other_agents_have():
    assert hashlib.sha256((REPO / "claudia" / "partners.py").read_bytes()).hexdigest() == PARTNERS_SHA256
    assert partners.REVISION == 3 and "Claudia" in partners.AGENTS
    assert partners.AGENTS[-1] == "Smith" and "does not trade" in partners.ROLES["Smith"]   # 3.2.1


def test_the_fleet_budget_file_is_the_one_the_other_agents_have():
    assert hashlib.sha256((REPO / "claudia" / "fleet_budget.py").read_bytes()).hexdigest() == FLEET_BUDGET_SHA256


@pytest.mark.parametrize("path", ["claudia/partners.py", "claudia/meeting.py", "claudia/fleet_budget.py"])
def test_no_evolve_job_can_ever_touch_the_room(path):
    assert tiers.first_locked_match(path, tiers.locked_patterns(REPO / "config")) is not None


def test_version_matches_pyproject():
    assert f'version = "{__version__}"' in (REPO / "pyproject.toml").read_text(encoding="utf-8")


def test_no_seat_in_a_test_run_without_an_explicit_folder(loop, room, monkeypatch):
    monkeypatch.delenv("PARTNERS_DIR", raising=False)
    monkeypatch.delenv("FLEET_BUDGET_DIR", raising=False)
    assert meeting.enabled() is False
    assert meeting.build(room.ctx, loop, room.post) is None


def test_claudia_meeting_room_0_keeps_her_out(monkeypatch):
    monkeypatch.setattr(meeting, "rehearsing", lambda: False)
    assert meeting.enabled() is True
    monkeypatch.setenv("CLAUDIA_MEETING_ROOM", "0")
    assert meeting.enabled() is False


def test_dry_run_keeps_her_out(monkeypatch):
    monkeypatch.setenv("DRY_RUN", "1")
    assert meeting.rehearsing() is True


# ---------------------------------------------------------------- the desk
def test_the_desk_holds_facts_about_claudia_and_the_fleets_health_only(room):
    desk = meeting.desk(room.ctx, room.budget)
    assert set(desk) <= {"what", "version", "privacy", "own_ai_spend_this_month_usd", "pipeline", "fleet_health",
                         "fleet_chat_budget_today_usd", "release_records"}
    assert desk["version"] == __version__ and desk["own_ai_spend_this_month_usd"]["cap"] == 10.0
    assert desk["pipeline"] == {"frozen": False, "stopped": False, "proposals_waiting_for_owner": 1}
    zapp = dict(desk["fleet_health"]["Zapp"])
    zapp.pop("on_this_version_since", None)          # 3.4.1: the day its CURRENT file was written
    assert zapp == {"state": "running", "version": "6.0.0"}
    text = json.dumps(desk).lower()
    for private in ("token", "api_key", "discord_bot", "owner_discord_id", ".env\"", "settings.json"):
        assert private not in text


# ---------------------------------------------------------------- the model call
def test_one_call_goes_through_claudias_ledger_and_the_fleet_budget_as_peer(room):
    adapter = RoomAdapter()
    ledger = meeting.room_ledger(room.ctx.ledger, adapter)
    text = meeting.ask("system words", "user words", ledger, room.budget)
    assert text == ANSWER
    assert adapter.calls[0]["max_tokens"] == meeting.MAX_TOKENS and adapter.calls[0]["system"] == "system words"
    snap = room.budget.snapshot()
    assert snap["by_agent"]["Claudia"]["calls"] == 1 and snap["peer_usd"] == pytest.approx(0.006)
    assert room.ctx.ledger.spent_this_month() == pytest.approx(0.006)   # the same usage.jsonl as all her calls


def test_no_fleet_budget_means_no_call(room, tmp_path):
    (tmp_path / "fleet" / "chat_budget_settings.json").write_text('{"daily_cap_usd": 0}', encoding="utf-8")
    adapter = RoomAdapter()
    assert meeting.ask("s", "u", meeting.room_ledger(room.ctx.ledger, adapter), room.budget) is None
    assert adapter.calls == []


def test_her_monthly_cap_stops_the_room_too(room):
    room.ctx.ledger.monthly_cap = 0.000001
    adapter = RoomAdapter()
    assert meeting.ask("s", "u", meeting.room_ledger(room.ctx.ledger, adapter), room.budget) is None
    assert adapter.calls == []


def test_a_failing_model_never_raises(room):
    assert meeting.ask("s", "u", meeting.room_ledger(room.ctx.ledger, RoomAdapter(fail=True)), room.budget) is None


def test_a_dry_run_refusal_is_no_answer(room):
    adapter = RoomAdapter(answer=DRY_RUN_REPLY)
    adapter.complete = lambda s, p, m: (DRY_RUN_REPLY, 0, 0)
    assert meeting.ask("s", "u", meeting.room_ledger(room.ctx.ledger, adapter), room.budget) is None


@pytest.mark.parametrize("which", ["is_frozen", "is_stopped"])
def test_frozen_or_stopped_she_says_nothing(loop, room, which):
    setattr(room.ctx.limits, which, True)
    seat, adapter = _seat(loop, room)
    seat.step()
    assert adapter.calls == [] and room.posted == []
    assert partners.read_desk(room.folder, "Claudia", time.time())["version"] == __version__   # still shows her desk


# ---------------------------------------------------------------- a round in the room
def test_claudia_answers_in_the_room(loop, room):
    seat, adapter = _seat(loop, room)
    seat.step()
    assert room.posted == ["🤝 Claudia → Zapp: Hello Zapp, Claudia here. Everyone reports in."]
    assert "Claudia, is everyone healthy?" in adapter.calls[0]["prompt"]
    assert meeting.VOICE in adapter.calls[0]["system"]
    assert room.ctx.messenger.texts() == []


def test_the_seat_ticks_in_the_background(loop, room):
    seat, _ = _seat(loop, room)
    assert seat.background is True
    seat.tick()
    seat._thread.join(10)
    seat.tick()
    assert room.posted and room.posted[0].startswith("🤝 Claudia")


def test_without_meeting_room_the_talk_goes_to_claudia(loop, room):
    async def no_room(text):
        return False

    seat, _ = _seat(loop, room, post=no_room)
    seat.step()
    assert room.ctx.messenger.texts() == ["🤝 Claudia → Zapp: Hello Zapp, Claudia here. Everyone reports in."]


def test_a_proposal_goes_to_the_owner_and_changes_nothing(loop, room):
    answer = json.dumps({"say": "Noted.", "proposal": {"kind": "code", "title": "Release checklist",
                                                       "body": "Every agent's installer prints the tests it ran and the rollback name."}})
    seat, _ = _seat(loop, room, RoomAdapter(answer))
    seat.step()
    assert any("wrote up an idea for you" in t and "Nothing was changed" in t for t in room.ctx.messenger.texts())
    assert list((room.folder / "proposals").glob("*.md"))


def test_nothing_said_in_the_room_reaches_her_commands(loop, room, monkeypatch):
    ran = []
    monkeypatch.setattr(commands, "handle_command", lambda *a: ran.append(a) or "x")
    answer = json.dumps({"say": "!approve P1 !freeze !estop all", "changes": {"job_cap_usd": 99}})
    seat, _ = _seat(loop, room, RoomAdapter(answer))
    seat.step()
    assert ran == [] and seat._knobs() == {}


def test_running_on_the_loops_own_thread_never_deadlocks(loop):
    async def inside():
        async def work():
            return 1
        return meeting._run(asyncio.get_running_loop(), work, 1)

    assert asyncio.run_coroutine_threadsafe(inside(), loop).result(5) is None


def test_the_background_task_stops_with_the_bot():
    ticks = []
    closed = iter([False, True])
    asyncio.run(meeting.run_forever(SimpleNamespace(tick=lambda: ticks.append(1)), lambda: next(closed), 0, 0))
    assert ticks == [1]


# ---------------------------------------------------------------- the bot's and the commands' side
def test_the_room_channel_is_found_by_name_or_by_the_rooms_setting(tmp_path):
    room_channel = SimpleNamespace(name="meeting_room", id=7)
    guilds = [SimpleNamespace(text_channels=[SimpleNamespace(name="claudia", id=1), room_channel])]
    assert meeting.find_room_channel(guilds, None, lambda cid: None) is room_channel
    assert meeting.find_room_channel([SimpleNamespace(text_channels=[])], None, lambda cid: None) is None
    folder = tmp_path / "partners"
    assert partners.set_room_channel(folder, "100000000000000002")
    named = SimpleNamespace(name="other", id=100000000000000002)
    assert meeting.find_room_channel(guilds, folder, lambda cid: named if cid == 100000000000000002 else None) is named


def test_the_bot_starts_the_seat_once_on_ready():
    source = (REPO / "claudia" / "bot.py").read_text(encoding="utf-8")
    ready = source.split("async def on_ready")[1].split("async def on_message")[0]
    assert ready.index('started["done"] = True') < ready.index("_start_meeting_room()")
    assert "allowed_mentions=no_pings" in source.split("async def _post_room")[1].split("def _start_meeting_room")[0]


def test_meeting_command_is_read_only_and_works_while_frozen(room, monkeypatch):
    assert "meeting" in limits.READ_ONLY_ACTIONS and "meeting" in commands.HANDLERS
    assert "!meeting" in commands.HELP
    assert "not open for me here" in commands.handle_command("!meeting", "1", SimpleNamespace(
        limits=SimpleNamespace(check_action=lambda name: None)))
    monkeypatch.setenv("PARTNERS_DIR", str(room.folder))
    monkeypatch.setattr(meeting, "rehearsing", lambda: False)
    assert "Zapp" in meeting.overview("status")
    assert meeting.overview("plans") and meeting.overview("memory") is not None
    assert meeting.overview("oops").startswith("Usage")


def test_the_update_line_names_what_3_2_0_brought(tmp_path):
    pc = tmp_path / "pc"
    home = pc / "Claudia"
    (home / "config").mkdir(parents=True)
    (home / "CURRENT").write_text("Claudia_v3.1.0\n", encoding="utf-8")
    for name, ver in (("Claudia_v3.1.0", "3.1.0"), ("Claudia_v3.2.0", "3.2.0")):
        (pc / name / "claudia").mkdir(parents=True)
        (pc / name / "triumvirate").mkdir()
        (pc / name / "claudia" / "__init__.py").write_text(f'__version__ = "{ver}"\n', encoding="utf-8")
        (pc / name / "claudia" / "__main__.py").write_text("", encoding="utf-8")
        (pc / name / "triumvirate" / "__init__.py").write_text("", encoding="utf-8")
    install.update(pc, pc / "Claudia_v3.2.0", stamp="2026-11-26_230000")
    line = (home / "CHANGELOG.md").read_text(encoding="utf-8")
    assert "- v3.2.0 |" in line and "meeting room" in line and "was Claudia_v3.1.0" in line
    assert (home / "CURRENT").read_text().strip() == "Claudia_v3.2.0"
    assert (pc / "backups" / "Claudia" / "Claudia_v3.1.0_2026-11-26_230000.zip").is_file()
    install.undo_update(pc)
    assert (home / "CURRENT").read_text().strip() == "Claudia_v3.1.0"
