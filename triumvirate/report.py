"""Human-readable cost reports: estimates, run totals, and weekly usage per model."""

from __future__ import annotations

from triumvirate.config import Config
from triumvirate.estimate import STAGE_LABELS, Estimate
from triumvirate.pricing import PriceBook, usd
from triumvirate.providers.base import Usage
from triumvirate.usage import UsageRecord, UsageTracker


def _table(headers: list[str], rows: list[list[str]], aligns: str) -> str:
    widths = [max(len(h), *(len(r[i]) for r in rows)) if rows else len(h) for i, h in enumerate(headers)]

    def fmt(cells: list[str]) -> str:
        out = []
        for c, wdt, a in zip(cells, widths, aligns, strict=False):
            out.append(c.rjust(wdt) if a == "r" else c.ljust(wdt))
        return "  ".join(out).rstrip()

    lines = [fmt(headers), "  ".join("-" * wdt for wdt in widths)]
    lines += [fmt(r) for r in rows]
    return "\n".join(lines)


def weekly_table(tracker: UsageTracker, cfg: Config, *, models: list[str] | None = None,
                 planned: dict[str, float] | None = None, title: str | None = None) -> str:
    spent = tracker.week_spend()
    planned = planned or {}
    models = models or sorted(set(cfg.models_in_use()) | set(spent))
    start = tracker.current_week_start()
    title = title or f"WEEKLY USAGE BY MODEL (week starting {start:%a %b %d, %Y})"
    rows = []
    for m in models:
        limit = tracker.limits.get(m)
        s = spent.get(m, 0.0)
        p = planned.get(m, 0.0)
        if limit:
            remaining = limit - s - p
            pct = (s + p) / limit * 100
            row = [m, usd(s)]
            if planned:
                row.append(usd(p))
            row += [usd(limit), usd(remaining), f"{pct:.0f}%" + ("  OVER LIMIT" if remaining < 0 else "")]
        else:
            row = [m, usd(s)] + ([usd(p)] if planned else []) + ["no limit", "-", "-"]
        rows.append(row)
    headers = ["Model", "Spent this week"] + (["+ This build (est.)"] if planned else []) + \
        ["Weekly limit", "Remaining", "Used"]
    aligns = "l" + "r" * (len(headers) - 1)
    enforce = "enforced" if tracker.enforce else "not enforced (warning only)"
    return f"{title}\n{_table(headers, rows, aligns)}\nLimits are Triumvirate's own caps ({enforce}); edit [weekly_limits_usd] in config/triumvirate.toml."


def estimate_report(est: Estimate, *, conversation_usd: float, run_budget: float,
                    tracker: UsageTracker, cfg: Config, calibration_note: str | None = None) -> str:
    rows = []
    stage_models: dict[str, dict[str, float]] = {}
    for ln in est.expected:
        stage_models.setdefault(ln.stage, {})
        stage_models[ln.stage][ln.model] = stage_models[ln.stage].get(ln.model, 0.0) + ln.usd
    for stage, models in stage_models.items():
        for model, amount in models.items():
            rows.append([STAGE_LABELS.get(stage, stage), model, usd(amount)])
    table = _table(["Stage", "Model", "Expected"], rows, "llr")
    total_expected = est.expected_usd + conversation_usd
    if calibration_note is None:
        from triumvirate.calibration import Calibration

        calibration_note = Calibration(cfg.memory_dir / "calibration.json").summary()
    lines = [
        "ESTIMATED COST OF THIS BUILD (USD)",
        table,
        "",
        f"Expected build cost:   {usd(est.expected_usd)}   (model range {usd(est.low_usd)} to {usd(est.high_usd)})",
        f"Planning conversation: {usd(conversation_usd)} (already spent)",
        f"Expected total:        {usd(total_expected)}",
        f"Hard ceiling:          {usd(run_budget)} run budget cap - the only enforced number; the build stops and "
        "asks you before going over it",
        f"How good is this estimate: {calibration_note}.",
        f"Basis: about {est.files} files of code; low = everything passes first time, high = every retry loop used; "
        "includes each model's reasoning/thinking tokens at the configured effort.",
        "",
        weekly_table(tracker, cfg, models=sorted(est.by_model()), planned=est.by_model(),
                     title="WEEKLY LIMITS IF THIS BUILD COSTS THE EXPECTED AMOUNT"),
    ]
    return "\n".join(lines)


