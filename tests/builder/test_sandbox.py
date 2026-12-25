import os
import sys
from pathlib import Path

import pytest

from triumvirate.sandbox import CommandResult, Sandbox, check_thresholds, clean_env, split_command


def test_clean_env_strips_secrets(monkeypatch, tmp_path):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-secret")
    monkeypatch.setenv("MY_TOKEN", "t")
    env = clean_env(tmp_path, {"EXTRA_SECRET": "x", "OK_VALUE": "y"})
    assert "OPENAI_API_KEY" not in env and "MY_TOKEN" not in env and "EXTRA_SECRET" not in env
    assert env["OK_VALUE"] == "y" and env["PYTHONPATH"] == str(tmp_path) and env["TRIUMVIRATE_SANDBOX"] == "1"


def _project(tmp_path):
    (tmp_path / "pkg").mkdir(parents=True)
    (tmp_path / "pkg" / "__init__.py").write_text("")
    (tmp_path / "pkg" / "m.py").write_text("def add(a, b):\n    return a + b\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_m.py").write_text(
        "import os\nfrom pkg.m import add\n\n"
        "def test_ok():\n    assert add(1, 2) == 3\n\n"
        "def test_bad():\n    assert add(1, 1) == 3\n\n"
        "def test_no_keys():\n    assert 'OPENAI_API_KEY' not in os.environ\n")
    return tmp_path


