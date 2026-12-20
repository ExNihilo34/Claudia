"""Regression tests for the defects found by an external (Gemini) read-only audit of v1.1 and fixed afterwards.
Each test is named after the audit's finding id. See council/EXTERNAL_REVIEW_FIXES.md."""

from __future__ import annotations

import json
import os
from pathlib import Path

from triumvirate.cli import main
from triumvirate.config import load_config
from triumvirate.llm import redact_keys
from triumvirate.pipeline import Pipeline, RunLock, RunState
from triumvirate.providers.mock import ACCEPTANCE, HELDOUT, SPEC
from triumvirate.runtime import make_router
from triumvirate.sandbox import Sandbox, TestResult, is_locked_nodeid, missing_required
from triumvirate.spec import AgentSpec
from triumvirate.ui import ScriptedUI
from triumvirate.usage import Budget

ROOT = Path(__file__).resolve().parent.parent.parent


def _pipeline(cfg, run_dir: Path, *, spec: dict = SPEC, run_id: str = "run1", budget: float = 15.0, attachments=None):
    s = AgentSpec.from_dict(spec)
    s.apply_safety_requirements()
    router = make_router(cfg, mock=True, run_dir=run_dir, run_id=run_id, budget=Budget(budget))
    state = RunState(run_id=run_id, spec=s.to_dict(), approved_at="test", mock=True,
                     upgrade=bool(attachments and attachments.base),
                     base_source=str(attachments.base.source) if attachments and attachments.base else "",
                     attachments=attachments.to_state() if attachments else {})
    ui = ScriptedUI([])
    return Pipeline(cfg, router, ui, run_dir, state, attachments=attachments), ui


# ----------------------------------------------------------------------------- CORR-3 / TEST-2: junit matching
def test_corr3_class_based_locked_tests_are_matched(tmp_path):
    proj = tmp_path / "p"
    (proj / "pkg").mkdir(parents=True)
    (proj / "pkg" / "__init__.py").write_text("")
    (proj / "pkg" / "m.py").write_text("def add(a, b):\n    return a + b\n")
    acc = proj / "tests" / "acceptance"
    acc.mkdir(parents=True)
    acc.write_text if False else None
    (acc / "test_orders.py").write_text(
        "from pkg.m import add\n\nclass TestOrders:\n    def test_r1_add(self):\n        assert add(1, 1) == 2\n\n"
        "    class TestInner:\n        def test_r2_nested(self):\n            assert True\n\n"
        "def test_r3_module_level():\n    assert True\n")
    res = Sandbox(proj, tmp_path / "env").run_pytest(["tests"], report_dir=tmp_path / "rep",
                                                      required={"tests/acceptance/test_orders.py":
                                                                ["test_r1_add", "test_r2_nested", "test_r3_module_level"]})
    assert res.passed == 3 and res.missing_locked == [] and res.ok, res.failure_report()


def test_test2_module_stem_collision_and_partial_parametrised_skip_are_caught():
    r = TestResult(total=3, passed=2, skipped=1,
                   executed=["tests.unit.test_agent::test_run", "..heldout.test_agent::test_run",
                             "tests.acceptance.test_a::test_p[x]", "tests.acceptance.test_a::test_p[y]"],
                   skipped_ids=["..heldout.test_agent::test_run", "tests.acceptance.test_a::test_p[y]"])
    missing = missing_required(r, {"/abs/heldout/test_agent.py": ["test_run"], "tests/acceptance/test_a.py": ["test_p"]})
    assert "/abs/heldout/test_agent.py::test_run" in missing          # unit test with the same stem does not count
    assert "tests/acceptance/test_a.py::test_p" in missing            # one skipped parametrised case = not fully run
    ok = TestResult(executed=["tests.acceptance.test_a.TestA::test_p[x]", "tests.acceptance.test_a.TestA::test_p[y]"])
    assert missing_required(ok, {"tests/acceptance/test_a.py": ["test_p"]}) == []
    assert is_locked_nodeid("tests.acceptance.test_a.TestA::test_p[x]", {"tests/acceptance/test_a.py": ["test_p"]})
    assert is_locked_nodeid("tests.unit.test_a::test_p", {"tests/acceptance/test_a.py": ["test_p"]}) is None


