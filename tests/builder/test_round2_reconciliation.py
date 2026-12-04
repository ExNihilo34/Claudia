"""Tests for the changes made after the advisory council's Round 2 vote (council/RECOMMENDATION.md and
council/RECONCILIATION.md): the network guard's audit default and tier-2 block, the one-time notice before
the first paid build, the per-build run cap, and the pilot spec's shape."""

from __future__ import annotations

import json
import re
from pathlib import Path

from triumvirate.acknowledgement import (ACK_FILE, TIER2_REMINDER, acknowledgement_text, is_acknowledged,
                                         require_acknowledgement)
from triumvirate.cli import _preflight, _run_cap, main
from triumvirate.estimate import estimate_build
from triumvirate.pipeline import RunState
from triumvirate.pricing import PriceBook
from triumvirate.providers.mock import SPEC
from triumvirate.sandbox import AUDIT_FILE_NAME, audit_line, audit_summary, effective_network
from triumvirate.spec import AgentSpec
from triumvirate.ui import ScriptedUI
from triumvirate.usage import UsageTracker

ROOT = Path(__file__).resolve().parent.parent.parent


# ----------------------------------------------------------------------------- G4: network guard
def test_network_guard_defaults_to_audit_and_tier2_is_always_blocked():
    assert effective_network("audit", 0) == "audit"
    assert effective_network("audit", 1) == "audit"
    assert effective_network("audit", 2) == "block"
    assert effective_network("allow", 2) == "block"      # money or irreversible actions: never unguarded
    assert effective_network("block", 0) == "block"      # the owner may tighten the default
    assert effective_network("nonsense", 0) == "audit"   # a typo falls back to the safe default, not to "allow"
    assert effective_network("", 0) == "audit"


def test_shipped_config_uses_audit_by_default_and_vendor_default_effort_on_sonnet_roles():
    """Round 2 kept vendor-default effort on the pipeline's Sonnet/Opus roles; v1.2 (owner's instruction,
    October 31, 2026) moved the conversation roles to each vendor's most capable model - see test_v12_upgrade."""
    text = (ROOT / "config" / "triumvirate.toml").read_text(encoding="utf-8")
    assert 'network = "audit"' in text
    import tomllib

    roles = tomllib.loads(text)["roles"]
    assert roles["remediator"]["model"] == "claude-sonnet-5-5" and roles["remediator"]["effort"] == "high"
    for role in ("planner", "builder"):
        assert roles[role]["model"] == "claude-opus-5-5" and roles[role]["effort"] == "medium", role
    assert roles["lesson_distiller"]["effort"] == "low"


def test_audit_summary_reads_the_guard_log_and_reports_it_plainly(tmp_path):
    assert audit_summary(tmp_path, "audit") == {"mode": "audit", "attempts": 0, "distinct": 0, "targets": []}
    assert "no attempt" in audit_line(audit_summary(tmp_path, "audit"))
    (tmp_path / AUDIT_FILE_NAME).write_text(
        json.dumps({"kind": "connect", "target": "example.com"}) + "\n"
        + json.dumps({"kind": "connect", "target": "example.com"}) + "\n"
        + json.dumps({"kind": "open_env_outside_project", "target": "/x/.env"}) + "\n"
        + "garbage line\n", encoding="utf-8")
    s = audit_summary(tmp_path, "audit")
    assert s["attempts"] == 4 and s["distinct"] == 3 and s["targets"][0] == "connect -> example.com"
    line = audit_line(s)
    assert "4 attempt(s)" in line and "recorded (allowed)" in line and "SANDBOX_AUDIT.jsonl" in line
    assert "blocked" in audit_line(audit_summary(tmp_path, "block"))
    assert "off" in audit_line(audit_summary(tmp_path, "allow"))


def test_pipeline_uses_audit_for_tier1_and_block_for_tier2(cfg, tmp_path):
    from triumvirate.pipeline import Pipeline
    from triumvirate.runtime import make_router
    from triumvirate.usage import Budget

    for tier, expected in ((0, "audit"), (1, "audit"), (2, "block")):
        spec = dict(SPEC, side_effect_tier=tier)
        s = AgentSpec.from_dict(spec)
        s.apply_safety_requirements()
        run_dir = tmp_path / "runs" / f"t{tier}"
        router = make_router(cfg, mock=True, run_dir=run_dir, run_id=f"t{tier}", budget=Budget(15))
        pipe = Pipeline(cfg, router, ScriptedUI([]), run_dir, RunState(run_id=f"t{tier}", spec=s.to_dict(),
                                                                       approved_at="test", mock=True))
        assert pipe.sandbox.network == expected, tier


