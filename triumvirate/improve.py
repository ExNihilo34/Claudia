"""Self-improvement: routing statistics, benchmark-gated adoption of variants, rollback."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

from triumvirate.config import Config
from triumvirate.workspace import atomic_write_text


class RoutingStats:
    """Per role and model: runs, successes, first-pass rate, findings, rounds, cost."""

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict:
        if not self.path.exists():
            return {"runs": [], "by_role": {}}
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except json.JSONDecodeError:
            return {"runs": [], "by_role": {}}

    def record_run(self, models: dict[str, str], metrics: dict, *, cost: float, success: bool, run_id: str,
                   cost_by_role: dict[str, float] | None = None) -> None:
        """`cost` is the whole run; each role's own spend comes from `cost_by_role` (from the ledger) so a role
        that was never called is not charged with the build."""
        data = self.load()
        data["runs"].append({"run_id": run_id, "time": datetime.now().isoformat(timespec="seconds"),
                             "models": models, "metrics": metrics, "cost": round(cost, 4), "success": success})
        data["runs"] = data["runs"][-200:]
        by_role = data.setdefault("by_role", {})
        findings = metrics.get("review_findings", {}) or {}
        serious = int(findings.get("blocker", 0)) + int(findings.get("major", 0))
        for role, model in models.items():
            s = by_role.setdefault(role, {}).setdefault(model, {
                "runs": 0, "successes": 0, "first_pass": 0, "serious_findings": 0, "rounds": 0, "cost": 0.0})
            s["runs"] += 1
            s["successes"] += int(success)
            s["cost"] = round(s["cost"] + (cost_by_role.get(role, 0.0) if cost_by_role is not None else cost), 4)
            if role == "builder":
                s["first_pass"] += int(bool(metrics.get("first_pass_ok")))
                s["serious_findings"] += serious
                s["rounds"] += int(metrics.get("selffix_rounds", 0))
            elif role == "reviewer":
                s["serious_findings"] += serious
            elif role == "remediator":
                s["rounds"] += int(metrics.get("remediation_rounds", 0))
            elif role == "debugger":
                s["rounds"] += int(metrics.get("debug_hypotheses", 0))
            elif role == "final_reviewer":
                s["rounds"] += int(metrics.get("final_review_rounds", 0))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(self.path, json.dumps(data, indent=2))

    def suggestions(self, min_runs: int = 3) -> list[str]:
        """Rule-based observations from recorded runs (no model calls)."""
        data = self.load()
        out = []
        runs = data.get("runs", [])
        if len(runs) < min_runs:
            return [f"Only {len(runs)} build(s) recorded; suggestions appear after {min_runs}."]
        recent = runs[-10:]
        rem = [r["metrics"].get("remediation_rounds", 0) for r in recent]
        if sum(1 for x in rem if x >= 2) / len(recent) > 0.5:
            out.append("Remediation often needs a second round: consider remediator.model = claude-opus-5-5 "
                       "(test it with: python -m triumvirate improve auto).")
        dbg = [r["metrics"].get("debug_hypotheses", 0) for r in recent]
        if sum(dbg) / len(recent) >= 2:
            out.append("Debugging often takes 2+ hypotheses: consider debugger.model = gpt-5.6-sol.")
        clean_reviews = [r for r in recent if not sum((r["metrics"].get("review_findings") or {}).values())
                         and r["metrics"].get("debug_hypotheses", 0) > 0]
        if len(clean_reviews) >= 3:
            out.append("The reviewer found nothing in several builds that later failed verification: "
                       "the reviewer may be too lenient; consider a stronger reviewer model.")
        fp = [r for r in recent if r["metrics"].get("first_pass_ok")]
        if len(fp) / len(recent) > 0.8:
            out.append("The builder passes first time in most builds: you could lower cost by testing "
                       "builder.model = claude-sonnet-5-5.")
        return out or ["No changes suggested; recent builds look healthy."]


class Overrides:
    """Adopted configuration variants (memory/overrides.json) with full history for rollback."""

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict:
        if not self.path.exists():
            return {"active": [], "history": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(data, dict):
                raise ValueError("not an object")
            data.setdefault("active", [])
            data.setdefault("history", [])
            return data
        except (ValueError, OSError):
            # a damaged file must not stop rollback; keep the damaged text aside and start clean
            try:
                self.path.rename(self.path.with_suffix(".json.damaged"))
            except OSError:
                pass
            return {"active": [], "history": [{"time": datetime.now().isoformat(timespec="seconds"),
                                               "action": "reset", "override": "(file was unreadable)"}]}

    def adopt(self, override: str, *, evidence: dict) -> None:
        data = self.load()
        key = override.split("=", 1)[0]
        data["active"] = [a for a in data["active"] if a.split("=", 1)[0] != key] + [override]
        data["history"].append({"time": datetime.now().isoformat(timespec="seconds"), "action": "adopt",
                                "override": override, "evidence": evidence})
        self._save(data)

    def rollback(self) -> str | None:
        data = self.load()
        if not data["active"]:
            self._save(data)   # also clears a damaged file (see load)
            return None
        removed = data["active"].pop()
        data["history"].append({"time": datetime.now().isoformat(timespec="seconds"), "action": "rollback",
                                "override": removed})
        self._save(data)
        return removed

    def _save(self, data: dict) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        atomic_write_text(self.path, json.dumps(data, indent=2))


def benchmark_score(result: dict) -> float:
    """Higher is better. Success dominates; rounds and cost are tie-breakers."""
    if not result.get("success"):
        return 0.0
    m = result.get("metrics", {})
    rounds = (int(m.get("selffix_rounds", 0)) + int(m.get("remediation_rounds", 0))
              + int(m.get("debug_hypotheses", 0)) + int(m.get("final_review_rounds", 0)))
    return 100.0 - 4.0 * rounds - 2.0 * float(result.get("cost", 0.0))


def benchmark_specs(app_root: Path) -> list[Path]:
    """The specs `improve auto` builds. pilot_*.json files are rehearsal builds for the owner, not benchmarks."""
    return sorted(p for p in benchmarks_dir(app_root).glob("*.json") if not p.name.startswith("pilot"))


def benchmarks_dir(app_root: Path) -> Path:
    """Benchmarks ship with the code. When settings live in Claudia's home folder (v3), fall back to the
    code folder's own benchmarks unless the home has its own."""
    from triumvirate.config import APP_ROOT
    local = app_root / "benchmarks"
    if local.is_dir() and any(local.glob("*.json")):
        return local
    return APP_ROOT / "benchmarks"


