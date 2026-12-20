"""Root pytest configuration for Claudia (sits next to pyproject.toml).

The Triumvirate test sandbox sets DRY_RUN=1 for every test, which is what we want almost everywhere:
adapters refuse real external actions. Two test files, however, exercise the build runner in
claudia/evolve.py with ``subprocess.run`` replaced by a fake. With DRY_RUN=1 the runner (correctly)
never reaches the subprocess call, so those tests could not observe the command. For those files only,
the variable is removed for the duration of each test. Every subprocess call in them is a fake, so no
real process is started and nothing external happens.
"""

from __future__ import annotations

import pytest

# Test files whose subprocess calls are all fakes and which need DRY_RUN off to observe them.
FAKED_SUBPROCESS_TEST_FILES = frozenset(
    {
        "test_evolve_provider_modes.py",
        "test_evolve_failure_boundaries.py",
        "test_untrusted_input_and_deploy_safety.py",
    }
)


def needs_dry_run_off(test_file_name: str) -> bool:
    """True only for the test files named in FAKED_SUBPROCESS_TEST_FILES."""
    return test_file_name in FAKED_SUBPROCESS_TEST_FILES


@pytest.fixture(autouse=True)
def _dry_run_off_for_faked_subprocess_tests(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> None:
    """Remove DRY_RUN for the files above; all other tests keep whatever the sandbox set."""
    if needs_dry_run_off(request.path.name):
        monkeypatch.delenv("DRY_RUN", raising=False)
