"""Everything the builder's window can read, as plain data (no user interface in here).

Overview, builds, one build with its documents, saved specifications, cost estimates, spending, lessons and the
settings in force. The native Claudia app shows it; tests call it directly. It used to sit behind a small local web
server (triumvirate.webui, retired in 4.0.0); nothing listens on a port any more.
"""

from __future__ import annotations

import json
import os
import platform
import re
from pathlib import Path

from triumvirate import __version__
from triumvirate.config import Config
from triumvirate.ledger import Ledger
from triumvirate.pricing import PriceBook
from triumvirate.report import economy_summary
from triumvirate.runtime import usage_tracker
from triumvirate.sessions import SessionManager

_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,120}$")
_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]{0,80}$")
STAGES = ["contract", "build", "review", "remediate", "verify", "final_review", "release"]


class ServiceError(Exception):
    """Something asked for does not exist or is not allowed. The message is meant for the owner."""


# ====================================================================== data assembly
def _state(st: object) -> dict:
    """A build's state.json with the types the screens rely on; a record cut short or edited by hand may hold anything."""
    if not isinstance(st, dict):
        raise ValueError("not a build record")
    out = dict(st)
    for key in ("run_id", "status", "stage", "created", "release_dir", "guide_path", "base_source"):
        if key in out and not isinstance(out[key], str):
            del out[key]
    for key in ("spec", "escalation", "estimate"):
        if not isinstance(out.get(key), dict):
            out[key] = {}
    cap = out.get("run_cap")
    if isinstance(cap, bool) or not isinstance(cap, (int, float)):
        out["run_cap"] = None
    out["spec"] = {k: str(v or "") if k in ("name", "version") else v for k, v in out["spec"].items()}
    return out


def _touched(run_dir: Path) -> tuple[float, int]:
    """When anything about a build was last written, in seconds since 1970, and how much there is. A build that still says
    "running" after hours of silence died with its computer."""
    out, size = 0.0, 0
    for name in ("state.json", "ledger.jsonl", "events.jsonl"):
        try:
            st = (run_dir / name).stat()
        except OSError:
            continue
        out, size = max(out, st.st_mtime), size + st.st_size
    return out, size


