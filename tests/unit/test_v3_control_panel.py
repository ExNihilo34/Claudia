"""3.0.0: live fleet discovery, tailored status cards, all-source change tracking, emergency stops,
the new Discord commands and the fleet watch. Everything runs against a made-up fleet in a temp folder."""

from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from claudia import auth, builds, changes, commands, config, emergency, fleet, telemetry, tiers
from claudia.limits import LimitError, Limits
from claudia.watch import FleetWatch

NOW = datetime(2026, 11, 26, 2, 35, tzinfo=timezone.utc)


def _health(path: Path, version: str, age_s: float = 30.0, pid: int = 4242) -> None:
    ts = (NOW - timedelta(seconds=age_s)).isoformat()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"ts": ts, "timestamp": ts, "version": version, "pid": pid}), encoding="utf-8")


@pytest.fixture()
def world(tmp_path: Path) -> Path:
    """A fleet folder shaped like the real one: four agents with four different folder layouts."""
    root = tmp_path / "AI Agent"
    # Zapp: home\releases\Zapp_vX, CURRENT holds an absolute path, stale old heartbeat left in the home
    zapp = root / "Zapp"
    rel = zapp / "releases" / "Zapp_v5.17.0"
    rel.mkdir(parents=True)
    (zapp / "releases" / "Zapp_v5.16.0").mkdir()
    (zapp / "releases" / "Zapp_v5.18.0").mkdir()
    (zapp / "CURRENT").write_text(str(rel) + "\n", encoding="utf-8")
    _health(zapp / "health.json", "5.4.0", age_s=6 * 86400)
    _health(rel / "health.json", "5.17.0")
    (zapp / "CHANGELOG.md").write_text(
        "- v5.16.0 | 2026-11-25 | Zapp 5.16.0 (built in Claude chat; = 5.15.0 + an example change). NOT deployed.\n"
        "- settings | 2026-11-25 | live Zapp 5.14.0, hourly checks switched on\n"
        "- v5.17.0 | 2026-11-26 | Zapp 5.17.0 (built in Claude chat; = 5.16.0 + a switch). NOT deployed.\n",
        encoding="utf-8")
    # Meowth: versions inside the home, relative CURRENT, heartbeat in the home
    meowth = root / "Meowth"
    (meowth / "Meowth_v1.9.2").mkdir(parents=True)
    (meowth / "CURRENT").write_text("Meowth_v1.9.2", encoding="utf-8")
    _health(meowth / "health.json", "1.9.2")
    (meowth / "CHANGELOG.md").write_text(
        "# Meowth changelog\n\n- v1.9.2 | 2026-11-25 | chat-20260101-example-1.9.2 | Fix for the rebalance window.\n", encoding="utf-8")
    # Key: the home is itself a versioned folder; code is a sibling
    key = root / "Key_v1.0.0"
    key.mkdir()
    (root / "Key_v2.1.0").mkdir()
    (key / "CURRENT").write_text("Key_v2.1.0", encoding="utf-8")
    _health(root / "Key_v2.1.0" / "health.json", "2.1.0")
    (key / "CHANGELOG.md").write_text(
        "- v2.1.0 | 2026-11-20 | P20261120-24bf8b | Key 2.1.0 (built in Claude Code on the owner's request; chat cap)\n", encoding="utf-8")
    # NineS: sibling code folder, heartbeat gone quiet
    nines = root / "NineS"
    (nines / "logs").mkdir(parents=True)
    (root / "NineS_v1.4.0").mkdir()
    (nines / "CURRENT").write_text("NineS_v1.4.0", encoding="utf-8")
    _health(root / "NineS_v1.4.0" / "health.json", "1.4.0", age_s=3600)
    (nines / "CHANGELOG.md").write_text("- v1.4.0 | 2026-11-20 | P20261120-60f82e | reply metrics\n", encoding="utf-8")
    (nines / "logs" / "metrics.jsonl").write_text("\n".join(
        json.dumps({"ts": (NOW - timedelta(hours=h)).timestamp(), "metric": "reply_seconds", "seconds": s})
        for h, s in ((2, 4.0), (30, 6.0), (50, 8.0), (400, 99.0))), encoding="utf-8")
    # Claudia's home
    home = root / "Claudia"
    (home / "config").mkdir(parents=True)
    (home / "evolve").mkdir()
    (home / "config" / "agents.toml").write_text("\n".join(
        f"[agents.{n}]\nfolder = '{p}'\n" for n, p in (("Zapp", zapp), ("Meowth", meowth), ("Key", key), ("NineS", nines), ("Claudia", home))),
        encoding="utf-8")
    (home / "evolve" / "deploys.json").write_text(json.dumps({"NineS": {
        "old_version": "1.3.1", "new_version": "1.4.0", "proposal_id": "P20261120-60f82e",
        "deployed_at": "2026-11-20T04:14:53+00:00"}}), encoding="utf-8")
    (home / "state.json").write_text(json.dumps({"frozen": False, "in_flight": None, "evolve_history": [
        {"agent": "NineS", "ts": "2026-11-20T04:00:00+00:00", "cost": 3.5}]}), encoding="utf-8")
    _health(home / "health.json", "3.0.0")
    # shared fleet files
    partners = root / "fleet" / "partners"
    partners.mkdir(parents=True)
    (partners / "desk_Zapp.json").write_text(json.dumps({"agent": "Zapp", "time": NOW.timestamp() - 20, "desk": {
        "version": "5.17.0", "mode": "live", "strategy": "breakout", "in_positions_usd": 1000.0,
        "cash_to_spend_usd": 400.0, "today": {"realized_usd": -3.5, "buys": 1}, "last_7_days_realized_usd": 12,
        "buying_blocked_because": "daily loss limit reached", "btc_usd": 50000.0, "coins_watched": 92,
        "owners_limits": {"budget_usd": 1000.0, "max_order_usd": 100.0, "max_buys_per_day": 10, "daily_loss_limit_pct": 3.0},
        "positions": [{"coin": "AAA", "usd": 100.0, "pnl_pct": -3.49}],
        "last_closed_trades": [{"coin": "BBB", "pnl_usd": -5.0, "why": "Trend over"}]}}), encoding="utf-8")
    (partners / "desk_Meowth.json").write_text(json.dumps({"agent": "Meowth", "time": NOW.timestamp() - 600, "desk": {
        "version": "1.9.2", "mode": "live", "not_trading_because": None, "buying_power_usd": 0.04,
        "invested_usd": 2000.0, "equity_usd": 2000.04, "lifetime_income_usd": 0.0, "open_orders": 0,
        "waiting_for_owners_approval": 2, "next_rebalance": "Tue 01 Dec", "next_trading_window": "Fri 27 Nov",
        "positions": [{"fund": "FUNDA", "usd": 300.0}, {"fund": "FUNDB", "usd": 100.0}],
        "owners_limits": {"max_order_usd": 100.0, "max_orders_per_day": 10}}}), encoding="utf-8")
    (partners / "changes.jsonl").write_text(json.dumps({
        "time": NOW.timestamp() - 7200, "agent": "Zapp", "changes": {"repeat_mode": 3}, "before": {"repeat_mode": 2},
        "why": "only add after a 5% rise"}) + "\n", encoding="utf-8")
    (root / "fleet" / "chat_budget.json").write_text(json.dumps(
        {"day": "2026-11-25", "by_agent": {"Zapp": {"calls": 11, "usd": 0.0635}}}), encoding="utf-8")
    settings_backups = root / "backups" / "Zapp" / "settings"
    settings_backups.mkdir(parents=True)
    (settings_backups / "coin_settings_2026-11-24_101500.json").write_text("{}", encoding="utf-8")
    (root / "Apps").mkdir()
    (root / "Apps" / "CURRENT").write_text("FleetApps_v1.1.0", encoding="utf-8")
    return root