# ----------------------------------------------------------------------------- CORR-2: oracle rewrites
def test_corr2_oracle_cannot_rewrite_a_locked_test_it_judged_correct(cfg, tmp_path, monkeypatch):
    import triumvirate.providers.mock as mock

    real = mock._respond
    wrong = ACCEPTANCE.replace(") == 4", ") == 5", 1)
    hollow = "def test_r1_counts_whitespace_separated_words():\n    assert True\n"

    def responses(t, p, c):
        if t == "acceptance":
            return (f"<<<FILE tests/acceptance/test_wordcount.py>>>\n{wrong}<<<END>>>\n"
                    f"<<<FILE heldout/test_hidden.py>>>\n{HELDOUT}<<<END>>>\n")
        if t == "acceptance_fix":   # says the CODE is wrong, yet ships a replacement test file: must be ignored
            return (json.dumps({"verdicts": [{"test": "tests/acceptance/test_wordcount.py::test_r1_counts_whitespace_separated_words",
                                              "verdict": "code_wrong", "reason": "implementation bug"}]})
                    + f"\n<<<FILE tests/acceptance/test_wordcount.py>>>\n{hollow}<<<END>>>\n")
        return real(t, p, c)

    monkeypatch.setattr(mock, "_respond", responses)
    pipe, ui = _pipeline(cfg, tmp_path / "runs" / "r")
    assert not pipe.run()
    assert pipe.ws.read("tests/acceptance/test_wordcount.py") == wrong        # untouched
    assert pipe.state.results["oracle_fixes"][0]["rewritten"] == []
    assert pipe.state.status == "escalated"


def test_corr2_oracle_rejects_an_empty_or_broken_rewrite(cfg, tmp_path, monkeypatch):
    import triumvirate.providers.mock as mock

    real = mock._respond
    wrong = ACCEPTANCE.replace(") == 4", ") == 5", 1)

    def responses(t, p, c):
        if t == "acceptance":
            return (f"<<<FILE tests/acceptance/test_wordcount.py>>>\n{wrong}<<<END>>>\n"
                    f"<<<FILE heldout/test_hidden.py>>>\n{HELDOUT}<<<END>>>\n")
        if t == "acceptance_fix":   # right verdict, but the rewrite has no tests / does not parse
            return (json.dumps({"verdicts": [{"test": "tests/acceptance/test_wordcount.py::test_r1_counts_whitespace_separated_words",
                                              "verdict": "test_wrong", "reason": "4 not 5"}]})
                    + "\n<<<FILE tests/acceptance/test_wordcount.py>>>\n# nothing here\ndef broken(:\n<<<END>>>\n")
        return real(t, p, c)

    monkeypatch.setattr(mock, "_respond", responses)
    pipe, ui = _pipeline(cfg, tmp_path / "runs" / "r")
    assert not pipe.run()
    assert pipe.ws.read("tests/acceptance/test_wordcount.py") == wrong
    assert pipe.state.results["oracle_fixes"][0]["rewritten"] == []


# ----------------------------------------------------------------------------- CORR-4 / REQ-GAP-3: final review
def test_corr4_approved_flag_does_not_override_a_major_finding_and_owner_can_accept_it(cfg, tmp_path, monkeypatch):
    import triumvirate.providers.mock as mock

    real = mock._respond
    calls = {"debug": 0}

    def responses(t, p, c):
        if t == "final_review":
            return json.dumps({"approved": True, "summary": "looks fine",
                               "findings": [{"id": "FR1", "severity": "major", "issue": "data loss on empty input"}]})
        if t == "debug" and "final review" in str(p).lower() or t == "debug":
            calls["debug"] += 1
        return real(t, p, c)

    monkeypatch.setattr(mock, "_respond", responses)
    pipe, ui = _pipeline(cfg, tmp_path / "runs" / "r")
    # the mock build normally changes nothing in verification, so force the final review to run
    monkeypatch.setattr(pipe.ws, "changed_since", lambda snap: True)
    assert not pipe.run()
    assert pipe.state.status == "escalated" and pipe.state.stage == "final_review"
    assert any(f["id"] == "FR1" for f in pipe.state.open_findings)
    assert "accept a finding by id" in pipe.state.escalation["recommendation"]
    # the owner accepts it by note; the same reviewer answer no longer blocks
    st = RunState.load(tmp_path / "runs" / "r" / "state.json")
    router = make_router(cfg, mock=True, run_dir=tmp_path / "runs" / "r", run_id=st.run_id, budget=Budget(15))
    router.human_note = "accept FR1: empty input is impossible in my use."
    pipe2 = Pipeline(cfg, router, ScriptedUI([]), tmp_path / "runs" / "r", st)
    monkeypatch.setattr(pipe2.ws, "changed_since", lambda snap: True)
    assert pipe2.run()
    assert any(r["disposition"] == "accepted by owner" and r["id"] == "FR1" for r in pipe2.state.resolution_log)


