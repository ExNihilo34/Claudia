"""Version 1.2: token economy (caps untouched), model re-routing for the conversation roles, UI hooks."""

from __future__ import annotations

import json
import tomllib
from pathlib import Path

import pytest

from triumvirate.council import Council, apply_spec_patch
from triumvirate.pipeline import Pipeline, RunState
from triumvirate.protocol import ProtocolError
from triumvirate.providers.base import Completion, Usage
from triumvirate.providers.mock import SPEC
from triumvirate.runtime import make_router
from triumvirate.spec import AgentSpec
from triumvirate.ui import ScriptedUI
from triumvirate.usage import Budget

ROOT = Path(__file__).resolve().parent.parent.parent

# The owner's pre-set maximums as installed on October 31, 2026 (v1.1.1). v1.2 must not move them.
INSTALLED_V111_CAPS = {
    "budget": {"max_usd_per_run": 20.0, "max_usd_per_conversation": 5.0, "confirm_if_estimate_over": 5.0,
               "max_usd_per_improve": 20.0},
    "weekly_limits_usd": {"claude-opus-5-5": 25.0, "claude-sonnet-5-5": 10.0, "claude-haiku-5-5": 1.0,
                          "gemini-4-argon": 10.0, "gemini-3.8-flash": 3.0, "gpt-5.6-sol": 15.0,
                          "gpt-5.6-terra": 10.0, "gpt-5.6-luna": 3.0},
    "limits": {"max_output_tokens_ceiling": 64000},
    "loops": {"build_selffix": 2, "review_rounds": 2, "debug_hypotheses": 3, "final_review_rounds": 2,
              "test_trials": 2, "oracle_fixes": 1},
    "sandbox": {"test_timeout_seconds": 600, "pip_timeout_seconds": 900, "system_site_packages": False,
                "network": "audit"},
}


def _shipped() -> dict:
    return tomllib.loads((ROOT / "config" / "triumvirate.toml").read_text(encoding="utf-8"))


# ----------------------------------------------------------------------------- A2 caps unchanged
def test_caps_unchanged():
    raw = _shipped()
    for section, expected in INSTALLED_V111_CAPS.items():
        for key, value in expected.items():
            assert raw[section][key] == value, f"[{section}] {key} changed"
    assert set(raw["weekly_limits_usd"]) == set(INSTALLED_V111_CAPS["weekly_limits_usd"]), \
        "no weekly line may be added or removed without the owner's say-so"
    assert raw["weekly"]["enforce"] is True and raw["weekly"]["reset_day"] == "monday"


# ----------------------------------------------------------------------------- A7 routing
def test_routing_moves_conversation_roles_to_the_most_capable_models():
    roles = _shipped()["roles"]
    assert roles["council_claude"]["model"] == "claude-opus-5-5"
    assert roles["council_gemini"]["model"] == "gemini-4-argon"
    assert roles["council_openai"]["model"] == "gpt-5.6-sol"
    assert roles["synthesizer"]["model"] == "claude-opus-5-5"
    assert roles["spec_writer"]["model"] == "claude-opus-5-5" and roles["spec_writer"]["effort"] == "high"
    assert roles["turn_triager"]["model"] == "claude-haiku-5-5" and roles["turn_triager"]["max_output_tokens"] <= 500
    assert roles["json_repairer"]["model"] == "claude-haiku-5-5"
    # the pipeline roles the council review tuned are untouched
    assert roles["builder"]["model"] == "claude-opus-5-5" and roles["reviewer"]["model"] == "gemini-4-argon"
    assert roles["debugger"]["model"] == "gpt-5.6-terra" and roles["debugger"]["escalation_model"] == "gpt-5.6-sol"
    pricing = _shipped()["pricing"]
    assert pricing["claude-fable-5-1"]["input"] == 10.0 and pricing["claude-fable-5-1"]["output"] == 50.0
    assert "claude-fable-5-1" not in _shipped()["weekly_limits_usd"]   # opt-in only


def test_config_validates_and_optional_roles_are_optional(cfg, app):
    from triumvirate.config import load_config

    assert cfg.has_role("turn_triager") and cfg.has_role("json_repairer")
    text = app.read_text(encoding="utf-8")
    start = text.index("[roles.turn_triager]")
    end = text.index("[roles.json_repairer]")
    app.write_text(text[:start] + text[end:], encoding="utf-8")   # an older settings file without the triager
    older = load_config(app)
    assert not older.has_role("turn_triager")


# ----------------------------------------------------------------------------- A3 advisor gating
def _council(cfg, tmp_path, answers, **kw):
    router = make_router(cfg, mock=True, run_dir=tmp_path / "run", run_id="c1", use_cache=False)
    ui = ScriptedUI(answers)
    return Council(router, ui, budget=Budget(5.0), specs_dir=tmp_path / "specs", **kw), ui


def _calls(council, role):
    return [c for c in council.router.ledger.calls() if c.role == role]


