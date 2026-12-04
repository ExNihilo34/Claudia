from triumvirate.estimate import estimate_build
from triumvirate.pricing import PriceBook
from triumvirate.providers.mock import SPEC
from triumvirate.report import estimate_report, weekly_table
from triumvirate.runtime import usage_tracker
from triumvirate.spec import AgentSpec


def test_estimate_ordering_and_breakdown(cfg):
    spec = AgentSpec.from_dict(SPEC)
    est = estimate_build(spec, cfg, PriceBook(cfg.pricing))
    assert 0 < est.low_usd < est.expected_usd < est.high_usd
    assert abs(sum(est.by_model().values()) - est.expected_usd) < 1e-9
    assert set(est.by_stage()) >= {"contract", "build", "review", "verify"}


def test_bigger_spec_costs_more(cfg):
    small = AgentSpec.from_dict(SPEC)
    big = AgentSpec.from_dict({**SPEC, "requirements": [f"requirement {i}" for i in range(40)],
                               "interface": {"public_api": [{"signature": f"f{i}()"} for i in range(20)]}})
    prices = PriceBook(cfg.pricing)
    assert estimate_build(big, cfg, prices).expected_usd > estimate_build(small, cfg, prices).expected_usd


def test_estimate_report_includes_weekly_limits(cfg):
    spec = AgentSpec.from_dict(SPEC)
    est = estimate_build(spec, cfg, PriceBook(cfg.pricing))
    text = estimate_report(est, conversation_usd=0.12, run_budget=15, tracker=usage_tracker(cfg, mock=True), cfg=cfg)
    assert "Expected build cost" in text and "Planning conversation: $0.12" in text
    assert "WEEKLY LIMITS" in text and "claude-opus-5-5" in text and "Remaining" in text


def test_weekly_table_flags_over_limit(cfg):
    tracker = usage_tracker(cfg, mock=True)
    text = weekly_table(tracker, cfg, models=["claude-haiku-5-5"], planned={"claude-haiku-5-5": 5.0})
    assert "OVER LIMIT" in text
