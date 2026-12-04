"""Pre-build cost estimate (shown before you approve a build)."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from triumvirate.config import Config
from triumvirate.pricing import PriceBook, estimate_tokens
from triumvirate.providers.base import Usage
from triumvirate.spec import AgentSpec

REASONING_OVERHEAD = {None: 0, "minimal": 200, "low": 600, "medium": 2500, "high": 7000}

STAGE_LABELS = {
    "contract": "0 Contract + acceptance tests",
    "build": "1 Build (plan + code + self-fix)",
    "review": "2 Independent review",
    "remediate": "3 Remediation + verification",
    "verify": "4 Verify, backtest, debug",
    "final_review": "5 Final review",
    "release": "6 Release + lessons",
}


@dataclass
class Line:
    stage: str
    role: str
    model: str
    usage: Usage
    calls: float
    usd: float


@dataclass
class Estimate:
    expected: list[Line] = field(default_factory=list)
    low_usd: float = 0.0
    expected_usd: float = 0.0
    high_usd: float = 0.0
    files: int = 0

    def by_model(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for ln in self.expected:
            out[ln.model] = out.get(ln.model, 0.0) + ln.usd
        return out

    def by_stage(self) -> dict[str, float]:
        out: dict[str, float] = {}
        for ln in self.expected:
            out[ln.stage] = out.get(ln.stage, 0.0) + ln.usd
        return out


class _Builder:
    def __init__(self, cfg: Config, prices: PriceBook):
        self.cfg, self.prices = cfg, prices
        self.lines: list[Line] = []

    def add(self, stage: str, role: str, *, inp: float, out: float, cached: float = 0.0,
            cache_write: float = 0.0, calls: float = 1.0, escalate: bool = False) -> None:
        if calls <= 0:
            return
        rc = self.cfg.role(role)
        model = rc.escalation_model if (escalate and rc.escalation_model) else rc.model
        out_total = out + REASONING_OVERHEAD.get(rc.effort, 0)
        u = Usage(input_tokens=int(inp * calls), output_tokens=int(out_total * calls),
                  cached_input_tokens=int(cached * calls), cache_write_tokens=int(cache_write * calls))
        self.lines.append(Line(stage, role, model, u, calls, self.prices.cost(model, u)))

    def total(self) -> float:
        return sum(ln.usd for ln in self.lines)


def _build_lines(spec: AgentSpec, cfg: Config, prices: PriceBook, mode: str) -> tuple[list[Line], int]:
    """mode: 'low' (everything passes first time), 'expected', or 'high' (every loop maxed)."""
    loops = cfg.section("loops")
    b = _Builder(cfg, prices)
    S = estimate_tokens(spec.to_json(compact=True)) + 1500
    R = max(1, len(spec.requirements))
    api = len(spec.interface.get("public_api", []) or []) + len(spec.interface.get("cli", []) or [])
    F = max(5, min(40, 5 + api // 2 + R // 4 + (2 if spec.backtest.get("enabled") else 0)))
    C = F * 1500                 # tokens of generated code
    T = R * 900                  # tokens of acceptance + held-out tests
    T_acc = int(T * 0.55)
    per_batch = int(cfg.get("build", "files_per_batch", 4))
    batches = math.ceil(F / per_batch)
    plan = F * 60 + 1500
    anthropic_builder = cfg.role("builder").provider == "anthropic"

    w = {"low": 0.0, "expected": 1.0, "high": 1.0}[mode]
    selffix = {"low": 0, "expected": 1, "high": int(loops.get("build_selffix", 2))}[mode]
    rem_rounds = {"low": 0, "expected": 1, "high": int(loops.get("review_rounds", 2))}[mode]
    debug = {"low": 0, "expected": 1, "high": int(loops.get("debug_hypotheses", 3))}[mode]
    final_rounds = {"low": 0, "expected": 1, "high": int(loops.get("final_review_rounds", 2))}[mode]

    # Stage 0
    b.add("contract", "acceptance_author", inp=S + 800, out=T)
    b.add("contract", "coverage_checker", inp=S + R * 60 + 600, out=600)
    b.add("contract", "acceptance_author", inp=S + 400, out=0.2 * T, calls=0.3 * w + (0.7 if mode == "high" else 0))
    # Stage 1
    b.add("build", "planner", inp=S + T_acc + 1500, out=plan)
    prefix = S + T_acc + plan
    if anthropic_builder:  # first batch writes the shared prefix to the prompt cache
        b.add("build", "builder", inp=500, cache_write=prefix, out=per_batch * 1500)
    else:
        b.add("build", "builder", inp=500 + prefix, out=per_batch * 1500)
    if batches > 1:
        b.add("build", "builder", inp=500 + F * 40, cached=prefix, out=per_batch * 1500, calls=batches - 1)
    b.add("build", "builder", inp=0.6 * C + 2000, cached=prefix, out=0.15 * C, calls=selffix)
    # Stage 2
    b.add("review", "reviewer", inp=S + C + 0.2 * T_acc + 1500, out=2500)
    # Stage 3
    if rem_rounds:
        b.add("remediate", "remediator", inp=S + 0.5 * C + 2500, out=0.15 * C + 800)
        b.add("remediate", "resolution_verifier", inp=0.3 * C + 3500, out=1200)
        if rem_rounds > 1:
            b.add("remediate", "remediator", inp=S + 0.5 * C + 2500, out=0.15 * C + 800,
                  calls=rem_rounds - 1, escalate=True)
            b.add("remediate", "resolution_verifier", inp=0.3 * C + 3500, out=1200, calls=rem_rounds - 1)
    # Stage 4
    if debug:
        b.add("verify", "debugger", inp=0.4 * C + 3000, out=0.1 * C + 800)
        if debug > 1:
            b.add("verify", "debugger", inp=0.4 * C + 3500, out=0.1 * C + 800, calls=debug - 1, escalate=True)
    # Stage 5 (only runs when stage 4 changed code)
    if final_rounds:
        b.add("final_review", "final_reviewer", inp=0.2 * C + 2500, out=1000, calls=final_rounds)
        if final_rounds > 1:
            b.add("final_review", "debugger", inp=0.3 * C + 2500, out=0.08 * C, calls=final_rounds - 1, escalate=True)
    # Stage 6
    if cfg.get("self_improvement", "enabled", True) and mode != "low":
        b.add("release", "lesson_distiller", inp=2500, out=300)
    return b.lines, F


def estimate_build(spec: AgentSpec, cfg: Config, prices: PriceBook) -> Estimate:
    expected, files = _build_lines(spec, cfg, prices, "expected")
    low, _ = _build_lines(spec, cfg, prices, "low")
    high, _ = _build_lines(spec, cfg, prices, "high")
    est = Estimate(expected=expected, files=files)
    est.expected_usd = sum(x.usd for x in expected)
    est.low_usd = sum(x.usd for x in low)
    est.high_usd = sum(x.usd for x in high) * 1.15  # buffer for longer-than-usual outputs
    return est
