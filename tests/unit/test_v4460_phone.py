"""4.46.0: the line to the app on the iPhone. Real HTTP, on this computer only, against the made-up fleet."""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("claudia_desktop.core")

from claudia import fleet, inbox, phone  # noqa: E402
from claudia_desktop import demo, qr  # noqa: E402

KEY = "1b9d6bcd-bbfd-4b2d-9b5d-ab8dfbbd4bed"


class Phone:
    def __init__(self, link: phone.Link):
        self.link, self.token = link, ""

    def call(self, method: str, path: str, body=None, *, raw: bytes | None = None, headers: dict | None = None, token: str | None = None):
        host, port = self.link.server.server_address[:2]
        t = self.token if token is None else token
        r = urllib.request.Request(f"http://{host}:{port}{path}", method=method, data=raw if raw is not None else None if body is None else json.dumps(body).encode(),
                                   headers={**({"Authorization": f"Bearer {t}"} if t else {}), **(headers or {})})
        try:
            with urllib.request.urlopen(r, timeout=10) as x:
                self.headers = x.headers
                return x.status, json.loads(x.read() or b"{}")
        except urllib.error.HTTPError as x:
            self.headers = x.headers
            return x.code, json.loads(x.read() or b"{}")

    def get(self, path: str, **kw):
        return self.call("GET", path, **kw)

    def post(self, path: str, body, **kw):
        return self.call("POST", path, body, **kw)


class Ctx:
    def __init__(self):
        self.said: list[str] = []

    def say(self, text, key=None):
        self.said.append(text)


@pytest.fixture
def now():
    return [datetime.now(timezone.utc)]


@pytest.fixture
def home(tmp_path):
    return demo.build(tmp_path / "Fleet")


@pytest.fixture
def link(home, now):
    x = phone.Link(Ctx(), home, address=lambda: "127.0.0.1", inside=lambda ip: True, clock=lambda: now[0], port=0)
    yield x
    x.stop()


@pytest.fixture
def me(home, link):
    """A phone that is in."""
    code, _ = phone.new_code(home)
    link.look()
    p = Phone(link)
    p.token = p.post("/v1/pair", {"code": code, "device": "My iPhone"})[1]["token"]
    return p


# ---------------------------------------------------------------- on and off
def test_nothing_listens_until_it_is_switched_on(home, link):
    link.look()
    assert link.server is None and phone.state(home)["why"] == "off"
    assert phone.words(home, True) == ("muted", "Off. No phone can reach Claudia.")
    phone.switch(home, True)
    link.look()
    assert phone.state(home)["host"] == "127.0.0.1" and phone.state(home)["port"] > 0
    assert phone.words(home, True)[0] == "good" and phone.words(home, False)[0] == "bad"
    phone.switch(home, False)
    link.look()
    assert link.server is None and phone.state(home)["host"] == ""


def test_without_tailscale_she_says_so_and_opens_nothing(home):
    x = phone.Link(Ctx(), home, address=lambda: None, port=0)
    phone.switch(home, True)
    x.look()
    assert x.server is None and phone.words(home, True) == ("bad", "Tailscale is not running on this computer. The phone reaches this computer through it.")


def test_a_new_address_moves_the_line(home, now):
    where = ["127.0.0.1"]
    x = phone.Link(Ctx(), home, address=lambda: where[0], inside=lambda ip: True, port=0)
    phone.switch(home, True)
    x.look()
    where[0] = None
    x.look()
    assert x.server is None
    where[0] = "127.0.0.1"
    x.look()
    assert x.server is not None
    x.stop()


def test_a_port_in_use_is_told(home, link):
    phone.switch(home, True)
    link.look()
    other = phone.Link(Ctx(), home, address=lambda: "127.0.0.1", port=link.server.server_address[1])
    other.look()
    assert other.server is None and "cannot be opened" in other.why


def test_only_tailscale_addresses_are_let_in(home):
    x = phone.Link(Ctx(), home)
    assert x.inside("100.64.0.1") and x.inside("100.127.255.254")
    assert not any(x.inside(ip) for ip in ("192.168.1.5", "10.0.0.2", "127.0.0.1", "100.128.0.1", "8.8.8.8"))