def test_advisor_gating(cfg, tmp_path):
    council, ui = _council(cfg, tmp_path, [
        "I need a word counter that lists the most common words",   # turn 1: always the council
        "yes",                                                       # fast path: no triage call, no advisors
        "2",                                                         # fast path
        "Discord",                                                   # short -> triage (mock: answer)
        "Also add a JSON output option and a web dashboard please",  # triage (mock: council)
        "/quit"])
    council.run()
    advisors = _calls(council, "council_claude")
    triage = _calls(council, "turn_triager")
    synth = _calls(council, "synthesizer")
    assert len(synth) == 5                      # every turn gets a reply
    assert len(advisors) == 2                   # turns 1 and 5 only
    assert len(triage) == 2                     # "Discord" and the long message; yes/2 never reached the model
    assert council.turns_with_council == 2 and council.turns_without_council == 3
    kinds = [e["kind"] for e in council.router.ledger.events()]
    assert kinds.count("advisors_convened") == 2 and kinds.count("advisors_skipped") == 3
    assert "answering directly" in ui.text                 # the console status line
    assert any(k == "advisors" and not p["convened"] for k, p in ui.events)   # the structured event for the UI


def test_council_and_quick_commands_override_the_triage(cfg, tmp_path):
    council, ui = _council(cfg, tmp_path, ["word counter", "/quick", "Add a web dashboard and email reports",
                                           "/council", "ok", "/quit"])
    council.run()
    assert len(_calls(council, "council_claude")) == 2          # turn 1, and the /council-forced "ok"
    assert len(_calls(council, "synthesizer")) == 3
    assert "convened for your next message" in ui.text


def test_advisors_always_setting_restores_v11_behaviour(cfg, tmp_path):
    cfg.raw.setdefault("conversation", {})["advisors"] = "always"
    council, _ = _council(cfg, tmp_path, ["word counter", "yes", "no", "/quit"])
    council.run()
    assert len(_calls(council, "council_claude")) == 3 and not _calls(council, "turn_triager")


def test_advisors_never_setting(cfg, tmp_path):
    cfg.raw.setdefault("conversation", {})["advisors"] = "never"
    council, _ = _council(cfg, tmp_path, ["word counter", "add json output please and a dashboard", "/quit"])
    council.run()
    assert not _calls(council, "council_claude") and len(_calls(council, "synthesizer")) == 2   # never means never


def test_triage_failure_falls_back_to_the_council(cfg, tmp_path, monkeypatch):
    from triumvirate.providers import mock as mockmod

    real = mockmod._respond
    monkeypatch.setattr(mockmod, "_respond", lambda t, p, c: "garbage" if t == "triage" else real(t, p, c))
    council, _ = _council(cfg, tmp_path, ["word counter", "Discord", "/quit"])
    council.run()
    assert len(_calls(council, "council_claude")) == 2           # unclear triage -> council, never silence


# ----------------------------------------------------------------------------- A4 spec patches
def test_spec_patch_merge():
    draft = {"name": "A", "functions": ["x", "y"], "summary": "s"}
    out = apply_spec_patch(draft, {"functions": ["x", "y", "z"], "users": "me", "bogus": 1}, ["summary"])
    assert out == {"name": "A", "functions": ["x", "y", "z"], "users": "me"}
    assert draft == {"name": "A", "functions": ["x", "y"], "summary": "s"}   # the old draft is not mutated
    assert apply_spec_patch(draft, {}, []) == draft and apply_spec_patch(draft, None, None) == draft
    assert apply_spec_patch(draft, "nonsense", "nonsense") == draft


def test_synthesizer_patches_accumulate_and_whole_draft_is_still_accepted(cfg, tmp_path, monkeypatch):
    from triumvirate.providers import mock as mockmod

    real = mockmod._respond
    turn = {"n": 0}

    def respond(t, p, c):
        if t != "synthesizer":
            return real(t, p, c)
        turn["n"] += 1
        if turn["n"] == 1:
            return json.dumps({"reply": "ok", "spec_updates": {"name": "Agent", "functions": ["a"], "summary": "first"},
                               "remove_fields": [], "ready": False})
        if turn["n"] == 2:
            return json.dumps({"reply": "ok", "spec_updates": {"functions": ["a", "b"]}, "remove_fields": ["summary"],
                               "ready": False})
        return json.dumps({"reply": "ok", "draft_spec": {"name": "Whole", "functions": ["c"]}, "ready": True})

    monkeypatch.setattr(mockmod, "_respond", respond)
    council, _ = _council(cfg, tmp_path, ["first message about an agent", "second message with more detail here",
                                           "third message with even more detail here", "/quit"])
    council.run()
    assert council.draft == {"name": "Whole", "functions": ["c"]}
    drafts = [p["draft"] for k, p in council.ui.events if k == "draft"]
    assert drafts[0] == {"name": "Agent", "functions": ["a"], "summary": "first"}
    assert drafts[1] == {"name": "Agent", "functions": ["a", "b"]}


