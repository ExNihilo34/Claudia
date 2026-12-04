from pathlib import Path

import pytest

import claudia.evolve as evolve


def test_run_triumvirate_raises_once_on_nonzero_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tri = tmp_path / "Triumvirate"
    python = tri / ".venv" / "Scripts" / "python.exe"
    python.parent.mkdir(parents=True)
    python.write_text("", encoding="utf-8")
    spec = tmp_path / "spec.json"
    spec.write_text("{}", encoding="utf-8")

    monkeypatch.setenv("CLAUDIA_BUILDER_DIR", str(tri))
    monkeypatch.setenv("CLAUDIA_HOME", str(tmp_path))

    calls: list[list[str]] = []

    class FailedProcess:
        stdout = iter(["run id: failed-run\n", "build failed\n"])

        def wait(self, timeout: float | None = None) -> int:
            return 17

    def fake_popen(command: list[str], **kwargs: object) -> FailedProcess:
        calls.append(command)
        return FailedProcess()

    monkeypatch.setattr(evolve.subprocess, "Popen", fake_popen)

    with pytest.raises(evolve.subprocess.CalledProcessError) as error:
        evolve.run_triumvirate(spec, 2.0, lambda line: None)

    assert error.value.returncode == 17
    assert error.value.run_result.run_id == "failed-run"
    assert error.value.run_result.error == "Triumvirate exited with code 17."
    assert len(calls) == 1
    assert calls[0][2:4] == ["triumvirate", "build"]
    assert "resume" not in calls[0]