def test_a_stranger_gets_no_answer_at_all(home):
    x = phone.Link(Ctx(), home, address=lambda: "127.0.0.1", port=0)          # this computer is not in the Tailscale range
    phone.switch(home, True)
    x.look()
    with pytest.raises((urllib.error.URLError, ConnectionError)):
        Phone(x).get("/v1/hello")
    x.stop()


# ---------------------------------------------------------------- connecting
def test_a_code_works_once_and_nothing_secret_is_written_down(home, link):
    code, _until = phone.new_code(home)
    link.look()
    p = Phone(link)
    assert p.get("/v1/hello") == (200, {"app": "Claudia", "api": 1, "pairing": True})
    status, got = p.post("/v1/pair", {"code": code.lower().replace("-", " "), "device": "  My\niPhone\x00  "})
    assert status == 200 and len(got["token"]) >= 40 and got["version"]
    assert [x["name"] for x in phone.state(home)["phones"]] == ["My iPhone"]
    kept = "".join(f.read_text(encoding="utf-8", errors="replace") for f in (home / phone.WANTED, home / "logs" / phone.STATE))
    assert got["token"] not in kept and code not in kept and code.replace("-", "") not in kept
    assert p.post("/v1/pair", {"code": code, "device": "second"})[0] == 409
    assert p.get("/v1/hello")[1]["pairing"] is False
    assert "is now connected to me" in link.ctx.said[-1]


def test_an_old_code_and_five_wrong_ones(home, link, now):
    code, _ = phone.new_code(home, now[0])
    link.look()
    p = Phone(link)
    wrong = [p.post("/v1/pair", {"code": "2222-2222"}) for _ in range(5)]
    assert [w[0] for w in wrong] == [401] * 5 and "Ask Claudia's window" in wrong[-1][1]["error"]
    assert p.post("/v1/pair", {"code": code})[0] == 409, "after five wrong tries even the right one is void"
    code, _ = phone.new_code(home, now[0])
    now[0] += timedelta(minutes=5, seconds=1)
    assert p.post("/v1/pair", {"code": code})[0] == 409


def test_closing_the_sheet_takes_the_code_away(home, link):
    code, _ = phone.new_code(home)
    link.look()
    phone.no_code(home)
    assert Phone(link).post("/v1/pair", {"code": code})[0] == 409 and phone.wanted(home)["on"] is True


def test_who_is_not_in_sees_nothing(home, me):
    for method, path in (("GET", "/v1/snapshot"), ("GET", "/v1/messages"), ("GET", "/v1/agents/Key"), ("GET", "/v1/stop"), ("GET", "/v1/replies/x"),
                         ("POST", "/v1/ask"), ("POST", "/v1/do"), ("POST", "/v1/stop"), ("DELETE", "/v1/pair")):
        status, got = me.call(method, path, {} if method == "POST" else None, token="no-such-token")
        assert status == 401 and set(got) == {"error"}, path


def test_twenty_wrong_tokens_in_a_minute_close_the_door_for_a_while(me):
    codes = [me.get("/v1/snapshot", token="wrong")[0] for _ in range(21)]
    assert codes[:20] == [401] * 20 and codes[20] == 429


def test_a_removed_phone_is_out_at_once_and_stays_out(home, link, me):
    pid = phone.state(home)["phones"][0]["id"]
    phone.remove(home, pid)
    assert phone.state(home)["phones"] == []
    assert me.get("/v1/snapshot")[0] == 401, "before Claudia has even looked again"
    link.look()
    assert link.phones == [] and phone.Link(Ctx(), home).phones == []


def test_a_phone_takes_itself_off(home, me):
    assert me.call("DELETE", "/v1/pair") == (200, {"ok": True})
    assert me.get("/v1/snapshot")[0] == 401 and phone.state(home)["phones"] == []


def test_a_restarted_claudia_still_knows_the_phone(home, link, me):
    link.stop()
    again = phone.Link(Ctx(), home, address=lambda: "127.0.0.1", inside=lambda ip: True, port=0)
    again.look()
    p = Phone(again)
    p.token = me.token
    assert p.get("/v1/snapshot")[0] == 200
    again.stop()


