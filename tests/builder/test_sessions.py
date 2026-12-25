"""The builder's session layer and service (4.0.0: used by the native window), with the simulated models."""

from __future__ import annotations

import threading
import time
from pathlib import Path

import pytest

from triumvirate.service import BuilderService, ServiceError
from triumvirate.sessions import Session, SessionManager, SessionUI


# ----------------------------------------------------------------------------- session layer
def test_session_ask_and_confirm_round_trip():
    s = Session("chat", label="t")
    ui = SessionUI(s)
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
    ui = SessionUI(s)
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


# ----------------------------------------------------------------------------- what the window's builder page uses
@pytest.fixture
def manager(cfg, app):
    return SessionManager(cfg, app)


@pytest.fixture
def service(cfg, app, manager):
    return BuilderService(cfg, app, manager)


def _wait(s, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if s.pending or s.status in {"done", "error", "cancelled"}:
            return s
        time.sleep(0.02)
    raise AssertionError("session never asked for input")


def test_mock_conversation_and_build(manager, service, cfg):
    s = manager.start_chat(mock=True, attach=[], note="")
    assert _wait(s).pending["kind"] == "ask" and "You>" in s.pending["prompt"]
    assert s.answer("I need a word counter")
    _wait(s).answer("yes")                                     # a short answer: no advisors
    _wait(s).answer("/done")
    assert "spend money" in _wait(s).pending["prompt"]         # the tier question
    s.answer("none")
    assert _wait(s).pending["kind"] == "confirm" and "Begin building" in s.pending["prompt"]
    s.answer("yes")
    _wait(s, 300)
    assert s.status == "done", s.snapshot()
    kinds = [e["kind"] for e in s.events]
    assert {"advisors", "draft", "spec", "estimate", "run", "stage", "release"} <= set(kinds) and kinds[-1] == "end"
    advisors = [e for e in s.events if e["kind"] == "advisors"]
    assert advisors[0]["convened"] is True and advisors[1]["convened"] is False   # "yes" skipped the council
    release = next(e for e in s.events if e["kind"] == "release")
    assert release["name"] == "WordCount" and release["location"]
    # the run is visible with its documents
    runs = service.runs()["runs"]
    assert runs and runs[0]["status"] == "done"
    run = service.run(runs[0]["run_id"])
    assert "REVIEW.md" in run["docs"] and run["cost"] > 0 and run["stage_index"] == 7
    assert run["economy"]["advisor_turns_skipped"] >= 1 and run["economy"]["advisor_turns"] >= 1
    assert "Review record" in service.run_doc(run["run_id"], "REVIEW.md")["text"]
    with pytest.raises(ServiceError):
        service.run_doc(run["run_id"], "../state.json")
    assert service.usage()["economy"]["advisor_turns_skipped"] >= 1
    assert "lessons" in service.learn()
    specs = service.specs()["specs"]
    assert specs and specs[0]["name"] == "WordCount"
    est = service.estimate(specs[0]["path"])
    assert est["expected"] > 0 and est["lines"]


def test_doctor_session_tells_its_whole_story(manager):
    s = manager.start_doctor(ping=False, mock=True)
    _wait(s)
    assert s.events[0]["kind"] == "start" and s.events[-1]["kind"] == "end"
    assert any("Triumvirate" in e.get("text", "") for e in s.events if e["kind"] == "say")


def test_overview_and_settings(service, manager):
    ov = service.overview()
    assert ov["roles"] and ov["weekly_total_limit"] > 0 and isinstance(ov["acknowledged"], bool) and ov["version"]
    assert {w["model"] for w in ov["weekly"]} >= {"claude-opus-5-5", "gemini-4-argon", "gpt-5.6-sol"}
    st = service.settings()
    assert st["roles"] and st["weekly_limits"] and st["path"].endswith("triumvirate.toml")
    with pytest.raises(ServiceError):
        service.run("../etc")
    specs = service.specs()
    assert isinstance(specs["benchmarks"], list) and specs["benchmarks"][0]["name"] == "WordCount"


def test_a_practice_window_can_only_practise(cfg, app):
    m = SessionManager(cfg, app, force_mock=True)
    assert m._mock(False) is True


def test_nothing_in_the_builder_listens_on_a_port():
    """4.0.0: the window talks to the builder in-process. A web server must not creep back in."""
    import triumvirate
    for f in Path(triumvirate.__file__).parent.rglob("*.py"):
        assert "http.server" not in f.read_text(encoding="utf-8"), f


def test_a_double_click_answers_one_question_only():
    s = Session("chat")
    ui = SessionUI(s)
    got = []
    threading.Thread(target=lambda: got.extend([ui.confirm("Go?"), ui.confirm("Spend money?")]), daemon=True).start()
    deadline = time.time() + 5
    while s.pending is None and time.time() < deadline:
        time.sleep(0.001)
    assert s.answer("yes") and not s.answer("yes")
    while (s.pending is None or "Spend" not in s.pending["prompt"]) and time.time() < deadline:
        time.sleep(0.001)
    assert got == [] and s.pending["prompt"].startswith("Spend")
    s.answer("no")


def test_event_sequence_numbers_stay_monotonic_after_truncation(monkeypatch):
    import triumvirate.sessions as sess

    monkeypatch.setattr(sess, "MAX_EVENTS", 20)
    s = Session("chat")
    for i in range(30):
        s.emit("say", {"text": str(i)})
    seqs = [e["seq"] for e in s.events]
    assert len(seqs) == 20 and seqs == sorted(seqs) and len(set(seqs)) == 20 and seqs[-1] == 30
    assert [e["seq"] for e in s.events_since(28)] == [29, 30]
    s.emit("say", {"text": "x"})
    assert s.events_since(30)[0]["seq"] == 31
