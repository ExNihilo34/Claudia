"""End-to-end builds with the simulated provider (no network, no cost)."""

import json
from pathlib import Path

from triumvirate.attachments import AttachmentSet
from triumvirate.pipeline import Pipeline, RunState
from triumvirate.providers.mock import SPEC
from triumvirate.runtime import make_router
from triumvirate.sandbox import CommandResult, Sandbox
from triumvirate.spec import AgentSpec
from triumvirate.ui import ScriptedUI
from triumvirate.usage import Budget


def _build(cfg, run_dir: Path, *, spec: dict = SPEC, attachments=None, run_id="run1"):
    s = AgentSpec.from_dict(spec)
    s.apply_safety_requirements()
    router = make_router(cfg, mock=True, run_dir=run_dir, run_id=run_id, budget=Budget(15))
    state = RunState(run_id=run_id, spec=s.to_dict(), approved_at="test",
                     upgrade=bool(attachments and attachments.base),
                     base_source=str(attachments.base.source) if attachments and attachments.base else "",
                     attachments=attachments.to_state() if attachments else {})
    ui = ScriptedUI([])
    pipe = Pipeline(cfg, router, ui, run_dir, state, attachments=attachments)
    return pipe, pipe.run(), ui


def test_full_build_releases_a_working_agent(cfg, tmp_path):
    pipe, ok, ui = _build(cfg, tmp_path / "runs" / "run1")
    assert ok, ui.text
    st = pipe.state
    assert st.status == "done"
    assert [h["stage"] for h in st.history] == ["contract", "build", "review", "remediate", "verify",
                                                 "final_review", "release"]
    dest = Path(st.release_dir)
    assert dest == cfg.output_root / "WordCount"
    for rel in ("wordcount_agent/core.py", "tests/acceptance/test_wordcount.py", "evals/heldout/test_hidden.py",
                "setup_and_test.bat", "USER_GUIDE.txt", "docs/CONTRACT.md", "docs/REVIEW.md",
                "docs/VERIFICATION.md", "docs/RUN_LEDGER.csv", "docs/RELEASE_MANIFEST.json",
                "docs/COST_REPORT.txt", "docs/spec.json", "docs/BACKTEST_BASELINE.json"):
        assert (dest / rel).exists(), rel
    guide = Path(st.guide_path)
    assert guide.parent == cfg.guides_dir and guide.suffix == ".txt"
    text = guide.read_text(encoding="utf-8")
    for section in ("WHAT THIS AGENT DOES", "FIRST-TIME STARTUP", "Keys, webhooks and connectors",
                    "SAFETY AND CONDITIONS OF USE", "TROUBLESHOOTING", "BUILD COST"):
        assert section in text
    # The released agent passes its own suites, including the hidden ones.
    res = Sandbox(dest, tmp_path / "env").run_pytest(["tests", (dest / "evals" / "heldout").resolve()],
                                                     report_dir=tmp_path / "rep")
    assert res.ok and res.total == 9
    # Each stage did real work: self-fix, remediation, debugging.
    assert st.metrics["selffix_rounds"] == 1 and st.metrics["remediation_rounds"] == 1
    assert st.metrics["debug_hypotheses"] == 1 and st.results["final_review"]["approved"]
    assert "TOTAL COST OF PRODUCING THIS AGENT" in ui.text and "WEEKLY USAGE BY MODEL" in ui.text
    manifest = json.loads((dest / "docs" / "RELEASE_MANIFEST.json").read_text())
    assert manifest["models"]["builder"] == "claude-opus-5-5" and manifest["total_cost_usd"] > 0
    # Simulated runs keep their lessons and statistics apart from real ones.
    lessons = json.loads((cfg.memory_dir / "lessons_mock.json").read_text())
    assert len(lessons) == 2 and not (cfg.memory_dir / "lessons.json").exists()
    stats = json.loads((cfg.memory_dir / "routing_stats_mock.json").read_text())
    assert stats["by_role"]["builder"]["claude-opus-5-5"]["successes"] == 1
    # The release manifest says what ran: every locked test collected, none skipped.
    assert manifest["checks"]["locked_tests_required"] == 6 and manifest["checks"]["tests_skipped"] == []
    assert "6 of 9 tests passed" not in manifest["checks"]["final_counts"]  # 9 of 9: 3 acceptance + 3 hidden + 3 unit
    assert manifest["checks"]["final_counts"].startswith("9 of 9 tests passed (3 acceptance + 3 hidden + 3 unit)")
    # The sentinel .env never reaches the release, and the run folder sits outside the Triumvirate folder.
    assert not (dest / ".env").exists() and (pipe.ws.root / ".env").exists()
    assert cfg.app_root.resolve() not in cfg.runs_dir.resolve().parents