def test_run_pytest_counts_and_failures(tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-should-not-leak")
    proj = _project(tmp_path / "p")
    sb = Sandbox(proj, tmp_path / "env")
    # no requirements: the offline suite runs these tests under its own interpreter (see conftest.py); a real build
    # creates a clean venv instead (test_project_without_requirements_still_gets_its_own_clean_venv)
    assert sb.ensure_env().ok and sb.python() == __import__("pathlib").Path(sys.executable)
    res = sb.run_pytest(["tests"], report_dir=tmp_path / "rep")
    assert (res.total, res.passed, res.failed) == (3, 2, 1)
    assert not res.ok and "test_bad" in res.failure_report()
    assert sb.compile_check(["pkg/m.py"]).ok
    (proj / "pkg" / "broken.py").write_text("def x(:\n")
    assert not sb.compile_check(["pkg/broken.py"]).ok


@pytest.mark.real_agent_env
@pytest.mark.parametrize("requirements", [None, "", "# nothing third-party\n\n"])
def test_project_without_requirements_still_gets_its_own_clean_venv(tmp_path, monkeypatch, requirements):
    """Regression: with no requirements the agent's tests ran in Triumvirate's own interpreter, which already has
    anthropic, openai, google-genai and their dependencies, so an agent that imported one of them without listing
    it passed the build and then failed in the clean venv of its own setup_and_test.bat."""
    proj = tmp_path / "p"
    proj.mkdir()
    if requirements is not None:
        (proj / "requirements.txt").write_text(requirements)
    created, commands = [], []

    def fake_create(self, env_dir):
        created.append((Path(env_dir), self.system_site_packages))
        py = Sandbox(proj, env_dir)._venv_python()
        py.parent.mkdir(parents=True, exist_ok=True)
        py.write_text("")

    def fake_run(args, *, timeout=None, extra_env=None, network=None):
        commands.append((list(args), network))
        return CommandResult(0, "ok")

    monkeypatch.setattr("venv.EnvBuilder.create", fake_create)
    sb = Sandbox(proj, tmp_path / "env", pytest_version="9.9.9")
    monkeypatch.setattr(sb, "run", fake_run)
    assert sb.ensure_env().ok
    assert created == [(tmp_path / "env", False)]                     # a clean venv, no system packages
    assert sb.python() == sb._venv_python() and sb.python() != Path(sys.executable)
    pip_cmd, network = commands[0]
    assert pip_cmd[1:4] == ["-m", "pip", "install"] and pip_cmd[-1] == "pytest==9.9.9" and "-r" not in pip_cmd
    assert network == "allow" and "import pytest" in " ".join(commands[1][0])

    # the next check reuses that venv without installing again
    again = Sandbox(proj, tmp_path / "env", pytest_version="9.9.9")
    monkeypatch.setattr(again, "run", fake_run)
    before = len(commands)
    assert again.ensure_env().ok and len(commands) == before and len(created) == 1
    assert again.python() == again._venv_python()


OFFLINE_PIP = ("WARNING: Retrying (Retry(total=4, connect=None, read=None, redirect=None, status=None)) after "
               "connection broken by 'NewConnectionError(\"HTTPSConnection(host='pypi.org', port=443): Failed to "
               "establish a new connection: [Errno 11001] getaddrinfo failed\")': /simple/pytest/\n"
               "ERROR: Could not find a version that satisfies the requirement pytest==9.9.9 (from versions: none)\n"
               "ERROR: No matching distribution found for pytest==9.9.9\n")


def test_install_failures_the_agent_cannot_fix_are_told_apart(tmp_path):
    # Regression: since every project gets its own venv, a PyPI or proxy failure for an agent with no requirements
    # was handed to the builder's self-fix and remediation rounds, which cannot fix a missing internet connection.
    plain, listed = tmp_path / "plain", tmp_path / "listed"
    plain.mkdir()
    listed.mkdir()
    (plain / "requirements.txt").write_text("# no third-party packages\n")
    (listed / "requirements.txt").write_text("requests>=2\n")
    no_reqs, with_reqs = Sandbox(plain, tmp_path / "e1"), Sandbox(listed, tmp_path / "e2")
    assert no_reqs.requirements() == [] and with_reqs.requirements() == ["requests>=2"]
    wrong_name = CommandResult(1, "ERROR: No matching distribution found for reqeusts>=2\n")
    assert not no_reqs.install_failed_outside_the_project(CommandResult(0, "ok"))
    assert no_reqs.install_failed_outside_the_project(wrong_name)      # only pytest was being installed
    assert with_reqs.install_failed_outside_the_project(CommandResult(1, OFFLINE_PIP))
    assert with_reqs.install_failed_outside_the_project(CommandResult(1, "could not create virtual environment: x"))
    assert not with_reqs.install_failed_outside_the_project(wrong_name)  # a misspelt package: the builder can fix it


def test_collection_error_detected(tmp_path):
    proj = tmp_path / "p"
    (proj / "tests").mkdir(parents=True)
    (proj / "tests" / "test_x.py").write_text("import does_not_exist\n\ndef test_a():\n    pass\n")
    res = Sandbox(proj, tmp_path / "env").run_pytest(["tests"], report_dir=tmp_path / "rep")
    assert not res.ok and (res.collection_error or res.errors)


def test_backtest_metrics_and_thresholds(tmp_path):
    proj = tmp_path / "p"
    proj.mkdir()
    (proj / "bt.py").write_text("print('running')\nprint('{\"win_rate\": 0.6, \"drawdown\": 0.3}')\n")
    res, metrics = Sandbox(proj, tmp_path / "env").run_backtest("python bt.py", report_dir=tmp_path / "rep")
    assert res.ok and metrics == {"win_rate": 0.6, "drawdown": 0.3}
    assert check_thresholds(metrics, {"win_rate": ">=0.55", "drawdown": "<=0.4"}) == []
    problems = check_thresholds(metrics, {"win_rate": ">0.7", "sharpe": ">=1", "x": "about 3"})
    assert len(problems) == 3


def test_backtest_command_quotes_are_removed_on_windows():
    import subprocess

    cmd = 'python -m pkg.backtest --data "data/sample prices.csv" --raw data\\x.csv --name \'a b\''
    args = split_command(cmd, windows=True)
    assert args == ["python", "-m", "pkg.backtest", "--data", "data/sample prices.csv", "--raw", "data\\x.csv",
                    "--name", "a b"]
    assert subprocess.list2cmdline(args[3:5]) == '--data "data/sample prices.csv"'
    assert split_command('python bt.py --data "a b.csv"', windows=False) == ["python", "bt.py", "--data", "a b.csv"]


def test_timeout(tmp_path):
    proj = tmp_path / "p"
    proj.mkdir()
    res = Sandbox(proj, tmp_path / "env").run([sys.executable, "-c", "import time; time.sleep(5)"], timeout=1)
    assert res.timed_out and not res.ok
    assert os.path.exists(proj)
