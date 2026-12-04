"""Local web server for the Triumvirate interface (standard library only).

Routes (all JSON under /api, token required; static files under /):

    GET  /api/overview                     version, caps, roles, this week's spend, recent runs, sessions
    GET  /api/usage                        weekly and all-time spend per model, cache savings, economy counters
    GET  /api/runs                         every run folder (newest first)
    GET  /api/runs/<id>                    one run: state, costs, documents, escalation, event tail
    GET  /api/runs/<id>/doc?name=X         a document from the run's docs folder (or state/conversation)
    GET  /api/specs                        saved specifications
    GET  /api/estimate?spec=<path>         cost estimate for a saved specification
    GET  /api/learn                        lessons, routing statistics, adopted variants, calibration
    GET  /api/settings                     the settings file, read-only
    POST /api/settings/open                open the settings file in the system editor (Windows: Notepad)
    POST /api/browse        {path}         list a folder on this PC (for attaching files)
    GET  /api/sessions                     sessions started in this server process
    POST /api/sessions/chat {mock, attach, note}
    POST /api/sessions/build {spec_path, cap, mock}
    POST /api/sessions/resume {run_id, note, cap, mock}
    POST /api/sessions/doctor {ping, mock}
    POST /api/sessions/backtest {agent_dir}
    POST /api/sessions/rollback
    GET  /api/sessions/<id>                snapshot (status, pending question, event count)
    GET  /api/sessions/<id>/events?since=N[&wait=1]   events after N (long-poll when wait=1)
    GET  /api/sessions/<id>/stream?since=N            the same as Server-Sent Events
    POST /api/sessions/<id>/input {text}   answer the pending question / send a chat message
    POST /api/sessions/<id>/cancel
"""

from __future__ import annotations

import json
import mimetypes
import os
import platform
import re
import secrets
import socket
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from triumvirate import __version__
from triumvirate.config import Config
from triumvirate.ledger import Ledger
from triumvirate.pricing import PriceBook
from triumvirate.report import economy_summary
from triumvirate.runtime import usage_tracker
from triumvirate.webui.sessions import SessionManager, session_event_json

STATIC_DIR = Path(__file__).resolve().parent / "static"
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "[::1]", "::1"}
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.\-]{0,120}$")
_RUN_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_\-]{0,80}$")
STAGES = ["contract", "build", "review", "remediate", "verify", "final_review", "release"]


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


