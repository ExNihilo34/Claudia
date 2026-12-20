"""The root conftest turns DRY_RUN off only for the two test files that fake subprocess.run."""

from __future__ import annotations

import importlib.util
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]


def _load_root_conftest():
    spec = importlib.util.spec_from_file_location("claudia_root_conftest", REPO_ROOT / "conftest.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_root_conftest_sits_next_to_the_code_root() -> None:
    assert (REPO_ROOT / "conftest.py").is_file()


def test_dry_run_is_lifted_only_for_the_two_faked_subprocess_files() -> None:
    conftest = _load_root_conftest()
    assert conftest.needs_dry_run_off("test_evolve_provider_modes.py")
    assert conftest.needs_dry_run_off("test_evolve_failure_boundaries.py")


def test_every_other_test_file_keeps_dry_run() -> None:
    conftest = _load_root_conftest()
    for name in (
        "test_run_build_dry_run_env.py",
        "test_provider_mode.py",
        "test_evolve.py",
        "test_escalation.py",
        "test_evolve_provider_modes_extra.py",
    ):
        assert not conftest.needs_dry_run_off(name), name