def run_benchmark(cfg_path: Path | None, overrides: list[str], spec_file: Path, *, mock: bool, ui,
                  session_budget=None) -> dict:
    """Build one benchmark spec non-interactively with the given overrides. Returns a result dict.
    `session_budget` (a shared Budget) caps the whole improve-auto session; each build also keeps the
    per-run cap."""
    from triumvirate.config import load_config
    from triumvirate.pipeline import Pipeline, RunState, new_run_id
    from triumvirate.runtime import make_router
    from triumvirate.spec import AgentSpec
    from triumvirate.usage import Budget

    cfg = load_config(cfg_path, extra_overrides=overrides)
    spec = AgentSpec.from_dict(json.loads(spec_file.read_text(encoding="utf-8")))
    spec.apply_safety_requirements()
    run_id = new_run_id("bench-" + spec.package)
    run_dir = cfg.runs_dir / "benchmarks" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    per_run = float(cfg.get("budget", "max_usd_per_run", 15.0))
    budget = Budget(per_run)
    if session_budget is not None:
        # The run may spend only what the session has left, and the session is charged for it.
        budget = SharedBudget(per_run, session_budget)
    router = make_router(cfg, mock=mock, run_dir=run_dir, run_id=run_id, budget=budget)
    # Benchmarks release into the run folder, never into your agents folder.
    cfg.raw.setdefault("paths", {})["output_root"] = str(run_dir / "release")
    cfg.raw["paths"]["guides_dir"] = str(run_dir / "release" / "Guides")
    state = RunState(run_id=run_id, spec=spec.to_dict(), approved_at="benchmark", mock=mock)
    pipe = Pipeline(cfg, router, ui, run_dir, state)
    ok = pipe.run()
    return {"success": ok, "metrics": pipe.state.metrics, "cost": router.ledger.total_cost() if router.ledger else 0.0,
            "run_id": run_id, "overrides": overrides}