def test_recent_statements_are_bounded_but_spec_writer_gets_everything(cfg, tmp_path):
    cfg.raw.setdefault("conversation", {})["recent_statements"] = 2
    council, _ = _council(cfg, tmp_path, ["one about the agent", "two about the agent", "three about the agent",
                                           "/done", "none", "n"])
    council.run()
    assert council.statements[:3] == ["one about the agent", "two about the agent", "three about the agent"]
    text = council._recent_statements()
    assert "messages 1-1 are reflected" in text and "two about the agent" in text and "one about the agent" not in text


# ----------------------------------------------------------------------------- A5 ranked fix context
def _pipeline(cfg, tmp_path):
    s = AgentSpec.from_dict(SPEC)
    router = make_router(cfg, mock=True, run_dir=tmp_path / "runs" / "r", run_id="r", budget=Budget(15))
    state = RunState(run_id="r", spec=s.to_dict(), approved_at="test")
    return Pipeline(cfg, router, ScriptedUI([]), tmp_path / "runs" / "r", state)


def test_relevant_files_ranking(cfg, tmp_path):
    pipe = _pipeline(cfg, tmp_path)
    ws = pipe.ws
    ws.write("wordcount_agent/__init__.py", "")
    ws.write("wordcount_agent/core.py", "from wordcount_agent.util import clean\n\ndef count_words(t):\n    return len(clean(t).split())\n")
    ws.write("wordcount_agent/util.py", "def clean(t):\n    return t\n")
    ws.write("wordcount_agent/cli.py", "import argparse\n\ndef main():\n    pass\n" + "# pad\n" * 400)
    ws.write("wordcount_agent/other.py", "def other():\n    return 1\n" + "# pad\n" * 400)
    ws.write("tests/unit/test_core.py", "from wordcount_agent.core import count_words\n\ndef test_x():\n    assert count_words('a') == 1\n")
    ws.write("requirements.txt", "")
    failure = "FAILED tests/unit/test_core.py::test_x - wordcount_agent/core.py:4: AssertionError"
    out = pipe.relevant_files(failure, limit=1500)
    # mentioned file and its import neighbour (util) and the test that imports it come in full ...
    assert "def count_words(t)" in out and "def clean(t)" in out and "def test_x" in out
    # ... the big unrelated files are summarised, not dropped
    assert "### FILE: wordcount_agent/cli.py" in out and "signatures only" in out
    assert "# pad" not in out.split("### FILE: wordcount_agent/cli.py")[1]
    assert "def main()" in out                       # the signature survives in the summary
    events = [e for e in pipe.router.ledger.events() if e["kind"] == "fix_context_summarised"]
    assert events and events[-1]["files"] >= 2
    # a small project within budget is sent whole, as before
    full = pipe.relevant_files(failure)
    assert "signatures only" not in full and "# pad" in full


def test_fix_context_default_budget_comes_from_settings(cfg):
    assert int(cfg.get("build", "fix_context_chars")) == 60000


# ----------------------------------------------------------------------------- A6 repair before rerun
class _Scripted:
    """A provider whose answers are scripted per template, counting calls."""

    name = "anthropic"

    def __init__(self, answers: dict[str, list[str]]):
        self.answers = answers
        self.calls: list[str] = []

    def complete(self, *, model, system, context, prompt, history, max_output_tokens, effort=None, cache_key=None):
        import re

        template = re.match(r"ROLE:\s*(\w+)", system.strip()).group(1)
        self.calls.append(template)
        queue = self.answers.get(template, ["{}"])
        text = queue.pop(0) if len(queue) > 1 else queue[0]
        return Completion(text=text, usage=Usage(input_tokens=10, output_tokens=5), model=model)


def test_json_repair_before_rerun(cfg, tmp_path):
    router = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r", use_cache=False)
    # unquoted keys are beyond the parser's own tolerance (trailing commas and fences it repairs itself)
    scripted = _Scripted({"review": ['Here you go: {findings: [{id: "F1", severity: "major", issue: "x"}], summary: "s"}'],
                          "json_repair": ['{"findings": [{"id": "F1", "severity": "major", "issue": "x"}], "summary": "s"}']})
    router.providers = {"anthropic": scripted, "gemini": scripted, "openai": scripted}
    c = router.call("reviewer", "review", stage="review", builder_notes="", test_results="", code="")
    data = router.json_from(c, stage="review", role="reviewer")
    assert data["findings"][0]["id"] == "F1"
    kinds = [e["kind"] for e in router.ledger.events()]
    assert "json_repair" in kinds and "json_repaired" in kinds
    # the repair call was recorded and charged as a json_repairer call
    assert [x.role for x in router.ledger.calls()] == ["reviewer", "json_repairer"]