def test_acceptance_tests_are_locked_against_builder(cfg, tmp_path):
    pipe, ok, _ = _build(cfg, tmp_path / "runs" / "run1")
    assert ok
    assert any(k.startswith("tests/acceptance/") for k in pipe.state.locks)
    assert any(k.startswith("heldout/") for k in pipe.state.locks)
    builder_ctx = (tmp_path / "runs" / "run1" / "builder_context.txt").read_text()
    assert "test_r1_counts" in builder_ctx and "test_r6_negative_n_rejected" not in builder_ctx


def test_escalation_then_resume(cfg, tmp_path):
    cfg.raw["loops"]["debug_hypotheses"] = 0
    run_dir = tmp_path / "runs" / "run1"
    pipe, ok, ui = _build(cfg, run_dir)
    assert not ok and pipe.state.status == "escalated" and pipe.state.stage == "verify"
    assert (run_dir / "docs" / "ESCALATION.md").exists() and "ESCALATED TO YOU" in ui.text
    cfg.raw["loops"]["debug_hypotheses"] = 2
    state = RunState.load(run_dir / "state.json")
    router = make_router(cfg, mock=True, run_dir=run_dir, run_id=state.run_id, budget=Budget(15))
    router.human_note = "R6: negative n must raise ValueError."
    pipe2 = Pipeline(cfg, router, ScriptedUI([]), run_dir, state)
    assert pipe2.run() and pipe2.state.status == "done"


def test_no_internet_for_pytest_stops_the_run_without_spending_fix_rounds(cfg, tmp_path, monkeypatch):
    # Regression: the WordCount demo lists no requirements, yet its tests now run in a fresh venv that needs pytest
    # from PyPI. Offline, pip's output went to two self-fix and two remediation rounds before the run escalated
    # with "DEPENDENCY INSTALL FAILED" - paid model rounds in a real build, for an error no model can fix.
    from tests.builder.test_sandbox import OFFLINE_PIP

    tried = []

    def offline_ensure_env(self):
        tried.append(self.project_dir)
        return CommandResult(1, OFFLINE_PIP)

    monkeypatch.setattr(Sandbox, "ensure_env", offline_ensure_env)
    run_dir = tmp_path / "runs" / "run1"
    pipe, ok, ui = _build(cfg, run_dir)
    assert not ok and pipe.state.status == "escalated" and pipe.state.stage == "build" and len(tried) == 1
    esc = pipe.state.escalation
    assert esc["reason"].startswith("Could not install pytest") and "internet" in esc["recommendation"]
    assert "getaddrinfo failed" in esc["evidence"]
    stages = {c.stage for c in pipe.router.ledger.calls()}
    assert "build" in stages and not stages & {"review", "remediate", "verify"}
    assert "selffix_rounds" not in pipe.state.metrics      # no self-fix round was spent on pip's output
    assert "internet" in (run_dir / "docs" / "ESCALATION.md").read_text(encoding="utf-8")


def test_budget_exhaustion_escalates_cleanly(cfg, tmp_path):
    s = AgentSpec.from_dict(SPEC)
    run_dir = tmp_path / "runs" / "b"
    router = make_router(cfg, mock=True, run_dir=run_dir, run_id="b", budget=Budget(0.001))
    pipe = Pipeline(cfg, router, ScriptedUI([]), run_dir, RunState(run_id="b", spec=s.to_dict()))
    assert not pipe.run()
    assert pipe.state.status == "escalated" and "budget" in pipe.state.escalation["reason"]


