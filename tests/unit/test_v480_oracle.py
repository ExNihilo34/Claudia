"""4.8.0: Oracle, the owner's own AI server, may write Claudia's words. Free, never swapped for a paid model."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from types import SimpleNamespace

import pytest

from claudia import answers, doctor, inbox, llm, meeting
from claudia.config import ConfigError
from claudia.ledger import CapReached, UsageLedger
from claudia.oracle import CHARS_PER_TOKEN, OracleAdapter, OracleError, address_problem, fit

KEY = "test-only-not-a-key"


class Server:
    """A stand-in for Oracle on this computer. `script` holds what to answer, in order; the last one repeats."""

    def __init__(self, *script):
        self.script, self.seen = list(script), []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.seen.append((self.path, self.headers.get("Authorization"), body))
                code, out = outer.script.pop(0) if len(outer.script) > 1 else outer.script[0]
                data = out if isinstance(out, bytes) else json.dumps(out).encode()
                self.send_response(code)
                if 300 <= code < 400:
                    self.send_header("Location", outer.url + "/elsewhere")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):  # noqa: N802
                outer.seen.append((self.path, self.headers.get("Authorization"), None))
                self.send_response(200)
                self.end_headers()

            def log_message(self, *_a):
                pass
        self.http = HTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.http.server_port}/v1"
        threading.Thread(target=self.http.serve_forever, args=(0.02,), daemon=True).start()

    def adapter(self, **kw):
        return OracleAdapter(self.url, **{"api_key": KEY, "timeout": 5, "retry_wait": 0, "blocked": False, **kw})


def said(text, **kw):
    return 200, {"choices": [{"message": {"content": text}}], "model": "models/gemma-test.gguf", "usage": {"prompt_tokens": 12, "completion_tokens": 3}, **kw}


@pytest.fixture
def serve():
    made = []

    def make(*script):
        made.append(Server(*script))
        return made[-1]
    yield make
    for s in made:
        s.http.shutdown()
        s.http.server_close()


def test_it_asks_in_oracles_own_words_and_never_names_a_model(serve):
    s = serve(said("<think>hmm</think> All is well."))
    a = s.adapter()
    assert a.complete("be brief", "how are you", 50) == ("All is well.", 12, 3)
    path, auth, body = s.seen[0]
    assert path == "/v1/chat/completions" and auth == f"Bearer {KEY}" and "model" not in body and body["max_tokens"] == 50
    assert [m["role"] for m in body["messages"]] == ["system", "user"]
    assert a.model == "oracle/gemma-test" and KEY not in repr(a)


def test_a_busy_oracle_is_asked_once_more(serve):
    s = serve((503, {}), said("ok"))
    assert s.adapter().complete("", "x", 5)[0] == "ok" and len(s.seen) == 2


@pytest.mark.parametrize("reply, words", [
    ((401, {}), "refused Claudia's key"), ((404, {}), "not Oracle"), ((503, {}), "busy or restarting"), ((400, {}), "HTTP 400"),
    ((200, b"<html>"), "not Oracle"), ((200, b"\xff\xfe"), "not Oracle"), ((200, {"choices": []}), "no words"), ((200, {"choices": [{"message": None}]}), "no words"),
    ((200, {"choices": [{"message": {"content": "<think>only thoughts"}}]}), "no words"), ((302, {}), "somewhere else")])
def test_every_failure_says_what_to_do(serve, reply, words):
    s = serve(reply)
    with pytest.raises(OracleError, match=words) as e:
        s.adapter().complete("", "x", 5)
    assert KEY not in str(e.value)
    assert all(p != "/v1/elsewhere" for p, _, _ in s.seen)              # the key never follows a redirect


def test_nobody_home(serve):
    s = serve(said("x"))
    s.http.shutdown()
    s.http.server_close()
    with pytest.raises(OracleError, match="off or asleep"):
        s.adapter().complete("", "x", 5)
    s.http = HTTPServer(("127.0.0.1", 0), BaseHTTPRequestHandler)       # something for the fixture to close
    threading.Thread(target=s.http.serve_forever, args=(0.02,), daemon=True).start()


@pytest.mark.parametrize("url, fine", [
    ("https://mac.tail.ts.net/v1", True), ("http://127.0.0.1:8484/v1", True), ("http://192.168.1.20:8484/v1", True), ("http://100.101.1.2/v1", True),
    ("http://mac.tail.ts.net/v1", True), ("http://mymac:8484/v1", True), ("http://example.com/v1", False), ("http://8.8.8.8/v1", False), ("ftp://x/v1", False),
    ("https://me:secret@host/v1", False), ("mac", False), ("https://x/v1?key=1", False), ("http://[bad", False), ("http://host:99999", False)])
def test_the_key_is_not_sent_unencrypted_over_the_internet(url, fine):
    assert (address_problem(url) == "") is fine
    if not fine:
        with pytest.raises(OracleError):
            OracleAdapter(url, api_key=KEY, blocked=False).complete("", "x", 5)


def test_a_long_question_is_cut_in_the_middle_and_says_so():
    text = "A" * 40000 + "Z" * 40000
    out = fit(text, 5000)
    assert len(out) <= 5000 * CHARS_PER_TOKEN and out[0] == "A" and out[-1] == "Z" and "shortened to fit" in out
    assert fit("short", 5000) == "short"


def test_free_calls_cost_nothing_and_the_monthly_limit_does_not_stop_them(serve, tmp_path):
    usage = tmp_path / "usage.jsonl"
    paid = UsageLedger(usage, SimpleNamespace(complete=lambda *_: ("x", 1, 1)), monthly_cap=1.0)
    paid._record({"ts": paid._now().isoformat(), "cost": 1.0})
    with pytest.raises(CapReached):
        paid.call("q", "s", 10)
    s = serve(said("free words"))
    free = UsageLedger(usage, s.adapter(), monthly_cap=1.0)
    assert free.call("q", "s", 10) == "free words"
    assert free.take_cost() == 0.0 and free.take_free() is True and free.take_free() is False
    row = free.entries()[-1]
    assert row["cost"] == 0 and row["model"] == "oracle/gemma-test" and row["input_tokens"] == 12
    room = meeting.room_ledger(free)
    assert room.free and room.call("q", "s", 10) == "free words" and room.cost(*room.adapter.last) == 0


def test_claude_stays_unless_oracle_is_chosen_and_there_is_never_a_paid_fallback(monkeypatch):
    monkeypatch.delenv("CLAUDIA_WRITER", raising=False)
    assert isinstance(llm.writer("m"), llm.LLMAdapter)
    monkeypatch.setenv("CLAUDIA_WRITER", "Oracle")
    monkeypatch.setenv("ORACLE_URL", "http://127.0.0.1:9/v1")
    monkeypatch.setenv("ORACLE_API_KEY", KEY)
    a = llm.writer("m")
    assert isinstance(a, OracleAdapter)
    a._blocked, a.retry_wait = False, 0
    monkeypatch.setattr(llm.LLMAdapter, "complete", lambda *_a, **_k: pytest.fail("a paid model was asked"))
    ctx = SimpleNamespace(ledger=SimpleNamespace(call=lambda p, s, n, **_: a.complete(s, p, n)))
    monkeypatch.setattr(answers, "gather_context", lambda *_: ("data", "Source: none"))
    assert "did not ask a paid model" in answers.answer("how is it going", ctx)
    monkeypatch.setenv("CLAUDIA_WRITER", "gpt")
    with pytest.raises(ConfigError):
        llm.writer("m")
    assert any("CLAUDIA_WRITER" in p for p in doctor._check_env())


def test_the_check_up_asks_for_oracles_key_and_not_for_anthropics(monkeypatch):
    for k in ("ANTHROPIC_API_KEY", "ORACLE_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("CLAUDIA_WRITER", "oracle")
    monkeypatch.setenv("ORACLE_URL", "http://example.com/v1")
    text = "\n".join(doctor._check_env())
    assert "ORACLE_API_KEY is missing" in text and "not encrypted" in text and "Missing in .env: ANTHROPIC_API_KEY" not in text


def test_a_rehearsal_asks_nobody(serve):
    s = serve(said("x"))
    assert s.adapter(blocked=True).complete("", "x", 5)[0] == llm.DRY_RUN_REPLY and not s.seen


def test_the_record_says_who_wrote_it(tmp_path):
    inbox.record(tmp_path, "claudia", "hello", by="oracle")
    assert inbox.said(tmp_path, 5)[-1]["by"] == "oracle"