def test_json_repair_that_yields_nothing_raises_so_the_caller_can_rerun(cfg, tmp_path):
    router = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r", use_cache=False)
    scripted = _Scripted({"review": ["no json here at all"], "json_repair": ["{}"]})
    router.providers = {"anthropic": scripted, "gemini": scripted, "openai": scripted}
    c = router.call("reviewer", "review", stage="review", builder_notes="", test_results="", code="")
    with pytest.raises(ProtocolError):
        router.json_from(c, stage="review", role="reviewer")
    assert "json_repair_failed" in [e["kind"] for e in router.ledger.events()]


def test_review_stage_uses_one_cheap_repair_instead_of_a_second_full_review(cfg, tmp_path, monkeypatch):
    from triumvirate.providers import mock as mockmod

    real = mockmod._respond
    n = {"review": 0, "json_repair": 0}

    def respond(t, p, c):
        if t == "review":
            n["review"] += 1
            return "Review follows: " + str(json.loads(real(t, p, c)))   # Python repr: single quotes, not JSON
        if t == "json_repair":
            n["json_repair"] += 1
            return real("review", p, c)                                   # the repairer re-emits it as JSON
        return real(t, p, c)

    monkeypatch.setattr(mockmod, "_respond", respond)
    pipe = _pipeline(cfg, tmp_path)
    ok = pipe.run()
    assert ok and n["review"] == 1 and n["json_repair"] == 1
    roles = [c.role for c in pipe.router.ledger.calls()]
    assert roles.count("reviewer") == 1 and roles.count("json_repairer") == 1


def test_without_a_repairer_role_the_old_behaviour_remains(cfg, tmp_path):
    cfg.roles.pop("json_repairer")
    router = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r", use_cache=False)
    scripted = _Scripted({"review": ["not json"]})
    router.providers = {"anthropic": scripted, "gemini": scripted, "openai": scripted}
    c = router.call("reviewer", "review", stage="review", builder_notes="", test_results="", code="")
    with pytest.raises(ProtocolError):
        router.json_from(c, stage="review", role="reviewer")
    assert scripted.calls == ["review"]


# ----------------------------------------------------------------------------- UI hooks and reports
def test_pipeline_emits_structured_events_for_front_ends(cfg, tmp_path):
    pipe = _pipeline(cfg, tmp_path)
    assert pipe.run()
    kinds = [k for k, _ in pipe.ui.events]
    assert kinds.count("stage") == 14 and "release" in kinds and kinds[-1] == "stage"
    stages = [p for k, p in pipe.ui.events if k == "stage"]
    assert stages[0] == {**stages[0], "stage": "contract", "index": 0, "status": "running"}
    assert stages[-1]["stage"] == "release" and stages[-1]["status"] == "done" and stages[-1]["next"] == "done"
    rel = [p for k, p in pipe.ui.events if k == "release"][0]
    assert rel["name"] == "WordCount" and Path(rel["location"]).exists() and rel["total_cost"] > 0
    assert rel["startup"].strip() and rel["keys"].strip()
    assert "9 of 9 tests passed" in rel["checks"]["counts"]


def test_cost_report_mentions_the_economy_measures(cfg, tmp_path):
    from triumvirate.pricing import PriceBook
    from triumvirate.report import economy_summary, run_cost_report
    from triumvirate.runtime import usage_tracker

    events = [{"kind": "advisors_convened"}, {"kind": "advisors_skipped"}, {"kind": "advisors_skipped"},
              {"kind": "json_repaired"}, {"kind": "fix_context_summarised"}]
    assert economy_summary(events) == {"advisor_turns": 1, "advisor_turns_skipped": 2, "json_repairs": 1,
                                       "json_repairs_failed": 0, "fix_contexts_trimmed": 1}
    text = run_cost_report([], PriceBook(cfg.pricing), usage_tracker(cfg, mock=True), cfg, events=events)
    assert "2 turn(s) were answered directly" in text and "repaired cheaply" in text and "signature summaries" in text


def test_cancel_from_a_front_end_is_treated_like_ctrl_c(cfg, tmp_path):
    from triumvirate.ui import UserStop

    class StoppingUI(ScriptedUI):
        def status(self, text):
            super().status(text)
            if "writing files" in text:
                raise UserStop()

    s = AgentSpec.from_dict(SPEC)
    router = make_router(cfg, mock=True, run_dir=tmp_path / "runs" / "r", run_id="r", budget=Budget(15))
    pipe = Pipeline(cfg, router, StoppingUI([]), tmp_path / "runs" / "r", RunState(run_id="r", spec=s.to_dict()))
    with pytest.raises(UserStop):
        pipe.run()
    st = RunState.load(tmp_path / "runs" / "r" / "state.json")
    assert st.status == "interrupted" and st.stage == "build"
    # and it resumes to release afterwards
    router2 = make_router(cfg, mock=True, run_dir=tmp_path / "runs" / "r", run_id="r", budget=Budget(15))
    pipe2 = Pipeline(cfg, router2, ScriptedUI([]), tmp_path / "runs" / "r", RunState.load(tmp_path / "runs" / "r" / "state.json"))
    assert pipe2.run() and pipe2.state.status == "done"