# ---------------------------------------------------------------- looking
def test_the_snapshot_is_what_the_window_shows(home, me):
    status, got = me.get("/v1/snapshot")
    assert status == 200 and got["api"] == 1 and fleet.parse_ts(got["at"])
    agents = {a["name"]: a for a in got["agents"]}
    assert {"Zapp", "Meowth", "Key", "NineS"} <= set(agents)
    for a in agents.values():
        assert set(a) >= {"name", "version", "state", "tone", "headline", "heartbeat", "alerts", "can_restart", "can_stop", "stopped", "restart"}
        assert a["tone"] in ("good", "warn", "bad", "busy", "muted")
        assert (a["can_stop"], a["can_restart"]) == ((True, False) if a["name"] in ("Zapp", "Meowth") else (False, a["name"] != "Kelevra"))
    assert agents["Kelevra"]["state"].startswith("on ") and agents["Kelevra"]["heartbeat"] == ""
    assert got["needs"] and {n["kind"] for n in got["needs"]} <= {"agent", "proposal", "claudia", "file"}
    p = next(p for p in got["proposals"] if p["status"] == "awaiting_approval")
    assert p["actions"] == ["approve", "reject"] and {c["key"] for c in p["choices"]} >= {"approve", "reject"} and all(c["label"] for c in p["choices"])
    assert not {"topup", "edit", "mode", "package"} & {c["key"] for p in got["proposals"] for c in p["choices"]}, "money and settings stay in the window"
    assert set(got["spending"]) == {"month_usd", "month_cap", "builds_week_usd", "builds_week_cap", "days"}


def test_nothing_changed_costs_nothing(me):
    assert me.get("/v1/snapshot")[0] == 200
    tag = me.headers["ETag"]
    assert me.get("/v1/snapshot", headers={"If-None-Match": tag}) == (304, {})
    assert me.get("/v1/snapshot", headers={"If-None-Match": '"old"'})[0] == 200


def test_one_agent(me):
    status, got = me.get("/v1/agents/NineS")
    assert status == 200 and got["name"] == "NineS" and all(len(f) == 2 for f in got["facts"])
    assert {s["kind"] for s in got["week"]["spans"]} <= {"up", "down", "off", "unknown"} and got["week"]["words"]
    assert all(set(c) == {"when", "version", "title"} for c in got["changes"])
    assert me.get("/v1/agents/Nobody")[0] == 404 and me.get("/v1/agents/..%2F..%2F.env")[0] == 404


def test_the_conversation(home, me):
    inbox.record(home, "owner", "Hello")
    inbox.record(home, "claudia", "Hello to you")
    rows = me.get("/v1/messages?limit=2")[1]["messages"]
    assert [(r["who"], r["text"]) for r in rows] == [("owner", "Hello"), ("claudia", "Hello to you")] and len({r["key"] for r in rows}) == 2
    assert me.get("/v1/messages?limit=lots")[0] == 200


# ---------------------------------------------------------------- doing
def texts(home):
    return [json.loads(p.read_text(encoding="utf-8")) for p in inbox.pending(home)]


def test_a_question_goes_through_the_inbox_once(home, me):
    a = me.post("/v1/ask", {"text": " How is Key doing? ", "key": KEY})
    assert a[0] == 202 and me.post("/v1/ask", {"text": "How is Key doing?", "key": KEY}) == a
    (got,) = texts(home)
    assert got["text"] == "How is Key doing?" and got["source"] == "phone" and got["id"] == a[1]["id"]
    assert me.get(f"/v1/replies/{a[1]['id']}") == (200, {"state": "waiting"})
    box = inbox.inbox_dir(home)
    (box / "done").mkdir(exist_ok=True)
    (box / f"{a[1]['id']}.json").rename(box / "done" / f"{a[1]['id']}.json")
    (box / "done" / f"{a[1]['id']}.json").write_text(json.dumps({"ok": True, "reply": "Fine."}), encoding="utf-8")
    assert me.get(f"/v1/replies/{a[1]['id']}") == (200, {"state": "answered", "ok": True, "text": "Fine."})
    assert me.post("/v1/ask", {"text": "How is Key doing?", "key": KEY}) == a and texts(home) == [], "answered is still the same request"