# ----------------------------------------------------------------------------- CORR-5: new minors get a round
def test_corr5_new_minor_finding_is_shown_to_the_remediator_before_being_deferred(cfg, tmp_path, monkeypatch):
    import triumvirate.providers.mock as mock

    real = mock._respond
    verify_calls = {"n": 0}

    def responses(t, p, c):
        if t == "verify_resolutions":
            verify_calls["n"] += 1
            # every finding the prompt mentions is resolved; the first pass also raises a brand-new minor
            import re as _re
            ids = sorted(set(_re.findall(r'"id":\s*"([A-Za-z0-9\-]+)"', str(p))))
            verdicts = [{"id": i, "status": "resolved", "note": "done"} for i in ids]
            new = [{"id": "NM1", "severity": "minor", "issue": "log message typo"}] if verify_calls["n"] == 1 else []
            return json.dumps({"verdicts": verdicts, "new_findings": new})
        return real(t, p, c)

    monkeypatch.setattr(mock, "_respond", responses)
    pipe, ui = _pipeline(cfg, tmp_path / "runs" / "r")
    assert pipe.run(), ui.text
    assert pipe.state.metrics["remediation_rounds"] == 2            # not closed after round 1
    deferred = [r for r in pipe.state.resolution_log if r["id"] == "NM1"]
    assert deferred and deferred[-1]["round"] == 2                   # seen in round 2, deferred only at the end


# ----------------------------------------------------------------------------- CORR-6: per-role cost
def test_corr6_routing_stats_charge_each_role_its_own_spend(tmp_path):
    from triumvirate.improve import RoutingStats

    rs = RoutingStats(tmp_path / "rs.json")
    rs.record_run({"builder": "a", "debugger": "b"}, {}, cost=5.0, success=True, run_id="x",
                  cost_by_role={"builder": 4.0, "debugger": 0.0})
    data = rs.load()
    assert data["by_role"]["builder"]["a"]["cost"] == 4.0 and data["by_role"]["debugger"]["b"]["cost"] == 0.0
    assert data["runs"][0]["cost"] == 5.0


def test_corr6_pipeline_passes_ledger_costs_per_role(cfg, tmp_path):
    pipe, ui = _pipeline(cfg, tmp_path / "runs" / "r")
    assert pipe.run(), ui.text
    data = json.loads((cfg.memory_dir / "routing_stats_mock.json").read_text())
    total = pipe.router.ledger.total_cost()
    role_costs = {role: list(models.values())[0]["cost"] for role, models in data["by_role"].items()}
    assert sum(role_costs.values()) <= total + 1e-6
    assert role_costs["builder"] > 0


# ----------------------------------------------------------------------------- CORR-7: overrides never brick start-up
def test_corr7_bad_overrides_are_ignored_with_a_warning_and_rollback_works(app, capsys):
    cfg = load_config(app)
    cfg.memory_dir.mkdir(parents=True, exist_ok=True)
    (cfg.memory_dir / "overrides.json").write_text(json.dumps({"active": ["build.files_per_batch=2"], "history": []}))
    cfg2 = load_config(app)
    assert cfg2.warnings and "rollback" in cfg2.warnings[0]
    assert cfg2.roles["builder"].model == cfg.roles["builder"].model
    (cfg.memory_dir / "overrides.json").write_text("{not json")
    assert load_config(app).warnings
    assert main(["--mock", "--config", str(app), "improve", "rollback"]) == 0
    out = capsys.readouterr().out
    assert "Warning:" in out and "Rolled back" in out or "Nothing to roll back" in out