def test_ui_launcher_is_crlf_and_version_is_1_2():
    from triumvirate import __version__

    assert __version__.startswith("1.3.")   # 1.3.0: the builder inside Claudia 3
    bat = (ROOT / "start_triumvirate_ui.bat").read_bytes()
    assert b"\r\n" in bat and b"\n" not in bat.replace(b"\r\n", b"") and b"python -m triumvirate %* ui" in bat
    assert (ROOT / "triumvirate" / "webui" / "static" / "index.html").exists()
    assert "webui/static/*" in (ROOT / "pyproject.toml").read_text(encoding="utf-8")


def test_ui_subcommand_is_registered():
    from triumvirate.cli import _parser

    args = _parser().parse_args(["ui", "--port", "9000", "--no-browser"])
    assert args.command == "ui" and args.port == 9000 and args.no_browser
    args = _parser().parse_args(["--mock", "ui"])
    assert args.mock and args.command == "ui"


# ----------------------------------------------------------------------------- independent review of v1.2.0 (fixes)
def test_failed_repair_keeps_the_expensive_calls_cache_key(cfg, tmp_path):
    """B1: after a failed repair, last_cache_key must name the expensive call so an escalation forgets THAT
    answer and resume re-asks the reviewer instead of replaying the broken text forever."""
    router = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r")   # cache on
    scripted = _Scripted({"review": ["prose with a stray {} in it"], "json_repair": ["{}"]})
    router.providers = {"anthropic": scripted, "gemini": scripted, "openai": scripted}
    c = router.call("reviewer", "review", stage="review", builder_notes="", test_results="", code="")
    primary = router.last_cache_key
    assert primary == c.meta["cache_key"]
    with pytest.raises(ProtocolError):
        router.json_from(c, stage="review", role="reviewer", valid=lambda v: isinstance(v, dict) and "findings" in v)
    assert router.last_cache_key == primary                       # not the repairer's key
    assert (router.cache_dir / f"{primary}.json").exists()
    router.forget(primary)
    assert not (router.cache_dir / f"{primary}.json").exists()   # the escalation's forget hits the right answer


def test_successful_repair_is_cached_under_the_expensive_key_for_resume(cfg, tmp_path):
    router = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r")
    scripted = _Scripted({"review": ['{findings: [{id: "F1", severity: "major", issue: "x"}], summary: "s"}'],
                          "json_repair": ['{"findings": [{"id": "F1", "severity": "major", "issue": "x"}], "summary": "s"}']})
    router.providers = {"anthropic": scripted, "gemini": scripted, "openai": scripted}
    c = router.call("reviewer", "review", stage="review", builder_notes="", test_results="", code="")
    router.json_from(c, stage="review", role="reviewer")
    assert scripted.calls == ["review", "json_repair"]
    # a resume replays the repaired JSON for free: no new reviewer call, no new repair
    router2 = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r")
    scripted2 = _Scripted({"review": ["should not be called"], "json_repair": ["should not be called"]})
    router2.providers = {"anthropic": scripted2, "gemini": scripted2, "openai": scripted2}
    c2 = router2.call("reviewer", "review", stage="review", builder_notes="", test_results="", code="")
    assert c2.cached_response and router2.json_from(c2, stage="review", role="reviewer")["findings"][0]["id"] == "F1"
    assert scripted2.calls == []


def test_escalated_review_is_reasked_on_resume_after_a_failed_repair(cfg, tmp_path, monkeypatch):
    """B1 end to end: reviewer answers prose, the repairer cannot help -> escalation; on resume the reviewer
    is asked again (not replayed), and when it answers properly the build goes on to release."""
    from triumvirate.providers import mock as mockmod

    real = mockmod._respond
    n = {"review": 0, "repair": 0, "good": False}

    def respond(t, p, c):
        if t == "review":
            n["review"] += 1
            return real(t, p, c) if n["good"] else "I looked at the code and it seems fine, nothing to report here."
        if t == "json_repair":
            n["repair"] += 1
            return "{}"
        return real(t, p, c)

    monkeypatch.setattr(mockmod, "_respond", respond)
    pipe = _pipeline(cfg, tmp_path)
    assert not pipe.run()
    st = pipe.state
    assert st.status == "escalated" and st.stage == "review" and n["review"] == 3
    assert st.escalation["forget_cache"] and (pipe.router.cache_dir / f"{st.escalation['forget_cache']}.json").exists()
    cached = json.loads((pipe.router.cache_dir / f"{st.escalation['forget_cache']}.json").read_text())
    assert cached["meta"]["role"] == "reviewer", "the escalation must forget the REVIEWER's answer"
    raw = json.loads((pipe.docs / "last_unreadable_response.json").read_text())
    assert raw["meta"]["role"] == "reviewer"
    # resume, as cmd_resume does: forget the failed answer, then run again with a reviewer that now behaves
    n["good"] = True
    before = n["review"]
    router2 = make_router(cfg, mock=True, run_dir=pipe.run_dir, run_id="r", budget=Budget(15))
    router2.forget(st.escalation["forget_cache"])
    pipe2 = Pipeline(cfg, router2, ScriptedUI([]), pipe.run_dir, RunState.load(pipe.run_dir / "state.json"))
    assert pipe2.run() and pipe2.state.status == "done"
    assert n["review"] == before + 1, "the reviewer must be asked again on resume"


