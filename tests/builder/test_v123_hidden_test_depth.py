"""1.2.3: hidden tests run at release depth (<project>/<x>/heldout/), so a hidden test that takes
`Path(__file__).parents[2]` as the project root and starts child processes with it works in a build.

Found on Meowth run 20261119-152922-meowth: 12 hidden CLI tests failed with "No module named meowth"
and the build escalated although the agent was correct.
"""

from pathlib import Path

from triumvirate.pipeline import HIDDEN_MIRROR_MARK, Pipeline, RunState
from triumvirate.providers.mock import SPEC
from triumvirate.runtime import make_router
from triumvirate.spec import AgentSpec
from triumvirate.ui import ScriptedUI
from triumvirate.usage import Budget

ROOT_DEPENDENT = '''\
import os, subprocess, sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def test_child_process_finds_the_package_from_another_folder(tmp_path):
    env = dict(os.environ, PYTHONPATH=str(PROJECT_ROOT))
    done = subprocess.run([sys.executable, "-c", "import demo_pkg; print(demo_pkg.NAME)"], cwd=str(tmp_path),
                          env=env, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    assert done.stdout.strip() == "demo"


def test_project_root_is_the_code_folder():
    assert (PROJECT_ROOT / "demo_pkg" / "__init__.py").is_file()
'''


def _pipeline(cfg, run_dir: Path) -> Pipeline:
    spec = AgentSpec.from_dict(SPEC)
    router = make_router(cfg, mock=True, run_dir=run_dir, run_id=run_dir.name, budget=Budget(15))
    pipe = Pipeline(cfg, router, ScriptedUI([]), run_dir, RunState(run_id=run_dir.name, spec=spec.to_dict()))
    (pipe.ws.root / "demo_pkg").mkdir(parents=True)
    (pipe.ws.root / "demo_pkg" / "__init__.py").write_text('NAME = "demo"\n', encoding="utf-8")
    (pipe.ws.root / "tests").mkdir(exist_ok=True)
    (pipe.ws.root / "tests" / "test_visible.py").write_text("def test_visible():\n    assert True\n", encoding="utf-8")
    (pipe.heldout_dir / "test_legacy_cli.py").write_text(ROOT_DEPENDENT, encoding="utf-8")
    return pipe


def test_root_dependent_hidden_test_passes_and_is_matched_to_its_locked_file(cfg, tmp_path):
    pipe = _pipeline(cfg, tmp_path / "runs" / "20261119-000000-demo")
    res, report = pipe.run_full_suite("depth")
    assert res is not None and res.ok, report
    assert res.total == 3 and res.failed == 0
    assert res.missing_locked == []   # the junit ids still match <run id>/heldout/test_legacy_cli.py


def test_no_hidden_test_is_left_in_the_workspace(cfg, tmp_path):
    pipe = _pipeline(cfg, tmp_path / "runs" / "20261119-000000-demo")
    pipe.run_full_suite("depth")
    assert not (pipe.ws.root / pipe.run_dir.name).exists()
    assert not [p for p in pipe.ws.list_files() if "heldout" in p or "test_legacy_cli" in p]
    assert (pipe.heldout_dir / "test_legacy_cli.py").is_file()   # the originals stay where they were


def test_mirror_is_removed_even_when_the_test_run_blows_up(cfg, tmp_path, monkeypatch):
    pipe = _pipeline(cfg, tmp_path / "runs" / "20261119-000000-demo")

    def boom(*args, **kwargs):
        assert (pipe.ws.root / pipe.run_dir.name / "heldout" / "test_legacy_cli.py").is_file()
        raise RuntimeError("pytest was killed")

    monkeypatch.setattr(pipe.sandbox, "run_pytest", boom)
    try:
        pipe.run_full_suite("depth")
    except RuntimeError:
        pass
    assert not (pipe.ws.root / pipe.run_dir.name).exists()


def test_a_leftover_mirror_from_a_killed_run_is_removed_when_the_run_is_opened_again(cfg, tmp_path):
    run_dir = tmp_path / "runs" / "20261119-000000-demo"
    pipe = _pipeline(cfg, run_dir)
    left = pipe.ws.root / run_dir.name
    (left / "heldout").mkdir(parents=True)
    (left / HIDDEN_MIRROR_MARK).write_text("x", encoding="utf-8")
    (left / "heldout" / "test_secret.py").write_text("def test_s():\n    pass\n", encoding="utf-8")
    router = make_router(cfg, mock=True, run_dir=run_dir, run_id=run_dir.name, budget=Budget(15))
    Pipeline(cfg, router, ScriptedUI([]), run_dir, pipe.state)
    assert not left.exists()


def test_a_project_folder_with_the_runs_name_is_never_touched(cfg, tmp_path):
    pipe = _pipeline(cfg, tmp_path / "runs" / "20261119-000000-demo")
    mine = pipe.ws.root / pipe.run_dir.name
    mine.mkdir()
    (mine / "keep.txt").write_text("the project's own file", encoding="utf-8")
    res, _report = pipe.run_full_suite("depth")   # falls back to the old location: the root-dependent test fails
    assert res is not None and res.total == 3
    assert res.failed == 2   # this is the pre-1.2.3 behaviour: both root-dependent tests fail at the old depth
    assert (mine / "keep.txt").read_text(encoding="utf-8") == "the project's own file"
    assert not (mine / "heldout").exists()
