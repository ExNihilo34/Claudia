import os
import sys

from triumvirate.sandbox import Sandbox, check_thresholds, clean_env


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
    assert sb.ensure_env().ok and sb.python() == __import__("pathlib").Path(sys.executable)
    res = sb.run_pytest(["tests"], report_dir=tmp_path / "rep")
    assert (res.total, res.passed, res.failed) == (3, 2, 1)
    assert not res.ok and "test_bad" in res.failure_report()
    assert sb.compile_check(["pkg/m.py"]).ok
    (proj / "pkg" / "broken.py").write_text("def x(:\n")
    assert not sb.compile_check(["pkg/broken.py"]).ok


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


def test_timeout(tmp_path):
    proj = tmp_path / "p"
    proj.mkdir()
    res = Sandbox(proj, tmp_path / "env").run([sys.executable, "-c", "import time; time.sleep(5)"], timeout=1)
    assert res.timed_out and not res.ok
    assert os.path.exists(proj)