def test_repairer_vendor_failure_falls_back_to_reask(cfg, tmp_path):
    """M1: a busy / capped / cut-off repairer is a failed repair (ProtocolError), never a new kind of escalation."""
    from triumvirate.providers.base import ProviderError
    from triumvirate.usage import WeeklyLimitExceeded

    class Flaky(_Scripted):
        def __init__(self, exc):
            super().__init__({"review": ["not json at all, just prose"]})
            self.exc = exc

        def complete(self, **kw):
            if "ROLE: json_repair" in kw["system"]:
                self.calls.append("json_repair")
                raise self.exc
            return super().complete(**kw)

    for exc in (ProviderError("anthropic: 529 overloaded"), WeeklyLimitExceeded("claude-haiku-5-5 over its cap")):
        router = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r", use_cache=False)
        flaky = Flaky(exc)
        router.providers = {"anthropic": flaky, "gemini": flaky, "openai": flaky}
        c = router.call("reviewer", "review", stage="review", builder_notes="", test_results="", code="")
        with pytest.raises(ProtocolError):
            router.json_from(c, stage="review", role="reviewer")
        assert flaky.calls == ["review", "json_repair"]
        assert any(e["kind"] == "json_repair_failed" for e in router.ledger.events())


def test_repair_may_not_invent_keys_or_hide_a_cutoff(cfg, tmp_path):
    """m6: on the wrong-shape path the repaired object may only carry keys present in the original answer."""
    router = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r", use_cache=False)
    valid = lambda v: isinstance(v, dict) and isinstance(v.get("findings"), list) and type(v.get("approved")) is bool  # noqa: E731
    scripted = _Scripted({"final_review": ['{"findings": [{"id": "Z1", "severity": "blocker", "issue": "bad"}]} and that is all'],
                          "json_repair": ['{"findings": [], "approved": true}']})          # invents "approved"
    router.providers = {"anthropic": scripted, "gemini": scripted, "openai": scripted}
    c = router.call("final_reviewer", "final_review", stage="final_review", contract="", debug_log="", test_results="", diff="")
    with pytest.raises(ProtocolError):
        router.json_from(c, stage="final_review", role="final_reviewer", valid=valid)
    scripted = _Scripted({"final_review": ["{findings: [], approved: tr"], "json_repair": ['{"findings": [], "approved": true, "truncated": true}']})
    router.providers = {"anthropic": scripted, "gemini": scripted, "openai": scripted}
    c = router.call("final_reviewer", "final_review", stage="final_review", contract="", debug_log="", test_results="", diff="")
    with pytest.raises(ProtocolError):
        router.json_from(c, stage="final_review", role="final_reviewer", valid=valid)


def test_resume_note_is_not_appended_to_utility_prompts(cfg, tmp_path):
    router = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r", use_cache=False)
    router.human_note = "accept F3: the limit is fine"
    seen = {}

    class Capture(_Scripted):
        def complete(self, **kw):
            seen[kw["system"].split("\n", 1)[0]] = kw["prompt"]
            return super().complete(**kw)

    cap = Capture({"json_repair": ["{}"], "triage": ['{"mode": "answer"}'], "review": ['{"findings": []}']})
    router.providers = {"anthropic": cap, "gemini": cap, "openai": cap}
    router.call("json_repairer", "json_repair", stage="x", broken="{")
    router.call("turn_triager", "triage", stage="x", last_reply="", draft_fields="", user_message="hi")
    router.call("reviewer", "review", stage="x", builder_notes="", test_results="", code="")
    assert "accept F3" not in seen["ROLE: json_repair"] and "accept F3" not in seen["ROLE: triage"]
    assert "accept F3" in seen["ROLE: review"]


