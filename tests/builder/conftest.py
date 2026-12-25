import json
import shutil
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from triumvirate.config import load_config  # noqa: E402
from triumvirate.providers.mock import SPEC  # noqa: E402


@pytest.fixture
def app(tmp_path: Path) -> Path:
    """A throwaway Triumvirate install: tmp/app/config/triumvirate.toml; agents go to tmp/."""
    cfg_dir = tmp_path / "app" / "config"
    cfg_dir.mkdir(parents=True)
    shutil.copy(ROOT / "config" / "triumvirate.toml", cfg_dir / "triumvirate.toml")
    bench = tmp_path / "app" / "benchmarks"
    bench.mkdir()
    (bench / "wordcount.json").write_text(json.dumps(SPEC), encoding="utf-8")
    return cfg_dir / "triumvirate.toml"


@pytest.fixture
def cfg(app: Path, monkeypatch):
    # Tests exercise the API-key path unless they switch Claude Code on themselves, whatever the owner's setting.
    monkeypatch.delenv("TRIUMVIRATE_CLAUDE_CODE", raising=False)
    c = load_config(app)
    c.raw.setdefault("claude_code", {})["enabled"] = False
    return c


def pytest_configure(config):
    config.addinivalue_line("markers", "real_agent_env: use the real Sandbox.ensure_env for a project with no "
                                       "requirements (the test must stub venv creation and pip itself)")


@pytest.fixture(autouse=True)
def _offline_agent_env(request, monkeypatch):
    """These tests run offline, so they cannot pip-install pytest into a fresh venv for every simulated build.
    In a real build a project with no requirements still gets its own clean venv with only pytest
    (Sandbox.ensure_env, tested with venv creation stubbed in test_sandbox.py); here such a project runs its
    tests under this interpreter, which has pytest. Projects that list requirements use the real method."""
    if request.node.get_closest_marker("real_agent_env"):
        return
    from triumvirate.sandbox import CommandResult, Sandbox

    real_ensure_env = Sandbox.ensure_env

    def ensure_env(self):
        req = self.project_dir / "requirements.txt"
        listed = req.exists() and any(ln.strip() and not ln.strip().startswith("#")
                                      for ln in req.read_text(encoding="utf-8").splitlines())
        if listed:
            return real_ensure_env(self)
        self._python = Path(sys.executable)
        return CommandResult(0, "no third-party dependencies (offline test suite: this interpreter)")

    monkeypatch.setattr(Sandbox, "ensure_env", ensure_env)