def test_release_manifest_and_screen_carry_the_network_audit(cfg, tmp_path):
    from triumvirate.pipeline import Pipeline
    from triumvirate.runtime import make_router
    from triumvirate.usage import Budget

    s = AgentSpec.from_dict(SPEC)
    s.apply_safety_requirements()
    run_dir = tmp_path / "runs" / "r"
    router = make_router(cfg, mock=True, run_dir=run_dir, run_id="r", budget=Budget(15))
    ui = ScriptedUI([])
    pipe = Pipeline(cfg, router, ui, run_dir, RunState(run_id="r", spec=s.to_dict(), approved_at="test", mock=True,
                                                       run_cap=4.0))
    assert pipe.run(), ui.text
    manifest = json.loads((Path(pipe.state.release_dir) / "docs" / "RELEASE_MANIFEST.json").read_text())
    assert manifest["sandbox_audit"]["mode"] == "audit" and manifest["sandbox_audit"]["attempts"] == 0
    assert manifest["run_cap_usd"] == 4.0
    assert "NETWORK GUARD (audit): no attempt" in ui.text


# ----------------------------------------------------------------------------- G6: the one-time notice
def test_acknowledgement_is_skipped_in_mock_shown_once_and_needs_a_typed_yes(tmp_path):
    mem = tmp_path / "memory"
    ui = ScriptedUI([])
    assert require_acknowledgement(mem, ui, mock=True, tier=2, run_cap=15, weekly_total=77)
    assert not is_acknowledged(mem) and "five things" not in ui.text          # mock runs never show it

    ui = ScriptedUI(["y"])                                                    # "y" is not "yes"
    assert not require_acknowledgement(mem, ui, mock=False, tier=0, run_cap=15, weekly_total=77)
    assert "five things you should know" in ui.text and "Stopped" in ui.text and not is_acknowledged(mem)

    ui = ScriptedUI(["YES"])
    assert require_acknowledgement(mem, ui, mock=False, tier=0, run_cap=4, weekly_total=77)
    assert is_acknowledged(mem)
    data = json.loads((mem / ACK_FILE).read_text())
    assert data["accepted_at"] and data["version"] == 1
    assert "$4.00" in ui.text and "$77.00" in ui.text                          # the real caps, not placeholders

    ui = ScriptedUI([])                                                       # second build: not shown again
    assert require_acknowledgement(mem, ui, mock=False, tier=1, run_cap=15, weekly_total=77)
    assert "five things" not in ui.text and TIER2_REMINDER not in ui.text

    ui = ScriptedUI([])                                                       # first tier-2 build: one reminder line
    assert require_acknowledgement(mem, ui, mock=False, tier=2, run_cap=15, weekly_total=77)
    assert TIER2_REMINDER in ui.text and "five things" not in ui.text


def test_yes_flag_cannot_accept_the_notice_on_the_owners_behalf(tmp_path):
    mem = tmp_path / "memory"
    ui = ScriptedUI([])
    assert not require_acknowledgement(mem, ui, mock=False, tier=0, run_cap=15, weekly_total=77, interactive=False)
    assert "without --yes" in ui.text and not is_acknowledged(mem)


def test_notice_text_matches_the_owner_seats_five_points():
    text = " ".join(acknowledgement_text(run_cap=15, weekly_total=77).split())   # the screen wraps lines
    for phrase in ("checked against 0 real builds", "probably low for the Claude parts", "$15.00", "$77.00",
                   "runs on this PC as you", "removed from its environment", "files outside Triumvirate's run folder",
                   "written to misbehave", "public internet", "ESCALATION.md", "not the one Triumvirate was tested on",
                   "demo_offline.bat"):
        assert phrase in text, phrase
    import re

    assert not re.search(r"\bhangs?\b", text.lower())   # the process-tree kill shipped, so the hang sentence was removed


def test_preflight_shows_the_notice_before_the_first_paid_build_only(cfg, tmp_path):
    spec = AgentSpec.from_dict(SPEC)
    est = estimate_build(spec, cfg, PriceBook(cfg.pricing))
    tracker = UsageTracker(tmp_path / "u.jsonl", cfg.weekly_limits)
    cfg.memory_dir.mkdir(parents=True, exist_ok=True)

    ui = ScriptedUI(["y"])                                     # mock: no notice, straight to the y/n
    assert _preflight(cfg, est, tracker, ui, mock=True)
    assert "five things" not in ui.text

    ui = ScriptedUI(["no"])                                    # real: the notice first; declining stops before the y/n
    assert not _preflight(cfg, est, tracker, ui, mock=False)
    assert "five things" in ui.text and "Begin building" not in ui.text

    ui = ScriptedUI(["yes", "y"])                              # real: accepted, then the usual y/n
    assert _preflight(cfg, est, tracker, ui, mock=False, tier=1)
    assert is_acknowledged(cfg.memory_dir) and "Begin building" in ui.text

    ui = ScriptedUI(["y"])                                     # next real build: no notice
    assert _preflight(cfg, est, tracker, ui, mock=False)
    assert "five things" not in ui.text

    ui = ScriptedUI([])                                        # --yes after acceptance is fine; before it, refused
    assert _preflight(cfg, est, tracker, ui, mock=False, yes=True)
    (cfg.memory_dir / ACK_FILE).unlink()
    assert not _preflight(cfg, est, tracker, ScriptedUI([]), mock=False, yes=True)


