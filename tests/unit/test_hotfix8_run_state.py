"""Hotfix 8 (2026-11-08): the outcome of a Triumvirate run comes from the run's own state.json, the
Evolve progress lines reach #claudia, and the 7-day measurement reads the rows agents really write."""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import claudia.evolve as evolve
from claudia.discord_io import CardIndex, DiscordMessenger
from claudia.measure import _values, read_rows

REAL_OUTPUT = [
    "Stage                             Model              Expected",
    "Building NineS (run 20261108-025522-nines). A real build usually takes 10-40 minutes; progress is saved",
    "--- Stage 0: Contract ---",
    "--- Stage 6: Release ---",
    "CHECKS: 49 of 49 tests passed (8 acceptance + 8 hidden + 33 unit); 0 skipped",
    "2. Open the folder C:\\AI Agent\\NineS_v1.1.0 in File Explorer and double-click setup_and_test.bat.",
    "By stage",
    "Stage                                Cost",
]


def _triumvirate(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path]:
    tdir = tmp_path / "Triumvirate"
    py = tdir / ".venv" / "Scripts" / "python.exe"
    py.parent.mkdir(parents=True)
    py.write_text("", encoding="utf-8")
    monkeypatch.setenv("CLAUDIA_BUILDER_DIR", str(tdir))
    runs = tmp_path / "Triumvirate_runs"
    runs.mkdir()
    monkeypatch.setattr(evolve, "_runs_dir", lambda: runs)
    return tdir, runs


def _run_folder(runs: Path, run_id: str, **state: object) -> Path:
    d = runs / run_id
    d.mkdir()
    base = {
        "run_id": run_id,
        "created": datetime.now().isoformat(timespec="seconds"),
        "spec": {"name": "NineS", "version": "1.1.0"},
        "attachments": {"paths": ["C:\\AI Agent\\NineS", "C:\\AI Agent\\Claudia\\proposals\\docs\\P20261108-f55018.md"]},
        "status": "running",
        "release_dir": "",
        "escalation": {},
        "history": [],
    }
    base.update(state)
    (d / "state.json").write_text(json.dumps(base), encoding="utf-8")
    return d


def _spec(tmp_path: Path, name: str = "P20261108-f55018_NineS_v1.1.0.json") -> Path:
    spec = tmp_path / name
    spec.write_text(json.dumps({"spec": {"name": "NineS", "version": "1.1.0"}}), encoding="utf-8")
    return spec


def _fake_popen(monkeypatch: pytest.MonkeyPatch, lines: list[str], code: int = 0) -> None:
    class P:
        returncode = code
        stdout = iter([line + "\n" for line in lines])

        def wait(self, timeout=None):
            return code

        def poll(self):
            return code

    monkeypatch.setattr(evolve.subprocess, "Popen", lambda cmd, **kw: P())


def test_real_output_is_understood_through_state_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, runs = _triumvirate(tmp_path, monkeypatch)
    run = _run_folder(runs, "20261108-025522-nines", status="done", release_dir="C:\\AI Agent\\NineS_v1.1.0",
                      history=[{"stage": "release", "cost_so_far": 2.9077}])
    (run / "ledger.jsonl").write_text(
        '{"cost_usd": 0.5}\n{"cost_usd": 2.408}\nnot json\n{"cost_usd": "x"}\n', encoding="utf-8")
    _fake_popen(monkeypatch, REAL_OUTPUT)

    result = evolve.run_triumvirate(_spec(tmp_path), 8.0, lambda _l: None)

    assert result.ok, result.error
    assert result.run_id == "20261108-025522-nines"
    assert result.version_folder == "C:\\AI Agent\\NineS_v1.1.0"
    assert result.final_cost == pytest.approx(2.908)
    assert result.escalated is False
    assert result.state_path == str(run / "state.json")


def test_run_folder_is_found_by_spec_when_no_run_id_was_printed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, runs = _triumvirate(tmp_path, monkeypatch)
    # an old run for the same agent must not be picked
    _run_folder(runs, "20261101-000000-nines", status="done", release_dir="C:\\old",
                created=(datetime.now() - timedelta(days=3)).isoformat(timespec="seconds"))
    _run_folder(runs, "20261108-030000-nines", status="done", release_dir="C:\\AI Agent\\NineS_v1.1.0",
                history=[{"stage": "release", "cost_so_far": 1.25}])
    _fake_popen(monkeypatch, ["--- Stage 0: Contract ---", "done"])

    result = evolve.run_triumvirate(_spec(tmp_path), 8.0, lambda _l: None)

    assert result.ok, result.error
    assert result.run_id == "20261108-030000-nines"
    assert result.version_folder == "C:\\AI Agent\\NineS_v1.1.0"
    assert result.final_cost == pytest.approx(1.25)