def _fleet(root: Path):
    return fleet.discover(root, root / "Claudia" / "config" / "agents.toml", now=NOW)


# ------------------------------------------------------------------ live discovery
def test_versions_come_from_the_agents_own_files_in_every_layout(world):
    got = {a.name: a for a in _fleet(world)}
    assert set(got) == {"Zapp", "Meowth", "Key", "NineS", "Claudia"}          # Apps has a CURRENT but is no agent
    assert got["Zapp"].version == "5.17.0" and got["Zapp"].code.name == "Zapp_v5.17.0"
    assert got["Zapp"].state == "running"                                     # the fresh heartbeat wins over the stale one
    assert got["Meowth"].version == "1.9.2" and got["Meowth"].code == world / "Meowth" / "Meowth_v1.9.2"
    assert got["Key"].version == "2.1.0" and got["Key"].code == world / "Key_v2.1.0"
    assert got["NineS"].state == "not responding" and got["NineS"].version == "1.4.0"
    assert [a.name for a in _fleet(world)][:2] == ["Zapp", "Meowth"]           # money first


def test_a_built_but_not_switched_on_version_is_flagged(world):
    zapp = fleet.find(_fleet(world), "zapp")
    assert zapp.newest_on_disk == "5.18.0"
    assert any("5.18.0 is built but not switched on" in f for f in zapp.flags)


