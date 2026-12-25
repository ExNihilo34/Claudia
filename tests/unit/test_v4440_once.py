"""4.44.0: a request from the window runs once or not at all, and an unreadable record of the month stops paid calls."""
from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

import pytest

from claudia import files, inbox
from claudia.ledger import CapReached, UsageLedger

NOW = datetime(2026, 12, 24, 20, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def _owner(monkeypatch):
    monkeypatch.setenv("OWNER_DISCORD_ID", "1")
    monkeypatch.setattr(files, "WAIT_S", 0.0)


def _run(home, seen, reply="done"):
    return inbox.process(None, home, now=NOW, run_command=lambda text, owner, ctx: seen.append(text) or reply)


def test_a_file_that_cannot_be_deleted_is_not_run_again(tmp_path, monkeypatch):
    seen: list = []
    rid = inbox.submit(tmp_path, "!topup P1 20", now=NOW)
    real = Path.unlink
    monkeypatch.setattr(Path, "unlink", lambda self, missing_ok=False: (_ for _ in ()).throw(PermissionError("open elsewhere")) if self.name == f"{rid}.json" else real(self, missing_ok))
    for _ in range(3):
        _run(tmp_path, seen)
    assert seen == ["!topup P1 20"] and inbox.read_reply(tmp_path, rid)["reply"] == "done"


def test_a_locked_request_waits_and_is_not_thrown_away(tmp_path, monkeypatch):
    seen: list = []
    rid = inbox.submit(tmp_path, "!status", now=NOW)
    with monkeypatch.context() as m:
        m.setattr(files, "swap", lambda a, b: (_ for _ in ()).throw(PermissionError("locked")))
        assert _run(tmp_path, seen) == [] and inbox.pending(tmp_path)
    _run(tmp_path, seen)
    assert seen == ["!status"] and inbox.read_reply(tmp_path, rid)


def test_what_she_has_begun_cannot_be_taken_back(tmp_path):
    begun, go_on, took = threading.Event(), threading.Event(), []
    rid = inbox.submit(tmp_path, "!deploy P1", now=NOW)

    def slow(text, owner, ctx):
        begun.set()
        go_on.wait(5)
        return "switched on"
    t = threading.Thread(target=lambda: inbox.process(None, tmp_path, now=NOW, run_command=slow))
    t.start()
    assert begun.wait(5)
    took.append(inbox.cancel(tmp_path, rid))
    waiting = (inbox.inbox_dir(tmp_path) / f"{rid}.json").exists()       # what the window and Fleet Apps look at
    go_on.set()
    t.join(5)
    assert took == [False] and not waiting and inbox.read_reply(tmp_path, rid)["reply"] == "switched on"


def test_one_taken_back_in_time_never_runs(tmp_path):
    seen: list = []
    rid = inbox.submit(tmp_path, "!deploy P1", now=NOW)
    assert inbox.cancel(tmp_path, rid)
    assert _run(tmp_path, seen) == [] and seen == []


def test_after_a_restart_it_is_said_and_not_run_again(tmp_path):
    rid, other = inbox.submit(tmp_path, "!deploy P1", now=NOW), inbox.submit(tmp_path, "!status", now=NOW)
    folder = inbox.inbox_dir(tmp_path)
    (folder / inbox.WORKING_DIR).mkdir()
    for x in (rid, other):
        (folder / f"{x}.json").rename(folder / inbox.WORKING_DIR / f"{x}.json")
    (folder / inbox.DONE_DIR).mkdir()
    (folder / inbox.DONE_DIR / f"{other}.json").write_text(json.dumps({"id": other, "reply": "fine", "ok": True}))
    seen: list = []
    got = inbox.settle(tmp_path, NOW)
    _run(tmp_path, seen)
    assert [r["id"] for r in got] == [rid] and seen == []
    reply = inbox.read_reply(tmp_path, rid)
    assert not reply["ok"] and "Look first" in reply["reply"] and inbox.read_reply(tmp_path, other)["reply"] == "fine"
    assert not list((folder / inbox.WORKING_DIR).glob("*")) and inbox.settle(tmp_path, NOW) == []


class Model:
    calls = 0

    def complete(self, system, prompt, max_tokens):
        self.calls += 1
        return "hello", 1000, 1000


def _ledger(tmp_path, **more):
    return UsageLedger(tmp_path / "usage.jsonl", Model(), monthly_cap=1.0, clock=lambda: NOW, **more)


def test_an_unreadable_record_is_not_zero_dollars(tmp_path, monkeypatch):
    book = _ledger(tmp_path)
    book.call("a", "b", 100)
    with monkeypatch.context() as m:
        m.setattr(files, "read", lambda *a, **k: (_ for _ in ()).throw(PermissionError("locked")))
        with pytest.raises(CapReached, match="cannot read"):
            book.call("a", "b", 100)
        assert book.adapter.calls == 1 and book.cap_reached() and book.remaining() == 0
    book.call("a", "b", 100)                                             # readable again: she goes on by herself
    assert book.adapter.calls == 2 and not book.cap_reached()


def test_your_own_server_is_still_asked(tmp_path, monkeypatch):
    book = _ledger(tmp_path)
    book.adapter.free = True
    book.call("a", "b", 100)
    monkeypatch.setattr(files, "read", lambda *a, **k: (_ for _ in ()).throw(PermissionError("locked")))
    assert book.call("a", "b", 100) == "hello"


def test_a_call_that_could_not_be_written_down_still_counts_and_is_written_later(tmp_path):
    class Guard:
        broken = True

        def append(self, path, text):
            if self.broken:
                raise PermissionError("locked")
            with open(path, "a", encoding="utf-8") as fh:
                fh.write(text)
    guard = Guard()
    book = _ledger(tmp_path, guard=guard)
    book.call("a", "b", 100)
    book.call("a", "b", 100)
    assert book.spent_this_month() == pytest.approx(0.012)
    guard.broken = False
    book.call("a", "b", 100)
    assert book.spent_this_month() == pytest.approx(0.018) and len((tmp_path / "usage.jsonl").read_text().splitlines()) == 3