class BuilderService:
    """Read-only views of the builder's files, plus the session manager that starts work."""

    def __init__(self, cfg: Config, config_path: Path | None, manager: SessionManager):
        self.cfg = cfg
        self.config_path = config_path
        self.manager = manager
        self._rows: dict[str, tuple] = {}

    # ---------------------------------------------------------------- helpers
    def _cfg(self) -> Config:
        try:
            return self.manager._fresh_cfg()
        except Exception:  # noqa: BLE001 - a broken edit to the settings file must not blank the interface
            return self.cfg

    def _runs(self, cfg: Config, limit: int = 200) -> list[dict]:
        runs_dir = cfg.runs_dir
        if not runs_dir.exists():
            return []
        out = []
        for f in sorted(runs_dir.glob("*/state.json"), key=lambda p: p.parent.name, reverse=True)[:limit]:
            try:
                stamp = _touched(f.parent)                      # a finished build never changes, so it is read once
                hit = self._rows.get(str(f))
                if hit is None or hit[0] != stamp:
                    hit = self._rows[str(f)] = (stamp, self._run_row(f))
                out.append(dict(hit[1]))
            except (OSError, ValueError, TypeError, AttributeError, LookupError):
                continue                                # one damaged record must not hide the others
        return out

    @staticmethod
    def _run_row(f: Path) -> dict:
        st = _state(json.loads(f.read_text(encoding="utf-8")))
        ledger = Ledger(f.parent)
        spec = st.get("spec") or {}
        return {
            "run_id": st.get("run_id", f.parent.name), "name": spec.get("name", ""),
            "version": spec.get("version", ""), "status": st.get("status", ""), "stage": st.get("stage", ""),
            "stage_index": STAGES.index(st["stage"]) if st.get("stage") in STAGES else (7 if st.get("status") == "done" else -1),
            "created": st.get("created", ""), "touched": _touched(f.parent)[0], "mock": bool(st.get("mock")), "cost": round(ledger.total_cost(), 4),
            "run_cap": st.get("run_cap") or None, "release_dir": st.get("release_dir", ""),
            "guide_path": st.get("guide_path", ""), "upgrade": bool(st.get("upgrade")),
            "escalation": {k: st["escalation"][k] for k in ("reason", "recommendation", "time")
                           if k in (st.get("escalation") or {})} if st.get("status") == "escalated" else None,
            "estimate": st.get("estimate") or {},
        }

    def overview(self) -> dict:
        cfg = self._cfg()
        tracker = usage_tracker(cfg)
        spent = tracker.week_spend()
        from triumvirate.acknowledgement import is_acknowledged
        from triumvirate.calibration import Calibration
        from triumvirate.lessons import LessonStore

        weekly = []
        for m in cfg.models_in_use():
            limit = tracker.limits.get(m)
            weekly.append({"model": m, "spent": round(spent.get(m, 0.0), 4), "limit": limit,
                           "roles": sorted(r.name for r in cfg.roles.values() if m in (r.model, r.escalation_model))})
        runs = self._runs(cfg, limit=12)
        return {
            "version": __version__, "python": platform.python_version(), "platform": f"{platform.system()} {platform.release()}",
            "config_path": str(self.config_path or (cfg.app_root / "config" / "triumvirate.toml")),
            "app_root": str(cfg.app_root), "runs_dir": str(cfg.runs_dir), "output_root": str(cfg.output_root),
            "guides_dir": str(cfg.guides_dir),
            "budget": cfg.section("budget"), "conversation": cfg.section("conversation"),
            "week_start": tracker.current_week_start().isoformat(timespec="seconds"),
            "weekly": weekly, "weekly_enforced": tracker.enforce,
            "weekly_total_limit": round(sum(cfg.weekly_limits.values()), 2),
            "weekly_total_spent": round(sum(spent.get(m, 0.0) for m in cfg.weekly_limits), 4),
            "runs": runs, "active_sessions": [s.snapshot() for s in self.manager.active()],
            "lessons": len(LessonStore(cfg.memory_dir / "lessons.json").load()),
            "calibration": Calibration(cfg.memory_dir / "calibration.json").summary(),
            "real_builds": len(Calibration(cfg.memory_dir / "calibration.json").load()),
            "acknowledged": is_acknowledged(cfg.memory_dir),
            "keys_present": self._keys_present(cfg),
            "roles": self._roles(cfg),
            "force_mock": self.manager.force_mock,
            "sessions": self.manager.list(),
        }

    def _keys_present(self, cfg: Config) -> dict:
        from triumvirate.envfile import PROVIDER_KEYS, load_env_file

        load_env_file(cfg.app_root / ".env")
        return {p: any(os.environ.get(n) for n in names) for p, names in PROVIDER_KEYS.items()}

    @staticmethod
    def _roles(cfg: Config) -> list[dict]:
        return [{"role": r.name, "provider": r.provider, "model": r.model, "escalation_model": r.escalation_model,
                 "effort": r.effort, "max_output_tokens": r.max_output_tokens} for r in cfg.roles.values()]

    def usage(self) -> dict:
        cfg = self._cfg()
        tracker = usage_tracker(cfg)
        prices = PriceBook(cfg.pricing)
        records = tracker.records()
        week = tracker.week_spend()
        by_model: dict[str, dict] = {}
        by_run: dict[str, dict] = {}
        savings = 0.0
        for r in records:
            m = by_model.setdefault(r.model, {"model": r.model, "calls": 0, "input": 0, "cached": 0, "output": 0, "cost": 0.0})
            m["calls"] += 1
            m["input"] += r.usage.input_tokens + r.usage.cached_input_tokens + r.usage.cache_write_tokens
            m["cached"] += r.usage.cached_input_tokens
            m["output"] += r.usage.output_tokens
            m["cost"] += r.cost_usd
            run = by_run.setdefault(r.run_id, {"run_id": r.run_id, "cost": 0.0, "calls": 0, "first": r.ts, "last": r.ts})
            run["cost"] += r.cost_usd
            run["calls"] += 1
            run["last"] = r.ts
            try:
                p = prices.price(r.model)
                savings += r.usage.cached_input_tokens * (p.input - p.cached_input) / 1_000_000
            except KeyError:
                pass
        for m in by_model.values():
            m["cost"] = round(m["cost"], 4)
        for r in by_run.values():
            r["cost"] = round(r["cost"], 4)
        weekly = [{"model": m, "spent": round(week.get(m, 0.0), 4), "limit": tracker.limits.get(m)}
                  for m in sorted(set(cfg.models_in_use()) | set(week))]
        # economy counters across every run folder's event log
        econ = {"advisor_turns": 0, "advisor_turns_skipped": 0, "json_repairs": 0, "fix_contexts_trimmed": 0}
        if cfg.runs_dir.exists():
            for ev_file in cfg.runs_dir.glob("*/events.jsonl"):
                e = economy_summary(Ledger(ev_file.parent).events())
                for k in econ:
                    econ[k] += e.get(k, 0)
        return {"week_start": tracker.current_week_start().isoformat(timespec="seconds"), "weekly": weekly,
                "weekly_enforced": tracker.enforce, "by_model": sorted(by_model.values(), key=lambda x: -x["cost"]),
                "by_run": sorted(by_run.values(), key=lambda x: x["last"], reverse=True)[:40],
                "all_time": round(sum(r.cost_usd for r in records), 4), "cache_savings": round(savings, 4),
                "economy": econ, "records": len(records), "sessions_total": len(by_run)}

    def runs(self) -> dict:
        return {"runs": self._runs(self._cfg())}

    def run(self, run_id: str) -> dict:
        if not _RUN_ID.match(run_id):
            raise ServiceError("bad run id")
        cfg = self._cfg()
        run_dir = cfg.runs_dir / run_id
        state_file = run_dir / "state.json"
        if not state_file.exists():
            raise ServiceError("no such run")
        try:
            st = _state(json.loads(state_file.read_text(encoding="utf-8")))
        except ValueError:
            raise ServiceError("its record is damaged; the build's own folder still has everything it wrote") from None
        ledger = Ledger(run_dir)
        calls = ledger.calls()
        by_stage: dict[str, float] = {}
        by_model: dict[str, float] = {}
        for c in calls:
            by_stage[c.stage or "other"] = by_stage.get(c.stage or "other", 0.0) + c.cost_usd
            by_model[c.model] = by_model.get(c.model, 0.0) + c.cost_usd
        docs_dir = run_dir / "docs"
        docs = sorted(p.name for p in docs_dir.glob("*") if p.is_file()) if docs_dir.exists() else []
        if (run_dir / "conversation.json").exists():
            docs.append("conversation.json")
        docs.append("state.json")
        escalation = None
        if st.get("status") == "escalated" and (docs_dir / "ESCALATION.md").exists():
            escalation = (docs_dir / "ESCALATION.md").read_text(encoding="utf-8", errors="replace")[:20000]
        events = ledger.events()
        return {"run_id": st.get("run_id", run_id), "state": {k: v for k, v in st.items() if k not in {"locks", "attachments"}},
                "cost": round(ledger.total_cost(), 4), "by_stage": {k: round(v, 4) for k, v in by_stage.items()},
                "by_model": {k: round(v, 4) for k, v in by_model.items()}, "calls": len(calls),
                "truncated_calls": len(ledger.truncated_calls()), "docs": docs, "escalation_md": escalation,
                "events": events[-80:], "economy": economy_summary(events),
                "stage_index": STAGES.index(st["stage"]) if st.get("stage") in STAGES else (7 if st.get("status") == "done" else -1)}

    def run_doc(self, run_id: str, name: str) -> dict:
        if not _RUN_ID.match(run_id) or not _SAFE_NAME.match(name or ""):
            raise ServiceError("bad name")
        cfg = self._cfg()
        run_dir = cfg.runs_dir / run_id
        path = run_dir / name if name in {"state.json", "conversation.json"} else run_dir / "docs" / name
        if not path.exists() or not path.is_file():
            raise ServiceError("no such document")
        text = path.read_text(encoding="utf-8", errors="replace")
        return {"name": name, "text": text[:400000], "truncated": len(text) > 400000, "path": str(path)}

    def specs(self) -> dict:
        cfg = self._cfg()
        d = cfg.runs_dir / "specs"
        out = []
        if d.exists():
            for f in sorted(d.glob("*.json"), reverse=True):
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                spec = data.get("spec", data) if isinstance(data, dict) else None
                if not isinstance(spec, dict):
                    continue                            # no plan: it must not hide the others
                with_it = data.get("attachments")
                paths = with_it.get("paths") if isinstance(with_it, dict) else []
                out.append({**self._spec_row(f, spec), "attachments": [str(p) for p in paths] if isinstance(paths, list) else []})
        from triumvirate.improve import benchmarks_dir
        bench = benchmarks_dir(cfg.app_root)
        pilots = []
        if bench.exists():
            for f in sorted(bench.glob("*.json")):
                try:
                    spec = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, ValueError):
                    continue
                if isinstance(spec, dict):
                    pilots.append({**self._spec_row(f, spec), "pilot": f.name.startswith("pilot")})
        return {"specs": out, "benchmarks": pilots}

    @staticmethod
    def _spec_row(f: Path, spec: dict) -> dict:
        needs, tier = spec.get("requirements"), spec.get("side_effect_tier")
        return {"path": str(f), "file": f.name, "name": str(spec.get("name") or ""), "version": str(spec.get("version") or ""),
                "summary": str(spec.get("summary") or ""), "tier": tier if isinstance(tier, int) else 0, "requirements": len(needs) if isinstance(needs, list) else 0}

    def estimate(self, spec_path: str, provider_mode: str | None = None) -> dict:
        """What building this specification should cost, in the provider mode the build would really use."""
        from triumvirate.cli import _apply_mode, _read_spec_file, _resolve_mode, _spec_file_mode
        from triumvirate.council import estimate_payload
        from triumvirate.estimate import estimate_build
        from triumvirate.report import blocking_reasons

        cfg = self._cfg()
        p = Path(spec_path)
        if not p.exists():
            raise ServiceError("specification file not found")
        try:
            spec, _ = _read_spec_file(p)
        except Exception as exc:  # noqa: BLE001
            raise ServiceError(f"could not read the specification: {exc}") from exc
        mode = _resolve_mode(cfg, provider_mode, _spec_file_mode(p))
        cfg = _apply_mode(cfg, mode)
        try:
            est = estimate_build(spec, cfg, PriceBook(cfg.pricing))
        except (AttributeError, TypeError, ValueError) as exc:
            raise ServiceError("this plan is damaged, so no price can be given for it; plan the agent again") from exc
        tracker = usage_tracker(cfg)
        cap = float(cfg.get("budget", "max_usd_per_run", 15.0))
        payload = estimate_payload(est, conversation_usd=0.0, run_budget=cap, tracker=tracker)
        payload["blocking"] = blocking_reasons(est, run_budget=cap, tracker=tracker)
        payload["spec"] = spec.to_dict()
        payload["provider_mode"] = mode
        return payload

    def learn(self) -> dict:
        from triumvirate.calibration import Calibration
        from triumvirate.improve import Overrides, RoutingStats
        from triumvirate.lessons import LessonStore

        cfg = self._cfg()
        stats = RoutingStats(cfg.memory_dir / "routing_stats.json")
        data = stats.load()
        cal = Calibration(cfg.memory_dir / "calibration.json")
        return {"lessons": LessonStore(cfg.memory_dir / "lessons.json").load(),
                "lessons_mock": len(LessonStore(cfg.memory_dir / "lessons_mock.json").load()),
                "routing": data.get("by_role", {}), "runs_recorded": len(data.get("runs", [])),
                "suggestions": stats.suggestions(), "overrides": Overrides(cfg.memory_dir / "overrides.json").load(),
                "calibration": cal.load()[-20:], "calibration_summary": cal.summary(),
                "candidates": cfg.get("self_improvement", "candidates", []) or [],
                "improve_cap": cfg.get("budget", "max_usd_per_improve", 20.0),
                "adopt_margin": cfg.get("self_improvement", "adopt_margin", 5.0)}

    def settings(self) -> dict:
        cfg = self._cfg()
        path = self.config_path or (cfg.app_root / "config" / "triumvirate.toml")
        return {"path": str(path), "roles": self._roles(cfg), "budget": cfg.section("budget"),
                "weekly_limits": cfg.weekly_limits, "weekly": cfg.section("weekly"), "limits": cfg.section("limits"),
                "loops": cfg.section("loops"), "sandbox": cfg.section("sandbox"), "build": cfg.section("build"),
                "conversation": cfg.section("conversation"), "attachments": cfg.section("attachments"),
                "self_improvement": cfg.section("self_improvement"),
                "pricing": {m: cfg.pricing[m] for m in cfg.pricing},
                "paths": {"app_root": str(cfg.app_root), "runs_dir": str(cfg.runs_dir), "output_root": str(cfg.output_root),
                          "guides_dir": str(cfg.guides_dir), "memory_dir": str(cfg.memory_dir)},
                "warnings": cfg.warnings}