def test_an_agent_nobody_registered_is_still_found(world):
    new = world / "Scout"
    (new / "Scout_v0.1.0").mkdir(parents=True)
    (new / "CURRENT").write_text("Scout_v0.1.0", encoding="utf-8")
    _health(new / "Scout_v0.1.0" / "health.json", "0.1.0")
    scout = fleet.find(_fleet(world), "Scout")
    assert scout is not None and scout.version == "0.1.0" and not scout.registered and scout.running


def test_windows_absolute_current_that_moved_is_found_by_folder_name(world):
    (world / "Zapp" / "CURRENT").write_text(r"C:\Old Place\Zapp\releases\Zapp_v5.17.0", encoding="utf-8")
    assert fleet.resolve_current(world / "Zapp") == world / "Zapp" / "releases" / "Zapp_v5.17.0"


def test_unreadable_files_never_raise(world):
    (world / "Zapp" / "releases" / "Zapp_v5.17.0" / "health.json").write_text("{not json", encoding="utf-8")
    (world / "fleet" / "partners" / "desk_Zapp.json").write_text("[]", encoding="utf-8")
    zapp = fleet.find(_fleet(world), "zapp")
    assert zapp.state == "not responding"                                     # only the 6-day-old heartbeat is left
    card = telemetry.card(zapp, world, now=NOW)
    assert card["tone"] == "bad" and any("desk file is missing" in a for a in card["alerts"])


# ------------------------------------------------------------------ tailored cards
def test_each_agent_gets_its_own_kind_of_card(world):
    cards = {c["name"]: c for c in telemetry.cards(_fleet(world), world, now=NOW)}
    z = dict(cards["Zapp"]["rows"])
    assert "LIVE | breakout" in cards["Zapp"]["headline"] and "-$3.50" in cards["Zapp"]["headline"]
    assert z["Buying"].startswith("BLOCKED: daily loss limit") and cards["Zapp"]["tone"] == "warn"
    assert z["Cash to spend"] == "$400.00" and "AAA $100.00 (-3.5%)" in z["Open positions (1)"]
    assert z["Chat spend"].startswith("$0.06 in 11 replies")
    m = dict(cards["Meowth"]["rows"])
    assert m["Waiting for your approval"] == "2" and any("waiting for your approval" in a for a in cards["Meowth"]["alerts"])
    assert m["Largest holdings"].startswith("FUNDA $300.00")
    n = dict(cards["NineS"]["rows"])
    assert n["Replies, last 7 days"] == "3" and n["Typical reply time (7 days)"] == "6.0 s"
    assert cards["NineS"]["tone"] == "bad" and "No heartbeat for 60 min" in cards["NineS"]["alerts"][0]
    assert dict(cards["Claudia"]["rows"])["Builds through me, last 7 days"] == "1 for $3.50"
    assert cards["Zapp"]["can_estop"] and cards["Meowth"]["can_estop"] and not cards["Key"]["can_estop"]
    text = telemetry.discord_summary(list(cards.values()))
    assert "Zapp 5.17.0" in text and "NineS 1.4.0" in text and len(text) <= 1900