def blocking_reasons(est: Estimate, *, run_budget: float, tracker: UsageTracker, conversation_usd: float = 0.0) -> list[str]:
    """Why a build should not start: a model already over its weekly cap, or a run cap below the estimate."""
    reasons = []
    if run_budget < est.expected_usd + conversation_usd:
        reasons.append(f"The run budget cap ({usd(run_budget)}) is below the expected cost "
                       f"({usd(est.expected_usd + conversation_usd)}). Start the build with a higher cap "
                       "(build --cap <USD>), raise [budget] max_usd_per_run in config/triumvirate.toml, or choose "
                       "a smaller agent.")
    spent = tracker.week_spend()
    for model, planned in est.by_model().items():
        limit = tracker.limits.get(model)
        if limit is not None and tracker.enforce and spent.get(model, 0.0) + planned > limit:
            reasons.append(f"{model} would go over its weekly limit ({usd(spent.get(model, 0.0))} spent + "
                           f"{usd(planned)} planned > {usd(limit)}). Raise [weekly_limits_usd] or wait for the reset.")
    return reasons


def economy_summary(events: list[dict]) -> dict:
    """What the v1.2 token-economy measures did in one run, counted from the run's event log."""
    kinds = [str(e.get("kind", "")) for e in events or []]
    return {
        "advisor_turns": kinds.count("advisors_convened"),
        "advisor_turns_skipped": kinds.count("advisors_skipped"),
        "json_repairs": kinds.count("json_repaired"),
        "json_repairs_failed": kinds.count("json_repair_failed"),
        "fix_contexts_trimmed": kinds.count("fix_context_summarised"),
    }


def economy_lines(events: list[dict]) -> list[str]:
    e = economy_summary(events)
    out = []
    if e["advisor_turns"] or e["advisor_turns_skipped"]:
        out.append(f"Advisors convened on {e['advisor_turns']} turn(s); {e['advisor_turns_skipped']} turn(s) were "
                   "answered directly (three top-tier calls saved each).")
    if e["json_repairs"]:
        out.append(f"Malformed answers repaired cheaply instead of re-run: {e['json_repairs']}.")
    if e["fix_contexts_trimmed"]:
        out.append(f"Fix prompts sent with signature summaries for files outside the budget: "
                   f"{e['fix_contexts_trimmed']}.")
    return out


def run_cost_report(calls: list[UsageRecord], prices: PriceBook, tracker: UsageTracker, cfg: Config,
                    *, title: str = "TOTAL COST OF PRODUCING THIS AGENT (USD)", mock: bool = False,
                    estimate: dict | None = None, events: list[dict] | None = None) -> str:
    total = sum(c.cost_usd for c in calls)
    by_stage: dict[str, float] = {}
    by_model: dict[str, tuple[Usage, float, int]] = {}
    savings = 0.0
    for c in calls:
        by_stage[c.stage or "other"] = by_stage.get(c.stage or "other", 0.0) + c.cost_usd
        u, s, n = by_model.get(c.model, (Usage(), 0.0, 0))
        by_model[c.model] = (u + c.usage, s + c.cost_usd, n + 1)
        try:
            p = prices.price(c.model)
            savings += c.usage.cached_input_tokens * (p.input - p.cached_input) / 1_000_000
        except KeyError:
            pass
    stage_rows = [[STAGE_LABELS.get(k, k.capitalize() if k != "conversation" else "Planning conversation"), usd(v)]
                  for k, v in by_stage.items()]
    model_rows = []
    for m, (u, s, n) in sorted(by_model.items(), key=lambda kv: -kv[1][1]):
        model_rows.append([m, str(n), f"{u.input_tokens + u.cached_input_tokens + u.cache_write_tokens:,}",
                           f"{u.cached_input_tokens:,}", f"{u.output_tokens:,}", usd(s)])
    note = ("  (MOCK RUN - no real charges; the simulated models write short answers, so these figures are far "
            "below what a real run costs)" if mock else "")
    parts = [
        title + note,
        f"Total: {usd(total)}",
    ]
    if estimate and float(estimate.get("expected", 0) or 0) > 0:
        exp = float(estimate["expected"])
        parts.append(f"Estimate shown before the build: {usd(exp)} (range {usd(float(estimate.get('low', 0)))} to "
                     f"{usd(float(estimate.get('high', 0)))}); actual was {total / exp:.2f}x the expected figure"
                     + (" (mock run; not comparable)" if mock else ""))
    parts += [
        "",
        "By stage",
        _table(["Stage", "Cost"], stage_rows, "lr") if stage_rows else "(no model calls)",
        "",
        "By model",
        _table(["Model", "Calls", "Input tokens", "of which cached", "Output tokens", "Cost"], model_rows, "lrrrrr")
        if model_rows else "(no model calls)",
        "",
        f"Prompt caching saved about {usd(savings)}.",
        *economy_lines(events or []),
        "",
        weekly_table(tracker, cfg, models=sorted(set(by_model) | set(cfg.models_in_use()))),
    ]
    return "\n".join(parts)
