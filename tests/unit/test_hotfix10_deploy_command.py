"""Hotfix 10 (2026-11-09): owner-only !deploy <id> for a finished release folder (e.g. completed by hand)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from claudia import auth, commands
from claudia.commands import find_release


def _release(root, name, agent, run_id):
    docs = root / name / "docs"
    docs.mkdir(parents=True)
    (docs / "RELEASE_MANIFEST.json").write_text(json.dumps({"agent": agent, "run_id": run_id}), encoding="utf-8")
    return root / name


def test_deploy_is_owner_only_and_listed():
    assert "deploy" in auth.OWNER_ACTIONS and "deploy" in commands.HANDLERS and "!deploy" in commands.HELP


def test_find_release_matches_agent_and_run(tmp_path):
    home = tmp_path / "NineS"
    home.mkdir()
    (home / "CURRENT").write_text("NineS_v1.1.0", encoding="utf-8")
    _release(tmp_path, "NineS_v1.1.0", "NineS", "run-old")
    want = _release(tmp_path, "NineS_v1.2.0", "NineS", "run-new")
    _release(tmp_path, "Key_v1.1.0", "Key", "run-new")
    entry = SimpleNamespace(name="NineS", folder=str(home))
    assert find_release(entry, SimpleNamespace(id="P1", run_id="run-new")) == want
    assert find_release(entry, SimpleNamespace(id="P1", run_id=None)) == want      # only undeployed one
    with pytest.raises(ValueError, match="no finished release"):
        find_release(entry, SimpleNamespace(id="P1", run_id="run-missing"))


def test_deploy_command_checks_status_then_runs_in_background(tmp_path, monkeypatch):
    home = tmp_path / "NineS"
    home.mkdir()
    folder = _release(tmp_path, "NineS_v1.2.0", "NineS", "r1")
    entry = SimpleNamespace(name="NineS", folder=str(home))
    said, jobs, calls = [], [], []
    prop = SimpleNamespace(id="P20261109-682343", status="shipped", target_agent="NineS", run_id="r1")
    ctx = SimpleNamespace(
        registry=SimpleNamespace(get=lambda name: entry), limits=SimpleNamespace(check_deploy=lambda a: None),
        guard=None, proc=None, messenger=None, store=None, state=None, settings=SimpleNamespace(),
        claudia_channel_id=1, say=lambda text, key=None: said.append(text),
        spawn=lambda fn, name: jobs.append((fn, name)))
    monkeypatch.setattr(commands, "_load", lambda c, pid: prop)
    monkeypatch.setattr(commands, "_dry_tag", lambda c: "")
    with pytest.raises(ValueError, match="only an approved"):
        commands._cmd_deploy(ctx, prop.id)
    prop.status = "escalated"
    import claudia.deployer as deployer
    monkeypatch.setattr(deployer, "deploy",
                        lambda agent, f, reg, **kw: calls.append((agent, f, kw["proposal"])) or
                        SimpleNamespace(message="shipped"))
    reply = commands._cmd_deploy(ctx, prop.id)
    assert "NineS_v1.2.0" in reply and jobs and jobs[0][1] == f"deploy-{prop.id}" and not calls
    jobs[0][0]()
    assert calls == [("NineS", folder, prop)] and "shipped" in said[0]
    monkeypatch.setattr(deployer, "deploy", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom")))
    commands._cmd_deploy(ctx, prop.id)
    jobs[-1][0]()
    assert "failed: boom" in said[-1]