# ------------------------------------------------------------------ change tracking
def test_changes_are_collected_from_every_source_and_say_where_they_were_made(world):
    agents = _fleet(world)
    found = changes.collect(agents, world, world / "Claudia")
    by = {(c.agent, c.kind, c.version): c for c in found}
    assert by[("Zapp", "release", "5.17.0")].where == "a Claude chat"
    assert by[("Zapp", "release", "5.17.0")].status == "running now"     # the changelog said NOT deployed
    assert by[("Key", "release", "2.1.0")].where == "Claude Code"
    assert by[("NineS", "release", "1.4.0")].where == "Claudia (Evolve)"
    assert by[("Meowth", "release", "1.9.2")].where == "a Claude chat"
    assert by[("Zapp", "own-tweak", "")].where.startswith("the agent itself") and "repeat_mode 2 -> 3" in by[("Zapp", "own-tweak", "")].title
    assert by[("Zapp", "app-edit", "")].when == datetime(2026, 11, 24, 10, 15, tzinfo=timezone.utc)
    undocumented = by[("Zapp", "undocumented", "5.18.0")]
    assert "newer than what is running" in undocumented.title
    assert ("Key", "undocumented", "1.0.0") not in by                              # a home folder is not a release
    assert found == sorted(found, key=lambda c: c.when, reverse=True)
    s = changes.summary(found, now=NOW)
    assert s["by_where"]["a Claude chat"] == 3 and s["by_where"]["Claudia (Evolve)"] == 1
    assert "Changes to Zapp" in changes.discord_text(found, agent="Zapp", now=NOW)
    line = "- v1.9.0 | 2026-11-25 | project-thread-example-1.9.0 | Meowth 1.9.0 (built and installed by Claude)"
    (world / "Meowth" / "CHANGELOG.md").write_text(line + "\n", encoding="utf-8")
    thread = changes.from_changelog("Meowth", world / "Meowth" / "CHANGELOG.md")[0]
    assert thread.where == "a Claude project thread" and thread.ref == "project-thread-example-1.9.0" and thread.version == "1.9.0"


def test_each_change_is_announced_once_and_old_news_is_not_flooded(world):
    agents = _fleet(world)
    path = world / "Claudia" / "evolve" / "changes_seen.json"
    store = changes.SeenStore(path)
    assert store.new(changes.collect(agents, world, world / "Claudia")) == []      # first run only memorises
    with (world / "Meowth" / "CHANGELOG.md").open("a", encoding="utf-8") as fh:
        fh.write("- v1.9.3 | 2026-11-26 | chat-20260102-example-1.9.3 | New thing.\n")
    store = changes.SeenStore(path)
    fresh = store.new(changes.collect(agents, world, world / "Claudia"))
    assert [c.version for c in fresh] == ["1.9.3"]
    store.mark(fresh)
    assert changes.SeenStore(path).new(changes.collect(agents, world, world / "Claudia")) == []


# ------------------------------------------------------------------ emergency stops
def test_zapp_stop_writes_only_zapps_own_request_file(world):
    before = {p for p in world.rglob("*") if p.is_file()}
    result = emergency.estop("zapp", world / "Zapp", by="Owner", reason="test", now=NOW)
    after = {p for p in world.rglob("*") if p.is_file()}
    assert after - before == {world / "Zapp" / "data" / "control" / "stop.request"}
    assert result.ok and "Nothing is sold" in result.message and "I cannot start it" in result.message
    assert "emergency stop from Owner: test" in result.path.read_text(encoding="utf-8")
    assert any(f.startswith("STOP requested") for f in fleet.find(_fleet(world), "zapp").flags)


def test_meowth_halt_matches_meowths_own_format_and_keeps_the_first_reason(world):
    result = emergency.estop("meowth", world / "Meowth", by="Owner via Claudia", reason="first", now=NOW)
    halt = world / "Meowth" / "HALT"
    assert halt.read_text(encoding="utf-8") == "Halted by Owner via Claudia at 2026-11-26T02:35:00+00:00: first\n"
    assert "no buys and no sells" in result.message
    again = emergency.estop("meowth", world / "Meowth", by="someone", reason="second", now=NOW)
    assert again.already and "first" in halt.read_text(encoding="utf-8")
    card = telemetry.card(fleet.find(_fleet(world), "meowth"), world, now=NOW)
    assert card["tone"] == "bad" and card["alerts"][0].startswith("HALTED: Halted by Owner via Claudia")
    assert dict(card["rows"])["Trading"] == "STOPPED: halted"


def test_there_is_no_estop_for_other_agents_and_no_way_to_undo_one(world):
    with pytest.raises(emergency.EstopError):
        emergency.estop("key", world / "Key_v1.0.0")
    with pytest.raises(emergency.EstopError):
        emergency.estop("zapp", world / "NoSuchFolder")
    assert not [n for n in dir(emergency) if any(w in n.lower() for w in ("unhalt", "resume", "start", "lift", "clear", "sell", "order"))]