def test_summarised_files_cannot_be_rewritten_from_signatures(cfg, tmp_path):
    """M2: a FILE or EDIT block for a file the model only saw as a summary is refused, the refusal names the
    file, and feeding the refusal into the next round's text brings the file in full."""
    from triumvirate.protocol import parse_output

    pipe = _pipeline(cfg, tmp_path)
    ws = pipe.ws
    ws.write("wordcount_agent/__init__.py", "")
    ws.write("wordcount_agent/core.py", "def count_words(t):\n    return len(t.split())\n")
    ws.write("wordcount_agent/big.py", "def big():\n    return 1\n" + "# pad\n" * 600)
    ws.write("requirements.txt", "")
    text = pipe.relevant_files("wordcount_agent/core.py:2: AssertionError", limit=800)
    assert "wordcount_agent/big.py" in pipe.summarised and "signatures only" in text
    parsed = parse_output("<<<FILE wordcount_agent/big.py>>>\ndef big():\n    return 2\n<<<END>>>\n"
                          "<<<EDIT wordcount_agent/big.py>>>\n<<<SEARCH>>>\nreturn 1\n<<<REPLACE>>>\nreturn 3\n<<<END>>>\n"
                          "<<<EDIT wordcount_agent/core.py>>>\n<<<SEARCH>>>\nlen(t.split())\n<<<REPLACE>>>\nlen(str(t).split())\n<<<END>>>\n")
    res = ws.apply(parsed, summarised=pipe.summarised)
    assert ws.read("wordcount_agent/big.py").startswith("def big():\n    return 1\n")      # untouched
    assert "len(str(t).split())" in ws.read("wordcount_agent/core.py")                   # the real edit applied
    assert len(res.errors) == 2 and all("big.py" in e and "signature summary" in e for e in res.errors)
    # the next round names the file in its apply errors -> it is sent in full
    text2 = pipe.relevant_files("wordcount_agent/core.py:2: AssertionError\n" + "\n".join(res.errors), limit=800)
    assert "wordcount_agent/big.py" not in pipe.summarised and "# pad" in text2


def test_relative_imports_count_as_neighbours(cfg, tmp_path):
    """m5: `from .util import clean` and `from . import helpers` make util.py and helpers.py direct neighbours."""
    from triumvirate.workspace import python_imports

    assert python_imports("from .util import clean\nfrom . import helpers\nfrom ..top import x\n", module="pkg.sub.core") == {
        "pkg.sub.util", "pkg.sub.util.clean", "pkg.sub", "pkg.sub.helpers", "pkg.top", "pkg.top.x"}
    pipe = _pipeline(cfg, tmp_path)
    ws = pipe.ws
    ws.write("wordcount_agent/__init__.py", "")
    ws.write("wordcount_agent/core.py", "from .util import clean\nfrom . import helpers\n\ndef count_words(t):\n    return len(clean(t).split())\n")
    ws.write("wordcount_agent/util.py", "def clean(t):\n    return t\n" + "# pad\n" * 100)
    ws.write("wordcount_agent/helpers.py", "def helper():\n    return 1\n" + "# pad\n" * 100)
    ws.write("wordcount_agent/unrelated.py", "def other():\n    return 2\n" + "# pad\n" * 100)
    ws.write("requirements.txt", "")
    pipe.relevant_files("wordcount_agent/core.py:4: AssertionError", limit=1800)
    assert "wordcount_agent/unrelated.py" in pipe.summarised
    assert "wordcount_agent/util.py" not in pipe.summarised and "wordcount_agent/helpers.py" not in pipe.summarised


def test_requirements_are_merged_by_id_never_silently_dropped():
    draft = {"requirements": [{"id": "R1", "text": "a"}, {"id": "R2", "text": "b"}]}
    out = apply_spec_patch(draft, {"requirements": [{"id": "R3", "text": "c"}]}, [])
    assert [r["id"] for r in out["requirements"]] == ["R1", "R2", "R3"]
    out = apply_spec_patch(draft, {"requirements": [{"id": "R2", "text": "b2"}]}, [], ["R1"])
    assert out["requirements"] == [{"id": "R2", "text": "b2"}]


def test_never_policy_means_never_and_first_turn_rule_otherwise(cfg, tmp_path):
    cfg.raw.setdefault("conversation", {})["advisors"] = "never"
    council, _ = _council(cfg, tmp_path, ["word counter that lists common words please", "/council", "ok", "/quit"])
    council.run()
    assert len(_calls(council, "council_claude")) == 1          # only the /council-forced turn


def test_advisor_context_is_byte_stable_across_turns(cfg, tmp_path, monkeypatch):
    """C4: the attachment digest the advisors receive is identical on every turn, so vendor prompt caches hit."""
    from triumvirate.providers import mock as mockmod

    seen: list[str] = []
    real = mockmod.MockProvider.complete

    def complete(self, **kw):
        if "ROLE: council_member" in kw["system"]:
            seen.append(kw["context"])
        return real(self, **kw)

    monkeypatch.setattr(mockmod.MockProvider, "complete", complete)
    doc = tmp_path / "rules.md"
    doc.write_text("Never post after 10pm. " * 200)
    from triumvirate.attachments import AttachmentSet

    atts = AttachmentSet()
    atts.add(doc)
    council, _ = _council(cfg, tmp_path, ["a bot that posts my notes to Discord each evening",
                                           "/council", "also summarise them first with an AI model", "/quit"],
                          attachments=atts)
    council.run()
    assert len(seen) == 6 and len(set(seen)) == 1 and seen[0].startswith("ATTACHED FILES:")


