"""Unit tests for R15 (7-day measurement), R17 (answers from local files) and R20 (doctor)."""

from __future__ import annotations

import json
import os
import socket
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

from claudia import heartbeat
from claudia.discord_io import FakeMessenger
from claudia.proposals import Proposal, ProposalStore


# --------------------------------------------------------------------------- helpers

METRIC = "orders_per_day"
NOW = datetime(2026, 11, 20, 12, 0, tzinfo=timezone.utc)
DEPLOYED = NOW - timedelta(days=8)


@pytest.fixture(autouse=True)
def no_network(monkeypatch: pytest.MonkeyPatch) -> None:
    """Any attempt to open a network connection fails the test loudly."""

    def refuse(*_a: Any, **_k: Any) -> None:
        raise AssertionError("network access attempted in a unit test")

    monkeypatch.setattr(socket, "create_connection", refuse)
    monkeypatch.setattr(socket.socket, "connect", refuse)


def _toml_path(p: Path) -> str:
    return p.as_posix()


def _make_home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    home = tmp_path / "home"
    config = home / "config"
    config.mkdir(parents=True)
    fleet = tmp_path / "fleet"
    key = fleet / "Key"
    key.mkdir(parents=True)
    start = key / "start_key.bat"
    start.write_text("@echo off\r\n", encoding="utf-8")
    metrics = key / "logs" / "metrics.jsonl"
    metrics.parent.mkdir()
    metrics.write_text("", encoding="utf-8")

    (config / "agents.toml").write_text(
        f"""
[agents.Key]
folder = "{_toml_path(key)}"
start_command = "{_toml_path(start)}"
channel_id = 111111111111111111
bot_user_id = 222222222222222222
tier_floor = 0
side_effect_tier = 1
version = "1.0.0"

[[agents.Key.metric_sources]]
metric = "{METRIC}"
path = "{_toml_path(metrics)}"
direction = "higher"
""".strip(),
        encoding="utf-8",
    )
    (config / "tiers.toml").write_text('[tiers]\ntier0 = ["prompts/**"]\n', encoding="utf-8")

    triumvirate = tmp_path / "Triumvirate"
    py = triumvirate / ".venv" / "Scripts" / "python.exe"
    py.parent.mkdir(parents=True)
    py.write_text("", encoding="utf-8")

    monkeypatch.setenv("CLAUDIA_HOME", str(home))
    monkeypatch.setenv("CLAUDIA_BUILDER_DIR", str(triumvirate))
    return {"home": home, "key": key, "metrics": metrics, "triumvirate": triumvirate}


def _set_fake_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "fake-token-for-tests")
    monkeypatch.setenv("OWNER_DISCORD_ID", "123456789012345678")
    monkeypatch.setenv("CLAUDIA_CHANNEL_ID", "333333333333333333")
    monkeypatch.setenv("BREAK_ROOM_CHANNEL_ID", "444444444444444444")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "fake-key-for-tests")


def _make_ctx(home: Path) -> tuple[Any, list[str]]:
    from claudia.commands import Context
    from claudia.config import load_settings

    ctx = Context.create(load_settings(home))
    fake = FakeMessenger()
    for name in ("messenger", "msg", "discord"):
        if hasattr(ctx, name):
            setattr(ctx, name, fake)
    said: list[str] = []
    original_say = ctx.say

    def capture(text: str, key: str | None = None) -> None:
        said.append(text)
        try:
            original_say(text, key)
        except Exception:  # pragma: no cover - the capture is what matters
            pass

    try:
        ctx.say = capture  # type: ignore[method-assign]
    except Exception:  # pragma: no cover - frozen/slotted contexts
        pass
    ctx._test_messenger = fake  # type: ignore[attr-defined]
    return ctx, said


def _store(home: Path) -> ProposalStore:
    from claudia.config import load_settings

    return ProposalStore(load_settings(home).queue_dir)


def _proposal(store: ProposalStore, tier: int, status: str = "shipped") -> Proposal:
    pid = store.new_id(DEPLOYED - timedelta(days=1))
    p = Proposal.from_dict(
        {
            "id": pid,
            "created_at": (DEPLOYED - timedelta(days=1)).isoformat(),
            "author": "Zapp",
            "target_agent": "Key",
            "problem": "Too few orders planned",
            "change": "Suggest staples automatically",
            "expected_gain": "more orders per day",
            "metric": METRIC,
            "source_message_ids": [],
            "certifications": {},
            "impact": 3,
            "effort": 2,
            "tier": tier,
            "status": "deploying",
            "run_id": "run-1",
            "version_folder": "",
            "measurement": None,
        }
    )
    p.set_status(status, note="deployed", now=DEPLOYED)
    store.save(p)
    return p


def _write_metrics(path: Path, before: float, after: float) -> None:
    lines = []
    for day in range(1, 8):
        lines.append({"ts": (DEPLOYED - timedelta(days=day, hours=1)).isoformat(), "metric": METRIC, "value": before})
        lines.append({"ts": (DEPLOYED + timedelta(days=day - 1, hours=2)).isoformat(), "metric": METRIC, "value": after})
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")