class SharedBudget:
    """A per-run budget that also draws on one shared session budget (for improve auto)."""

    def __init__(self, limit_usd: float, session):
        from triumvirate.usage import Budget

        self._own = Budget(limit_usd, "run")
        self._session = session

    @property
    def spent(self) -> float:
        return self._own.spent

    @spent.setter
    def spent(self, value: float) -> None:
        self._own.spent = value

    @property
    def limit(self) -> float:
        return self._own.limit

    def check(self, projected_usd: float) -> None:
        self._own.check(projected_usd)
        try:
            self._session.check(projected_usd)
        except Exception:
            self._own.add(0.0, reserved_usd=projected_usd)
            raise

    def add(self, usd_amount: float, *, reserved_usd: float = 0.0) -> None:
        self._own.add(usd_amount, reserved_usd=reserved_usd)
        self._session.add(usd_amount, reserved_usd=reserved_usd)


def improve_auto(cfg: Config, cfg_path: Path | None, *, mock: bool, ui, confirm=True) -> str:
    from triumvirate.usage import Budget, BudgetExceeded

    specs = benchmark_specs(cfg.app_root)
    if not specs:
        return "No benchmark specs found in the benchmarks folder."
    candidates = list(cfg.get("self_improvement", "candidates", []) or [])
    margin = float(cfg.get("self_improvement", "adopt_margin", 5.0))
    session = Budget(float(cfg.get("budget", "max_usd_per_improve", 20.0)), "improve session")
    lines = []
    ui.say(f"Benchmarking the current setup and {len(candidates)} variant(s) on {len(specs)} benchmark(s); "
           f"this whole session stops at ${session.limit:.2f}.")
    try:
        baseline = [run_benchmark(cfg_path, [], s, mock=mock, ui=ui, session_budget=session) for s in specs]
    except BudgetExceeded as exc:
        return f"Stopped: {exc} Raise [budget] max_usd_per_improve to continue."
    base_score = sum(benchmark_score(r) for r in baseline) / len(baseline)
    lines.append(f"Current setup: score {base_score:.1f}")
    best = (base_score, None, None)
    for cand in candidates:
        if session.spent >= session.limit:
            lines.append(f"{cand}: skipped, the improve session budget (${session.limit:.2f}) is used up")
            continue
        try:
            results = [run_benchmark(cfg_path, [cand], s, mock=mock, ui=ui, session_budget=session) for s in specs]
        except BudgetExceeded as exc:
            lines.append(f"{cand}: stopped by the session budget ({exc})")
            continue
        except Exception as exc:  # noqa: BLE001 - a broken variant must not stop the comparison
            lines.append(f"{cand}: failed to run ({exc})")
            continue
        score = sum(benchmark_score(r) for r in results) / len(results)
        lines.append(f"{cand}: score {score:.1f}")
        if score > best[0]:
            best = (score, cand, results)
    if best[1] and best[0] >= base_score + margin:
        Overrides(cfg.memory_dir / "overrides.json").adopt(
            best[1], evidence={"baseline": base_score, "variant": best[0]})
        lines.append(f"ADOPTED {best[1]} (score {best[0]:.1f} vs {base_score:.1f}). "
                     "Undo with: python -m triumvirate improve rollback")
    else:
        lines.append(f"No variant beat the current setup by the required margin ({margin}); nothing changed.")
    lines.append(f"Session spend: ${session.spent:.2f} of the ${session.limit:.2f} ceiling.")
    return "\n".join(lines)