# ----------------------------------------------------------------------------- the per-build run cap
def test_run_cap_override_and_resume_raise(app, cfg, tmp_path, capsys):
    default_cap = float(cfg.get("budget", "max_usd_per_run"))   # the owner's own setting, whatever it is
    assert _run_cap(cfg) == default_cap and _run_cap(cfg, 4) == 4.0 and _run_cap(cfg, 0) == default_cap
    assert _run_cap(cfg, None) == default_cap
    spec_file = tmp_path / "spec.json"
    spec_file.write_text(json.dumps(SPEC))
    assert main(["--mock", "--config", str(app), "build", "--spec", str(spec_file), "--yes", "--cap", "4"]) == 0
    out = capsys.readouterr().out
    assert "Run cap for this build: $4.00" in out and "AGENT READY" in out
    states = list(cfg.runs_dir.glob("*/state.json"))
    assert len(states) == 1
    st = RunState.load(states[0])
    assert st.run_cap == 4.0 and st.status == "done"
    # a finished run is reported as finished even with --cap
    assert main(["--mock", "--config", str(app), "resume", st.run_id, "--cap", "6"]) == 0
    assert "already finished" in capsys.readouterr().out
    # a run that has spent its whole cap is refused until the cap is raised
    st.status = "escalated"
    st.stage = "verify"
    st.run_cap = 0.0001
    st.save(states[0])
    assert main(["--mock", "--config", str(app), "resume", st.run_id]) == 2
    assert "--cap" in capsys.readouterr().out
    # an old state file without run_cap still loads (0.0 -> the configured cap)
    data = json.loads(states[0].read_text())
    data.pop("run_cap")
    states[0].write_text(json.dumps(data))
    assert RunState.load(states[0]).run_cap == 0.0


def test_pilot_spec_has_what_the_council_asked_for():
    d = json.loads((ROOT / "benchmarks" / "pilot_tier1.json").read_text(encoding="utf-8"))
    assert d["side_effect_tier"] == 1
    deps = " ".join(d["dependencies"])
    assert "requests" in deps and "python-dotenv" in deps
    assert d["backtest"]["enabled"] and set(d["backtest"]["metrics"]) == {"tasks_matched", "parse_errors"}
    assert any("parent folder" in r["text"] for r in d["requirements"])          # the sentinel .env is exercised
    assert 8 <= len(d["requirements"]) <= 14
    spec = AgentSpec.from_dict(d)
    added = spec.apply_safety_requirements()
    assert added, "a tier-1 spec must receive the dry-run and limit requirements"
    bat = (ROOT / "run_pilot.bat").read_text(encoding="utf-8")
    assert "benchmarks\\pilot_tier1.json" in bat and "--cap 4" in bat and "--yes" not in bat


# ----------------------------------------------------------------------------- after the independent review
def test_backtest_of_a_tier2_agent_runs_with_the_network_blocked(cfg, tmp_path, monkeypatch):
    """The reviewer noted the backtest tier-2 path was only confirmed by reading; this exercises it."""
    import triumvirate.backtest as bt_mod
    from triumvirate.backtest import backtest_agent

    agent = tmp_path / "Agent"
    (agent / "docs").mkdir(parents=True)
    (agent / "pkg").mkdir()
    (agent / "pkg" / "__init__.py").write_text("")
    (agent / "tests").mkdir()
    (agent / "tests" / "test_ok.py").write_text("def test_ok():\n    assert True\n")
    (agent / "requirements.txt").write_text("")
    seen: dict[str, str] = {}
    real_sandbox = bt_mod.Sandbox

    class SpySandbox(real_sandbox):
        def __init__(self, *a, **kw):
            super().__init__(*a, **kw)
            seen["network"] = self.network

    monkeypatch.setattr(bt_mod, "Sandbox", SpySandbox)
    for tier, expected in ((1, "audit"), (2, "block")):
        (agent / "docs" / "spec.json").write_text(json.dumps({"name": "A", "version": "1.0.0", "package": "pkg",
                                                               "side_effect_tier": tier}))
        ok, text = backtest_agent(agent, cfg)
        assert seen["network"] == expected, (tier, text)
        assert "NETWORK GUARD" in text and ("blocked" in text if tier == 2 else "recorded" in text), text