def test_no_commands_no_empty_texts_no_missing_key(home, me):
    for body in ({"text": "!set Zapp max 5", "key": KEY}, {"text": " ", "key": KEY}, {"text": "hi"}, {"text": "hi", "key": "../../x"}, {"text": "x" * 5000, "key": KEY}):
        assert me.post("/v1/ask", body)[0] == 400, body
    assert texts(home) == []


def test_a_decision_is_the_windows_command_and_a_lost_answer_does_no_harm(home, me):
    p = next(p for p in me.get("/v1/snapshot")[1]["proposals"] if "approve" in p["actions"])
    a = me.post("/v1/do", {"action": "approve", "target": p["id"], "key": KEY})
    assert a[0] == 202 and [t["text"] for t in texts(home)] == [f"!approve {p['id']}"]
    from claudia.proposals import ProposalStore
    store = ProposalStore(home / "proposals" / "queue")
    mine = store.load(p["id"])
    mine.set_status("rejected")
    store.save(mine)
    assert me.post("/v1/do", {"action": "approve", "target": p["id"], "key": KEY}) == a, "the same tap again, although it is no longer offered"
    got = me.post("/v1/do", {"action": "approve", "target": p["id"], "key": "another-key"})
    assert got[0] == 409 and "not possible any more" in got[1]["error"]
    assert len(texts(home)) == 1


@pytest.mark.parametrize("body, code", [
    ({"action": "restart", "target": "Zapp"}, 409), ({"action": "restart", "target": "meowth"}, 409), ({"action": "restart", "target": "Kelevra"}, 409),
    ({"action": "restart", "target": "Nobody"}, 404), ({"action": "topup", "target": "P20261223-7e11a4"}, 400), ({"action": "set", "target": "Key"}, 400),
    ({"action": "approve", "target": "P0"}, 404), ({"action": "deploy", "target": "P20261224-31c7d0"}, 409), ({}, 400)])
def test_what_a_phone_may_not_do(home, me, body, code):
    status, got = me.post("/v1/do", {**body, "key": KEY})
    assert status == code and got["error"] and texts(home) == []


def test_a_finished_version_of_zapp_is_switched_on_at_the_pc_only():
    class S:
        job_cap = 5.0
    p = {"id": "P1", "target_agent": "Zapp", "status": "built", "version_folder": "x", "change": "c", "tier": 2}
    got = phone._proposal(p, S)
    assert "deploy" not in got["actions"] and "deploy" not in [c["key"] for c in got["choices"]] and "in Claudia's window on the PC" in got["note"]
    assert "deploy" in phone._proposal({**p, "target_agent": "Key"}, S)["actions"]


def test_pause_go_on_and_restart(home, me):
    for i, (body, want) in enumerate([({"action": "pause"}, "!freeze"), ({"action": "resume"}, "!unfreeze"), ({"action": "resume", "target": "Claudia"}, "!unfreeze"),
                                      ({"action": "restart", "target": "nines"}, "!restart NineS"), ({"action": "restart", "target": "Claudia"}, "!restart Claudia")]):
        assert me.post("/v1/do", {**body, "key": f"key-number-{i}"})[0] == 202
        assert want in [t["text"] for t in texts(home)]


def test_the_emergency_stop_waits_for_nobody(home, link, me, now):
    status, got = me.post("/v1/stop", {"agents": ["Zapp", "Meowth"]})
    assert status == 200 and all(r["ok"] for r in got["results"]) and texts(home) == []
    root = home.parent
    assert (root / "Meowth" / "HALT").is_file() and (root / "Zapp" / "data" / "control" / "stop.request").is_file()
    assert "Emergency stop from the iPhone" in link.ctx.said[-1]
    now[0] = datetime.now(timezone.utc)
    stops = {s["agent"]: s for s in me.get("/v1/stop")[1]["stops"]}
    assert set(stops) == {"Zapp", "Meowth"} and all(s["state"] in ("stopping", "stopped", "ignored", "unknown", "again") and s["title"] and s["words"] for s in stops.values())
    m = next(a for a in me.get("/v1/snapshot")[1]["agents"] if a["name"] == "Meowth")
    assert m["stopped"] is True and m["can_stop"] is True


