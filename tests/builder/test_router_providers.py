import pytest

from triumvirate.providers.base import ProviderError, with_retries
from triumvirate.runtime import SetupError, make_router
from triumvirate.usage import Budget, BudgetExceeded, WeeklyLimitExceeded


def test_router_records_usage_and_caches(cfg, tmp_path):
    run_dir = tmp_path / "run"
    router = make_router(cfg, mock=True, run_dir=run_dir, run_id="r1", budget=Budget(5))
    c = router.call("reviewer", "review", context="contract", stage="review", builder_notes="", test_results="",
                    code="x = 1")
    assert c.cost_usd > 0 and c.meta["role"] == "reviewer" and c.meta["prompt_version"]
    assert len(router.ledger.calls()) == 1 and router.usage.week_spend()["gemini-4-argon"] > 0
    again = router.call("reviewer", "review", context="contract", stage="review", builder_notes="",
                        test_results="", code="x = 1")
    assert again.cached_response and again.cost_usd == 0 and len(router.ledger.calls()) == 1
    other = router.call("reviewer", "review", context="contract", stage="review", attempt=1, builder_notes="",
                        test_results="", code="x = 1")
    assert not other.cached_response


def test_escalation_model_used(cfg, tmp_path):
    router = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r2")
    c = router.call("debugger", "debug", stage="verify", escalate=True, failures="", problems="", previous="",
                    files="")
    assert c.model == "gpt-5.6-sol"


def test_budget_and_weekly_limits_block_calls(cfg, tmp_path):
    router = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r3", budget=Budget(0.0001))
    with pytest.raises(BudgetExceeded):
        router.call("builder", "build", files_to_write="", current_files="", written="")
    cfg.raw["weekly_limits_usd"]["claude-opus-5-5"] = 0.0001
    router = make_router(cfg, mock=True, run_dir=tmp_path / "r2", run_id="r4")
    router.usage.limits["claude-opus-5-5"] = 0.0001
    with pytest.raises(WeeklyLimitExceeded):
        router.call("builder", "build", files_to_write="", current_files="", written="")


def test_human_note_appended(cfg, tmp_path):
    router = make_router(cfg, mock=True, run_dir=tmp_path / "r", run_id="r5")
    router.human_note = "Use SQLite"
    seen = {}
    real = router.providers["gemini"].complete

    def spy(**kw):
        seen.update(kw)
        return real(**kw)

    router.providers["gemini"].complete = spy
    router.call("coverage_checker", "coverage", requirements="R1 [test]: x", inventory="")
    assert "Use SQLite" in seen["prompt"]


def test_missing_keys_reported(cfg, monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(SetupError, match="ANTHROPIC_API_KEY"):
        make_router(cfg, mock=False)


def test_with_retries_classifies_errors():
    calls = {"n": 0}

    class RateLimit(Exception):
        status_code = 429

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise RateLimit("slow down")
        return "ok"

    assert with_retries(flaky, sleep=lambda s: None) == "ok" and calls["n"] == 3

    def bad_request():
        raise ValueError("invalid model name")

    with pytest.raises(ProviderError, match="invalid model"):
        with_retries(bad_request, sleep=lambda s: None)
