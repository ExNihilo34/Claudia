"""R8 parsing, version bumps and R18 log line."""

from __future__ import annotations

from pathlib import Path

import pytest

import claudia.evolve as evolve
from claudia.evolve import bump_version, run_triumvirate
from claudia.logjson import log_event, read_events, set_log_path


def test_bump_version_per_tier() -> None:
    assert bump_version("1.2.3", 0) == "1.2.4"
    assert bump_version("1.2.3", 1) == "1.3.0"
    assert bump_version("1.2.3", 2) == "1.3.0"


def test_failed_build_raises_once_and_never_resumes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    tdir = tmp_path / "T"
    py = tdir / ".venv" / "Scripts" / "python.exe"
    py.parent.mkdir(parents=True)
    py.write_text("", encoding="utf-8")
    monkeypatch.setenv("CLAUDIA_BUILDER_DIR", str(tdir))
    calls: list[list[str]] = []

    class P:
        returncode = 1
        stdout = iter(["run id: r-9\n", "final cost: $1.50\n"])

        def wait(self, timeout=None):
            return 1

        def poll(self):
            return 1

    def fake(cmd, **kw):
        calls.append(cmd)
        return P()

    monkeypatch.setattr(evolve.subprocess, "Popen", fake)
    spec = tmp_path / "s.json"
    spec.write_text("{}", encoding="utf-8")
    # A non-zero exit fails loudly (R8): one CalledProcessError, parsed details attached, no retry.
    with pytest.raises(evolve.subprocess.CalledProcessError) as error:
        run_triumvirate(spec, 8.0, lambda _l: None)
    res = error.value.run_result
    assert error.value.returncode == 1
    assert res.run_id == "r-9"
    assert res.final_cost == pytest.approx(1.5)
    assert res.error == "Triumvirate exited with code 1."
    assert len(calls) == 1 and "resume" not in calls[0]


def test_log_event_writes_jsonl(tmp_path: Path) -> None:
    path = tmp_path / "log.jsonl"
    set_log_path(path)
    try:
        log_event("dry_run_intent", action="restart", agent="Key")
        events = read_events()
        assert any(e.get("action") == "restart" for e in events)
    finally:
        set_log_path(None)
