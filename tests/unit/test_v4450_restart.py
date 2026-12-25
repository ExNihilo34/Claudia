"""4.45.0: only one Claudia, a restart that is one, and an answer that knows whether the agent came back."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest

from claudia import commands, deployer, one, process, recover, restarts
from claudia.restarts import BACK, FAILED, SAME, SILENT, UNKNOWN, WAITING, Restart, Sign

T0 = datetime(2026, 12, 25, 4, 0, tzinfo=timezone.utc)


def at(s: float) -> datetime:
    return T0 + timedelta(seconds=s)


def health(folder: Path, when: datetime, pid=1, version="1.0.0") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "health.json").write_text(json.dumps({"ts": when.isoformat(), "version": version, "pid": pid}))


# ------------------------------------------------------------------------------------------------ only one
HOLDER = """
import sys
from pathlib import Path
from claudia import one
held = one.hold(Path(sys.argv[1]), "9.9.9")
print("held", flush=True)
sys.stdin.readline()
"""


@pytest.fixture
def other(tmp_path):
    # In a venv on Windows python.exe only starts the real one: another process number, and killing it may leave the real one alive.
    python = sys._base_executable if os.name == "nt" else sys.executable
    p = subprocess.Popen([python, "-c", HOLDER, str(tmp_path)], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                         cwd=Path(__file__).resolve().parents[2])
    assert p.stdout.readline().strip() == "held"
    yield p
    p.kill()
    p.wait()


def test_a_second_claudia_does_not_start_and_says_which_one_runs(tmp_path, other):
    waits = []
    with pytest.raises(one.Already, match=rf"already running for this folder \(process {other.pid}\)"):
        one.hold(tmp_path, wait_s=0.0, sleep=waits.append)
    assert one.read(tmp_path)["version"] == "9.9.9" and one.ended(tmp_path, other.pid) is False
    other.kill()                                                     # however she ends, nothing has to be cleaned up
    other.wait()
    assert one.ended(tmp_path, other.pid) is True and one.ended(tmp_path, 1) is False
    held = one.hold(tmp_path, wait_s=0.0)
    assert one.read(tmp_path)["pid"] == os.getpid()
    held.close()


def test_the_bot_ends_at_once_and_touches_nothing_while_another_runs(tmp_path, other, monkeypatch, capsys):
    from claudia import bot
    monkeypatch.setenv("DISCORD_BOT_TOKEN", "not-a-token")
    monkeypatch.setattr(one, "WAIT_S", 0.0)
    ctx = SimpleNamespace(settings=SimpleNamespace(base_dir=tmp_path), state=None)       # any use of her memory would fail here
    assert bot.run_bot(ctx) == one.ALREADY == 3
    assert "already running" in capsys.readouterr().out and not (tmp_path / "health.json").exists()


def test_the_handover_waits_for_the_one_that_is_ending(tmp_path, other, monkeypatch):
    monkeypatch.setenv("CLAUDIA_WAIT", "1")

    def sleep(_s):
        other.kill()
        other.wait()
    one.hold(tmp_path, sleep=sleep).close()
    assert "CLAUDIA_WAIT" not in os.environ


def test_a_disk_without_locks_is_no_reason_not_to_start(tmp_path, monkeypatch):
    def none(_fd):
        raise OSError(95, "not supported")
    monkeypatch.setattr(one, "_lock", none)
    one.hold(tmp_path).close()
    (tmp_path / "x").write_text("")
    one.hold(tmp_path / "x").close()                                  # and neither is a folder that cannot be made


# ------------------------------------------------------------------------------------------------ restarting herself
def _ctx(home: Path, **kw):
    said = []
    limits = SimpleNamespace(self_name="Claudia", in_flight=lambda: None, deploys_in_progress=lambda: [], check_deploy=lambda _n: None, check_action=lambda _n: None)
    ctx = SimpleNamespace(settings=SimpleNamespace(base_dir=home, heartbeat_timeout_s=900), guard=None, limits=limits, leave=lambda: said.append("left"),
                          now=lambda: datetime.now(timezone.utc), say=lambda t, key=None: said.append(t), spawn=lambda fn, name: said.append(name))
    ctx.said = said
    for k, v in kw.items():
        setattr(ctx, k, v)
    return ctx


@pytest.fixture
def launched(monkeypatch):
    monkeypatch.setenv("CLAUDIA_LAUNCHER", "2")
    monkeypatch.setenv("DRY_RUN", "0")
    monkeypatch.setattr(commands, "_dry_tag", lambda _c: "")


def test_she_tries_the_new_start_first_and_only_then_goes(tmp_path, launched, monkeypatch):
    ctx = _ctx(tmp_path)
    monkeypatch.setattr(one, "trial", lambda home, code=None: "No module named 'discord'")
    with pytest.raises(ValueError, match="I stay, because the new start would fail: No module named 'discord'"):
        commands._cmd_restart(ctx, "claudia")
    assert ctx.said == [] and restarts.read(tmp_path) == {}
    monkeypatch.setattr(one, "trial", lambda home, code=None: "")
    assert "I am restarting" in commands._cmd_restart(ctx, "Claudia")
    assert ctx.said == ["left"] and restarts.read(tmp_path)["Claudia"].state == WAITING
    assert one.again(tmp_path) == one.AGAIN == 75


@pytest.mark.parametrize("busy, words", [({"in_flight": lambda: {"agent": "Key"}}, "a build for Key is running"),
                                         ({"deploys_in_progress": lambda: ["NineS"]}, "I am switching NineS right now")])
def test_she_does_not_cut_off_her_own_work(tmp_path, launched, busy, words):
    ctx = _ctx(tmp_path)
    for k, v in busy.items():
        setattr(ctx.limits, k, v)
    with pytest.raises(ValueError, match=words):
        commands._cmd_restart(ctx, "Claudia")
    assert ctx.said == []


def test_paused_or_not_she_can_be_restarted(tmp_path, launched, monkeypatch):
    def refuse(_n):
        raise commands.LimitError("I'm frozen")
    ctx = _ctx(tmp_path)
    ctx.limits.check_action = refuse
    monkeypatch.setattr(one, "trial", lambda home, code=None: "")
    monkeypatch.setattr(commands.auth, "authorize", lambda *_a: None)
    monkeypatch.setattr(commands.auth, "is_owner", lambda *_a: True)
    assert "I am restarting" in commands.handle_command("!restart claudia", 1, ctx)
    assert "frozen" in commands.handle_command("!restart Key", 1, ctx)


def test_the_trial_is_real(tmp_path):
    """The code of this very folder, started as the start file would, but with a token it could never use."""
    env = {**os.environ, "CLAUDIA_HOME": str(tmp_path), "DISCORD_BOT_TOKEN": "not-a-token"}
    (tmp_path / "config").mkdir()

    def run(cmd, **kw):
        return subprocess.run(cmd, **{**kw, "env": env})
    assert one.trial(tmp_path, Path(one.__file__).resolve().parents[1], run=run) == ""
    env["DISCORD_BOT_TOKEN"] = ""
    assert "DISCORD_BOT_TOKEN is missing" in one.trial(tmp_path, Path(one.__file__).resolve().parents[1], run=run)
    broken = tmp_path / "Claudia_v9.9.9"
    (broken / "claudia").mkdir(parents=True)
    (broken / "claudia" / "__init__.py").write_text("")
    assert one.trial(tmp_path, broken) != ""                         # an old or half copied folder has no bot to import
    assert not (tmp_path / "health.json").exists() and not (tmp_path / "logs" / one.FILE).exists()


def test_restart_by_the_process_control_never_starts_a_second_one(tmp_path, other):
    started = []
    p = process.ProcessControl(dry_run=False, popen=lambda *a, **k: started.append(a))
    entry = SimpleNamespace(name="Claudia", folder=tmp_path, start_command=["x"], is_self=True, current_folder=lambda: tmp_path)
    with pytest.raises(process.ProcessError, match="already running"):
        p.restart(entry)
    assert started == []


def test_both_start_files_go_round_again(tmp_path):
    from claudia.install import LAUNCHER
    for text in (LAUNCHER, (Path(one.__file__).resolve().parents[1] / "start_claudia.bat").read_text()):
        assert 'set "CLAUDIA_LAUNCHER=2"' in text and '"%RC%"=="75"' in text and '"%RC%"=="3"' in text
        assert text.index(":again") < text.index("-m claudia bot") < text.index("goto again")


# ------------------------------------------------------------------------------------------------ did it come back?
@pytest.mark.parametrize("sign, after, state, words", [
    (Sign(at(-30), 1, "1.0.0"), 5, WAITING, "Waiting for Key's first sign of life."),
    (Sign(at(9), 2, "1.0.0"), 10, BACK, "Key is back, 9 s after the restart."),
    (Sign(at(9), 2, "1.1.0"), 10, BACK, "It now runs 1.1.0; it was 1.0.0."),
    (Sign(at(3), 1, "1.0.0"), 5, WAITING, "Waiting for Key's first"),                 # it was on its way out
    (Sign(at(60), 1, "1.0.0"), 61, WAITING, "The Key that ran before still reports."),
    (Sign(at(120), 1, "1.0.0"), 181, SAME, "Key did not restart: the process that ran before (1)"),
    (Sign(at(-30), 1, "1.0.0"), 181, SILENT, "No sign of life from Key 3 minutes after the restart."),
    (Sign(unreadable=True), 181, UNKNOWN, "I cannot read Key's heartbeat file"),
])
def test_what_a_heartbeat_proves(sign, after, state, words):
    got = restarts.judge(Restart("Key", T0.isoformat(), pid=1, version="1.0.0"), sign, at(after))
    assert got[0] == state and words in got[1]


def test_what_cannot_be_known_is_not_called_a_failure():
    assert restarts.judge(Restart("Key", T0.isoformat(), beats=False), Sign(), at(181))[0] == UNKNOWN
    state, words = restarts.judge(Restart("Key", T0.isoformat(), pid=1, off=True), Sign(at(-9), 1), at(181))
    assert state == UNKNOWN and "By its schedule it is off" in words
    assert restarts.judge(Restart("Old", T0.isoformat()), Sign(at(5)), at(6))[0] == BACK            # no process numbers: believed


def test_the_window_forgets_good_news_and_corrects_bad_news():
    done = Restart("Key", T0.isoformat(), pid=1, state=BACK, words="Key is back, 9 s after the restart.", ended=at(9).isoformat())
    assert restarts.seen(done, Sign(), at(60)).words.startswith("Key is back, 9 s") and restarts.seen(done, Sign(), at(700)) is None
    bad = Restart("Key", T0.isoformat(), pid=1, state=SILENT, words="No sign", ended=at(180).isoformat())
    assert restarts.seen(bad, Sign(at(-5), 1), at(4000)).state == SILENT and restarts.seen(bad, Sign(at(-5), 1), at(90000)) is None
    assert restarts.seen(bad, Sign(at(300), 2), at(310)).state == BACK
    assert restarts.seen(Restart("Key", T0.isoformat(), pid=1), Sign(at(70), 2), at(71)).words == "Key is back."


def test_restart_says_what_became_of_it(tmp_path, launched):
    key, home = tmp_path / "Key", tmp_path / "Claudia"
    health(key, datetime.now(timezone.utc) - timedelta(seconds=30), pid=7)
    entry, jobs = SimpleNamespace(name="Key", folder=key), []
    ctx = _ctx(home, registry=SimpleNamespace(get=lambda _n: entry), proc=SimpleNamespace(restart=lambda _e: None), spawn=lambda fn, name: jobs.append(fn))
    assert "tell you when it is back" in commands._cmd_restart(ctx, "key")
    assert restarts.read(home)["Key"].pid == 7
    health(key, datetime.now(timezone.utc) + timedelta(seconds=1), pid=8)
    jobs.pop()()
    assert ctx.said[-1].startswith("Key is back") and restarts.read(home)["Key"].state == BACK

    def broken(_e):
        raise process.ProcessError("no such file")
    ctx.proc.restart = broken
    with pytest.raises(ValueError, match="Key could not be started: no such file"):
        commands._cmd_restart(ctx, "key")
    assert restarts.read(home)["Key"].state == FAILED and not jobs


def test_a_later_claudia_finds_the_end_of_it(tmp_path):
    home = tmp_path / "Claudia"
    now = datetime.now(timezone.utc)
    restarts.write(home, Restart("Claudia", (now - timedelta(seconds=9)).isoformat(), pid=1))
    restarts.write(home, Restart("Key", (now - timedelta(days=1)).isoformat(), pid=1))
    health(home, now, pid=2)

    def none(_n):
        raise KeyError("not registered")
    ctx = _ctx(home, registry=SimpleNamespace(get=none))
    ctx.spawn = lambda fn, name: fn()
    assert restarts.resume(ctx) == 1
    assert ctx.said == ["Claudia is back, 9 s after the restart."] and restarts.read(home)["Key"].state == UNKNOWN


def test_a_damaged_record_is_empty(tmp_path):
    (tmp_path / "logs").mkdir()
    for bad in ("", "[]", "7", '{"Key": 3}', '{"Key": {"agent": "Key"}}', '{"Key": {"agent": "Key", "sent": "soon"}}', '{"Key": {"agent": "Key", "sent": "2026-12-25T00:00:00+00:00", "limit_s": "x"}}'):
        (tmp_path / "logs" / restarts.FILE).write_text(bad)
        assert restarts.read(tmp_path) == {}


# ------------------------------------------------------------------------------------------------ switching versions
class Guard:
    def __init__(self, base):
        self.base, self.dry_run, self.locked = base, False, set()

    def write_text(self, path, text):
        if Path(path).name in self.locked:
            raise PermissionError(13, "in use")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text)

    def zip_folder(self, src, dest):
        import shutil
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        shutil.make_archive(str(dest)[:-4], "zip", src)

    def append(self, path, text):
        with open(path, "a") as fh:
            fh.write(text)

    def unlink(self, path):
        Path(path).unlink()


class Fleet:
    """An agent with an old and a new version folder, and a clock that only moves when somebody waits."""

    def __init__(self, tmp_path, monkeypatch, name="Key", is_self=False):
        monkeypatch.setenv("DRY_RUN", "0")
        monkeypatch.setattr(deployer.config, "is_dry_run", lambda: False)
        self.home, self.name, self.t, self.said, self.starts = tmp_path / name, name, 0.0, [], 0
        for v in ("1.0.0", "1.1.0"):
            (tmp_path / f"{name}_v{v}").mkdir(parents=True)
            (tmp_path / f"{name}_v{v}" / "main.py").write_text(v)
        self.home.mkdir()
        (self.home / "CURRENT").write_text(f"{name}_v1.0.0\n")
        health(self.home, at(-20), pid=1)
        self.new = tmp_path / f"{name}_v1.1.0"
        folder = lambda: tmp_path / (self.home / "CURRENT").read_text().strip()          # noqa: E731
        self.entry = SimpleNamespace(name=name, folder=self.home, current_file=self.home / "CURRENT", is_self=is_self, channel_id=0, missing_fields=lambda: [],
                                     current_folder=folder, current_version=lambda: folder().name.split("_v")[1], health_file=lambda: self.home / "health.json")
        self.guard = Guard(tmp_path)
        self.blocked = []
        self.state = SimpleNamespace(is_blocked=lambda _n: False, block_agent=self.blocked.append, start_deploy=lambda _n: None, finish_deploy=lambda _n: None,
                                     save=lambda: None, record_graduation_event=lambda *_a, **_k: None)
        self.settings = SimpleNamespace(evolve_dir=tmp_path / "evolve", backups_dir=tmp_path / "backups", agents_toml=tmp_path / "none.toml", heartbeat_timeout_s=120)
        (tmp_path / "none.toml").write_text("")
        self.pids = iter(())
        self.proc = SimpleNamespace(restart=self._restart)

    def _restart(self, _e):
        self.starts += 1
        self.pid = next(self.pids, None)

    def _sleep(self, s):
        self.t += s
        if self.pid:
            health(self.home, at(self.t), pid=self.pid)

    def kw(self):
        return dict(guard=self.guard, proc=self.proc, clock=lambda: at(self.t), sleep=self._sleep, state=self.state, settings=self.settings,
                    messenger=SimpleNamespace(send=lambda _c, text, key=None: self.said.append(text)), claudia_channel_id=1)

    def deploy(self):
        return deployer.deploy(self.name, self.new, SimpleNamespace(get=lambda _n: self.entry), **self.kw())

    def rollback(self, **kw):
        return deployer.rollback(self.name, SimpleNamespace(get=lambda _n: self.entry), **self.kw(), **kw)

    @property
    def current(self):
        return (self.home / "CURRENT").read_text().strip()

    @property
    def record(self):
        return json.loads((self.settings.evolve_dir / "deploys.json").read_text())[self.name]


def test_the_old_version_cannot_vouch_for_the_new_one(tmp_path, monkeypatch):
    f = Fleet(tmp_path, monkeypatch)
    f.pids = iter([1, 1])                                    # the start file started nothing new: process 1 goes on reporting
    got = f.deploy()
    assert not got.ok and got.rolled_back and "the old Key (process 1) was never stopped" in got.message and f.current == "Key_v1.0.0"
    assert not got.urgent and f.blocked == []                # it runs, on the version CURRENT names again
    g = Fleet(tmp_path / "b", monkeypatch)
    g.pids = iter([2])
    assert g.deploy().ok and g.current == "Key_v1.1.0" and g.record[-1]["ok"]


def test_a_new_version_that_hangs_cannot_vouch_for_the_old_one(tmp_path, monkeypatch):
    f = Fleet(tmp_path, monkeypatch)
    f.pids = iter([None, None])
    got = f.deploy()
    assert got.urgent and f.blocked == ["Key"] and [x[:6] for x in f.said] == ["URGENT"]           # no "Key is back on ..." after it
    f.pids = iter([2, 2])
    g = Fleet(tmp_path / "b", monkeypatch)
    g.pids = iter([2])
    g.deploy()
    g.pids = iter([2])                                       # and now the new one does not let go
    back = g.rollback()
    assert not back.ok and back.urgent and "no sign of life" in back.message


def test_a_current_file_that_cannot_be_written_switches_nothing(tmp_path, monkeypatch):
    f = Fleet(tmp_path, monkeypatch)
    f.guard.locked = {"CURRENT"}
    with pytest.raises(deployer.DeployError, match="CURRENT of Key could not be written .PermissionError.. Nothing was switched"):
        f.deploy()
    assert f.starts == 0 and f.record == []


def test_a_way_back_that_fails_is_shouted(tmp_path, monkeypatch):
    f = Fleet(tmp_path, monkeypatch)

    def restart(_e):
        f.starts += 1
        f.pid = None
        f.guard.locked = {"CURRENT"}
    f.proc.restart = restart
    got = f.deploy()
    assert got.urgent and not got.ok and not got.rolled_back and f.blocked == ["Key"] and f.starts == 1
    assert "URGENT: Key does not run on 1.1.0" in f.said[0] and "Put Key_v1.0.0 into" in f.said[0] and "way back failed" in got.message


def test_what_runs_is_reported_even_if_the_record_fails(tmp_path, monkeypatch):
    f = Fleet(tmp_path, monkeypatch)

    def restart(_e):
        f.pid = 2
        f.guard.locked = {"deploys.json"}
    f.proc.restart = restart
    got = f.deploy()
    assert got.ok and "Shipped Key v1.1.0" in got.message and "could not be written" in got.message


def test_claudia_hands_over_to_her_other_version(tmp_path, monkeypatch):
    f = Fleet(tmp_path, monkeypatch, "Claudia", is_self=True)
    left, tried = [], []
    f.proc.leave = lambda: left.append(1)
    monkeypatch.setattr(one, "trial", lambda home, code=None: tried.append(Path(code).name) or "")
    got = f.deploy()
    assert got.ok and left == [1] and tried == ["Claudia_v1.1.0"] and f.current == "Claudia_v1.1.0" and f.starts == 0
    assert f.said == ["I go from 1.0.0 to 1.1.0 now. I tell you when I am back."] and restarts.read(f.home)["Claudia"].state == WAITING


def test_a_version_of_herself_that_cannot_start_never_gets_the_chance(tmp_path, monkeypatch):
    f = Fleet(tmp_path, monkeypatch, "Claudia", is_self=True)
    left = []
    f.proc.leave = lambda: left.append(1)
    monkeypatch.setattr(one, "trial", lambda home, code=None: "SyntaxError: invalid syntax")
    got = f.deploy()
    assert not got.ok and got.rolled_back and left == [] and f.current == "Claudia_v1.0.0" and "I stay on 1.0.0" in got.message and "SyntaxError" in got.message


def test_from_the_command_line_a_running_claudia_is_not_switched(tmp_path, monkeypatch):
    f = Fleet(tmp_path, monkeypatch, "Claudia", is_self=True)
    held = one.hold(f.home)
    p = subprocess.run([sys.executable, "-c", "import sys; from pathlib import Path; from claudia import one\ntry: one.hold(Path(sys.argv[1]), wait_s=0)\nexcept one.Already: print('taken')", str(f.home)],
                       capture_output=True, text=True, cwd=Path(__file__).resolve().parents[2])
    assert p.stdout.strip() == "taken"
    monkeypatch.setattr(one, "hold", lambda *_a, **_k: (_ for _ in ()).throw(one.Already("Claudia is already running for this folder.")))
    with pytest.raises(deployer.DeployError, match="Close her first"):
        f.deploy()
    held.close()
    assert f.current == "Claudia_v1.0.0"


def test_the_new_claudia_writes_down_that_she_runs(tmp_path, monkeypatch):
    f = Fleet(tmp_path, monkeypatch, "Claudia", is_self=True)
    now = datetime.now(timezone.utc)
    f.settings.evolve_dir.mkdir()
    (f.settings.evolve_dir / "deploys.json").write_text(json.dumps({"Claudia": [
        {"from": "Claudia_v1.0.0", "to": "Claudia_v1.1.0", "old_version": "1.0.0", "new_version": "1.1.0", "ts": (now - timedelta(seconds=9)).isoformat(), "ok": False}]}))
    (f.home / "CURRENT").write_text("Claudia_v1.1.0")
    health(f.home, now, pid=2, version="1.1.0")
    monkeypatch.setattr(recover.fleet, "discover", lambda *_a, **_k: [SimpleNamespace(name="Claudia", running=True, version="1.1.0")])
    f.settings.base_dir = f.home
    said = []
    ctx = SimpleNamespace(guard=f.guard, settings=f.settings, registry=SimpleNamespace(get=lambda _n: f.entry), say=lambda t, key=None: said.append(t))
    assert recover.switches(ctx, now - timedelta(seconds=3), now) == 1
    assert f.record[-1]["ok"] and said == ["I run on 1.1.0 now. !rollback Claudia takes me back."]