def test_the_stop_works_even_when_the_page_cannot_be_drawn(home, link, me, monkeypatch):
    monkeypatch.setattr(link, "snapshot", lambda fresh=False: 1 / 0)
    assert me.post("/v1/stop", {"agents": ["meowth"]})[1]["results"][0]["ok"] is True and (home.parent / "Meowth" / "HALT").is_file()


@pytest.mark.parametrize("names", [[], ["Key"], ["Zapp", "Key"], "Zapp", None])
def test_only_the_two_traders_can_be_stopped(home, me, names):
    assert me.post("/v1/stop", {"agents": names})[0] == 400
    assert not (home.parent / "Zapp" / "data" / "control" / "stop.request").exists()


# ---------------------------------------------------------------- what goes wrong
def test_nonsense_gets_a_plain_answer(me):
    assert me.call("POST", "/v1/ask", raw=b"not json")[0] == 400
    assert me.call("POST", "/v1/ask", raw=b"[1]")[0] == 400
    assert me.call("POST", "/v1/ask", raw=b"{" + b" " * 20000 + b"}")[0] == 413
    for path in ("/", "/v1", "/v2/snapshot", "/v1/nothing", "/v1/a/b/c", "/v1/replies/..%2F..%2Fx"):
        assert me.get(path)[0] in (404, 200) and "error" in me.get(path)[1] or "replies" in path
    assert me.get("/v1/replies/..%2F..%2F.env") == (200, {"state": "waiting"}), "an id is never a path"


def test_an_error_inside_never_shows_its_insides(link, me, monkeypatch):
    monkeypatch.setattr(phone, "view", lambda s: (_ for _ in ()).throw(RuntimeError("secret path C:/x")))
    assert me.get("/v1/snapshot") == (500, {"error": "Something went wrong on Claudia's side. Her log says what."})


def test_damaged_files_mean_off_and_nobody(home):
    for text in ("", "{", "[]", '{"on": 1, "phones": [1, {"id": 5}, null], "pair": 7, "gone": null}'):
        (home / phone.WANTED).write_text(text, encoding="utf-8")
        (home / "logs" / phone.STATE).write_text(text, encoding="utf-8")
        assert phone.state(home)["phones"] == []
        x = phone.Link(Ctx(), home, address=lambda: "127.0.0.1", port=0)
        x.look()
        assert x.phones == [] and x._pairing() == ""
        x.stop()


def test_the_loop_survives_a_bad_moment_and_ends(home):
    n = []

    def address():
        n.append(1)
        if len(n) == 1:
            raise RuntimeError("no network yet")
        return "127.0.0.1"
    phone.switch(home, True)
    import threading
    stop = threading.Event()
    x = phone.Link(Ctx(), home, address=address, port=0)
    old, phone.LOOK_S = phone.LOOK_S, 0.02
    try:
        t = x.run(stop)
        end = time.monotonic() + 5
        while x.server is None and time.monotonic() < end:
            time.sleep(0.01)
        assert x.server is not None
        stop.set()
        t.join(3)
        assert x.server is None and phone.state(home)["why"] == "closed"
    finally:
        phone.LOOK_S = old


# ---------------------------------------------------------------- the QR code
def test_the_qr_code_is_the_one_everybody_else_draws():
    """Compared once with two other QR programs and read back with a third; these fingerprints keep it that way."""
    import hashlib
    got = {}
    for text in ("HELLO", phone.link_text("100.101.102.103", 8486, "K7QM-4XRT", "MY-PC"), "x" * 200):
        m = qr.matrix(text)
        assert len(m) == len(m[0]) and (len(m) - 17) % 4 == 0
        got[len(text)] = (len(m), hashlib.sha256("".join("#" if d else "." for r in m for d in r).encode()).hexdigest()[:16])
    assert got == FIXED
    with pytest.raises(ValueError):
        qr.matrix("x" * 400)


FIXED = {5: (21, "e53e2c0ed45347c2"), 71: (37, "4748c4e3ec5bff59"), 200: (57, "cdf97e33b3526945")}
