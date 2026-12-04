"""The web interface (v1.2): the API and the session layer, exercised in-process with the simulated models."""

from __future__ import annotations

import http.client
import json
import threading
import time

import pytest

from triumvirate.webui.server import STATIC_DIR, Api, make_server
from triumvirate.webui.sessions import Session, SessionManager, WebUI


# ----------------------------------------------------------------------------- session layer
def test_webui_ask_and_confirm_round_trip():
    s = Session("chat", label="t")
    ui = WebUI(s)
    answers: dict = {}

    def worker():
        s.status = "running"
        ui.say("hello")
        answers["name"] = ui.ask("Name> ")
        answers["ok"] = ui.confirm("Go?")
        ui.data("draft", {"draft": {"name": answers["name"]}})
        s.status = "done"

    threading.Thread(target=worker, daemon=True).start()
    deadline = time.time() + 5
    while s.pending is None and time.time() < deadline:
        time.sleep(0.01)
    assert s.pending and s.pending["kind"] == "ask" and s.pending["prompt"] == "Name> "
    assert s.answer("WordCount")
    while (s.pending is None or s.pending["kind"] != "confirm") and time.time() < deadline:
        time.sleep(0.01)
    assert s.pending["kind"] == "confirm"
    assert s.answer("maybe")           # not an answer: asked again
    while s.pending is None and time.time() < deadline:
        time.sleep(0.01)
    assert s.answer("yes")
    while s.status != "done" and time.time() < deadline:
        time.sleep(0.01)
    assert answers == {"name": "WordCount", "ok": True}
    kinds = [e["kind"] for e in s.events]
    assert kinds[:3] == ["say", "ask", "answered"] and "draft" in kinds
    assert [e["seq"] for e in s.events] == list(range(1, len(s.events) + 1))
    assert not s.answer("late")        # nothing pending any more


def test_cancel_unblocks_a_waiting_session():
    s = Session("chat")
    ui = WebUI(s)
    result = {}

    def worker():
        try:
            ui.ask("You> ")
        except Exception as exc:  # noqa: BLE001
            result["exc"] = type(exc).__name__

    threading.Thread(target=worker, daemon=True).start()
    deadline = time.time() + 5
    while s.pending is None and time.time() < deadline:
        time.sleep(0.01)
    s.cancel()
    while "exc" not in result and time.time() < deadline:
        time.sleep(0.01)
    assert result["exc"] == "SessionCancelled"


# ----------------------------------------------------------------------------- HTTP layer
@pytest.fixture
def server(cfg, app):
    srv = make_server(cfg, config_path=app, port=0, token="test-token")
    t = threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    yield srv
    srv.shutdown()
    srv.server_close()


def _req(srv, method, path, body=None, *, token="test-token", host=None):
    conn = http.client.HTTPConnection("127.0.0.1", srv.server_address[1], timeout=30)
    headers = {"X-Triumvirate-Token": token} if token else {}
    if host:
        headers["Host"] = host
    data = json.dumps(body).encode() if body is not None else None
    if data is not None:
        headers["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    try:
        return resp.status, json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return resp.status, raw


def test_static_files_and_security_headers(server):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=30)
    conn.request("GET", "/")
    resp = conn.getresponse()
    body = resp.read()
    assert resp.status == 200 and b"<!doctype html" in body.lower() and b"app.js" in body
    assert resp.getheader("Content-Security-Policy", "").startswith("default-src 'self'")
    assert resp.getheader("X-Content-Type-Options") == "nosniff" and resp.getheader("Cache-Control") == "no-store"
    conn.close()
    for name in ("app.js", "app.css"):
        assert (STATIC_DIR / name).exists()
        st, _ = _req(server, "GET", f"/{name}", token=None)
        assert st == 200
    assert _req(server, "GET", "/../../etc/passwd", token=None)[0] == 404


def test_api_requires_token_and_loopback_host(server):
    assert _req(server, "GET", "/api/overview", token=None)[0] == 401
    assert _req(server, "GET", "/api/overview", token="wrong")[0] == 401
    assert _req(server, "GET", "/api/overview", host="evil.example.com")[0] == 403
    status, body = _req(server, "GET", "/api/overview")
    assert status == 200 and body["version"] and body["budget"]["max_usd_per_run"] > 0
    assert {w["model"] for w in body["weekly"]} >= {"claude-opus-5-5", "gemini-4-argon", "gpt-5.6-sol"}


