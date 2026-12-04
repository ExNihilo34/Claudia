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
