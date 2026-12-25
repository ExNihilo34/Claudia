"""4.16.0: Claudia works while Discord is away, and says what she had to say when it is back."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import aiohttp
import discord
import pytest

from claudia import link
from claudia.discord_io import CardIndex, DiscordMessenger, OutItem, Outbox


class Client:
    def __init__(self, *troubles, connect=None):
        self.troubles, self.connect_error, self.logins, self.connected = list(troubles), connect, 0, False
        self.http = SimpleNamespace(close=self._close, connector="used")
        self.closed = 0

    async def _close(self):
        self.closed += 1

    async def login(self, _token):
        self.logins += 1
        if self.troubles:
            raise self.troubles.pop(0)

    async def connect(self, reconnect):
        assert reconnect
        if self.connect_error:
            raise self.connect_error
        self.connected = True


def _state(home):
    return json.loads((home / "logs" / link.FILE).read_text())


def test_no_internet_at_start_is_waited_out(tmp_path):
    waits, line = [], link.Line(tmp_path)

    async def sleep(s):
        waits.append(s)
        assert _state(tmp_path)["why"] == link.NO_NET and link.read(tmp_path) == link.NO_NET
    c = Client(aiohttp.ClientError(), OSError("no route"), asyncio.TimeoutError(), OSError(), OSError(), OSError())
    assert asyncio.run(link.stay(c, "t", line, sleep=sleep)) == ""
    assert c.connected and c.logins == 7 and c.closed == 6 and waits == [15, 30, 60, 120, 240, 300]
    assert c.http.connector is discord.utils.MISSING
    line.set()
    assert link.read(tmp_path) == ""


@pytest.mark.parametrize("client, why", [(Client(discord.LoginFailure("bad")), link.REFUSED),
                                         (Client(connect=discord.PrivilegedIntentsRequired(None)), link.INTENTS)])
def test_what_waiting_cannot_cure_is_said_once_in_plain_words(tmp_path, client, why):
    assert asyncio.run(link.stay(client, "t", link.Line(tmp_path))) == why
    assert client.logins == 1 and link.read(tmp_path) == why


def test_a_short_drop_is_no_news(tmp_path):
    now = [datetime(2026, 12, 20, tzinfo=timezone.utc)]
    line = link.Line(tmp_path, clock=lambda: now[0])
    line.set()
    line.dropped()
    now[0] += timedelta(seconds=90)
    line.look()
    assert link.read(tmp_path) == ""
    now[0] += timedelta(seconds=60)
    line.look()
    line.look()
    assert link.read(tmp_path) == link.NO_NET
    line.set()
    assert link.read(tmp_path) == ""


def test_a_damaged_note_says_nothing(tmp_path):
    (tmp_path / "logs").mkdir()
    for bad in ("", "[]", '{"ok": 0}', '{"ok": false}'):
        (tmp_path / "logs" / link.FILE).write_text(bad)
        assert link.read(tmp_path) == ""


def test_news_waits_for_the_line_and_says_when_it_was_meant(tmp_path):
    t, sent = [0.0], []
    online = [False]

    async def send(text, **_k):
        if not online[0]:
            raise ConnectionError("no line")
        sent.append(text)
        return SimpleNamespace(id=1)

    async def history(limit):
        for x in ():
            yield x
    channel = SimpleNamespace(id=5, send=send, history=history)
    client = SimpleNamespace(get_channel=lambda _i: channel, user=None)
    m = DiscordMessenger(client, 5, cards=CardIndex(tmp_path / "c.json"), outbox=Outbox(clock=lambda: t[0]), blocked=False)
    m.send(5, "NineS is down")
    for _ in range(40):
        asyncio.run(m.pump())
        t[0] += 130
    online[0] = True
    t[0] += 600
    asyncio.run(m.pump())
    assert len(sent) == 1 and sent[0].replace("[DRY RUN] ", "").startswith("NineS is down\n-# Meant for ") and len(m.outbox) == 0
    m.send(5, "fresh")
    asyncio.run(m.pump())
    assert sent[-1].endswith("fresh")


def test_a_message_discord_itself_fails_on_is_still_given_up_after_ten_minutes():
    t = [0.0]
    box = Outbox(clock=lambda: t[0])
    item = OutItem("send", 5, "x")
    box.enqueue(item)
    t[0] = 700
    assert box.requeue(item, "HTTPException", uncertain=True) is False
    assert box.requeue(item, "ConnectionError", uncertain=True, offline=True) is True
    t[0] = 13 * 3600
    assert box.requeue(item, "ConnectionError", uncertain=True, offline=True) is False


def test_the_whole_bot_works_without_a_line(tmp_path, monkeypatch):
    """The real run_bot with a Discord that cannot be reached: the scheduler ticks anyway, and stopping it is clean."""
    from claudia import bot
    from claudia_desktop import demo
    home = demo.build(tmp_path / "fleet")
    monkeypatch.setenv("CLAUDIA_MEETING_ROOM", "0")          # so that what the demo sets is taken back
    ctx = demo.Engine(home).ctx
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "not-a-token")
    monkeypatch.setattr("claudia.heartbeat.start", lambda *a, **k: None)
    monkeypatch.setattr("claudia.inbox.start", lambda *a, **k: None)
    ticks = []
    monkeypatch.setattr(bot, "scheduler_tick", lambda c, messages, now: ticks.append(messages))
    monkeypatch.setattr(bot, "TICK_SECONDS", 0.01)

    async def login(self, _token):
        raise OSError("no internet")

    async def sleep(_s):
        while len(ticks) < 3:
            await real(0.01)
        raise KeyboardInterrupt
    real = asyncio.sleep
    monkeypatch.setattr(discord.Client, "login", login)
    monkeypatch.setattr(link.stay, "__kwdefaults__", {"sleep": sleep})
    try:
        bot.run_bot(ctx)
    except KeyboardInterrupt:
        pass
    assert len(ticks) >= 3 and link.read(home) == link.NO_NET