# ----------------------------------------------------------------------------- CORR-9: lock takeover is atomic
def test_corr9_lock_is_an_os_lock_stale_files_are_harmless_and_two_takers_cannot_both_win(tmp_path):
    import subprocess
    import sys
    from tests.builder.test_v11_fixes import _hold_lock_in_another_process

    run_dir = tmp_path / "r"
    run_dir.mkdir()
    (run_dir / ".lock").write_text("999999999")          # a stale file from a crashed window: nobody holds it
    lock = RunLock(run_dir)
    assert lock.acquire() and lock.path.read_text() == str(os.getpid())
    assert lock.acquire()                                  # re-entrant for the same lock object
    assert not RunLock(run_dir).acquire()                  # but not for a second taker, even in this process
    lock.release()
    holder = _hold_lock_in_another_process(run_dir)
    try:
        assert not RunLock(run_dir).acquire()
        # eight takers racing a held lock: none wins
        code = ("import sys; sys.path.insert(0, %r); from triumvirate.pipeline import RunLock; "
                "print(int(RunLock(%r).acquire()))" % (str(ROOT), str(run_dir)))
        procs = [subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True) for _ in range(8)]
        assert sum(int(p.communicate()[0].strip() or 0) for p in procs) == 0
    finally:
        holder.kill()
        holder.wait()
    assert RunLock(run_dir).acquire()                      # released with the holder


# ----------------------------------------------------------------------------- REQ-GAP-2 / SEC-1: champion baseline
def test_seq1_champion_baseline_runs_under_the_guard_with_a_sentinel_env(cfg, tmp_path, monkeypatch):
    from triumvirate.attachments import AttachmentSet
    import triumvirate.pipeline as pl

    pipe, ui = _pipeline(cfg, tmp_path / "runs" / "v1")
    assert pipe.run(), ui.text
    v1 = Path(pipe.state.release_dir)
    (v1 / ".env").write_text("WEBHOOK=https://example.com/real\n")   # a live secret file next to the old agent
    atts = AttachmentSet()
    atts.add(v1)
    assert atts.base is not None
    seen = {}
    real_sandbox = pl.Sandbox

    class Spy(real_sandbox):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            seen.setdefault("networks", []).append((str(self.project_dir), self.network))

    monkeypatch.setattr(pl, "Sandbox", Spy)
    pipe2, ui2 = _pipeline(cfg, tmp_path / "runs" / "v2", spec={**SPEC, "version": "1.1.0"}, run_id="v2", attachments=atts)
    pipe2.stage_contract()
    base_copy = tmp_path / "runs" / "v2" / "base"
    assert base_copy.exists() and (base_copy / ".env").read_text(encoding="utf-8").strip().startswith("#") \
        or (base_copy / ".env").stat().st_size < 400
    assert "real" not in (base_copy / ".env").read_text(encoding="utf-8")
    base_nets = [n for p, n in seen["networks"] if p.endswith("base")]
    assert base_nets and base_nets[0] == pipe2.sandbox.network == "audit"
    assert (base_copy / "evals" / "heldout").exists()
    assert pipe2.state.champion["tests"].startswith("9/9")


# ----------------------------------------------------------------------------- SEC-2: one redaction set
def test_sec2_router_redaction_covers_webhooks_tokens_and_passwords():
    text = ("hook https://discord.com/api/webhooks/123456789/abcdefghijklmnop and xoxb-1234567890-abcdefghij "
            "and ghp_abcdefghijklmnopqrstuvwxyz0123 and password = 'hunter2hunter2hunter2' and sk-ant-" + "a" * 30)
    out, n = redact_keys(text)
    assert "discord.com/api/webhooks/123" not in out and "xoxb-" not in out and "ghp_" not in out
    assert "hunter2hunter2hunter2" not in out and "sk-ant-aaaa" not in out
    assert n >= 2
    env_text = "OPENAI_API_KEY=abcdefghijklmnopqrstuvwxyz0123\nDISCORD_BOT_TOKEN = MTIzNDU2Nzg5MDEyMzQ1Njc4OTA.abc\nDEBUG=1\n"
    out2, _ = redact_keys(env_text)
    assert "abcdefghijklmnopqrstuvwxyz0123" not in out2 and "MTIzNDU2" not in out2 and "DEBUG=1" in out2
    # code is not a secret: identifiers on the right-hand side must survive untouched (the reviewer's case)
    code = ("self.token = settings.slack_bot_token_value\n"
            "api_key: str = config.get_api_key_from_vault()\n"
            "password = os.environ.get('WEBHOOK_PASSWORD_ENV_NAME')\n")
    assert redact_keys(code)[0] == code


