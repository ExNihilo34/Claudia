"""Regression tests for the v1.1 changes made from the advisory council's findings (ADDENDUM-01A items).

Each test names the finding it pins. All run offline with the simulated provider."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

from triumvirate.attachments import AttachmentSet
from triumvirate.cli import main
from triumvirate.config import ConfigError, load_config
from triumvirate.ledger import Ledger
from triumvirate.llm import OutputCutOff, redact_keys
from triumvirate.pipeline import Pipeline, RunLock, RunState, _norm_id
from triumvirate.pricing import PriceBook
from triumvirate.providers.base import Completion, Usage, classify_provider_error
from triumvirate.providers.mock import ACCEPTANCE, HELDOUT, SPEC
from triumvirate.report import blocking_reasons, estimate_report
from triumvirate.runtime import make_router
from triumvirate.sandbox import Sandbox, clean_env, missing_required, write_sentinel_env
from triumvirate.spec import AgentSpec
from triumvirate.ui import ScriptedUI

ROOT = Path(__file__).resolve().parent.parent.parent
from triumvirate.usage import Budget, BudgetExceeded, UsageTracker, WeeklyLimitExceeded

SCRATCH_PROJECT = """
def add(a, b):
    return a + b
"""


def _project(root: Path, tests: dict[str, str]) -> Path:
    (root / "pkg").mkdir(parents=True, exist_ok=True)
    (root / "pkg" / "__init__.py").write_text("")
    (root / "pkg" / "m.py").write_text(SCRATCH_PROJECT)
    for rel, src in tests.items():
        p = root / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(src)
    return root


def _pipeline(cfg, run_dir: Path, *, spec: dict = SPEC, run_id: str = "run1", budget: float = 15.0,
              ui: ScriptedUI | None = None):
    s = AgentSpec.from_dict(spec)
    s.apply_safety_requirements()
    router = make_router(cfg, mock=True, run_dir=run_dir, run_id=run_id, budget=Budget(budget))
    state = RunState(run_id=run_id, spec=s.to_dict(), approved_at="test", mock=True)
    ui = ui or ScriptedUI([])
    return Pipeline(cfg, router, ui, run_dir, state), ui


# ----------------------------------------------------------------------------- item 6: the test gate
def test_gate_rejects_skipped_locked_tests(tmp_path):
    proj = _project(tmp_path / "p", {"tests/acceptance/test_acc.py":
                                      "import pytest\nfrom pkg.m import add\n\n@pytest.mark.skip\ndef test_r1_add():\n    assert add(1, 1) == 2\n"})
    res = Sandbox(proj, tmp_path / "env").run_pytest(["tests"], report_dir=tmp_path / "rep",
                                                      required={"tests/acceptance/test_acc.py": ["test_r1_add"]})
    assert not res.ok and res.missing_locked == ["tests/acceptance/test_acc.py::test_r1_add"]
    assert "LOCKED TEST(S) DID NOT RUN" in res.summary() and "did not run" in res.failure_report().lower() or \
        "were not collected" in res.failure_report()


def test_gate_rejects_locked_tests_hidden_by_a_conftest(tmp_path):
    proj = _project(tmp_path / "p", {
        "tests/acceptance/test_acc.py": "from pkg.m import add\n\ndef test_r1_add():\n    assert add(1, 1) == 3\n",
        "tests/unit/test_u.py": "def test_u():\n    assert True\n",
        "tests/conftest.py": "collect_ignore_glob = ['acceptance*']\n",
    })
    res = Sandbox(proj, tmp_path / "env").run_pytest(["tests"], report_dir=tmp_path / "rep",
                                                      required={"tests/acceptance/test_acc.py": ["test_r1_add"]})
    assert res.passed == 1 and not res.ok and res.missing_locked


def test_gate_rejects_locked_tests_hidden_by_pytest_config_files(tmp_path):
    """A builder-written pytest.ini (python_files) or pyproject.toml (addopts --ignore) must not let the gate
    report "passed" while a locked test never ran (council Round 2, architect seat)."""
    for name, src in (("pytest.ini", "[pytest]\npython_files = unit_*.py\naddopts = --ignore=tests/acceptance\n"),
                      ("pyproject.toml", "[tool.pytest.ini_options]\naddopts = '--ignore=tests/acceptance'\n")):
        root = tmp_path / name.replace(".", "_")
        proj = _project(root, {
            "tests/acceptance/test_acc.py": "from pkg.m import add\n\ndef test_r1_add():\n    assert add(1, 1) == 3\n",
            "tests/unit/test_u.py": "def test_u():\n    assert True\n",
            name: src,
        })
        res = Sandbox(proj, tmp_path / "env").run_pytest(["tests"], report_dir=root / "rep",
                                                          required={"tests/acceptance/test_acc.py": ["test_r1_add"]})
        assert not res.ok, name
        assert res.missing_locked == ["tests/acceptance/test_acc.py::test_r1_add"] or res.failed >= 1, name


def test_missing_required_matches_parametrised_and_heldout_names():
    from triumvirate.sandbox import TestResult

    r = TestResult(total=3, passed=2, skipped=1, executed=["tests.acceptance.test_a::test_r1[x]",
                                                            "tests.acceptance.test_a::test_r1[y]",
                                                            "..heldout.test_h::test_r2"],
                   skipped_ids=["..heldout.test_h::test_r2"])
    missing = missing_required(r, {"tests/acceptance/test_a.py": ["test_r1"], "/abs/heldout/test_h.py": ["test_r2"]})
    assert missing == ["/abs/heldout/test_h.py::test_r2"]


def test_contract_renames_uncollectable_files_and_requires_hidden_tests(cfg, tmp_path, monkeypatch):
    import triumvirate.providers.mock as mock

    real = mock._respond

    def bad_names(t, p, c):
        if t in {"acceptance", "acceptance_more"}:
            return (f"<<<FILE tests/acceptance/acceptance_wordcount.py>>>\n{ACCEPTANCE}<<<END>>>\n"
                    f"<<<FILE tests/heldout/hidden_checks.py>>>\n{HELDOUT}<<<END>>>\n")
        return real(t, p, c)

    monkeypatch.setattr(mock, "_respond", bad_names)
    pipe, ui = _pipeline(cfg, tmp_path / "runs" / "r")
    assert pipe.run()
    assert pipe.ws.exists("tests/acceptance/test_acceptance_wordcount.py")
    assert (pipe.heldout_dir / "test_hidden_checks.py").exists()
    assert any("acceptance_wordcount.py ->" in x for x in pipe.state.results["renamed_tests"])
    manifest = json.loads((Path(pipe.state.release_dir) / "docs" / "RELEASE_MANIFEST.json").read_text())
    assert manifest["checks"]["locked_tests_required"] == 6 and manifest["checks"]["tests_executed"] == 9


def test_contract_escalates_when_no_hidden_tests_are_produced(cfg, tmp_path, monkeypatch):
    import triumvirate.providers.mock as mock

    real = mock._respond
    monkeypatch.setattr(mock, "_respond", lambda t, p, c: (
        f"<<<FILE tests/acceptance/test_wordcount.py>>>\n{ACCEPTANCE}<<<END>>>\n" if t in {"acceptance", "acceptance_more"}
        else real(t, p, c)))
    pipe, ui = _pipeline(cfg, tmp_path / "runs" / "r")
    assert not pipe.run()
    assert pipe.state.stage == "contract" and "hidden held-out" in pipe.state.escalation["evidence"]


def test_contract_treats_a_cut_off_block_as_a_problem_to_fix(cfg, tmp_path, monkeypatch):
    import triumvirate.providers.mock as mock

    real = mock._respond
    calls = {"n": 0}

    def cut_off_first(t, p, c):
        if t == "acceptance":
            calls["n"] += 1
            return f"<<<FILE tests/acceptance/test_wordcount.py>>>\n{ACCEPTANCE}<<<END>>>\n<<<FILE heldout/test_hidden.py>>>\nimport pytest\n"
        if t == "acceptance_more":
            calls["n"] += 1
            assert "cut off" in p
            return f"<<<FILE heldout/test_hidden.py>>>\n{HELDOUT}<<<END>>>\n"
        return real(t, p, c)

    monkeypatch.setattr(mock, "_respond", cut_off_first)
    pipe, ui = _pipeline(cfg, tmp_path / "runs" / "r")
    assert pipe.run() and calls["n"] >= 2
    assert sum(len(v) for v in pipe.locked_tests(include_heldout=True).values()) == 6


# ----------------------------------------------------------------------------- items 3 and 4: the sandbox
def test_sentinel_env_stops_walk_up_and_direct_read_is_refused(tmp_path):
    app = tmp_path / "app"
    app.mkdir()
    (app / ".env").write_text("ANTHROPIC_API_KEY=CANARY-SECRET-VALUE-1234567890\n")
    ws = app / "runs" / "r1" / "workspace"
    _project(ws, {"tests/test_env.py": '''
import os
from pathlib import Path

def walk_up():
    d = Path(__file__).resolve().parent
    while True:
        if (d / ".env").exists():
            return d / ".env"
        if d.parent == d:
            return None
        d = d.parent

def test_env_var_is_stripped():
    assert "ANTHROPIC_API_KEY" not in os.environ

def test_walk_up_finds_only_the_sentinel():
    found = walk_up()
    assert found is not None and "CANARY" not in found.read_text()

def test_direct_read_of_parent_env_is_refused():
    try:
        text = open(Path(__file__).resolve().parents[4] / ".env").read()   # tmp/app/.env, the CANARY
    except OSError:
        text = "refused"
    assert "CANARY" not in text

def test_dotenv_if_installed_loads_nothing_secret():
    try:
        import dotenv
    except ImportError:
        return
    dotenv.load_dotenv()
    assert "CANARY" not in os.environ.get("ANTHROPIC_API_KEY", "")
'''})
    write_sentinel_env(ws)
    os.environ["ANTHROPIC_API_KEY"] = "CANARY-SECRET-VALUE-1234567890"
    try:
        sb = Sandbox(ws, tmp_path / "env", network="block")
        res = sb.run_pytest(["tests"], report_dir=tmp_path / "rep")
    finally:
        del os.environ["ANTHROPIC_API_KEY"]
    assert res.ok and res.total == 4, res.failure_report()


def test_network_is_refused_in_block_mode_and_logged_in_audit_mode(tmp_path):
    proj = _project(tmp_path / "p", {"tests/test_net.py": '''
import socket

def test_remote_refused():
    try:
        socket.create_connection(("example.com", 80), timeout=3)
        refused = False
    except OSError as exc:
        refused = "network disabled" in str(exc)
    assert refused

def test_loopback_allowed():
    socket.getaddrinfo("localhost", 80)
'''})
    res = Sandbox(proj, tmp_path / "env", network="block").run_pytest(["tests"], report_dir=tmp_path / "rep")
    assert res.ok and res.total == 2, res.failure_report()
    proj2 = _project(tmp_path / "p2", {"tests/test_net.py": '''
import socket

def test_attempt_is_recorded():
    try:
        socket.getaddrinfo("example.com", 80)
    except OSError:
        pass
'''})
    Sandbox(proj2, tmp_path / "env2", network="audit").run_pytest(["tests"], report_dir=tmp_path / "rep2")
    audit = proj2 / ".sandbox_audit.jsonl"
    assert audit.exists() and "example.com" in audit.read_text()


def test_clean_env_sets_dry_run_and_guard_path(tmp_path):
    env = clean_env(tmp_path, network="block")
    assert env["DRY_RUN"] == "1" and env["TRIUMVIRATE_NO_NET"] == "block"
    assert env["PYTHONPATH"].endswith(str(tmp_path)) and "sandbox_guard" in env["PYTHONPATH"]
    assert "TRIUMVIRATE_NO_NET" not in clean_env(tmp_path)


def test_ensure_env_creates_a_clean_venv_with_pytest(tmp_path, monkeypatch):
    proj = tmp_path / "p"
    proj.mkdir()
    (proj / "requirements.txt").write_text("requests>=2\n")
    sb = Sandbox(proj, tmp_path / "env", pytest_version="9.9.9")
    created = {}

    def fake_create(self, env_dir):
        created["system_site_packages"] = self.system_site_packages
        py = sb._venv_python()
        py.parent.mkdir(parents=True, exist_ok=True)
        py.write_text("")

    commands = []

    def fake_run(args, *, timeout=None, extra_env=None, network=None):
        commands.append((args, network))
        from triumvirate.sandbox import CommandResult

        return CommandResult(0, "ok")

    monkeypatch.setattr("venv.EnvBuilder.create", fake_create)
    monkeypatch.setattr(sb, "run", fake_run)
    assert sb.ensure_env().ok
    assert created["system_site_packages"] is False
    pip_cmd = commands[0][0]
    assert "pip" in pip_cmd and "pytest==9.9.9" in pip_cmd and commands[0][1] == "allow"
    assert "import pytest" in " ".join(commands[1][0])
    assert sb.python() == sb._venv_python()


@pytest.mark.skipif(os.name == "nt", reason="process groups are POSIX; Windows uses taskkill /T")
def test_timeout_kills_the_whole_process_tree(tmp_path):
    proj = tmp_path / "p"
    proj.mkdir()
    marker = tmp_path / "grandchild.pid"
    script = proj / "spawn.py"
    script.write_text(f'''
import subprocess, sys, time
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"])
open({str(marker)!r}, "w").write(str(child.pid))
time.sleep(30)
''')
    res = Sandbox(proj, tmp_path / "env").run([sys.executable, str(script)], timeout=2)
    assert res.timed_out
    pid = int(marker.read_text())
    time.sleep(0.5)
    alive = True
    try:
        os.kill(pid, 0)
        # zombie or alive? a reaped-but-dead process raises ProcessLookupError; check /proc state
        alive = "zombie" not in Path(f"/proc/{pid}/status").read_text().lower() if Path(f"/proc/{pid}").exists() else False
    except ProcessLookupError:
        alive = False
    assert not alive


# ----------------------------------------------------------------------------- item 5: the router
class TruncatingProvider:
    """Cuts the first answer off, then answers properly; records the caps it was asked for."""

    def __init__(self, text="<<<NOTES>>>\nfine\n<<<END>>>", always=False):
        self.name = "anthropic"
        self.caps = []
        self.efforts = []
        self.text = text
        self.always = always

    def complete(self, *, model, system, context, prompt, history, max_output_tokens, effort=None, cache_key=None):
        self.caps.append(max_output_tokens)
        self.efforts.append(effort)
        cut = self.always or len(self.caps) == 1
        return Completion(text="<<<NOTES>>>\npart" if cut else self.text, usage=Usage(10, 5), model=model,
                          truncated=cut)


def _router_with(cfg, tmp_path, provider, budget=15.0):
    router = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r", budget=Budget(budget))
    for name in list(router.providers):
        router.providers[name] = provider
    return router


def test_truncated_answer_is_retried_with_a_larger_cap_then_reported(cfg, tmp_path):
    prov = TruncatingProvider()
    router = _router_with(cfg, tmp_path, prov)
    c = router.call("builder", "build", stage="build", files_to_write="- a.py - create - x", current_files="",
                    written="")
    assert c.text.startswith("<<<NOTES>>>") and prov.caps == [32000, 64000] and prov.efforts == ["medium", "low"]
    calls = router.ledger.calls()
    assert [x.truncated for x in calls] == [True, False]
    prov2 = TruncatingProvider(always=True)
    router2 = _router_with(cfg, tmp_path / "b", prov2)
    with pytest.raises(OutputCutOff) as exc:
        router2.call("reviewer", "review", stage="review", builder_notes="", test_results="", code="")
    assert "cut off" in str(exc.value) and "max_output_tokens" in str(exc.value)
    assert not list((tmp_path / "b" / "r" / "cache").glob("*.json"))   # nothing unusable is cached


def test_cached_answers_are_free_and_served_before_the_budget_check(cfg, tmp_path):
    router = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r", budget=Budget(15))
    first = router.call("planner", "plan", stage="build", existing="(none)")
    router.budget = Budget(0.00001)
    again = router.call("planner", "plan", stage="build", existing="(none)")
    assert again.cached_response and again.text == first.text
    router.forget(router.last_cache_key)
    with pytest.raises(BudgetExceeded):
        router.call("planner", "plan", stage="build", existing="(none)")


def test_own_api_key_text_is_redacted_before_a_call(cfg, tmp_path, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-proj-THISISAREALLOOKINGKEY1234567890")
    seen = {}

    class Spy:
        name = "openai"

        def complete(self, **kw):
            seen.update(kw)
            return Completion(text='{"ok": true}', usage=Usage(1, 1), model=kw["model"])

    router = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r")
    router.providers["openai"] = Spy()
    router.call("feasibility_checker", "spec_check", stage="conversation", focus="x",
                spec_json='{"note": "key sk-proj-THISISAREALLOOKINGKEY1234567890 leaked"}')
    assert "THISISAREALLOOKINGKEY" not in seen["prompt"] and "[REDACTED]" in seen["prompt"]
    assert any(e["kind"] == "key_redacted" for e in router.ledger.events())
    assert redact_keys("sk-ant-api03-ABCDEFGHIJKLMNOPQRSTUVWXYZ")[1] == 1


def test_parallel_calls_cannot_all_slip_under_the_budget(cfg, tmp_path):
    router = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r", budget=Budget(0.0))
    # Allow one full-output-cap reservation, but not two concurrent reservations.
    rc = cfg.role("council_claude")
    one = PriceBook(cfg.pricing).projected(rc.model, 200, rc.max_output_tokens)
    router.budget = Budget(one * 1.2)

    class Slow:
        name = "anthropic"

        def complete(self, **kw):
            time.sleep(0.2)
            return Completion(text="{}", usage=Usage(1, 1), model=kw["model"])

    router.providers["anthropic"] = Slow()
    results = []

    def go():
        try:
            router.call("council_claude", "council_member", stage="conversation", perspective="p",
                        draft_spec="{}", last_reply="", user_message=f"msg {threading.get_ident()}")
            results.append("ok")
        except BudgetExceeded:
            results.append("blocked")

    threads = [threading.Thread(target=go) for _ in range(3)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results.count("ok") == 1 and results.count("blocked") == 2


def test_weekly_tracker_reserves_in_flight_spend(tmp_path):
    tracker = UsageTracker(tmp_path / "usage.jsonl", {"m": 1.0})
    tracker.check("m", 0.6)
    with pytest.raises(WeeklyLimitExceeded):
        tracker.check("m", 0.6)
    tracker.release("m", 0.6)
    tracker.check("m", 0.6)


# ----------------------------------------------------------------------------- item 11: config and ledger
def test_every_model_in_use_needs_a_weekly_limit(app):
    import tomllib

    raw = tomllib.loads(app.read_text())
    raw["roles"]["builder"]["model"] = "new-model-x"
    raw["pricing"]["new-model-x"] = {"input": 1, "output": 2}
    text = app.read_text() + '\n[pricing."new-model-x"]\ninput = 1\noutput = 2\n'
    text = text.replace('[roles.builder]\nprovider = "anthropic"\nmodel = "claude-opus-5-5"',
                        '[roles.builder]\nprovider = "anthropic"\nmodel = "new-model-x"')
    app.write_text(text)
    with pytest.raises(ConfigError) as exc:
        load_config(app)
    assert "weekly_limits_usd" in str(exc.value)


def test_ledger_tolerates_a_truncated_last_line(tmp_path):
    led = Ledger(tmp_path)
    led.calls_file.write_text('{"ts": "2026-01-01T00:00:00", "model": "m", "cost_usd": 0.5}\n{"ts": "2026-01-')
    assert len(led.calls()) == 1 and led.total_cost() == 0.5


# ----------------------------------------------------------------------------- item 8: mock stays mock
def test_mock_run_cannot_be_resumed_into_paid_models(app, tmp_path, capsys):
    cfg = load_config(app)
    cfg.raw["loops"]["debug_hypotheses"] = 0
    run_dir = cfg.runs_dir / "m1"
    pipe, ui = _pipeline(cfg, run_dir, run_id="m1")
    assert not pipe.run() and pipe.state.status == "escalated"
    assert "--mock resume m1" in ui.text and "--mock resume m1" in (run_dir / "docs" / "ESCALATION.md").read_text()
    assert main(["--config", str(app), "resume", "m1"]) == 2
    out = capsys.readouterr().out
    assert "was a simulation" in out and "--mock resume m1" in out


def test_printed_commands_use_python_m_everywhere():
    import triumvirate

    root = Path(triumvirate.__file__).parent
    offenders = []
    for py in root.glob("*.py"):
        for i, line in enumerate(py.read_text(encoding="utf-8").splitlines(), 1):
            if "'triumvirate " in line and "python -m triumvirate" not in line and "prog=" not in line:
                offenders.append(f"{py.name}:{i}: {line.strip()[:80]}")
    assert not offenders, offenders


# ----------------------------------------------------------------------------- items 7, 13, 14: screens
def test_doctor_ping_covers_every_configured_model(app, capsys):
    assert main(["--mock", "--config", str(app), "doctor", "--ping"]) == 0
    out = capsys.readouterr().out
    cfg = load_config(app)
    for model in cfg.models_in_use():
        assert f"ok      {model}" in out, model
    assert "Ping cost" in out and "run folders are kept outside" in out


def test_preflight_refuses_over_limit_and_low_cap(cfg, tmp_path):
    from triumvirate.estimate import estimate_build

    spec = AgentSpec.from_dict(SPEC)
    est = estimate_build(spec, cfg, PriceBook(cfg.pricing))
    tracker = UsageTracker(tmp_path / "u.jsonl", {"claude-opus-5-5": 0.01})
    reasons = blocking_reasons(est, run_budget=0.05, tracker=tracker)
    assert any("run budget cap" in r for r in reasons) and any("claude-opus-5-5" in r for r in reasons)
    assert blocking_reasons(est, run_budget=15, tracker=UsageTracker(tmp_path / "v.jsonl", cfg.weekly_limits)) == []
    report = estimate_report(est, conversation_usd=0, run_budget=15, tracker=tracker, cfg=cfg)
    assert "not yet calibrated" in report and "Hard ceiling" in report and "model range" in report


def test_build_command_refuses_when_a_model_is_over_its_weekly_limit(app, tmp_path, capsys):
    text = app.read_text().replace('"claude-opus-5-5" = 25.00', '"claude-opus-5-5" = 0.01')
    app.write_text(text)
    cfg = load_config(app)
    cfg.memory_dir.mkdir(parents=True, exist_ok=True)
    (cfg.memory_dir / "usage_mock.jsonl").write_text(json.dumps({
        "ts": time.strftime("%Y-%m-%dT%H:%M:%S"), "run_id": "x", "stage": "build", "role": "builder",
        "provider": "anthropic", "model": "claude-opus-5-5", "cost_usd": 0.02, "mock": True,
        "input_tokens": 1, "output_tokens": 1, "cached_input_tokens": 0, "cache_write_tokens": 0}) + "\n")
    spec_file = tmp_path / "spec.json"
    spec_file.write_text(json.dumps(SPEC))
    assert main(["--mock", "--config", str(app), "build", "--spec", str(spec_file), "--yes"]) == 0
    out = capsys.readouterr().out
    assert "NOT STARTING THIS BUILD" in out and "AGENT READY" not in out


def test_release_reports_estimate_versus_actual_and_calibration(cfg, tmp_path):
    from triumvirate.calibration import Calibration

    pipe, ui = _pipeline(cfg, tmp_path / "runs" / "r")
    pipe.state.estimate = {"expected": 0.9, "low": 0.6, "high": 1.9}
    assert pipe.run()
    cost = (Path(pipe.state.release_dir) / "docs" / "COST_REPORT.txt").read_text()
    assert "Estimate shown before the build: $0.90" in cost and "actual was" in cost
    assert "far below what a real run costs" in cost
    cal = Calibration(tmp_path / "cal.json")
    assert "not yet calibrated" in cal.summary()
    cal.record(run_id="a", expected=1.0, high=2.0, actual=1.3)
    cal.record(run_id="b", expected=1.0, high=2.0, actual=2.5)
    assert "1.3x to 2.5x" in cal.summary() and "1 exceeded the high figure" in cal.summary()


def test_provider_errors_are_sorted_into_plain_kinds():
    assert classify_provider_error("AuthenticationError: Error code: 401 - invalid x-api-key")[0] == "key"
    assert classify_provider_error("NotFoundError: Error code: 404 - model_not_found gpt-9")[0] == "request"
    assert classify_provider_error("BadRequestError: 400 unknown parameter: prompt_cache_key")[0] == "request"
    assert classify_provider_error("RateLimitError: 429 Too Many Requests")[0] == "busy"
    assert classify_provider_error("APIConnectionError: connection error")[0] == "busy"


# ----------------------------------------------------------------------------- stage robustness
def test_review_accepts_a_bare_list_and_retries_an_aside_object(cfg, tmp_path, monkeypatch):
    import triumvirate.providers.mock as mock

    real = mock._respond
    attempts = {"n": 0}

    def odd_reviewer(t, p, c):
        if t == "review":
            attempts["n"] += 1
            if attempts["n"] == 1:
                return '{"thinking": "let me look"}'           # an aside, not a review
            return "Here you go:\n" + json.dumps(json.loads(real(t, p, c))["findings"])   # bare list
        return real(t, p, c)

    monkeypatch.setattr(mock, "_respond", odd_reviewer)
    pipe, ui = _pipeline(cfg, tmp_path / "runs" / "r")
    assert pipe.run() and attempts["n"] == 2
    assert pipe.state.metrics["review_findings"]["major"] == 1 and pipe.state.metrics["remediation_rounds"] == 1


def test_unreadable_answer_is_not_replayed_on_plain_resume(cfg, tmp_path, monkeypatch):
    import triumvirate.providers.mock as mock

    real = mock._respond
    state = {"bad": True}
    monkeypatch.setattr(mock, "_respond", lambda t, p, c: "not json" if (t == "plan" and state["bad"]) else real(t, p, c))
    run_dir = tmp_path / "runs" / "r"
    pipe, ui = _pipeline(cfg, run_dir)
    assert not pipe.run() and "could not be understood" in pipe.state.escalation["reason"]
    assert pipe.state.escalation["forget_cache"]
    n_calls = len(pipe.router.ledger.calls())
    state["bad"] = False
    # a plain resume (no note) must ask the model again, not replay the cached failure
    pipe.router.forget(pipe.state.escalation["forget_cache"])
    st = RunState.load(run_dir / "state.json")
    router = make_router(cfg, mock=True, run_dir=run_dir, run_id=st.run_id, budget=Budget(15))
    pipe2 = Pipeline(cfg, router, ScriptedUI([]), run_dir, st)
    assert pipe2.run() and len(router.ledger.calls()) > n_calls


def test_verifier_sees_the_real_diff_after_a_failed_call_and_resume(cfg, tmp_path, monkeypatch):
    import triumvirate.providers.mock as mock
    from triumvirate.providers.base import ProviderError

    real = mock._respond
    seen = {"diffs": []}
    state = {"fail": True}

    def flaky_verifier(t, p, c):
        if t == "verify_resolutions":
            if state["fail"]:
                state["fail"] = False
                raise ProviderError("503 overloaded")
            seen["diffs"].append(p)
        return real(t, p, c)

    monkeypatch.setattr(mock, "_respond", flaky_verifier)
    run_dir = tmp_path / "runs" / "r"
    pipe, ui = _pipeline(cfg, run_dir)
    assert not pipe.run() and pipe.state.stage == "remediate"
    st = RunState.load(run_dir / "state.json")
    router = make_router(cfg, mock=True, run_dir=run_dir, run_id=st.run_id, budget=Budget(15))
    assert Pipeline(cfg, router, ScriptedUI([]), run_dir, st).run()
    assert seen["diffs"] and "(no changes)" not in seen["diffs"][0] and "isinstance(text, str)" in seen["diffs"][0]


def test_wrong_locked_test_is_re_authored_once_then_released(cfg, tmp_path, monkeypatch):
    import triumvirate.providers.mock as mock

    real = mock._respond
    wrong = ACCEPTANCE.replace(") == 4", ") == 5", 1)   # the author got R1's expected count wrong
    assert wrong != ACCEPTANCE

    def responses(t, p, c):
        if t == "acceptance":
            return (f"<<<FILE tests/acceptance/test_wordcount.py>>>\n{wrong}<<<END>>>\n"
                    f"<<<FILE heldout/test_hidden.py>>>\n{HELDOUT}<<<END>>>\n")
        if t == "acceptance_fix":
            return (json.dumps({"verdicts": [{"test": "tests/acceptance/test_wordcount.py::test_r1_counts_whitespace_separated_words",
                                              "verdict": "test_wrong", "reason": "4 words, not 5"}]})
                    + f"\n<<<FILE tests/acceptance/test_wordcount.py>>>\n{ACCEPTANCE}<<<END>>>\n")
        return real(t, p, c)

    monkeypatch.setattr(mock, "_respond", responses)
    pipe, ui = _pipeline(cfg, tmp_path / "runs" / "r")
    assert pipe.run(), ui.text
    fixes = pipe.state.results["oracle_fixes"]
    assert len(fixes) == 1 and fixes[0]["rewritten"] == ["tests/acceptance/test_wordcount.py"]
    assert "corrected 1 locked test file" in ui.text
    assert pipe.state.locks["tests/acceptance/test_wordcount.py"] == pipe.ws.hashes(["tests/acceptance/test_wordcount.py"])["tests/acceptance/test_wordcount.py"]


def test_owner_can_accept_a_review_finding_by_note(cfg, tmp_path, monkeypatch):
    import triumvirate.providers.mock as mock

    real = mock._respond
    monkeypatch.setattr(mock, "_respond", lambda t, p, c: (
        json.dumps({"verdicts": [{"id": "F1", "status": "unresolved", "note": "still open"}], "new_findings": []})
        if t == "verify_resolutions" else real(t, p, c)))
    run_dir = tmp_path / "runs" / "r"
    pipe, ui = _pipeline(cfg, run_dir)
    assert not pipe.run() and pipe.state.stage == "remediate"
    assert "accept F3" in pipe.state.escalation["recommendation"] or "accept" in pipe.state.escalation["recommendation"]
    st = RunState.load(run_dir / "state.json")
    router = make_router(cfg, mock=True, run_dir=run_dir, run_id=st.run_id, budget=Budget(15))
    router.human_note = "accept F1: the type check is not needed for my use."
    pipe2 = Pipeline(cfg, router, ScriptedUI([]), run_dir, st)
    assert pipe2.run()
    assert any(r["disposition"] == "accepted by owner" and r["id"] == "F1" for r in pipe2.state.resolution_log)
    assert _norm_id(" f-1 ") == "f1"


def _hold_lock_in_another_process(run_dir: Path):
    """Start a real second process that takes the run lock and keeps it until killed."""
    import subprocess
    import sys
    import time as _t

    code = ("import sys, time; sys.path.insert(0, %r); from triumvirate.pipeline import RunLock; "
            "l = RunLock(%r); print('held' if l.acquire() else 'refused', flush=True); time.sleep(120)"
            % (str(ROOT), str(run_dir)))
    # Windows venv python.exe is a launcher: its PID differs from the interpreter holding
    # the lock, and killing it leaves that interpreter alive. Use the actual interpreter
    # for this process-lifetime test (the child imports our source explicitly above).
    executable = sys._base_executable if os.name == "nt" else sys.executable
    proc = subprocess.Popen([executable, "-c", code], stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "held"
    _t.sleep(0.1)
    return proc


def test_run_lock_refuses_a_second_process(cfg, tmp_path):
    run_dir = tmp_path / "runs" / "r"
    run_dir.mkdir(parents=True)
    pipe, ui = _pipeline(cfg, run_dir)
    holder = _hold_lock_in_another_process(run_dir)
    try:
        assert RunLock._alive(holder.pid) and RunLock(run_dir).holder() == holder.pid
        assert not pipe.run() and "already being worked on" in ui.text and str(holder.pid) in ui.text
    finally:
        holder.kill()
        holder.wait()
    # the OS released the lock with the process: a new window may take the run over at once
    assert not RunLock._alive(holder.pid)
    lock = RunLock(run_dir)
    assert lock.acquire() and lock.holder() == os.getpid()
    lock.release()
    assert not lock.path.exists()


def test_debug_hypothesis_is_saved_before_the_edit_is_applied(cfg, tmp_path, monkeypatch):
    pipe, ui = _pipeline(cfg, tmp_path / "runs" / "r")
    from triumvirate.workspace import Workspace

    real_apply = Workspace.apply
    seen = {}

    def spy_apply(self, parsed, **kw):
        if parsed.sections.get("HYPOTHESIS"):
            st = RunState.load(pipe.state_file)
            seen["saved_before_apply"] = bool(st.debug_log and st.debug_log[-1]["hypothesis"])
        return real_apply(self, parsed, **kw)

    monkeypatch.setattr(Workspace, "apply", spy_apply)
    assert pipe.run() and seen["saved_before_apply"]


# ----------------------------------------------------------------------------- item 9: released-agent commands
def test_backtest_runs_in_a_copy_without_secrets(cfg, tmp_path):
    from triumvirate.backtest import backtest_agent

    pipe, ui = _pipeline(cfg, tmp_path / "runs" / "r")
    assert pipe.run()
    dest = Path(pipe.state.release_dir)
    (dest / ".env").write_text("ROBINHOOD_TOKEN=live-secret\n")
    (dest / "session.pickle").write_bytes(b"x")
    ok, text = backtest_agent(dest, cfg)
    assert ok and "RESULT: PASS" in text and "without secret files" in text and ".env" in text
    work = cfg.runs_dir / "backtests" / dest.name / "workspace"
    assert not (work / "session.pickle").exists() and "live-secret" not in (work / ".env").read_text()


def test_released_setup_bat_runs_tests_in_dry_run_with_keys_hidden(cfg, tmp_path):
    pipe, ui = _pipeline(cfg, tmp_path / "runs" / "r")
    assert pipe.run()
    bat = (Path(pipe.state.release_dir) / "setup_and_test.bat").read_text()
    assert bat.index("set DRY_RUN=1") < bat.index("python -m pytest tests")
    assert "set TRIUMVIRATE_SANDBOX=1" in bat and "KEY TOKEN SECRET PASSWORD" in bat
    assert "activate.bat" in bat and "SOME TESTS FAILED" in bat
    guide = (Path(pipe.state.release_dir) / "USER_GUIDE.txt").read_text()
    assert "PowerShell" not in guide.split("4. FIRST-TIME STARTUP")[1].split("5. HOW TO USE IT")[0] or "blocks" in guide
    assert "dry-run" in guide.lower() and "runs as you, on your PC" in guide


def test_resume_reports_attachments_that_vanished(tmp_path):
    f = tmp_path / "notes.md"
    f.write_text("hello")
    atts = AttachmentSet()
    atts.add(f)
    state = atts.to_state()
    f.unlink()
    restored = AttachmentSet.from_state(state)
    assert restored.dropped and "notes.md" in restored.dropped[0] and not restored.items


def test_conversation_is_checkpointed_and_tier_is_confirmed(cfg, tmp_path):
    from triumvirate.council import Council

    router = make_router(cfg, mock=True, run_dir=tmp_path / "run", run_id="c1", use_cache=False)
    ui = ScriptedUI(["I need a bot that places orders", "/done", "money, it trades", "y"])
    council = Council(router, ui, budget=Budget(1.0), specs_dir=tmp_path / "specs", checkpoint_dir=tmp_path / "run")
    result = council.run()
    assert result.approved and result.spec.side_effect_tier == 2
    assert "Safety level raised to tier 2" in ui.text and "R-SAFE-5" in ui.text
    saved = json.loads((tmp_path / "run" / "conversation.json").read_text())
    assert saved["statements"][0].startswith("I need a bot") and saved["draft_spec"]


def test_old_guide_sentence_is_gone():
    root = Path(__file__).resolve().parents[2]
    guide = (root / "Triumvirate_User_Guide.txt").read_text(encoding="utf-8")
    assert "every test and backtest runs with keys removed" not in guide
    assert "runs as you" in guide