def _patch_source(monkeypatch: pytest.MonkeyPatch, metrics: Path) -> None:
    import claudia.measure as measure_mod

    source = {
        "metric": METRIC,
        "path": str(metrics),
        "file": str(metrics),
        "direction": "higher",
        "better": "higher",
        "higher_is_better": True,
        "format": "jsonl",
    }
    monkeypatch.setattr(measure_mod, "pick_source", lambda entry, metric: dict(source))


def _patch_reverts(monkeypatch: pytest.MonkeyPatch) -> list[tuple]:
    import claudia.deployer as deployer
    import claudia.measure as measure_mod

    calls: list[tuple] = []

    def fake_rollback(agent: str, registry: Any, **kw: Any) -> Any:
        calls.append(("rollback", agent))
        return deployer.DeployResult.__new__(deployer.DeployResult)

    def fake_deploy(agent: str, version_folder: Path, registry: Any, **kw: Any) -> Any:
        calls.append(("deploy", agent, version_folder))
        return deployer.DeployResult.__new__(deployer.DeployResult)

    for mod in (deployer, measure_mod):
        if hasattr(mod, "rollback"):
            monkeypatch.setattr(mod, "rollback", fake_rollback)
        if hasattr(mod, "deploy"):
            monkeypatch.setattr(mod, "deploy", fake_deploy)
    return calls


def _all_texts(ctx: Any, said: list[str]) -> str:
    return "\n".join(said + ctx._test_messenger.texts())


# --------------------------------------------------------------------------- R15


def test_r15_read_rows_reads_jsonl_and_csv(tmp_path: Path) -> None:
    from claudia.measure import read_rows

    jl = tmp_path / "m.jsonl"
    jl.write_text(
        json.dumps({"ts": NOW.isoformat(), "metric": METRIC, "value": 1})
        + "\n"
        + json.dumps({"ts": NOW.isoformat(), "metric": METRIC, "value": 2})
        + "\n",
        encoding="utf-8",
    )
    csvf = tmp_path / "m.csv"
    csvf.write_text(f"ts,metric,value\n{NOW.isoformat()},{METRIC},3\n", encoding="utf-8")

    assert len(read_rows(jl)) == 2
    assert len(read_rows(csvf)) == 1
    assert read_rows(tmp_path / "missing.jsonl") == []


def _measure_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    paths = _make_home(tmp_path, monkeypatch)
    _set_fake_keys(monkeypatch)
    # Writes must really happen here; the messenger is a fake and reverts are patched.
    monkeypatch.delenv("DRY_RUN", raising=False)
    monkeypatch.delenv("TRIUMVIRATE_SANDBOX", raising=False)
    _patch_source(monkeypatch, paths["metrics"])
    return paths


def test_r15_tier0_worse_is_reverted_and_recorded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from claudia.measure import measure

    paths = _measure_env(tmp_path, monkeypatch)
    calls = _patch_reverts(monkeypatch)
    _write_metrics(paths["metrics"], before=10.0, after=5.0)
    store = _store(paths["home"])
    p = _proposal(store, tier=0)
    ctx, said = _make_ctx(paths["home"])

    result = measure(store.load(p.id), ctx, NOW)

    assert isinstance(result, dict)
    reloaded = store.load(p.id)
    assert reloaded.measurement
    changelog = paths["key"] / "CHANGELOG.md"
    assert changelog.exists() and p.id in changelog.read_text(encoding="utf-8")
    assert calls or reloaded.status == "rolled_back", "a worse Tier 0 change must be reverted"


def test_r15_tier1_worse_is_flagged_not_reverted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from claudia.measure import measure

    paths = _measure_env(tmp_path, monkeypatch)
    calls = _patch_reverts(monkeypatch)
    _write_metrics(paths["metrics"], before=10.0, after=5.0)
    store = _store(paths["home"])
    p = _proposal(store, tier=1)
    ctx, said = _make_ctx(paths["home"])

    measure(store.load(p.id), ctx, NOW)

    assert not calls, "Tier 1-2 changes are flagged to the owner, never auto-reverted"
    assert store.load(p.id).measurement
    assert p.id in _all_texts(ctx, said)


def test_r15_tier1_better_is_neither_flagged_nor_reverted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from claudia.measure import measure

    paths = _measure_env(tmp_path, monkeypatch)
    calls = _patch_reverts(monkeypatch)
    _write_metrics(paths["metrics"], before=5.0, after=10.0)
    store = _store(paths["home"])
    p = _proposal(store, tier=1)
    ctx, said = _make_ctx(paths["home"])

    measure(store.load(p.id), ctx, NOW)

    assert not calls
    reloaded = store.load(p.id)
    assert reloaded.measurement
    assert reloaded.status != "rolled_back"
    assert p.id in (paths["key"] / "CHANGELOG.md").read_text(encoding="utf-8")


# --------------------------------------------------------------------------- R17


