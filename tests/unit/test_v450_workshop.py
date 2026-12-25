"""New in 4.5.0: agents that are still being made, read from their folders."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone

import pytest

from claudia import workshop as w


def put(folder, **files):
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        name = name.replace("__", ".")
        (folder / name).write_text(text if isinstance(text, str) else json.dumps(text), encoding="utf-8")
    return folder


def names(found):
    return [n for n, _, _ in found]


def test_finds_what_looks_like_an_agent_and_leaves_the_rest(tmp_path):
    put(tmp_path / "Scout", shell__json={})
    put(tmp_path / "Shelf_v0.1.0", README__md="x", shelf__py="")
    put(tmp_path / "Shelf_v0.2.0", README__md="x", shelf__py="")
    put(tmp_path / "Zapp", CURRENT="Zapp_v1.0.0")                    # has its own app
    put(tmp_path / "Done", shell__json={"own_app": True})
    put(tmp_path / "backups", README__md="x", a__py="")
    put(tmp_path / "_staging", CURRENT="x")
    put(tmp_path / "Photos", a__txt="x")
    found = w.find(tmp_path)
    assert names(found) == ["Scout", "Shelf"]
    assert found[1][1].name == "Shelf_v0.2.0", "several version folders are one agent: the newest"


def test_by_hand_and_taken_out(tmp_path):
    other = put(tmp_path / "elsewhere" / "Odd", note__txt="x")
    scout = put(tmp_path / "Fleet" / "Scout", shell__json={})
    assert names(w.find(tmp_path / "Fleet", [str(other)], [str(scout)])) == ["Odd"]
    assert names(w.find(tmp_path / "Fleet", ["/no/such/folder"])) == ["Scout"]


@pytest.mark.parametrize("rel", ["../x", "/etc/passwd", "\\\\server\\x", "C:\\x", "a/../../x", "", None, 5])
def test_a_shell_json_cannot_point_outside_its_folder(tmp_path, rel):
    home = put(tmp_path / "Scout")
    got = w.inside(home, home, rel)
    assert got is None or home in got.parents


@pytest.mark.skipif(os.name == "nt", reason="links need rights on Windows")
def test_a_link_out_of_the_folder_is_refused(tmp_path):
    home = put(tmp_path / "Scout")
    put(tmp_path / "private", a__log="x")
    (home / "logs").symlink_to(tmp_path / "private")
    assert w.inside(home, home, "logs/a.log") is None


def test_figures_steps_and_keys(tmp_path):
    now = datetime.now(timezone.utc)
    home = put(tmp_path / "Scout", shell__json={"role": "Finds deals", "status": "status.json", "stop_file": "STOP",
                                                "show": [{"label": "Deals", "file": "status.json", "key": "deals.today"}, "nonsense", {"label": "x"}]},
               status__json={"deals": {"today": 3, "best": 1.5}, "api_key": "hide-me", "login": {"password": "hide-me"}, "ok": True},
               health__json={"ts": now.isoformat(), "version": "0.3.0", "pid": 1}, start_scout__bat="x", run__log="hello")
    g = w.look("Scout", home, now=now)
    assert g.running and g.version == "0.3.0" and g.start.name == "start_scout.bat"
    assert g.figures == [("Deals", "3"), ("Deals, best", "1.5"), ("Ok", "yes")]
    assert "hide-me" not in repr(g)
    assert [n for n, _ in g.missing] == ["Has tests", "Keeps a list of changes"]
    text = w.request_text(g)
    assert "without changing what it does" in text and text.count("\n- ") == 2


def test_a_folder_with_almost_nothing_and_broken_files(tmp_path):
    home = put(tmp_path / "Bare", shell__json="{broken", health__json="[]", pyproject__toml='version = "0.0.1"')
    g = w.look("Bare", home)
    assert not g.running and g.version == "0.0.1" and g.stop_file is None and g.start is None
    with pytest.raises(ValueError):
        w.request_stop(g)


def test_start_only_runs_a_script_of_its_own(tmp_path):
    home = put(tmp_path / "Scout", shell__json={"start": "../evil.bat"}, start__bat="x")
    put(tmp_path, evil__bat="x")
    assert w.look("Scout", home).start is None
    home = put(tmp_path / "Two", shell__json={"start": "go.exe"}, go__exe="x")
    assert w.look("Two", home).start is None


def test_stop_writes_only_the_named_file(tmp_path):
    home = put(tmp_path / "Scout", shell__json={"stop_file": "data/STOP"})
    g = w.look("Scout", home)
    before = {p.name for p in home.iterdir()}
    assert w.request_stop(g) == home / "data" / "STOP" and w.stop_is_set(g)
    assert {p.name for p in home.iterdir()} - before == {"data"}
