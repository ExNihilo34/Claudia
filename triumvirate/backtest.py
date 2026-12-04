"""Re-check a released agent against its recorded baseline (zero model tokens).

The agent's folder is copied to a work folder first, without secret files (.env, keys, sessions),
and the tests run there with the sandbox's protections (keys stripped, sentinel .env, network recorded or,
for agents that spend money or act irreversibly, refused),
so a backtest never runs beside your live credentials.
"""

from __future__ import annotations

import json
import shutil
from datetime import datetime
from pathlib import Path

from triumvirate.attachments import is_secret_file
from triumvirate.config import Config
from triumvirate.sandbox import Sandbox, audit_line, audit_summary, check_thresholds, effective_network, write_sentinel_env
from triumvirate.workspace import IGNORED_DIRS, IGNORED_NAMES

SKIP_DIRS = set(IGNORED_DIRS) | {"docs"}


def copy_agent_for_testing(agent_dir: Path, work_dir: Path) -> list[str]:
    """Copy the agent's code, tests and data (never secret files) into work_dir. Returns skipped secret files."""
    skipped: list[str] = []
    if work_dir.exists():
        shutil.rmtree(work_dir)
    for src in sorted(agent_dir.rglob("*")):
        rel = src.relative_to(agent_dir)
        if any(part in SKIP_DIRS for part in rel.parts) or not src.is_file():
            continue
        if is_secret_file(src) or src.name in IGNORED_NAMES:
            skipped.append(str(rel))
            continue
        dest = work_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src, dest)
    write_sentinel_env(work_dir)
    return skipped


def backtest_agent(agent_dir: Path, cfg: Config) -> tuple[bool, str]:
    agent_dir = Path(agent_dir).resolve()
    docs = agent_dir / "docs"
    spec_file = docs / "spec.json"
    if not spec_file.exists():
        return False, f"{agent_dir} has no docs/spec.json - was it built by Triumvirate?"
    spec = json.loads(spec_file.read_text(encoding="utf-8"))
    base = cfg.runs_dir / "backtests" / agent_dir.name
    work = base / "workspace"
    skipped = copy_agent_for_testing(agent_dir, work)
    sb = Sandbox(work, base / "env", test_timeout=int(cfg.get("sandbox", "test_timeout_seconds", 600)),
                 pip_timeout=int(cfg.get("sandbox", "pip_timeout_seconds", 900)),
                 system_site_packages=bool(cfg.get("sandbox", "system_site_packages", False)),
                 network=effective_network(str(cfg.get("sandbox", "network", "audit")),
                                           int(spec.get("side_effect_tier", 0) or 0)))
    report_dir = base / datetime.now().strftime("%Y%m%d-%H%M%S")
    lines = [f"BACKTEST: {spec.get('name')} v{spec.get('version')}  ({agent_dir})",
             f"Running in a copy without secret files ({work})"
             + (f"; left out: {', '.join(skipped[:6])}" if skipped else "")]
    env = sb.ensure_env()
    if not env.ok:
        return False, "\n".join(lines + ["Could not install requirements:", env.output[-2000:]])
    paths: list[str | Path] = [p for p in ("tests",) if (work / p).exists()]
    if (work / "evals" / "heldout").exists():
        paths.append((work / "evals" / "heldout").resolve())
    res = sb.run_pytest(paths, report_dir=report_dir)
    lines.append(f"Tests (incl. held-out): {res.summary()}")
    lines.append(audit_line(audit_summary(work, sb.network)))
    ok = res.ok
    if not res.ok:
        lines.append(res.failure_report(3000))
    metrics: dict = {}
    bt = spec.get("backtest") or {}
    if bt.get("enabled"):
        cmd = bt.get("command") or f"python -m {spec.get('package')}.backtest"
        cmd_res, metrics = sb.run_backtest(cmd, report_dir=report_dir)
        ok = ok and cmd_res.ok
        lines.append(f"Backtest command: {cmd} -> {'ok' if cmd_res.ok else 'FAILED'}")
        lines.append(f"Metrics: {json.dumps(metrics)}")
        problems = check_thresholds(metrics, {str(k): str(v) for k, v in (bt.get('metrics') or {}).items()})
        baseline_file = docs / "BACKTEST_BASELINE.json"
        if baseline_file.exists():
            base_metrics = json.loads(baseline_file.read_text(encoding="utf-8")).get("backtest", {})
            for name, rule in (bt.get("metrics") or {}).items():
                if isinstance(base_metrics.get(name), (int, float)) and isinstance(metrics.get(name), (int, float)):
                    better_high = not str(rule).strip().startswith("<")
                    delta = metrics[name] - base_metrics[name]
                    trend = "better" if (delta > 0) == better_high and delta != 0 else ("same" if delta == 0 else "worse")
                    lines.append(f"  {name}: {metrics[name]} vs baseline {base_metrics[name]} ({trend})")
        if problems:
            ok = False
            lines.append("Targets not met:\n  " + "\n  ".join(problems))
    history = docs / "BACKTEST_HISTORY.jsonl"
    with history.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps({"time": datetime.now().isoformat(timespec="seconds"), "tests": res.summary(),
                             "metrics": metrics, "ok": ok}) + "\n")
    lines.append("RESULT: " + ("PASS" if ok else "FAIL") + f"   (history: {history})")
    return ok, "\n".join(lines)