def test_upgrade_build_uses_previous_version(cfg, tmp_path):
    pipe, ok, _ = _build(cfg, tmp_path / "runs" / "v1")
    assert ok
    v1 = Path(pipe.state.release_dir)
    data = tmp_path / "readings.csv"
    data.write_text("t,v\n1,2\n")
    atts = AttachmentSet()
    atts.add(v1)
    atts.add(data)
    assert atts.base is not None
    spec2 = {**SPEC, "version": "1.1.0"}
    pipe2, ok2, ui2 = _build(cfg, tmp_path / "runs" / "v2", spec=spec2, attachments=atts, run_id="run2")
    assert ok2, ui2.text
    dest = Path(pipe2.state.release_dir)
    assert dest.name == "WordCount_v1.1.0" and v1.exists()
    assert (dest / "evals" / "heldout" / "test_legacy_hidden.py").exists()
    assert (dest / "data" / "readings.csv").exists()
    assert pipe2.state.champion["tests"].startswith("9/9 passed")
    assert "Upgrade mode" in ui2.text


def test_unexpected_error_and_unreadable_response_escalate(cfg, tmp_path, monkeypatch):
    import triumvirate.providers.mock as mock

    s = AgentSpec.from_dict(SPEC)
    run_dir = tmp_path / "runs" / "x"
    router = make_router(cfg, mock=True, run_dir=run_dir, run_id="x", budget=Budget(15))
    pipe = Pipeline(cfg, router, ScriptedUI([]), run_dir, RunState(run_id="x", spec=s.to_dict()))
    monkeypatch.setattr(pipe, "stage_contract", lambda: (_ for _ in ()).throw(RuntimeError("disk full")))
    assert not pipe.run()
    assert pipe.state.status == "escalated" and "disk full" in pipe.state.escalation["reason"]

    real = mock._respond
    monkeypatch.setattr(mock, "_respond", lambda t, p, c: "not json at all" if t == "plan" else real(t, p, c))
    run_dir2 = tmp_path / "runs" / "y"
    router2 = make_router(cfg, mock=True, run_dir=run_dir2, run_id="y", budget=Budget(15))
    pipe2 = Pipeline(cfg, router2, ScriptedUI([]), run_dir2, RunState(run_id="y", spec=s.to_dict()))
    assert not pipe2.run()
    assert pipe2.state.stage == "build" and "could not be understood" in pipe2.state.escalation["reason"]


def test_acceptance_author_can_retire_old_tests_before_lock(cfg, tmp_path):
    from triumvirate.protocol import parse_output

    s = AgentSpec.from_dict(SPEC)
    run_dir = tmp_path / "runs" / "z"
    router = make_router(cfg, mock=True, run_dir=run_dir, run_id="z")
    pipe = Pipeline(cfg, router, ScriptedUI([]), run_dir, RunState(run_id="z", spec=s.to_dict()))
    pipe.ws.write("tests/acceptance/test_old.py", "def test_old():\n    pass\n", force=True)
    (pipe.heldout_dir / "test_legacy_old.py").write_text("def test_x():\n    pass\n", encoding="utf-8")
    pipe._apply_tests(parse_output("<<<DELETE tests/acceptance/test_old.py>>>\n<<<DELETE heldout/test_legacy_old.py>>>\n"
                                   "<<<FILE tests/acceptance/fixtures/sample.json>>>\n{}\n<<<END>>>"))
    assert not pipe.ws.exists("tests/acceptance/test_old.py") and not (pipe.heldout_dir / "test_legacy_old.py").exists()
    assert pipe.ws.exists("tests/acceptance/fixtures/sample.json")
    assert pipe.state.results["retired_tests"] == ["tests/acceptance/test_old.py", "heldout/test_legacy_old.py"]