def test_synthesizer_without_a_reply_falls_back(cfg, tmp_path, monkeypatch):
    from triumvirate.providers import mock as mockmod

    real = mockmod._respond
    monkeypatch.setattr(mockmod, "_respond", lambda t, p, c: '{"text": "oops"}' if t == "synthesizer" else real(t, p, c))
    council, ui = _council(cfg, tmp_path, ["word counter please with common words", "/quit"])
    council.run()
    assert "A few questions from the council" in ui.text and "Triumvirate> \n" not in ui.text


def test_summarised_file_cannot_be_deleted_and_notes_bring_it_in_full(cfg, tmp_path):
    """R1/R2 of the review's second pass: a DELETE of a summarised file is refused, and a file named in the
    model's NOTES is sent in full in the next round (the loops feed NOTES into the selection text)."""
    from triumvirate.protocol import parse_output

    pipe = _pipeline(cfg, tmp_path)
    ws = pipe.ws
    ws.write("wordcount_agent/__init__.py", "")
    ws.write("wordcount_agent/core.py", "def count_words(t):\n    return len(t.split())\n")
    ws.write("wordcount_agent/big.py", "def big():\n    return 1\n" + "# pad\n" * 600)
    ws.write("requirements.txt", "")
    pipe.relevant_files("wordcount_agent/core.py:2: AssertionError", limit=800)
    assert "wordcount_agent/big.py" in pipe.summarised
    res = ws.apply(parse_output("<<<DELETE wordcount_agent/big.py>>>\n"), summarised=pipe.summarised)
    assert ws.exists("wordcount_agent/big.py") and res.errors and "not deleted" in res.errors[0]
    notes = parse_output("<<<NOTES>>>\nI need the full text of wordcount_agent/big.py to fix this.\n<<<END>>>\n").sections["NOTES"]
    text = pipe.relevant_files("wordcount_agent/core.py:2: AssertionError\n" + notes, limit=800)
    assert "wordcount_agent/big.py" not in pipe.summarised and "# pad" in text


# ----------------------------------------------------------------------------- 1.2.1: model-decorated paths (Nov 1, 2026 escalation)
def test_decorated_file_headers_are_parsed_and_unwritable_names_are_recorded_not_crashed(cfg, tmp_path):
    """A remediator wrote `<<<FILE path="tests/unit/test_x.py">>>`; v1.2.0 took `path="tests/unit/...` as the
    file name and crashed the stage on Windows (WinError 123). Decorations are stripped; a name Windows cannot
    create is a recorded error; an OS error while writing never escapes apply()."""
    from triumvirate.protocol import ProtocolError, normalize_path, parse_output

    assert normalize_path('path="tests/unit/test_x.py"') == "tests/unit/test_x.py"
    assert normalize_path("file: pkg/core.py") == "pkg/core.py"
    assert normalize_path("pkg/c.py  # new") == "pkg/c.py"
    for bad in ('tests/unit/x?.py', 'pkg/"quoted".py', "a:b.py", "pkg/x|y.py"):
        with pytest.raises(ProtocolError):
            normalize_path(bad)
    pipe = _pipeline(cfg, tmp_path)
    parsed = parse_output('<<<FILE path="tests/unit/test_new.py">>>\nimport pytest\n<<<END>>>\n'
                          '<<<FILE tests/unit/what?.py>>>\nx = 1\n<<<END>>>\n')
    assert [w.path for w in parsed.writes] == ["tests/unit/test_new.py"] and parsed.incomplete == ["tests/unit/what?.py"]
    res = pipe.ws.apply(parsed)
    assert res.written == ["tests/unit/test_new.py"] and any("what?.py" in e for e in res.errors)
    # an OS-level failure while writing is an error in the result, not an exception
    from triumvirate.protocol import FileWrite, ParsedOutput

    pipe.ws.write("tests/unit/blocker", "I am a file, not a folder\n")
    res = pipe.ws.apply(ParsedOutput(writes=[FileWrite("tests/unit/blocker/inside.py", "x = 1\n")]))
    assert not res.written and res.errors and "could not be written" in res.errors[0]


def test_released_setup_script_runs_pytest_like_the_sandbox():
    """1.2.1: a released agent's setup_and_test.bat must use --import-mode=importlib, as the sandbox did, or two
    test files with the same name (tests/acceptance/test_core.py, tests/unit/test_core.py) fail to collect."""
    from triumvirate.guides import setup_bat, user_guide

    bat = setup_bat(AgentSpec.from_dict(SPEC))
    assert "python -m pytest tests --import-mode=importlib" in bat
    assert "python -m pytest evals\\heldout --import-mode=importlib" in bat
    assert "\r\n" in bat and "\n" not in bat.replace("\r\n", "")