def _wait_pending(srv, sid, timeout=60):
    deadline = time.time() + timeout
    seen = 0
    while time.time() < deadline:
        st, snap = _req(srv, "GET", f"/api/sessions/{sid}")
        assert st == 200
        if snap["pending"] or snap["status"] in {"done", "error", "cancelled"}:
            return snap
        if snap["events"] != seen:
            seen = snap["events"]
        time.sleep(0.05)
    raise AssertionError("session never asked for input")


def test_mock_conversation_and_build_through_the_api(server, cfg):
    status, snap = _req(server, "POST", "/api/sessions/chat", {"mock": True, "attach": [], "note": ""})
    assert status == 201 and snap["kind"] == "chat"
    sid = snap["id"]
    snap = _wait_pending(server, sid)
    assert snap["pending"]["kind"] == "ask" and "You>" in snap["pending"]["prompt"]
    assert _req(server, "POST", f"/api/sessions/{sid}/input", {"text": "I need a word counter"})[1]["ok"]
    snap = _wait_pending(server, sid)
    _req(server, "POST", f"/api/sessions/{sid}/input", {"text": "yes"})       # a short answer: no advisors
    snap = _wait_pending(server, sid)
    _req(server, "POST", f"/api/sessions/{sid}/input", {"text": "/done"})
    snap = _wait_pending(server, sid)
    assert "spend money" in snap["pending"]["prompt"]                           # the tier question
    _req(server, "POST", f"/api/sessions/{sid}/input", {"text": "none"})
    snap = _wait_pending(server, sid)
    assert snap["pending"]["kind"] == "confirm" and "Begin building" in snap["pending"]["prompt"]
    _req(server, "POST", f"/api/sessions/{sid}/input", {"text": "yes"})
    deadline = time.time() + 300
    while time.time() < deadline:
        st, snap = _req(server, "GET", f"/api/sessions/{sid}")
        if snap["status"] in {"done", "error", "cancelled"}:
            break
        time.sleep(0.2)
    assert snap["status"] == "done", snap
    st, data = _req(server, "GET", f"/api/sessions/{sid}/events?since=0")
    kinds = [e["kind"] for e in data["events"]]
    assert "advisors" in kinds and "draft" in kinds and "spec" in kinds and "estimate" in kinds
    assert "run" in kinds and "stage" in kinds and "release" in kinds and kinds[-1] == "end"
    advisors = [e for e in data["events"] if e["kind"] == "advisors"]
    assert advisors[0]["convened"] is True and advisors[1]["convened"] is False   # "yes" skipped the council
    release = [e for e in data["events"] if e["kind"] == "release"][0]
    assert release["name"] == "WordCount" and release["location"]
    # the run is visible through the runs API with its documents
    st, runs = _req(server, "GET", "/api/runs")
    assert st == 200 and runs["runs"] and runs["runs"][0]["status"] == "done"
    run_id = runs["runs"][0]["run_id"]
    st, run = _req(server, "GET", f"/api/runs/{run_id}")
    assert st == 200 and "REVIEW.md" in run["docs"] and run["cost"] > 0 and run["stage_index"] == 7
    assert run["economy"]["advisor_turns_skipped"] >= 1 and run["economy"]["advisor_turns"] >= 1
    st, doc = _req(server, "GET", f"/api/runs/{run_id}/doc?name=REVIEW.md")
    assert st == 200 and "Review record" in doc["text"]
    assert _req(server, "GET", f"/api/runs/{run_id}/doc?name=../state.json")[0] == 400
    # usage and learn endpoints reflect the run
    st, usage = _req(server, "GET", "/api/usage")
    assert st == 200 and usage["economy"]["advisor_turns_skipped"] >= 1
    st, learn = _req(server, "GET", "/api/learn")
    assert st == 200 and "lessons" in learn
    st, specs = _req(server, "GET", "/api/specs")
    assert st == 200 and specs["specs"] and specs["specs"][0]["name"] == "WordCount"
    st, est = _req(server, "GET", "/api/estimate?spec=" + specs["specs"][0]["path"].replace("\\", "/"))
    assert st == 200 and est["expected"] > 0 and est["lines"]


