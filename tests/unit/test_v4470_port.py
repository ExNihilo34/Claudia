"""4.47.0: the port of the line to the iPhone: never one that another program uses, and through the Windows firewall."""

from __future__ import annotations

import os
import random
import contextlib
import socket
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("claudia_desktop.core")

from claudia import phone  # noqa: E402
from claudia_desktop import demo  # noqa: E402


class Ctx:
    def say(self, *a, **k):
        pass


@pytest.fixture
def home(tmp_path):
    h = demo.build(tmp_path / "Fleet")
    phone.switch(h, True)
    return h


def oracle(address: str = "0.0.0.0", port: int = 0) -> socket.socket:
    """Another program that listens, as the owner's Oracle does on every address."""
    s = socket.socket()
    if os.name != "nt":                                   # as servers do there; without it the system keeps the port for a minute after the end
        s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    s.bind((address, port))
    s.listen(8)
    threading.Thread(target=lambda: [None for _ in iter(lambda: _take(s), None)], daemon=True).start()
    return s


def quiet_port() -> int:
    """A free port that the system never hands out by itself: tests that run at the same time cannot take it in between."""
    for p in random.Random(os.getpid() * 7919 + time.monotonic_ns()).sample(range(20000, 30000), 50):
        if not phone.taken("127.0.0.1", p):
            return p
    raise AssertionError("no free port")


def _take(s):
    try:
        s.accept()[0].close()
        return True
    except OSError:
        return None


def link(home, port):
    return phone.Link(Ctx(), home, address=lambda: "127.0.0.1", inside=lambda ip: True, port=port)


def test_the_port_is_none_the_fleet_uses():
    assert phone.PORT == 8496 and phone.PORTS > 1


def test_a_port_that_answers_is_left_alone_and_the_next_one_is_taken(home):
    other = oracle()
    port = other.getsockname()[1]
    x = link(home, port)
    x.look()
    try:
        assert x.server and x.server.server_address[1] != port and phone.state(home)["port"] == x.server.server_address[1]
    finally:
        x.stop()
        other.close()


def test_the_port_that_a_phone_knows_is_not_changed_but_told(home):
    x = link(home, quiet_port())
    x.look()
    port = x.last
    x.phones.append({"id": "a1", "name": "My iPhone", "hash": "x"})
    x.stop()
    other = oracle(port=port)
    again = link(home, 0)
    again.port = 8496
    again.look()
    assert again.server is None and f"Another program on this computer uses port {port}." in again.why and "Close that program" in again.why
    assert phone.words(home, True) == ("bad", again.why)
    with contextlib.suppress(OSError):                    # Windows says "not connected"; closing is enough there
        other.shutdown(socket.SHUT_RDWR)                  # wakes the thread that waits in accept, or the port stays open
    other.close()
    end = time.monotonic() + 5
    while again.server is None and time.monotonic() < end:
        again.look()
        time.sleep(0.02)
    assert again.server and again.last == port, f"back on the same port as soon as it is free, but: {again.why}"
    again.stop()


def test_without_a_phone_the_old_port_is_only_a_wish(home):
    x = link(home, quiet_port())
    x.look()
    port = x.last
    x.stop()
    other = oracle(port=port)
    again = link(home, 0)
    again.port = port
    again.look()
    assert again.server and again.last != port
    again.stop()
    other.close()


def test_a_port_the_owner_wrote_down_is_the_only_one_tried(home):
    import json
    other = oracle()
    port = other.getsockname()[1]
    (home / phone.WANTED).write_text(json.dumps({"on": True, "port": port}), encoding="utf-8")
    x = link(home, 8496)
    x.look()
    assert x.server is None and str(port) in x.why
    other.close()


def test_the_firewall_rule_is_as_narrow_as_it_can_be():
    c = phone.firewall_command(8496)
    assert "localport=8496 " in c and "remoteip=100.64.0.0/10" in c and "protocol=TCP" in c and "dir=in" in c
    assert c.count("add rule") == 1 and c.index("delete rule") < c.index("add rule") and 'name="Claudia iPhone"' in c and "program=" not in c
    with pytest.raises(ValueError):
        phone.firewall_command("8496 & del x")


def test_the_rule_is_looked_up_by_name_and_port(monkeypatch):
    import subprocess
    out = {"code": 0, "text": "LocalPort:   8496\n"}
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: subprocess.CompletedProcess(a, out["code"], out["text"], ""))
    assert phone.rule_there(8496) and not phone.rule_there(849)
    out["code"] = 1
    assert not phone.rule_there(8496)
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: (_ for _ in ()).throw(OSError()))
    assert not phone.rule_there(8496)


def test_somebody_at_the_door_is_written_down(home):
    now = [datetime.now(timezone.utc)]
    x = phone.Link(Ctx(), home, address=lambda: "127.0.0.1", inside=lambda ip: True, clock=lambda: now[0], port=0)
    x.look()
    x.knocked("127.0.0.1")
    assert phone.state(home)["knock"] == "", "this computer itself proves nothing about the firewall"
    x.knocked("100.70.1.2")
    first = phone.state(home)["knock"]
    now[0] += timedelta(seconds=2)
    x.knocked("100.70.1.2")
    assert first and phone.state(home)["knock"] == first, "not written for every call"
    now[0] += timedelta(seconds=6)
    x.knocked("100.70.1.2")
    assert phone.state(home)["knock"] > first
    x.stop()