def test_escalated_state_reports_the_reason_and_no_release(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, runs = _triumvirate(tmp_path, monkeypatch)
    _run_folder(runs, "20261108-040000-nines", status="escalated",
                escalation={"stage": "verify", "reason": "tests kept failing"},
                history=[{"stage": "build", "cost_so_far": 0.75}])
    _fake_popen(monkeypatch, ["Building NineS (run 20261108-040000-nines).",
                              "ESCALATED TO YOU at stage 'verify': tests kept failing"], code=1)

    with pytest.raises(evolve.subprocess.CalledProcessError) as error:
        evolve.run_triumvirate(_spec(tmp_path), 8.0, lambda _l: None)
    res = error.value.run_result
    assert res.escalated is True
    assert res.escalation_reason == "tests kept failing"
    assert res.version_folder is None
    assert res.final_cost == pytest.approx(0.75)
    assert "resume 20261108-040000-nines" in res.resume_command


def test_state_json_wins_over_a_misleading_console_line(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _, runs = _triumvirate(tmp_path, monkeypatch)
    _run_folder(runs, "20261108-050000-nines", status="done", release_dir="C:\\AI Agent\\NineS_v1.1.0")
    # "escalation" appears in a harmless table line; the run itself finished.
    _fake_popen(monkeypatch, ["Building NineS (run 20261108-050000-nines).",
                              "planner  claude-opus-5-5 -> escalation model gpt-5.6-sol", "done"])

    result = evolve.run_triumvirate(_spec(tmp_path), 8.0, lambda _l: None)

    assert result.ok, result.error
    assert result.escalated is False


def test_without_a_run_folder_the_console_text_still_counts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _triumvirate(tmp_path, monkeypatch)
    _fake_popen(monkeypatch, ["run id: r-1", "released folder: C:/AI Agent/Key_v1.2.0", "final cost: $3.25"])

    result = evolve.run_triumvirate(_spec(tmp_path, "s.json"), 8.0, lambda _l: None)

    assert result.ok
    assert result.run_id == "r-1"
    assert result.final_cost == pytest.approx(3.25)
    assert result.state_path is None


def test_messages_without_a_channel_go_to_claudia(tmp_path: Path) -> None:
    class Client:
        def is_closed(self) -> bool:
            return True

    m = DiscordMessenger(Client(), 100000000000000001, cards=CardIndex(tmp_path / "cards.json"), blocked=False)
    assert m.send(None, "Building P1 for NineS with Triumvirate (cap $8.00).", key="k") is True
    due = m.outbox.pop_due()
    assert len(due) == 1 and due[0].channel_id == 100000000000000001

    silent = DiscordMessenger(Client(), None, cards=CardIndex(tmp_path / "cards2.json"), blocked=False)
    assert silent.send(None, "nowhere to go") is False


def test_measurement_reads_seconds_rows_with_epoch_timestamps(tmp_path: Path) -> None:
    deployed = datetime(2026, 11, 8, 12, 0, tzinfo=timezone.utc)
    before = (deployed - timedelta(hours=1)).timestamp()
    after = (deployed + timedelta(hours=1)).timestamp()
    path = tmp_path / "metrics.jsonl"
    path.write_text(
        json.dumps({"ts": before, "metric": "reply_seconds", "seconds": 4.0}) + "\n"
        + json.dumps({"ts": after, "metric": "reply_seconds", "seconds": 2.5}) + "\n"
        + json.dumps({"ts": int(after * 1000), "metric": "reply_seconds", "seconds": 1.5}) + "\n"  # milliseconds
        + json.dumps({"ts": (deployed + timedelta(hours=2)).isoformat(), "metric": "reply_seconds", "value": 3.0}) + "\n"
        + json.dumps({"ts": after, "metric": "other", "seconds": 99.0}) + "\n"
        + json.dumps({"ts": after, "metric": "reply_seconds", "seconds": "NaN"}) + "\n",
        encoding="utf-8",
    )
    rows = read_rows(path)
    window = timedelta(days=7)
    assert _values(rows, "reply_seconds", deployed - window, deployed) == [4.0]
    assert sorted(_values(rows, "reply_seconds", deployed, deployed + window)) == [1.5, 2.5, 3.0]