def test_openai_prices_match_the_vendor_pages_checked_by_the_council():
    """ADDENDUM-01A item 1 / handoff section 8: the nine corrected OpenAI figures, USD per 1M tokens."""
    from triumvirate.config import load_config
    book = PriceBook(load_config(ROOT / "config" / "triumvirate.toml").pricing)
    terra, luna = book.price("gpt-5.6-terra"), book.price("gpt-5.6-luna")
    assert (terra.input, terra.output, terra.cached_input, terra.cache_write) == (2.00, 12.00, 0.20, 2.50)
    assert (luna.input, luna.output, luna.cached_input, luna.cache_write) == (0.20, 1.20, 0.02, 0.25)
    import tomllib
    raw = tomllib.loads((ROOT / "config" / "triumvirate.toml").read_text(encoding="utf-8"))["pricing"]["gpt-5.6-sol"]
    assert (raw["input"], raw["output"], raw["cached_input"], raw["cache_write"]) == (5.00, 30.00, 0.50, 6.25)
    sched = raw["schedule"][0]
    assert str(sched["until"]) == "2026-11-21"
    assert (sched["input"], sched["output"], sched["cached_input"], sched["cache_write"]) == (4.00, 20.00, 0.40, 5.00)
    argon = tomllib.loads((ROOT / "config" / "triumvirate.toml").read_text(encoding="utf-8"))["pricing"]["gemini-4-argon"]
    assert (argon["input"], argon["output"]) == (4.00, 20.00) and str(argon["schedule"][0]["until"]) == "2026-11-30"


def test_estimate_counts_claude_thinking_at_the_configured_effort(cfg):
    """RECONCILIATION row B9: reasoning overhead enters the estimate per role effort (council G3)."""
    from triumvirate.estimate import REASONING_OVERHEAD

    assert REASONING_OVERHEAD["high"] > REASONING_OVERHEAD["medium"] > REASONING_OVERHEAD["low"] > 0
    spec = AgentSpec.from_dict(SPEC)
    base = estimate_build(spec, cfg, PriceBook(cfg.pricing))
    for role in ("builder", "planner", "spec_writer", "remediator"):
        cfg.roles[role].effort = "low"
    lower = estimate_build(spec, cfg, PriceBook(cfg.pricing))
    assert lower.expected_usd < base.expected_usd
    builder_base = [ln for ln in base.expected if ln.role == "builder"]
    builder_low = [ln for ln in lower.expected if ln.role == "builder"]
    assert builder_base and builder_low
    assert builder_base[0].usage.output_tokens > builder_low[0].usage.output_tokens


def test_launchers_are_crlf_and_resume_run_bat_uses_delayed_expansion():
    """The reviewer reproduced that %VAR% inside a parenthesised block expands before `set /p` runs."""
    for bat in ROOT.glob("*.bat"):
        if re.match(r"resume_.*\d{8}-\d{6}\.bat$", bat.name):
            continue   # one-shot resume scripts written for a single run are not shipped launchers
        data = bat.read_bytes()
        assert b"\r\n" in data and b"\n" not in data.replace(b"\r\n", b""), f"{bat.name} is not CRLF"
    text = (ROOT / "resume_run.bat").read_text(encoding="utf-8")
    assert "EnableDelayedExpansion" in text and "!RUNID!" in text and "%RUNID%" not in text
    assert "--mock resume" in text and "resume_run.bat --mock <run id>" not in text
    assert "--cap" in text


def test_ping_plan_pings_each_model_at_its_smallest_role_cap(cfg):
    from triumvirate.cli import _ping_plan

    plan = _ping_plan(cfg)
    assert {m for m, *_ in plan} == set(cfg.models_in_use())
    by_model = {m: (role, cap) for m, role, _esc, cap in plan}
    for model, (role, cap) in by_model.items():
        caps = [rc.max_output_tokens for rc in cfg.roles.values() if model in (rc.model, rc.escalation_model)]
        assert cap == min(caps), (model, role, cap, caps)
        assert cfg.roles[role].max_output_tokens == cap


def test_budget_stop_names_the_cap_option(cfg, tmp_path):
    from triumvirate.pipeline import Pipeline
    from triumvirate.runtime import make_router
    from triumvirate.usage import Budget

    s = AgentSpec.from_dict(SPEC)
    run_dir = tmp_path / "runs" / "b"
    router = make_router(cfg, mock=True, run_dir=run_dir, run_id="b", budget=Budget(0.001))
    pipe = Pipeline(cfg, router, ScriptedUI([]), run_dir, RunState(run_id="b", spec=s.to_dict(), mock=True))
    assert not pipe.run()
    rec = pipe.state.escalation["recommendation"]
    assert "--mock resume b --cap" in rec and "max_usd_per_run" in rec


def test_improve_auto_needs_the_notice_first(app, capsys):
    assert main(["--config", str(app), "improve", "auto"]) == 2
    assert "one-time notice" in capsys.readouterr().out
