"""4.56.0: what takes the room on the disk. It counts every file once, and it deletes nothing."""

import os
import sys
import zipfile

import pytest

from claudia import room


def put(path, size):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)


@pytest.fixture
def world(tmp_path):
    root = tmp_path / "AI Agent"
    for v, size in (("1.9.0", 100), ("1.10.0", 200), ("2.0.0", 300), ("2.1.0", 400), ("2.2.0", 50)):
        put(root / f"Key_v{v}" / "app.py", size)
    put(root / "Key_v2.1.0" / "logs" / "key.log", 7)
    put(root / "Key" / "CURRENT", 10)
    put(root / "Key" / "data" / "meals.json", 1000)
    put(root / "Key" / "logs" / "old.txt", 30)
    put(root / "Key" / "key.log.1", 3)
    for v in ("6.0.0", "6.1.0"):
        put(root / "Zapp" / "releases" / f"Zapp_v{v}" / "zapp.py", 500)
    put(root / "Scout" / "scout.py", 60)
    put(root / "Photos" / "a.jpg", 5000)
    (root / "Empty").mkdir()
    z = root / "backups" / "Key" / "Key_v1.9.0_2026-01-01_120000.zip"
    z.parent.mkdir(parents=True)
    with zipfile.ZipFile(z, "w") as f:
        f.writestr("app.py", "x" * 100)
    put(root / "backups" / "Gone" / "Gone_v1.0.0.zip", 900)
    return root


def agents(root):
    return [("Key", root / "Key", root / "Key_v2.1.0"), ("Zapp", root / "Zapp", root / "Zapp" / "releases" / "Zapp_v6.1.0"), ("Scout", root / "Scout", root / "Scout"),
            ("Ghost", root / "Ghost", root / "Ghost")]


def everything(root):
    return sorted((str(p), p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob("*"))


def test_each_file_is_counted_once_and_nothing_is_touched(world):
    before = everything(world)
    r = room.look(agents(world), world, world / "backups")
    assert everything(world) == before
    assert r.total == sum(p.stat().st_size for p in world.rglob("*") if p.is_file()) and r.whole and r.closed == 0
    key = next(s for s in r.shares if s.agent == "Key")
    assert [(v.version, v.kind, v.size, v.kept) for v in key.versions] == [
        ("2.2.0", "newer", 50, False), ("2.1.0", "running", 400, False), ("2.0.0", "before", 300, False), ("1.10.0", "older", 200, False), ("1.9.0", "older", 100, True)]
    assert (key.logs, key.records) == (40, 1010) and [v.version for v in key.unused] == ["1.10.0", "1.9.0"]
    zapp, scout, ghost = (next(s for s in r.shares if s.agent == n) for n in ("Zapp", "Scout", "Ghost"))
    assert [(v.version, v.kind) for v in zapp.versions] == [("6.1.0", "running"), ("6.0.0", "before")] and not zapp.unused and zapp.words() == "No old versions"
    assert scout.of("running") == 60 and ghost.total == 0
    assert r.others == [("Photos", 5000), ("backups", 900)]                                # without the empty one
    assert (r.count, r.unused) == (2, 300) and r.verdict().startswith("2 old versions that do not run any more take 300 bytes of ")


def test_in_words_for_the_command_line(world):
    words = room.text(room.look(agents(world), world, world / "backups"))
    assert "1.10.0  200 bytes  NO good backup" in words and "1.9.0  100 bytes  a backup of it opens" in words and "Photos 4.9 KB" in words and "free on that disk" in words


def test_when_the_time_is_up_it_says_at_least(world):
    ticks = iter(range(10_000))
    r = room.look(agents(world), world, world / "backups", seconds=6, clock=lambda: next(ticks))
    assert not r.whole and "at least" in r.verdict()


@pytest.mark.skipif(sys.platform == "win32", reason="making a link needs a permission there")
def test_what_a_link_points_to_is_not_counted_here(world):
    whole = room.look(agents(world), world, world / "backups").total
    os.symlink(world / "Photos", world / "Key" / "data" / "pictures")
    os.symlink(world / "Photos", world / "More photos")
    os.symlink(world / "Key", world / "Key" / "data" / "round")                              # never in circles
    assert room.look(agents(world), world, world / "backups").total == whole


def test_a_folder_that_is_gone_or_closed_stops_nothing(world, monkeypatch):
    real = os.scandir

    def scandir(path):
        if str(path).endswith("Photos"):
            raise PermissionError(13, "closed")
        return real(path)
    monkeypatch.setattr(room.os, "scandir", scandir)
    r = room.look(agents(world), world, world / "nowhere")
    assert r.closed == 1 and "1 folder could not be looked into" in room.text(r)


def test_from_the_command_line(world, capsys, monkeypatch):
    from claudia.__main__ import main
    home = world / "Claudia"
    put(home / "health.json", 0)
    monkeypatch.setenv("CLAUDIA_HOME", str(home))
    assert main(["room"]) == 0
    assert "free on that disk" in capsys.readouterr().out