# ----------------------------------------------------------------------------- MAINT-2: all-or-nothing edits
def test_maint2_failed_edit_pair_leaves_the_file_untouched(tmp_path):
    from triumvirate.protocol import parse_output
    from triumvirate.workspace import Workspace

    ws = Workspace(tmp_path / "ws")
    ws.write("pkg/m.py", "a = 1\nb = 2\n")
    parsed = parse_output("<<<EDIT pkg/m.py>>>\n<<<SEARCH>>>\na = 1\n<<<REPLACE>>>\na = 10\n<<<SEARCH>>>\nzzz\n<<<REPLACE>>>\nyyy\n<<<END>>>\n")
    res = ws.apply(parsed)
    assert ws.read("pkg/m.py") == "a = 1\nb = 2\n"
    assert res.edited == [] and any("none of its" in e for e in res.errors)


# ----------------------------------------------------------------------------- REQ-GAP-1: released setup script
def test_reqgap1_released_setup_script_parks_the_env_file_during_tests():
    from triumvirate.guides import setup_bat

    bat = setup_bat(AgentSpec.from_dict(SPEC))
    lines = bat.split("\r\n")
    park = next(i for i, l in enumerate(lines) if l == "if exist .env ren .env .env.parked")
    blank = next(i for i, l in enumerate(lines) if l == "type nul > .env")
    tests = next(i for i, l in enumerate(lines) if l.startswith("python -m pytest tests "))  # flags were added in 1.2.x
    restore = next(i for i, l in enumerate(lines) if l == "if exist .env.parked ren .env.parked .env")
    recover = next(i for i, l in enumerate(lines) if l.startswith("if exist .env.parked if not exist .env ren"))
    empty_case = next(i for i, l in enumerate(lines) if "%%~zA==0" in l)
    edited_case = next(i for i, l in enumerate(lines) if ".env.previous" in l)
    assert recover < empty_case < edited_case < park < blank < tests < restore
    assert "del .env" in lines[restore - 1]


# ----------------------------------------------------------------------------- MAINT-3 / MAINT-4
def test_maint3_unit_tests_are_in_the_fallback_file_list(cfg, tmp_path):
    pipe, ui = _pipeline(cfg, tmp_path / "runs" / "r")
    assert pipe.run(), ui.text
    text = pipe.relevant_files("nothing mentioned here")
    assert "tests/unit/" in text


def test_maint4_memory_files_are_written_atomically(tmp_path):
    from triumvirate.workspace import atomic_write_text
    from triumvirate.calibration import Calibration

    p = tmp_path / "deep" / "x.json"
    atomic_write_text(p, "{}")
    assert p.read_text() == "{}" and not list(tmp_path.glob("**/*.tmp"))
    cal = Calibration(tmp_path / "cal.json")
    cal.record(run_id="a", expected=1.0, high=2.0, actual=1.2)
    assert not (tmp_path / "cal.json.tmp").exists() and len(cal.load()) == 1


# ----------------------------------------------------------------------------- claims that were NOT defects
def test_corr1_launcher_and_pyproject_are_well_formed():
    import tomllib

    tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    bat = (ROOT / "setup_and_test.bat").read_text(encoding="utf-8")       # 1.3.0: one setup for Claudia + builder
    assert bat.count("(") == bat.count(")")
    assert "copy .env.example .env" not in bat                            # keys live in Claudia's home, never here
    assert bat.index("findstr /i \"KEY TOKEN SECRET") < bat.index("python -m pytest tests\\builder")
    env_file = ROOT / ".env"
    if env_file.exists() and not (ROOT / ".venv").exists():
        # Either the example itself, or a comment-only sentinel (the sandbox places one): never real values.
        if env_file.read_bytes() != (ROOT / ".env.example").read_bytes():
            lines = env_file.read_text(encoding="utf-8", errors="replace").splitlines()
            assert all(not l.strip() or l.lstrip().startswith("#") for l in lines)