def test_dry_run_estop_writes_nothing(world):
    result = emergency.estop("meowth", world / "Meowth", dry_run=True)
    assert result.dry_run and not (world / "Meowth" / "HALT").exists()


# ------------------------------------------------------------------ Discord commands
class _State:
    def __init__(self, frozen=False):
        self._frozen = frozen

    def get(self, key, default=None):
        return {"frozen": self._frozen}.get(key, default)

    def is_frozen(self):
        return self._frozen

    @property
    def frozen(self):
        return self._frozen


def _ctx(world: Path, monkeypatch, *, frozen=False, stop_file=False, dry_run=False):
    monkeypatch.setenv("OWNER_DISCORD_ID", "111")
    home = world / "Claudia"
    if stop_file:
        (home / "STOP").write_text("x", encoding="utf-8")
    settings = SimpleNamespace(base_dir=home, agents_toml=home / "config" / "agents.toml", dry_run=dry_run,
                               backups_dir=world / "backups", triumvirate_runs_dir=world / "Triumvirate_runs",
                               stop_file=home / "STOP")
    said: list[str] = []
    limits = SimpleNamespace(check_action=lambda name: _check(name, frozen, stop_file))
    ctx = commands.Context(settings=settings, registry=None, store=None, state=None, limits=limits,
                           clock=lambda: NOW)
    ctx.say = lambda text, key=None: said.append(text)          # type: ignore[method-assign]
    ctx.said = said                                             # type: ignore[attr-defined]
    return ctx


def _check(name, frozen, stopped):
    from claudia.limits import FROZEN_ALLOWED, READ_ONLY_ACTIONS
    if stopped and name not in READ_ONLY_ACTIONS:
        raise LimitError("stopped")
    if frozen and name not in FROZEN_ALLOWED:
        raise LimitError("frozen")


def test_estop_is_owner_only(world, monkeypatch):
    ctx = _ctx(world, monkeypatch)
    reply = commands.handle_command("!estop all", "999", ctx)
    assert "only the owner" in reply
    assert not (world / "Meowth" / "HALT").exists() and not (world / "Zapp" / "data").exists()
    assert auth.requires_owner("estop")


def test_estop_all_stops_both_even_when_frozen_and_stopped(world, monkeypatch):
    ctx = _ctx(world, monkeypatch, frozen=True, stop_file=True)
    assert commands.handle_command("!evolve Key: x", "111", ctx).startswith("Refused")
    reply = commands.handle_command("!estop all", "111", ctx)
    assert "EMERGENCY STOP sent to Zapp" in reply and "EMERGENCY HALT set for Meowth" in reply
    assert (world / "Meowth" / "HALT").is_file() and (world / "Zapp" / "data" / "control" / "stop.request").is_file()


def test_estop_needs_a_clear_target_and_respects_dry_run(world, monkeypatch):
    ctx = _ctx(world, monkeypatch, dry_run=True)
    assert commands.handle_command("!estop", "111", ctx).startswith("Usage: !estop zapp")
    assert commands.handle_command("!estop key", "111", ctx).startswith("Usage")
    assert "DRY RUN" in commands.handle_command("!estop meowth", "111", ctx)
    assert not (world / "Meowth" / "HALT").exists()


def test_fleet_changes_and_builds_commands_answer_anyone(world, monkeypatch):
    ctx = _ctx(world, monkeypatch)
    assert "Zapp 5.17.0" in commands.handle_command("!fleet", "999", ctx)
    assert "Cash to spend: $400.00" in commands.handle_command("!fleet zapp", "999", ctx)
    assert "No agent named" in commands.handle_command("!fleet nobody", "999", ctx)
    assert "a Claude chat" in commands.handle_command("!changes", "999", ctx)
    assert "Changes to Meowth" in commands.handle_command("!changes meowth", "999", ctx)
    assert "No builds recorded yet" in commands.handle_command("!builds", "999", ctx)
    for word in ("!fleet", "!changes", "!builds", "!estop"):
        assert word in commands.HELP


def test_real_limits_never_block_estop(tmp_path):
    from claudia import limits as limits_mod
    assert "estop" in limits_mod.READ_ONLY_ACTIONS and "estop" in limits_mod.FROZEN_ALLOWED
    assert "evolve" not in limits_mod.FROZEN_ALLOWED and "set" not in limits_mod.READ_ONLY_ACTIONS