@pytest.fixture()
def answer_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    paths = _make_home(tmp_path, monkeypatch)
    _set_fake_keys(monkeypatch)
    monkeypatch.setenv("DRY_RUN", "1")
    store = _store(paths["home"])
    p = _proposal(store, tier=1, status="awaiting_approval")
    heartbeat.write_once(paths["key"] / "health.json", "1.0.0")
    (paths["key"] / "CHANGELOG.md").write_text(
        f"v1.1.0 2026-11-10 {p.id} shorter grocery cards\n", encoding="utf-8"
    )
    ctx, _said = _make_ctx(paths["home"])
    return {"ctx": ctx, "pid": p.id, **paths}


def test_r17_queue_question_uses_proposals_and_cites_them(answer_env: dict[str, Any]) -> None:
    from claudia.answers import gather_context

    context, source = gather_context("what's in the queue?", answer_env["ctx"])
    assert answer_env["pid"] in context
    assert "proposal" in source.lower()
    assert "\n" not in source.strip()


def test_r17_shipped_question_uses_changelog(answer_env: dict[str, Any]) -> None:
    from claudia.answers import gather_context

    context, source = gather_context("what shipped this week?", answer_env["ctx"])
    assert "shorter grocery cards" in context
    assert "changelog" in source.lower()


def test_r17_health_question_uses_health_file(answer_env: dict[str, Any]) -> None:
    from claudia.answers import gather_context

    context, source = gather_context("how is Key doing?", answer_env["ctx"])
    assert "Key" in context
    assert "health" in source.lower()


def test_r17_answer_is_local_and_cites_source(answer_env: dict[str, Any]) -> None:
    from claudia.answers import answer

    reply = answer("what's in the queue?", answer_env["ctx"])
    assert isinstance(reply, str) and reply.strip()
    assert "proposal" in reply.lower()


# --------------------------------------------------------------------------- R20


ENV_KEYS = ("DISCORD_BOT_TOKEN", "OWNER_DISCORD_ID", "CLAUDIA_CHANNEL_ID", "BREAK_ROOM_CHANNEL_ID", "ANTHROPIC_API_KEY")


def _make_stale(path: Path, when: datetime) -> None:
    heartbeat.write_once(path, "1.0.0")
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, dict):
        for k, v in list(data.items()):
            if isinstance(v, str):
                try:
                    datetime.fromisoformat(v.replace("Z", "+00:00"))
                except ValueError:
                    continue
                data[k] = when.isoformat()
        path.write_text(json.dumps(data), encoding="utf-8")
    else:
        path.write_text(json.dumps(when.isoformat()), encoding="utf-8")
    old = time.mktime(when.astimezone().timetuple())
    os.utime(path, (old, old))


def _health_lines(lines: list[str]) -> list[str]:
    out = []
    for line in lines:
        low = line.lower()
        if "key" in low and ("health" in low or "heartbeat" in low or "stale" in low):
            out.append(line)
    return out


def test_r20_doctor_reports_missing_env_keys_and_triumvirate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from claudia.doctor import run_doctor

    paths = _make_home(tmp_path, monkeypatch)
    for key in ENV_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("CLAUDIA_BUILDER_DIR", str(tmp_path / "NoSuchTriumvirate"))
    heartbeat.write_once(paths["key"] / "health.json", "1.0.0")

    lines = run_doctor(None, task_check=lambda: False, now=datetime.now(timezone.utc))
    text = "\n".join(lines)

    assert isinstance(lines, list) and all(isinstance(x, str) for x in lines)
    for key in ENV_KEYS:
        assert key in text, f"doctor did not mention missing {key}"
    assert "triumvirate" in text.lower()
    for key in ENV_KEYS:
        assert os.environ.get(key) is None


def test_r20_doctor_reports_stale_heartbeat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from claudia.doctor import run_doctor

    paths = _make_home(tmp_path, monkeypatch)
    _set_fake_keys(monkeypatch)
    now = datetime.now(timezone.utc)
    _make_stale(paths["key"] / "health.json", now - timedelta(hours=6))

    lines = run_doctor(None, task_check=lambda: True, now=now)
    text = "\n".join(lines)

    assert _health_lines(lines), f"stale heartbeat not reported: {lines}"
    assert "fake-token-for-tests" not in text
    assert "fake-key-for-tests" not in text


def test_r20_doctor_quiet_when_keys_present_and_heartbeat_fresh(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from claudia.doctor import run_doctor

    paths = _make_home(tmp_path, monkeypatch)
    _set_fake_keys(monkeypatch)
    heartbeat.write_once(paths["key"] / "health.json", "1.0.0")

    lines = run_doctor(None, task_check=lambda: True, now=datetime.now(timezone.utc))
    text = "\n".join(lines)

    for key in ENV_KEYS:
        assert key not in text, f"doctor complained about {key} although it is set"
    assert not _health_lines(lines), f"fresh heartbeat reported as a problem: {lines}"
    assert "fake-token-for-tests" not in text