# ====================================================================== data assembly
class Api:
    """Everything the interface can read or start. Kept separate from HTTP so tests call it directly."""

    def __init__(self, cfg: Config, config_path: Path | None, manager: SessionManager):
        self.cfg = cfg
        self.config_path = config_path
        self.manager = manager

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
                st = json.loads(f.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            ledger = Ledger(f.parent)
            spec = st.get("spec") or {}
            out.append({
                "run_id": st.get("run_id", f.parent.name), "name": spec.get("name", ""),
                "version": spec.get("version", ""), "status": st.get("status", ""), "stage": st.get("stage", ""),
                "stage_index": STAGES.index(st["stage"]) if st.get("stage") in STAGES else (7 if st.get("status") == "done" else -1),
                "created": st.get("created", ""), "mock": bool(st.get("mock")), "cost": round(ledger.total_cost(), 4),
                "run_cap": st.get("run_cap") or None, "release_dir": st.get("release_dir", ""),
                "guide_path": st.get("guide_path", ""), "upgrade": bool(st.get("upgrade")),
                "escalation": {k: st["escalation"][k] for k in ("reason", "recommendation", "time")
                               if k in (st.get("escalation") or {})} if st.get("status") == "escalated" else None,
                "estimate": st.get("estimate") or {},
            })
        return out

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
            raise ApiError(400, "bad run id")
        cfg = self._cfg()
        run_dir = cfg.runs_dir / run_id
        state_file = run_dir / "state.json"
        if not state_file.exists():
            raise ApiError(404, "no such run")
        st = json.loads(state_file.read_text(encoding="utf-8"))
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
            raise ApiError(400, "bad name")
        cfg = self._cfg()
        run_dir = cfg.runs_dir / run_id
        path = run_dir / name if name in {"state.json", "conversation.json"} else run_dir / "docs" / name
        if not path.exists() or not path.is_file():
            raise ApiError(404, "no such document")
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
                except (OSError, json.JSONDecodeError):
                    continue
                spec = data.get("spec", data) if isinstance(data, dict) else {}
                out.append({"path": str(f), "file": f.name, "name": spec.get("name", ""), "version": spec.get("version", ""),
                            "summary": spec.get("summary", ""), "tier": spec.get("side_effect_tier", 0),
                            "requirements": len(spec.get("requirements") or []),
                            "attachments": (data.get("attachments") or {}).get("paths", []) if isinstance(data, dict) else []})
        from triumvirate.improve import benchmarks_dir
        bench = benchmarks_dir(cfg.app_root)
        pilots = []
        if bench.exists():
            for f in sorted(bench.glob("*.json")):
                try:
                    spec = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                pilots.append({"path": str(f), "file": f.name, "name": spec.get("name", ""), "version": spec.get("version", ""),
                               "summary": spec.get("summary", ""), "tier": spec.get("side_effect_tier", 0),
                               "requirements": len(spec.get("requirements") or []), "pilot": f.name.startswith("pilot")})
        return {"specs": out, "benchmarks": pilots}

    def estimate(self, spec_path: str) -> dict:
        from triumvirate.cli import _read_spec_file
        from triumvirate.council import estimate_payload
        from triumvirate.estimate import estimate_build
        from triumvirate.report import blocking_reasons

        cfg = self._cfg()
        p = Path(spec_path)
        if not p.exists():
            raise ApiError(404, "specification file not found")
        try:
            spec, _ = _read_spec_file(p)
        except Exception as exc:  # noqa: BLE001
            raise ApiError(400, f"could not read the specification: {exc}") from exc
        est = estimate_build(spec, cfg, PriceBook(cfg.pricing))
        tracker = usage_tracker(cfg)
        cap = float(cfg.get("budget", "max_usd_per_run", 15.0))
        payload = estimate_payload(est, conversation_usd=0.0, run_budget=cap, tracker=tracker)
        payload["blocking"] = blocking_reasons(est, run_budget=cap, tracker=tracker)
        payload["spec"] = spec.to_dict()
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

    def open_settings(self) -> dict:
        cfg = self._cfg()
        path = self.config_path or (cfg.app_root / "config" / "triumvirate.toml")
        if os.name == "nt":
            import subprocess

            # Windows has no default program for .toml files, so ask Notepad by name (startfile would fail).
            subprocess.Popen(["notepad.exe", str(path)], close_fds=True)  # noqa: S603,S607
            return {"opened": True, "path": str(path)}
        return {"opened": False, "path": str(path), "note": "Open this file in a text editor."}

    def browse(self, path: str) -> dict:
        cfg = self._cfg()
        p = Path(path).expanduser() if path else cfg.output_root
        if not p.exists():
            raise ApiError(404, f"not found: {p}")
        if p.is_file():
            p = p.parent
        dirs, files = [], []
        try:
            for child in sorted(p.iterdir(), key=lambda c: (not c.is_dir(), c.name.lower())):
                if child.name.startswith((".", "__")) and child.name not in {".env.example"}:
                    continue
                if child.is_dir():
                    dirs.append({"name": child.name, "path": str(child)})
                else:
                    try:
                        size = child.stat().st_size
                    except OSError:
                        size = 0
                    files.append({"name": child.name, "path": str(child), "size": size})
        except PermissionError as exc:
            raise ApiError(403, str(exc)) from exc
        return {"path": str(p), "parent": str(p.parent) if p.parent != p else None, "dirs": dirs[:500], "files": files[:500]}


# ====================================================================== HTTP layer
class TriumvirateServer(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows SO_REUSEADDR would let a second launcher bind the same port and answer with a different token.
    allow_reuse_address = os.name != "nt"

    def __init__(self, address, handler, *, api: Api, token: str):
        super().__init__(address, handler)
        self.api = api
        self.token = token
        self.started = time.time()


class Handler(BaseHTTPRequestHandler):
    server_version = f"Triumvirate/{__version__}"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # quiet by default
        return

    # ---------------------------------------------------------------- plumbing
    @property
    def api(self) -> Api:
        return self.server.api  # type: ignore[attr-defined]

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0].strip().lower()
        return host in LOOPBACK_HOSTS or host.startswith("[::1")

    def _token_ok(self, query: dict) -> bool:
        token = self.headers.get("X-Triumvirate-Token") or (query.get("token") or [""])[0]
        try:
            return bool(token) and secrets.compare_digest(token.encode("utf-8"), self.server.token.encode("utf-8"))  # type: ignore[attr-defined]
        except (UnicodeError, TypeError):
            return False

    def _discard_body(self) -> None:
        """Consume an unread request body so a rejected POST does not poison a kept-alive connection."""
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        while length > 0:
            chunk = self.rfile.read(min(length, 65536))
            if not chunk:
                break
            length -= len(chunk)

    def _send(self, status: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, obj, status: int = 200) -> None:
        self._send(status, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if length > 2_000_000:
            raise ApiError(413, "request too large")
        raw = self.rfile.read(length) if length else b""
        if not raw.strip():
            return {}
        try:
            data = json.loads(raw.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ApiError(400, f"bad JSON: {exc}") from exc
        return data if isinstance(data, dict) else {}

    # ---------------------------------------------------------------- static
    def _static(self, path: str) -> None:
        name = "index.html" if path in {"", "/"} else path.lstrip("/")
        if not _SAFE_NAME.match(name) or "/" in name:
            self._send(404, b"not found", "text/plain")
            return
        f = STATIC_DIR / name
        if not f.is_file():
            self._send(404, b"not found", "text/plain")
            return
        ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype in {"application/javascript", "application/json"}:
            ctype += "; charset=utf-8"
        self._send(200, f.read_bytes(), ctype,
                   {"Content-Security-Policy": "default-src 'self'; img-src 'self' data:; style-src 'self' 'unsafe-inline'; "
                                               "script-src 'self'; connect-src 'self'; frame-ancestors 'none'"})

    # ---------------------------------------------------------------- dispatch
    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        if not self._host_ok():
            self._send(403, b"forbidden host", "text/plain")
            return
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        if not url.path.startswith("/api/"):
            self._static(url.path)
            return
        if not self._token_ok(query):
            self._json({"error": "missing or wrong token; open the interface from the window Triumvirate started"}, 401)
            return
        try:
            self._api_get(url.path, query)
        except ApiError as exc:
            self._json({"error": exc.message}, exc.status)
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:  # noqa: BLE001
            self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)

    def do_POST(self) -> None:  # noqa: N802
        if not self._host_ok():
            self._discard_body()
            self._send(403, b"forbidden host", "text/plain")
            return
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        if not url.path.startswith("/api/"):
            self._discard_body()
            self._send(404, b"not found", "text/plain")
            return
        if not self._token_ok(query):
            self._discard_body()
            self._json({"error": "missing or wrong token"}, 401)
            return
        try:
            body = self._read_json()
            self._api_post(url.path, body)
        except ApiError as exc:
            self._json({"error": exc.message}, exc.status)
        except Exception as exc:  # noqa: BLE001
            self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)

    def _api_get(self, path: str, query: dict) -> None:
        api = self.api
        parts = path.strip("/").split("/")[1:]   # drop "api"
        if parts == ["overview"]:
            return self._json(api.overview())
        if parts == ["usage"]:
            return self._json(api.usage())
        if parts == ["runs"]:
            return self._json(api.runs())
        if len(parts) == 2 and parts[0] == "runs":
            return self._json(api.run(parts[1]))
        if len(parts) == 3 and parts[0] == "runs" and parts[2] == "doc":
            return self._json(api.run_doc(parts[1], (query.get("name") or [""])[0]))
        if parts == ["specs"]:
            return self._json(api.specs())
        if parts == ["estimate"]:
            return self._json(api.estimate((query.get("spec") or [""])[0]))
        if parts == ["learn"]:
            return self._json(api.learn())
        if parts == ["settings"]:
            return self._json(api.settings())
        if parts == ["sessions"]:
            return self._json({"sessions": api.manager.list()})
        if len(parts) >= 2 and parts[0] == "sessions":
            s = api.manager.get(parts[1])
            if s is None:
                raise ApiError(404, "no such session")
            if len(parts) == 2:
                return self._json(s.snapshot())
            since = int((query.get("since") or ["0"])[0] or 0)
            if parts[2] == "events":
                wait = (query.get("wait") or ["0"])[0] in {"1", "true"}
                events = s.wait_for_events(since, timeout=20.0) if wait else s.events_since(since)
                return self._json({"session": s.snapshot(), "events": events})
            if parts[2] == "stream":
                return self._stream(s, since)
        raise ApiError(404, "unknown API route")

    def _api_post(self, path: str, body: dict) -> None:
        api = self.api
        m = api.manager
        parts = path.strip("/").split("/")[1:]
        if parts == ["settings", "open"]:
            return self._json(api.open_settings())
        if parts == ["browse"]:
            return self._json(api.browse(str(body.get("path") or "")))
        if parts == ["sessions", "chat"]:
            attach = [str(x) for x in (body.get("attach") or []) if str(x).strip()]
            s = m.start_chat(mock=bool(body.get("mock")), attach=attach, note=str(body.get("note") or ""))
            return self._json(s.snapshot(), 201)
        if parts == ["sessions", "build"]:
            spec_path = str(body.get("spec_path") or "")
            if not spec_path:
                raise ApiError(400, "spec_path is required")
            cap = body.get("cap")
            s = m.start_build(spec_path=spec_path, cap=float(cap) if cap not in (None, "", 0) else None,
                              mock=bool(body.get("mock")))
            return self._json(s.snapshot(), 201)
        if parts == ["sessions", "resume"]:
            run_id = str(body.get("run_id") or "")
            if not _RUN_ID.match(run_id):
                raise ApiError(400, "run_id is required")
            cap = body.get("cap")
            s = m.start_resume(run_id=run_id, note=str(body.get("note") or ""),
                               cap=float(cap) if cap not in (None, "", 0) else None, mock=bool(body.get("mock")))
            return self._json(s.snapshot(), 201)
        if parts == ["sessions", "doctor"]:
            s = m.start_doctor(ping=bool(body.get("ping")), mock=bool(body.get("mock")))
            return self._json(s.snapshot(), 201)
        if parts == ["sessions", "backtest"]:
            agent_dir = str(body.get("agent_dir") or "")
            if not agent_dir:
                raise ApiError(400, "agent_dir is required")
            s = m.start_backtest(agent_dir=agent_dir)
            return self._json(s.snapshot(), 201)
        if parts == ["sessions", "rollback"]:
            return self._json(m.start_improve_rollback().snapshot(), 201)
        if len(parts) == 3 and parts[0] == "sessions":
            s = m.get(parts[1])
            if s is None:
                raise ApiError(404, "no such session")
            if parts[2] == "input":
                text = str(body.get("text") if body.get("text") is not None else "")
                if not s.answer(text):
                    raise ApiError(409, "the session is not waiting for input right now")
                return self._json({"ok": True})
            if parts[2] == "cancel":
                s.cancel()
                return self._json({"ok": True})
        raise ApiError(404, "unknown API route")

    def _stream(self, s, since: int) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Accel-Buffering", "no")
        self.send_header("Connection", "close")
        self.end_headers()
        seq = since
        try:
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while True:
                events = s.wait_for_events(seq, timeout=15.0)
                for ev in events:
                    seq = ev["seq"]
                    self.wfile.write(f"id: {seq}\ndata: {session_event_json(ev)}\n\n".encode("utf-8"))
                self.wfile.write(b": ping\n\n")
                self.wfile.flush()
                if events and events[-1]["kind"] == "end":
                    break
                if not events and s.status in {"done", "error", "cancelled"}:
                    break
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            return
        self.close_connection = True


# ====================================================================== entry point
def free_port(preferred: int = 0) -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        if os.name != "nt":
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            s.bind(("127.0.0.1", preferred))
        except OSError:
            s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_server(cfg: Config, *, config_path: Path | None = None, port: int = 0, token: str | None = None,
                force_mock: bool = False) -> TriumvirateServer:
    manager = SessionManager(cfg, config_path, force_mock=force_mock)
    api = Api(cfg, config_path, manager)
    return TriumvirateServer(("127.0.0.1", port), Handler, api=api, token=token or secrets.token_urlsafe(24))


def serve(cfg: Config, *, config_path: Path | None = None, port: int = 0, open_browser: bool = True,
          mock_default: bool = False) -> int:
    if not STATIC_DIR.exists():
        print(f"The interface files are missing ({STATIC_DIR}). Reinstall Triumvirate.")
        return 2
    chosen = free_port(port) if port else free_port(8765)
    try:
        server = make_server(cfg, config_path=config_path, port=chosen, force_mock=mock_default)
    except OSError as exc:
        print(f"Could not open port {chosen} on 127.0.0.1 ({exc}). Is another Triumvirate window already open? "
              "Use that one, or start this with a different port:  python -m triumvirate ui --port 8766")
        return 2
    url = f"http://127.0.0.1:{chosen}/?token={server.token}" + ("&mock=1" if mock_default else "")
    bar = "=" * 70
    print(f"{bar}\nTriumvirate {__version__} web interface" + (" - SIMULATION ONLY (--mock)" if mock_default else "")
          + f"\n{bar}\n"
          f"Open this address in your browser (it should open by itself):\n\n  {url}\n\n"
          "Keep this window open while you use the interface; close it (or press Ctrl+C) to stop.\n"
          "A build that is running keeps its saved progress and can be resumed later.\n")
    if open_browser:
        threading.Timer(0.6, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever(poll_interval=0.5)
    except KeyboardInterrupt:
        print("\nStopping the interface...")
    finally:
        active = server.api.manager.active()
        for s in active:
            s.cancel()
        for s in active:          # give a running build a moment to save its state
            if s.thread is not None:
                s.thread.join(timeout=5.0)
        server.server_close()
    return 0


if __name__ == "__main__":  # pragma: no cover
    from triumvirate.config import load_config

    sys.exit(serve(load_config(None)))