# ------------------------------------------------------------------ builder inside Claudia
def test_builder_is_claudias_own_folder_and_old_setting_is_ignored(monkeypatch):
    monkeypatch.delenv("CLAUDIA_BUILDER_DIR", raising=False)
    monkeypatch.setenv("TRIUMVIRATE_DIR", r"C:\AI Agent\Triumvirate")
    own = Path(config.__file__).resolve().parent.parent
    assert config.triumvirate_dir() == own and (own / "triumvirate" / "__init__.py").is_file()
    assert config.builder_is_builtin()
    # a blank CLAUDIA_BUILDER_DIR never points anywhere else: it means the bundled builder
    monkeypatch.setenv("CLAUDIA_BUILDER_DIR", "")
    assert config.triumvirate_dir() == own
    monkeypatch.setenv("CLAUDIA_BUILDER_DIR", "   ")
    assert config.triumvirate_dir() == own


def test_builder_reads_its_settings_from_claudias_home(tmp_path, monkeypatch):
    from triumvirate import config as bcfg
    home = tmp_path / "Claudia"
    (home / "config").mkdir(parents=True)
    (home / "config" / "triumvirate.toml").write_text(bcfg.DEFAULT_CONFIG.read_text(encoding="utf-8"), encoding="utf-8")
    monkeypatch.setenv("CLAUDIA_HOME", str(home))
    assert bcfg.default_config() == home / "config" / "triumvirate.toml"
    cfg = bcfg.load_config(bcfg.default_config())
    assert cfg.app_root == home
    monkeypatch.setenv("CLAUDIA_HOME", str(tmp_path / "Empty"))
    assert bcfg.default_config() == bcfg.DEFAULT_CONFIG


def test_claudias_code_and_the_builder_are_locked_in_code(tmp_path):
    (tmp_path / "locked.toml").write_text('[locked]\npatterns = ["**/zapp_settings.json"]\n', encoding="utf-8")
    pats = tiers.locked_patterns(tmp_path)
    assert "**/zapp_settings.json" in pats
    for path in (r"C:\AI Agent\Claudia_v3.0.0\claudia\emergency.py", r"C:\AI Agent\Claudia_v3.0.0\triumvirate\llm.py",
                 r"C:\AI Agent\Claudia\config\triumvirate.toml"):
        assert tiers.first_locked_match(path, pats), path
    assert tiers.first_locked_match(r"C:\AI Agent\NineS_v1.4.0\services\chat.py", pats) is None


def test_builder_scrubs_every_secret_in_the_environment(monkeypatch):
    from triumvirate.llm import redact_keys
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "plain-looking-value-12345")
    monkeypatch.setenv("ORDINARY_SETTING", "another-plain-value-12345")
    text, n = redact_keys("token plain-looking-value-12345 and another-plain-value-12345")
    assert "plain-looking-value-12345" not in text.replace("another-plain-value-12345", "") and n >= 1
    assert "another-plain-value-12345" in text


def test_builds_view_reads_runs_spend_and_caps(tmp_path):
    home = tmp_path / "Claudia"
    (home / "config").mkdir(parents=True)
    (home / "memory").mkdir()
    (home / "config" / "triumvirate.toml").write_text('[weekly]\nreset_day = "monday"\n[weekly_limits_usd]\n"model-a" = 20.0\n', encoding="utf-8")
    now = datetime(2026, 11, 26, 12, 0)
    (home / "memory" / "usage.jsonl").write_text("\n".join(json.dumps(r) for r in (
        {"ts": "2026-11-24T10:00:00", "run_id": "r1", "model": "model-a", "cost_usd": 1.25},
        {"ts": "2026-11-25T10:00:00", "run_id": "r1", "model": "model-b", "cost_usd": 0.75},
        {"ts": "2026-11-20T10:00:00", "run_id": "r0", "model": "model-a", "cost_usd": 9.0},
        {"ts": "2026-11-25T11:00:00", "run_id": "r1", "model": "model-a", "cost_usd": 5.0, "mock": True})), encoding="utf-8")
    (home / "memory" / "lessons.json").write_text(json.dumps([{"text": "x"}, {"text": "y"}]), encoding="utf-8")
    runs_dir = tmp_path / "Triumvirate_runs"
    (runs_dir / "r1").mkdir(parents=True)
    (runs_dir / "r1" / "state.json").write_text(json.dumps({"run_id": "r1", "status": "escalated", "stage": "verify",
        "spec": {"name": "NineS", "version": "1.5.0"}, "escalation": {"reason": "tests keep failing"}}), encoding="utf-8")
    week = builds.weekly_spend(home, now=now)
    assert week["total"] == 2.0 and ("model-a", 1.25, 20.0) in week["models"] and week["week_start"] == "2026-11-23"
    run = builds.runs(runs_dir, home)[0]
    assert run["agent"] == "NineS" and run["cost"] == 2.0 and run["escalation"] == "tests keep failing"
    text = builds.discord_text(home, runs_dir, now=now)
    assert "model-a: $1.25 of $20.00 weekly cap" in text and "needs you: tests keep failing" in text and "Lessons learned so far: 2" in text