def test_sse_stream_frames(server):
    status, snap = _req(server, "POST", "/api/sessions/doctor", {"ping": False, "mock": True})
    assert status == 201
    sid = snap["id"]
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=60)
    conn.request("GET", f"/api/sessions/{sid}/stream?since=0", headers={"X-Triumvirate-Token": "test-token"})
    resp = conn.getresponse()
    assert resp.status == 200 and resp.getheader("Content-Type").startswith("text/event-stream")
    raw = resp.read().decode("utf-8")
    conn.close()
    frames = [f for f in raw.split("\n\n") if f.startswith("id:")]
    assert frames, raw
    events = [json.loads(f.split("data: ", 1)[1]) for f in frames]
    assert events[0]["kind"] == "start" and events[-1]["kind"] == "end"
    assert any("Triumvirate" in e.get("text", "") for e in events if e["kind"] == "say")


def test_browse_settings_and_bad_routes(server, tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "notes.md").write_text("x")
    st, body = _req(server, "POST", "/api/browse", {"path": str(tmp_path)})
    assert st == 200 and [d["name"] for d in body["dirs"]][:1] and any(f["name"] == "notes.md" for f in body["files"])
    assert _req(server, "POST", "/api/browse", {"path": str(tmp_path / "missing")})[0] == 404
    st, body = _req(server, "GET", "/api/settings")
    assert st == 200 and body["roles"] and body["weekly_limits"] and body["path"].endswith("triumvirate.toml")
    assert _req(server, "GET", "/api/nothing")[0] == 404
    assert _req(server, "POST", "/api/sessions/zzz/input", {"text": "x"})[0] == 404
    assert _req(server, "POST", "/api/sessions/build", {})[0] == 400


def test_api_object_directly(cfg, app):
    api = Api(cfg, app, SessionManager(cfg, app))
    ov = api.overview()
    assert ov["roles"] and ov["weekly_total_limit"] > 0 and isinstance(ov["acknowledged"], bool)
    with pytest.raises(Exception):
        api.run("../etc")
    specs = api.specs()
    assert isinstance(specs["benchmarks"], list) and specs["benchmarks"][0]["name"] == "WordCount"


def test_event_sequence_numbers_stay_monotonic_after_truncation(monkeypatch):
    import triumvirate.webui.sessions as sess

    monkeypatch.setattr(sess, "MAX_EVENTS", 20)
    s = Session("chat")
    for i in range(30):
        s.emit("say", {"text": str(i)})
    seqs = [e["seq"] for e in s.events]
    assert len(seqs) == 20 and seqs == sorted(seqs) and len(set(seqs)) == 20 and seqs[-1] == 30
    assert [e["seq"] for e in s.events_since(28)] == [29, 30]
    s.emit("say", {"text": "x"})
    assert s.events_since(30)[0]["seq"] == 31


def test_rejected_post_does_not_poison_a_kept_alive_connection(server):
    conn = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=30)
    body = json.dumps({"text": "hello"}).encode()
    conn.request("POST", "/api/sessions/zzz/input", body=body, headers={"Content-Type": "application/json"})  # no token
    r1 = conn.getresponse(); r1.read()
    conn.request("GET", "/api/overview", headers={"X-Triumvirate-Token": "test-token"})
    r2 = conn.getresponse(); r2.read()
    conn.close()
    assert (r1.status, r2.status) == (401, 200)
    # a non-ASCII token is simply wrong, not a crash
    assert _req(server, "GET", "/api/overview?token=%C3%A9%C3%A9", token=None)[0] == 401


def test_force_mock_server_runs_only_simulations(cfg, app):
    srv = make_server(cfg, config_path=app, port=0, token="t", force_mock=True)
    try:
        assert srv.api.manager._mock(False) is True
        assert srv.api.overview()["force_mock"] is True
    finally:
        srv.server_close()


def test_overview_lists_sessions_for_reloads(server):
    st, snap = _req(server, "POST", "/api/sessions/chat", {"mock": True})
    assert st == 201
    _wait_pending(server, snap["id"])
    st, ov = _req(server, "GET", "/api/overview")
    assert any(x["id"] == snap["id"] and x["pending"] for x in ov["sessions"])
    _req(server, "POST", f"/api/sessions/{snap['id']}/cancel")