# ------------------------------------------------------------------ fleet watch
def test_watch_reports_outages_stops_and_outside_changes_once(world, monkeypatch):
    ctx = _ctx(world, monkeypatch)
    watch = FleetWatch()
    first = watch.tick(ctx, NOW)
    assert first == []                                                             # 3.3.1: no red in the first 6 minutes
    assert watch.tick(ctx, NOW + timedelta(minutes=1)) == []
    beat = (NOW + timedelta(minutes=6)).isoformat()                                # the healthy agents keep beating
    for name, v in (("Zapp/releases/Zapp_v5.17.0", "5.17.0"), ("Meowth", "1.9.2"), ("Key_v2.1.0", "2.1.0")):
        (world / name / "health.json").write_text(json.dumps({"ts": beat, "version": v, "pid": 4242}), encoding="utf-8")
    after_quiet = watch.tick(ctx, NOW + timedelta(minutes=6))
    assert len(after_quiet) == 1 and "NineS is not responding" in after_quiet[0]  # then only what is down
    # someone halts Meowth in its own window, NineS comes back on a new version, a chat ships a release
    (world / "Meowth" / "HALT").write_text("Halted by owner at x: checking\n", encoding="utf-8")
    later = NOW + timedelta(minutes=11)
    for name, v in (("Zapp/releases/Zapp_v5.17.0", "5.17.0"), ("Meowth", "1.9.2"), ("Key_v2.1.0", "2.1.0"), ("NineS_v1.4.0", "1.4.1")):
        ts = later.isoformat()
        (world / name / "health.json").write_text(json.dumps({"ts": ts, "version": v, "pid": 1}), encoding="utf-8")
    with (world / "Key_v1.0.0" / "CHANGELOG.md").open("a", encoding="utf-8") as fh:
        fh.write("- v2.2.0 | 2026-11-26 | Key 2.2.0 (built in Claude chat on the owner's request; = 2.1.0 + x)\n")
    said = watch.tick(ctx, later)
    joined = "\n".join(said)
    assert "NineS 1.4.1 is back" in joined and "Meowth: HALTED: Halted by owner" in joined
    assert "Noticed 1 change(s) made outside me" in joined and "Key 2.2.0" in joined
    assert watch.tick(ctx, later + timedelta(minutes=2)) == []
    (world / "Meowth" / "HALT").unlink()
    assert any("no longer set" in s for s in watch.tick(ctx, later + timedelta(minutes=3)))
    # everyone's heartbeat is now old (3.3.1: the next pass is within 10 minutes, so the PC did not sleep)
    quiet = watch.tick(ctx, later + timedelta(minutes=10))
    assert sum("is not responding" in s for s in quiet) == 4 and not any("Noticed" in s for s in quiet)


def test_watch_runs_from_the_scheduler_even_when_stopped(world, monkeypatch):
    from claudia import bot
    ctx = _ctx(world, monkeypatch, stop_file=True)
    ctx.limits = SimpleNamespace(stopped=lambda: True)
    import claudia.watch as watch_mod
    monkeypatch.setattr(watch_mod, "_WATCHERS", {})
    bot.scheduler_tick(ctx, None, NOW)
    bot.scheduler_tick(ctx, None, NOW + timedelta(minutes=6))       # 3.3.1: reds wait out the 6-minute quiet time
    assert any("NineS is not responding" in s for s in ctx.said)
