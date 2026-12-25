"""A made-up fleet for trying the app safely, for screenshots and for tests (`--demo`).

Everything lives in one throwaway folder: pretend agents, pretend proposals, pretend money. The commands are
Claudia's real ones, run by her real command handler on that folder, so every button does what it will do on the
real fleet. The dangerous edges are replaced: no program is started or stopped, no model is called, nothing is
sent anywhere, and a build or a deploy is acted out in a few seconds.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import threading
import time
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from claudia import files

PACKAGE_ROOT = Path(__file__).resolve().parent.parent
MARK = ".claudia_demo"


def _w(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _j(path: Path, data) -> Path:
    return _w(path, json.dumps(data, indent=1))


def _iso(when: datetime) -> str:
    return when.isoformat()


def beat(path: Path, version: str, age_s: float = 5.0, now: datetime | None = None, pid: int = 4242) -> None:
    ts = _iso((now or datetime.now(timezone.utc)) - timedelta(seconds=age_s))
    tmp = path.with_name(path.name + ".tmp")
    _j(tmp, {"ts": ts, "timestamp": ts, "version": version, "pid": pid})
    files.swap(tmp, path)


def _uptime(home: Path, now: datetime) -> None:
    """Weeks of who ran when: Claudia looked all the time except for one night, NineS fell over twice this week."""
    from claudia import uptime
    rows = [{"ts": _iso(now - timedelta(days=26)), "watch": "on", "last": None}]
    start = now - timedelta(days=9)

    def say(agent: str, kind: str, when: datetime) -> None:
        rows.append({"ts": _iso(when), "agent": agent, "is": kind})
    for name in ("Zapp", "Meowth", "Morpheus", "Scout", "NineS"):          # the weeks before, for the month
        say(name, "up", now - timedelta(days=26))
    for name, back, long in (("Morpheus", 23.2, 80), ("Morpheus", 19.6, 25), ("Morpheus", 15.4, 340), ("Morpheus", 13.1, 45), ("NineS", 17.3, 35)):
        say(name, "down", now - timedelta(days=back))
        say(name, "up", now - timedelta(days=back) + timedelta(minutes=long))
    dark, light = now - timedelta(days=4, hours=9), now - timedelta(days=4, hours=2)
    for name in ("Zapp", "Meowth", "Morpheus", "Scout", "NineS"):
        say(name, "up", start)
    for a, long in ((timedelta(days=2, hours=5), timedelta(minutes=47)), (timedelta(days=5, hours=12), timedelta(hours=3, minutes=10))):
        say("NineS", "down", now - a)
        say("NineS", "up", now - a + long)
    say("NineS", "down", now - timedelta(minutes=62))
    for d in range(26, 0, -1):
        on = now - timedelta(days=d) + timedelta(hours=3)
        say("Key", "up", on)
        say("Key", "rest", on + timedelta(minutes=30))
    rows += [{"ts": _iso(now - timedelta(days=26)), "agent": "Key", "version": "2.1.0"}, {"ts": _iso(now - timedelta(days=16)), "agent": "Key", "version": "2.2.0"}, {"ts": _iso(now - timedelta(days=3)), "agent": "Key", "version": "2.3.0"}]
    rows = [r for r in rows if not _iso(dark) < r["ts"] < _iso(light)]
    rows.append({"ts": _iso(light), "watch": "on", "last": _iso(dark)})
    rows += [{"ts": _iso(light), "agent": n, "is": "rest" if n == "Key" else "up"} for n in ("Zapp", "Meowth", "Morpheus", "Scout", "NineS", "Key")]
    rows.sort(key=lambda r: r["ts"])
    _w(home / "logs" / uptime.FILE, "".join(json.dumps(r) + "\n" for r in rows))
    _j(home / "logs" / uptime.ALIVE, {"ts": _iso(now)})


AGENTS = {   # name: (home, code folder, version, heartbeat age or None for "keep it fresh")
    "Zapp": ("Zapp", "Zapp/releases/Zapp_v6.2.0", "6.2.0", None),
    "Meowth": ("Meowth", "Meowth/Meowth_v1.10.0", "1.10.0", None),
    "NineS": ("NineS", "NineS_v2.10.0", "2.10.0", 4200.0),
    "Key": ("Key", "Key_v2.3.0", "2.3.0", 75000.0),
    "Morpheus": ("Morpheus", "Morpheus/Morpheus_v1.2.0", "1.2.0", None),
    "Claudia": ("Claudia", "Claudia", "", None),
}


def _proposal(now: datetime, n: int, agent: str, tier: int, status: str, problem: str, change: str, gain: str,
              metric: str, days: float, **extra) -> dict:
    created = now - timedelta(days=days)
    chain = {"awaiting_approval": ["triaged", "awaiting_approval"], "approved": ["triaged", "awaiting_approval", "approved"],
             "building": ["triaged", "awaiting_approval", "approved", "building"],
             "escalated": ["triaged", "awaiting_approval", "approved", "building", "escalated"],
             "built": ["triaged", "awaiting_approval", "approved", "building", "built"],
             "shipped": ["triaged", "awaiting_approval", "approved", "building", "built", "deploying", "shipped"],
             "measured": ["triaged", "awaiting_approval", "approved", "building", "built", "deploying", "shipped", "measured"],
             "rejected": ["triaged", "awaiting_approval", "rejected"], "new": []}[status]
    history, before = [], "new"
    for i, step in enumerate(chain):
        history.append({"ts": _iso(created + timedelta(minutes=9 * (i + 1) ** 2)), "from": before, "to": step, "note": ""})
        before = step
    return {"id": f"P{created:%Y%m%d}-{n:06x}", "created_at": _iso(created), "author": extra.pop("author", agent),
            "target_agent": agent, "problem": problem, "change": change, "expected_gain": gain, "metric": metric,
            "impact": extra.pop("impact", 3), "effort": extra.pop("effort", 2), "tier": tier, "status": status,
            "history": history, "tier_reason": extra.pop("tier_reason", "changes how the agent behaves, nothing with money"),
            **extra}


def proposals(now: datetime) -> list[dict]:
    p = _proposal
    return [
        p(now, 0xA2051F, "NineS", 1, "awaiting_approval", "The daily summary runs to 20 lines, so the open questions at the end get missed.",
          "Shorten the daily summary to five lines and put the open questions first.", "Open questions are answered the same day.",
          "reply_seconds", 0.3, touched_paths=["nines/summary.py", "tests/test_summary.py"], impact=4, effort=1),
        p(now, 0x31C7D0, "Zapp", 2, "awaiting_approval", "After a restart the watch list is rebuilt from scratch, which takes four minutes.",
          "Save the watch list on shutdown and load it again at the next start.", "Ready 4 minutes sooner after a restart.",
          "startup_seconds", 1.1, touched_paths=["zapp/watchlist.py"], impact=3, effort=2,
          tier_reason="Zapp trades real money, so every change to it waits for the owner",
          measure_note="Zapp does not log startup_seconds yet, so the result could not be measured afterwards."),
        p(now, 0xF09C7B, "Key", 1, "built", "Approved shopping lists stay inside Key.",
          "Write a cart handoff file when a shopping plan is approved.", "One less copy-and-paste per shop.", "lists_per_week", 2.0,
          run_id="20261222-101500-key", version_folder="Key_v2.4.0", provider_mode="anthropic_only"),
        p(now, 0x7E11A4, "Morpheus", 1, "escalated", "Practice results are only visible in the log.",
          "Post one line with the day's practice result.", "Results can be read at a glance.", "posts_per_day", 1.6,
          run_id="20261223-184200-morpheus", provider_mode="anthropic_only", original_cap=8.0),
        p(now, 0x5B2E90, "NineS", 0, "measured", "Slow first answer after a quiet night.", "Warm the map cache at 6 AM.",
          "Faster first reply.", "reply_seconds", 12.0, deployed_at=_iso(now - timedelta(days=11)),
          measurement={"verdict": "better", "metric": "reply_seconds", "before": 7.15, "after": 4.9, "n_before": 42, "n_after": 42,
                       "reason": "the typical reply is 2.2 s faster and no single day explains it"}),
        p(now, 0x2C40F7, "NineS", 1, "measured", "Long summaries are hard to read on a phone.", "Shorten the daily summary to eight lines.",
          "Quicker to read.", "reply_seconds", 33.0, deployed_at=_iso(now - timedelta(days=31)),
          measurement={"verdict": "better", "metric": "reply_seconds", "before": 8.4, "after": 7.3, "n_before": 40, "n_after": 41,
                       "reason": "the typical reply is 1.1 s faster and no single day explains it"}),
        p(now, 0x64D1C2, "Key", 1, "shipped", "Snack ideas repeat within a week.", "Do not suggest the same snack twice in seven days. Its log shows this problem 9 times on 4 days: \"key.plan: the same snack twice in one week: apple slices\". Find the cause and fix it.",
          "More variety.", "repeat_suggestions", 4.0, deployed_at=_iso(now - timedelta(days=3))),
        p(now, 0x19AA03, "Meowth", 2, "rejected", "The monthly note is long.", "Send the monthly note as a picture.",
          "Quicker to read.", "none", 6.0, tier_reason="Meowth trades real money, so every change to it waits for the owner"),
    ]


def _run(root: Path, home: Path, now: datetime, rid: str, name: str, version: str, status: str, stage: str, cost: float,
         days: float, **extra) -> None:
    created = now - timedelta(days=days)
    folder, found = root / "Triumvirate_runs" / rid, extra.pop("found", ())
    stages = ["contract", "build", "review", "remediate", "verify", "final_review", "release"]
    upto = stages.index(stage) if stage in stages else len(stages)
    spec = {"name": name, "version": version, "summary": extra.pop("summary", f"An improved {name}."), "side_effect_tier": 1,
            "requirements": [{"id": "R1", "text": "Keep every existing test passing."}], "metadata": {"provider_mode": "anthropic_only"}}
    _j(folder / "state.json", {
        "run_id": rid, "spec": spec, "status": status, "stage": stage, "created": created.replace(tzinfo=None).isoformat(timespec="seconds"),
        "mock": False, "run_cap": 8.0, "estimate": {"expected": round(cost * 0.9, 2), "low": round(cost * 0.6, 2), "high": round(cost * 1.6, 2)},
        "history": [{"stage": s, "ended": (created + timedelta(minutes=(4, 19, 24, 31, 37, 41, 42)[i])).replace(tzinfo=None).isoformat(timespec="seconds"),
                     "next": (stages + ["done"])[i + 1], "cost_so_far": round(cost * (i + 1) / max(1, upto), 2)} for i, s in enumerate(stages[:upto])],
        "metrics": {"review_findings": dict(zip(("blocker", "major", "minor"), found)), "first_pass_ok": found[1] == 0, "final_review_rounds": 0} if found else {},
        "provider_mode": "anthropic_only", **extra})
    _w(folder / "docs" / "REVIEW.md", f"# Review record: {name} {version}\n\n- 3 findings, all resolved\n- Tests: 48 passed\n")
    if status == "escalated":
        esc = extra.get("escalation") or {}
        _w(folder / "docs" / "ESCALATION.md", f"# Needs you: {name} {version}\n\n## Why it stopped\n\n{esc.get('reason', '')}\n\n"
           f"## Recommended next step\n\n{esc.get('recommendation', '')}\n")
    with (home / "memory" / "usage.jsonl").open("a", encoding="utf-8") as fh, (folder / "ledger.jsonl").open("a", encoding="utf-8") as own:
        done = stages[:upto] or stages[:1]
        parts = [("claude-opus-5-5", s, r, w) for s, r, w in (("contract", "spec_writer", .16), ("build", "builder", .42), ("final_review", "final_reviewer", .12)) if s in done]
        parts += [("claude-sonnet-5-5", s, r, w) for s, r, w in (("review", "reviewer", .13), ("remediate", "remediator", .11), ("verify", "debugger", .06)) if s in done]
        whole = {m: sum(p[3] for p in parts if p[0] == m) for m in ("claude-opus-5-5", "claude-sonnet-5-5")}
        for i, (model, step, role, weight) in enumerate(parts):
            share = (.7 if "opus" in model else .3) * weight / whole[model]
            when = (created + timedelta(minutes=5 + i)).replace(tzinfo=None).isoformat(timespec="seconds")
            call = {"role": role, "stage": step, "model": model, "truncated": step == "verify", "input_tokens": 12000, "cached_input_tokens": 31000,
                    "output_tokens": 3000, "cost_usd": round(cost * share, 4)}
            fh.write(json.dumps({"ts": when, "run_id": rid, "mock": False, **call}) + "\n")
            own.write(json.dumps({"ts": when, "run_id": rid, "provider": "anthropic", **call}) + "\n")


def _key_code(folder: Path, new: bool) -> None:
    """A little code for two versions of the pretend Key, so there is something to compare."""
    _w(folder / "requirements.txt", "discord.py>=2.3\n")
    _w(folder / "config.toml", f"[meals]\ndays = 7\nsnack_repeat_days = 7\n\n[shopping]\nstore = \"Costco\"\nwrite_handoff = {'true' if new else 'false'}\n"
       + ("handoff_file = \"data/cart_handoff.json\"\n" if new else ""))
    _w(folder / "key" / "planner.py", '"""Plans the week."""\n\n\ndef plan(days, recipes):\n    chosen = []\n    for day in range(days):\n        chosen.append(recipes[day % len(recipes)])\n    return chosen\n')
    _w(folder / "key" / "shopping.py", '"""Turns a plan into a shopping list."""\n\nimport json\nfrom pathlib import Path\n\n\ndef shopping_list(plan):\n    items = {}\n    for meal in plan:\n        for name, amount in meal["needs"].items():\n            items[name] = items.get(name, 0) + amount\n    return items\n'
       + ("\n\ndef write_handoff(items, path):\n    \"\"\"Leave the approved list where the owner's cart helper can read it. Nothing is ordered.\"\"\"\n    path = Path(path)\n    tmp = path.with_suffix(\".tmp\")\n"
          "    tmp.write_text(json.dumps({\"version\": 1, \"items\": items}, indent=1), encoding=\"utf-8\")\n    tmp.replace(path)\n    return path\n" if new else ""))
    _w(folder / "tests" / "test_shopping.py", 'from key.shopping import shopping_list\n\n\ndef test_amounts_add_up():\n    plan = [{"needs": {"eggs": 2}}, {"needs": {"eggs": 3}}]\n    assert shopping_list(plan) == {"eggs": 5}\n'
       + ('\n\ndef test_handoff_is_complete_or_absent(tmp_path):\n    from key.shopping import write_handoff\n    out = write_handoff({"eggs": 5}, tmp_path / "cart.json")\n    assert out.exists() and not list(tmp_path.glob("*.tmp"))\n' if new else ""))


_WORK = {
    "Zapp": ["prices read for 6 coins", "no signal, nothing to do", "practice buy filled, $20.00", "watch list saved"],
    "Meowth": ["account read, 2 holdings", "outside the trading window", "2 orders wait for approval", "desk file written"],
    "Key": ["meal plan posted for tomorrow", "food log saved", "shopping list built, 14 items", "window over, stopping"],
    "Morpheus": ["practice run finished", "prices read for 3 options", "result written", "sleeping 10 minutes"],
    "NineS": ["place found from the phone", "itinerary saved", "answered a question in 4.4 s", "map tiles read from the cache"],
}


def _daily_log(name: str, until: datetime) -> str:
    """Forty ordinary lines, ten minutes apart, the newest at `until`; NineS also has a real error among them."""
    lines = []
    for i in range(40):
        when = until - timedelta(minutes=10 * (39 - i))
        bad = name == "NineS" and i == 37
        lines.append(f"{when:%Y-%m-%d %H:%M:%S} {'ERROR' if bad else 'INFO'} {name.lower()}.main: "
                     + ("map server did not answer in 10 s; used the saved map" if bad else _WORK[name][i % 4]))
    return "\n".join(lines) + "\n"


def _stay_inside(config: Path) -> None:
    """The settings are a copy of the real ones, and those may name the real folders for backups, builds and memory. Here they are the
    demo's own, or its backups would land between the real ones."""
    for name, folders in (("claudia.toml", {"backups_dir": "", "triumvirate_runs_dir": ""}),
                          ("triumvirate.toml", {"output_root": "..", "guides_dir": "../Guides", "runs_dir": "../Triumvirate_runs", "memory_dir": "memory"})):
        try:
            text = files.text(config / name)
        except (OSError, ValueError):
            continue
        for key, folder in folders.items():
            text = re.sub(rf"(?m)^[ \t]*{key}[ \t]*=[^\r\n]*", f'{key} = "{folder}"' if folder else "", text)
        (config / name).write_text(text, encoding="utf-8", newline="")


def build(root: Path, now: datetime | None = None) -> Path:
    """Write the pretend fleet into `root` (an empty or new folder). Returns Claudia's home inside it."""
    root = Path(root)
    now = now or datetime.now(timezone.utc)
    if root.exists() and any(root.iterdir()) and not (root / MARK).is_file():
        raise ValueError(f"{root} is not empty and is not a demo folder; nothing was written.")
    root.mkdir(parents=True, exist_ok=True)
    _w(root / MARK, "This folder holds Claudia's pretend demo fleet. It is safe to delete.\n")
    from claudia import __version__
    home = root / "Claudia"
    shutil.copytree(PACKAGE_ROOT / "config", home / "config", dirs_exist_ok=True)
    _stay_inside(home / "config")
    for d in ("logs", "memory", "evolve", "proposals/queue", "inbox/done"):
        (home / d).mkdir(parents=True, exist_ok=True)
    reg = []
    for name, (h, code, version, age) in AGENTS.items():
        version = version or __version__
        (root / code).mkdir(parents=True, exist_ok=True)
        if name != "Claudia":
            _w(root / h / "CURRENT", Path(code).name + "\n")
        beat((root / h if name in ("Meowth", "Claudia") else root / code) / "health.json", version, 5.0 if age is None else age, now)
        reg.append(f"[agents.{name}]\nfolder = '{root / h}'\nstart_command = ['{root / h / 'start.bat'}']\nchannel_id = 1\nbot_user_id = 1\n"
                   f"tier_floor = {2 if name in ('Zapp', 'Meowth', 'Claudia') else 1}\nside_effect_tier = {2 if name in ('Zapp', 'Meowth') else 1}\n"
                   f"version = \"{version}\"\n" + ("" if name == "Claudia" else f"log_path = \"logs/{name.lower()}.log\"\n"))
    _w(home / "config" / "agents.toml", "\n".join(reg) + "\n[agents.NineS.metric_sources.reply_seconds]\npath = \"logs/metrics.jsonl\"\n"
       "direction = \"lower\"\n\n[agents.Key.metric_sources.repeat_suggestions]\npath = \"logs/metrics.jsonl\"\ndirection = \"lower\"\n\n[agents.NineS.editable.summary_lines]\nfile = \"settings.json\"\ntype = \"int\"\nmin = 1\nmax = 20\n")
    _j(root / "NineS" / "settings.json", {"summary_lines": 12})
    (root / "Zapp" / "releases" / "Zapp_v6.1.0").mkdir(parents=True, exist_ok=True)
    watching(root)
    for old in ("NineS_v2.9.0", "Key_v2.2.0"):
        (root / old).mkdir(exist_ok=True)
    built = root / "Key_v2.4.0"
    _key_code(root / "Key_v2.3.0", False)
    _key_code(built, True)
    _j(built / "docs" / "RELEASE_MANIFEST.json", {"agent": "Key", "run_id": "20261222-101500-key", "version": "2.4.0"})
    local = now.astimezone()
    h = (local + timedelta(hours=3)).replace(minute=0)
    _w(root / "_schedules" / "agent_schedule.toml",
       f"version = 1\n\n[Key]\non = [\"{h:%H:%M}-{(h + timedelta(minutes=30)):%H:%M}\"]\n\n[Morpheus]\nevery_minutes = 10\nallow_minutes = 20\n")
    # Key's last heartbeat: the end of yesterday's window, so it is calmly off now
    beat(root / "Key_v2.3.0" / "health.json", "2.3.0", (local - (h - timedelta(hours=23, minutes=31))).total_seconds(), now)
    _uptime(home, now)
    # what the trading agents publish
    partners = root / "fleet" / "partners"
    _j(partners / "desk_Zapp.json", {"agent": "Zapp", "time": now.timestamp() - 9, "desk": {
        "version": "6.2.0", "mode": "practice", "strategy": "breakout", "in_positions_usd": 640.0, "cash_to_spend_usd": 360.0,
        "today": {"realized_usd": 4.2, "buys": 2}, "last_7_days_realized_usd": 11.5, "buying_blocked_because": None, "btc_usd": 50000.0,
        "coins_watched": 40, "owners_limits": {"budget_usd": 1000.0, "max_order_usd": 100.0, "max_buys_per_day": 10, "daily_loss_limit_pct": 3.0},
        "positions": [{"coin": "AAA", "usd": 340.0, "pnl_pct": 2.4}, {"coin": "BBB", "usd": 300.0, "pnl_pct": -1.1}],
        "last_closed_trades": [{"coin": "CCC", "pnl_usd": 4.2, "why": "Target reached"}]}})
    _j(partners / "desk_Meowth.json", {"agent": "Meowth", "time": now.timestamp() - 60, "desk": {
        "version": "1.10.0", "mode": "practice", "not_trading_because": None, "buying_power_usd": 120.0, "invested_usd": 1880.0,
        "equity_usd": 2000.0, "lifetime_income_usd": 6.4, "open_orders": 0, "waiting_for_owners_approval": 2,
        "next_rebalance": "first trading day of the month", "next_trading_window": "next weekday 10:00-12:30 New York time",
        "positions": [{"fund": "FUNDA", "usd": 900.0}, {"fund": "FUNDB", "usd": 980.0}],
        "owners_limits": {"max_order_usd": 100.0, "max_orders_per_day": 10}}})
    _w(partners / "changes.jsonl", json.dumps({"time": now.timestamp() - 7200, "agent": "Zapp", "changes": {"cooldown_minutes": 45},
                                               "before": {"cooldown_minutes": 30}, "why": "three quick losses in a row"}) + "\n")
    _j(root / "fleet" / "chat_budget.json", {"day": f"{local:%Y-%m-%d}", "by_agent": {"Zapp": {"calls": 11, "usd": 0.06}, "NineS": {"calls": 4, "usd": 0.02}}})
    day = lambda n: f"{now - timedelta(days=n):%Y-%m-%d}"  # noqa: E731
    _w(root / "Zapp" / "CHANGELOG.md", f"- v6.2.0 | {day(5)} | Zapp 6.2.0 (built in Claude chat; calmer entries after a losing day)\n"
       f"- v6.1.0 | {day(19)} | Zapp 6.1.0 (built in Claude Code; the window opens twice as fast)\n- settings | {day(8)} | hourly checks switched on\n")
    _w(root / "Meowth" / "Meowth_v1.10.0" / "app.py", "print('pretend')\n")
    _w(root / "Meowth" / "CHANGELOG.md", f"- v1.10.0 | {day(9)} | Meowth 1.10.0 (built in Claude chat; clearer approval screen)\n")
    _w(root / "NineS" / "CHANGELOG.md", f"- v2.10.0 | {day(11)} | P{now - timedelta(days=12):%Y%m%d}-5b2e90 | warm the map cache at 6 AM\n"
       f"- v2.9.0 | {day(27)} | project-thread-7 | day plans can be shared\n")
    _w(root / "Key" / "CHANGELOG.md", f"- v2.3.0 | {day(3)} | P{now - timedelta(days=4):%Y%m%d}-64d1c2 | no repeated snacks within a week\n")
    _w(root / "Morpheus" / "CHANGELOG.md", f"- v1.2.0 | {day(15)} | Morpheus 1.2.0 (built in Claude chat; joins the meeting room)\n")
    _w(root / "NineS" / "logs" / "metrics.jsonl", "\n".join(json.dumps(
        {"ts": (now - timedelta(hours=4 * i + 1)).timestamp(), "metric": "reply_seconds",
         "seconds": round((3.2 if i < 66 else 5.6) + (i * 7 % 11) / 5 + (i * i % 13) / 9 + (7.5 if i in (52, 53, 54) else 0), 1)}) for i in range(108)))
    _w(root / "NineS" / "logs" / "nines.log.1", "\n".join(
        f"{local - timedelta(hours=4 * i + 1, minutes=1):%Y-%m-%d %H:%M:%S},000 WARNING nines.maps: ReadTimeout from the map server" for i in (54, 53, 52)) + "\n"
        # the two earlier outages of the week end the same way
        + "".join(f"{local - gone - timedelta(minutes=m):%Y-%m-%d %H:%M:%S},000 {line}\n" for gone in (timedelta(days=5, hours=12), timedelta(days=2, hours=5)) for m, line in (
            (14, "INFO nines.main: answered a question about the museum"), (9, "INFO nines.main: loading the day map"),
            (7, "ERROR nines.main: map server did not answer in 10 s; used the saved map"), (6, "INFO nines.main: reading the saved map")))
        + "".join(f"{local - timedelta(days=d, hours=h):%Y-%m-%d %H:%M:%S},000 ERROR nines.main: map server did not answer in 10 s; used the saved map\n"
                  for d, h in ((13, 1), (10, 3), (8, 2), (6, 4), (4, 14), (4, 15), (3, 5), (3, 6), (3, 7), (1, 2), (1, 5), (1, 6), (1, 20), (1, 21))))
    _w(root / "Key" / "logs" / "metrics.jsonl", "\n".join(json.dumps(
        {"ts": (now - timedelta(hours=8 * i + 2)).timestamp(), "metric": "repeat_suggestions", "value": (i * 5 % 4 if i < 9 else 1 + i * 7 % 5)}) for i in range(30)))
    for name, (h, _, _, age) in AGENTS.items():
        if name != "Claudia":
            old = 5 if age is None else age
            _w(root / h / "logs" / f"{name.lower()}.log", _daily_log(name, local - timedelta(seconds=old)))
            os.utime(root / h / "logs" / f"{name.lower()}.log", (now.timestamp() - old,) * 2)
    # a problem Key only has since 2.3.0
    _w(root / "Key" / "logs" / "key.log.1", "".join(f"{local - timedelta(hours=h):%Y-%m-%d %H:%M:%S} WARNING key.plan: the same snack twice in one week: apple slices\n" for h in (
        214, 192, 191, 167, 143, 142, 119, 95, 94)) + "".join(f"{local - timedelta(hours=h):%Y-%m-%d %H:%M:%S} {line}\n" for h, line in (
        (190, "INFO key.main: planned the week"), (166, "INFO key.main: read the pantry list"), (67, "INFO key.main: planned the week"),
        (66, "ERROR key.snacks: could not read the list of recent snacks"), (43, "ERROR key.snacks: could not read the list of recent snacks"),
        (42, "INFO key.main: planned the week"), (21, "ERROR key.snacks: could not read the list of recent snacks"))))
    # two agents that are still being made
    scout = root / "Scout"
    _j(scout / "shell.json", {"name": "Scout", "role": "Finds weekend flight deals from nearby airports", "status": "data/status.json",
                              "show": [{"label": "Deals today", "file": "data/status.json", "key": "deals.today"}], "stop_file": "STOP"})
    _j(scout / "data" / "status.json", {"deals": {"today": 3, "best_price_usd": 148}, "airports": ["SFO", "OAK"], "api_key": "never-shown"})
    _w(scout / "start_scout.bat", "@echo This is the demo.\n")
    _w(scout / "README.md", "# Scout\nFinds weekend flight deals.\n")
    _w(scout / "pyproject.toml", "[project]\nname = \"scout\"\nversion = \"0.3.0\"\n")
    _w(scout / "scout.py", "print('demo')\n")
    beat(scout / "health.json", "0.3.0", 5.0, now)
    _w(scout / "logs" / "scout.log", "".join(f"{(local - timedelta(minutes=30 * (5 - i))):%Y-%m-%d %H:%M:%S} INFO scout: {m}\n" for i, m in enumerate(
        ["looked at 2 airports", "1 deal under $200", "looked at 2 airports", "nothing new", "looked at 2 airports", "2 deals under $200"])))
    _w(root / "Kelevra" / "kelevra_v0.6.py", "print('demo')\n")
    _w(root / "Kelevra" / "MOVED_TO_MAC_MINI.txt", f"Kelevra moved to the Mac mini on {now - timedelta(days=4):%Y-%m-%d} 12:32.\nDo not start it on this PC: it would run twice. (Made up for the demo.)\n")
    _w(root / "Bookshelf_v0.1.0" / "README.md", "# Bookshelf\nKeeps a reading list.\n")
    _w(root / "Bookshelf_v0.1.0" / "bookshelf.py", "print('demo')\n")
    _j(root / "Bookshelf_v0.1.0" / "settings.json", {"shelf_size": 20, "library_api_key": "-".join(("made", "up", "4demo2show", "1not2a3key"))})
    _w(root / "Bookshelf_v0.1.0" / ".env", "# made up for the demo\n")
    for agent, version, mb in (("NineS", "2.10.0", 2.6), ("NineS", "2.9.0", 2.4), ("NineS", "2.8.0", 2.4), ("NineS", "2.7.0", 2.1), ("Key", "2.3.0", 1.2), ("Key", "2.2.0", 1.1), ("Key", "2.1.0", .9)):
        parts = root / f"{agent}_v{version}" / ".venv" / "parts.dat"       # what a version weighs, so that the disk page has something to count
        parts.parent.mkdir(parents=True, exist_ok=True)
        with open(parts, "wb") as fh:
            fh.truncate(int(mb * 1024 ** 2))
        if version in ("2.8.0", "2.7.0", "2.1.0"):                       # long gone: older than what the history shows
            long_ago = (now - timedelta(days=70)).timestamp()
            os.utime(parts.parent, (long_ago, long_ago))
            os.utime(parts.parent.parent, (long_ago, long_ago))
    # Claudia's own records
    _w(home / "notes" / "Key.txt", "Leave the shopping list as it is. New recipes are welcome.\n")
    for d in proposals(now):
        _j(home / "proposals" / "queue" / f"{d['id']}.json", d)
    _j(home / "state.json", {"frozen": False, "in_flight": None, "evolve_history": [
        {"agent": "Key", "ts": _iso(now - timedelta(days=2)), "cost": 1.9}, {"agent": "Morpheus", "ts": _iso(now - timedelta(days=1.5)), "cost": 2.4}],
        "graduation": {}, "last_run": {}, "deploys_in_progress": [], "blocked_agents": [], "graduated_pending": {}})
    deploys: dict[str, list] = {}
    for agent, old, new, days, ok in (("NineS", "2.8.0", "2.9.0", 27, True), ("Key", "2.1.0", "2.2.0", 22, True), ("Zapp", "6.0.0", "6.1.0", 19, True),
                                      ("NineS", "2.9.0", "2.10.0", 14, False), ("NineS", "2.9.0", "2.10.0", 11, True), ("Key", "2.2.0", "2.3.0", 3, True)):
        deploys.setdefault(agent, []).append({"from": f"{agent}_v{old}", "to": f"{agent}_v{new}", "old_version": old, "new_version": new,
                                              "backup": str(root / "backups" / agent / f"{agent}_v{old}.zip"), "proposal_id": None, "tier": 1,
                                              "ts": _iso(now - timedelta(days=days)), "ok": ok,
                                              **({} if ok else {"reason": "no heartbeat within 15 minutes"})})
    _j(home / "evolve" / "deploys.json", deploys)
    for agent, version, days in (("Key", "2.1.0", 22), ("Key", "2.2.0", 3), ("NineS", "2.8.0", 27), ("NineS", "2.9.0", 14), ("NineS", "2.9.0", 11), ("Zapp", "6.0.0", 19), ("Cerberus", "1.4.0", 60)):
        p = root / "backups" / agent / f"{agent}_v{version}_{now - timedelta(days=days):%Y-%m-%d_%H%M%S}.zip"
        p.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(p, "w", zipfile.ZIP_DEFLATED) as z:
            for name in ("README.md", "CHANGELOG.md", "app.py", "settings.example.json"):
                z.writestr(name, f"{agent} {version}, made up for the demo\n" * 400)
        if (agent, version) == ("NineS", "2.8.0"):                       # one that was cut short
            p.write_bytes(p.read_bytes()[:-60])
    _w(home / "logs" / "usage.jsonl", "\n".join(json.dumps(
        {"ts": _iso(now - timedelta(hours=7 * i + 1)), "stage": ("answer", "triage", "scribe", "meeting")[i % 4], "model": "claude-sonnet-5-5",
         "input_tokens": 2100, "output_tokens": 260, "cost": round(0.006 + (i % 5) * 0.004, 4)}) for i in range(60, -1, -1)) + "\n")
    _w(home / "memory" / "usage.jsonl", "")
    _run(root, home, now, "20261222-101500-key", "Key", "2.4.0", "done", "done", 1.9, 2.0, release_dir=str(built), found=(0, 1, 2))
    _run(root, home, now, "20261223-184200-morpheus", "Morpheus", "1.3.0", "escalated", "verify", 2.4, 1.5, found=(1, 2, 1), escalation={
        "reason": "Two tests about the daily line still fail after three repair rounds.",
        "recommendation": "Say which time zone the day ends in, then resume.", "time": f"{day(1)}T19:20:00"})
    _run(root, home, now, "20261212-090000-nines", "NineS", "2.10.0", "done", "done", 2.35, 12.2, found=(0, 0, 1))
    pilot = PACKAGE_ROOT / "benchmarks" / "pilot_tier1.json"
    if pilot.is_file():
        plan = json.loads(pilot.read_text(encoding="utf-8"))
        _j(root / "Triumvirate_runs" / "specs" / "20261224-201500-rainwatch.json", {"spec": {**plan, "name": "RainWatch", "package": "rainwatch", "version": "1.0.0",
            "summary": "Tells you an hour before it rains when you are away from home. Reads the forecast every 30 minutes and never sends more than two messages a day."}})
    _j(home / "memory" / "lessons.json", [
        {"lesson": "State the time zone in the contract whenever a feature runs once a day.", "area": "contract", "count": 2, "source_run": "20261223-184200-morpheus"},
        {"lesson": "Write files through a temporary file and a rename.", "area": "build", "count": 3, "source_run": "20261212-090000-nines"}])
    said = [("claudia", "discord", "Good morning. Five agents are fine. NineS has not answered for over an hour.", 62),
            ("owner", "app", "!queue", 41), ("claudia", "app", "Two proposals are waiting for you: one for NineS and one for Zapp.", 41),
            ("owner", "app", "Why is NineS not answering?", 38),
            ("claudia", "app", "Its heartbeat stopped over an hour ago, soon after its map server failed to answer. A restart from the Fleet page usually brings it back.\nSource: the agents' health.json files; NineS's status and log", 38)]
    _w(home / "logs" / "said.jsonl", "".join(json.dumps({"ts": _iso(now - timedelta(minutes=m)), "who": who, "via": via, "kind": "message", "text": t, **({"usd": .0021} if m == 38 and who == "claudia" else {})}) + "\n"
                                             for who, via, t, m in said))
    _w(home / "logs" / "claudia.log", "".join(f"{(local - timedelta(minutes=70 - i)):%Y-%m-%d %H:%M:%S},000 {lv} {src}: {msg}\n" for i, (lv, src, msg) in enumerate([
        ("INFO", "claudia.bot", "connected to Discord"), ("INFO", "claudia.watch", "6 agents found"),
        ("WARNING", "claudia.watch", "NineS: no heartbeat for 5 minutes"), ("INFO", "claudia.triage", "2 proposals scored"),
        ("ERROR", "claudia.discord_io", "could not post to #break_room (missing permission); the line went to #claudia"),
        ("INFO", "claudia.meeting", "took a seat in the meeting room")])))
    _w(home / "logs" / "discord.json", json.dumps({"ok": True, "why": ""}))
    _w(home / ".env", "OWNER_DISCORD_ID=1\nCLAUDIA_MODEL=\nDRY_RUN=0\nCLAUDIA_MEETING_ROOM=1\nDISCORD_BOT_TOKEN=\nANTHROPIC_API_KEY=\n")
    return home


def watching(root: Path) -> None:
    """What watches over the pretend Zapp writes that it is there."""
    now = time.time()
    _j(root / "Zapp" / "data" / "supervisor.json", {"mode": "paper", "since": now - 86400, "state": "running", "message": "Zapp runs.", "heartbeat": now, "pid": 4240, "child_pid": 4242})


class NoModel:
    """In place of the AI model: whatever asks for one in the demo is told no, before anything leaves the computer."""
    model, provider, free = "", "demo", False

    def complete(self, _system: str, _prompt: str, _max_tokens: int):
        from claudia.llm import LLMError
        raise LLMError("This is the demo, so no AI model is called.")


class Engine:
    """Plays the running Claudia for the demo: heartbeats, the inbox and pretend builds, all in one folder."""

    def __init__(self, home: Path, *, step_s: float = 2.5, phone_port: int = 0):
        home = Path(home)
        if not (home.parent / MARK).is_file():
            raise ValueError("the demo engine only runs on a demo folder")
        self.home, self.root, self.step_s = home, home.parent, step_s
        self.stop_event = threading.Event()
        self.leaving, self.zapp_off = 0.0, False
        self.back: dict[str, int] = {}                # restarted: name -> its new process number
        self.listening = True                 # tests switch this off to play "Claudia is not running"
        self.threads: list[threading.Thread] = []
        self.ctx = self._context()
        from claudia import inuse, phone, restarts
        self.ctx.trial, self.ctx.leave = lambda _home: "", lambda: restarts.resume(self.ctx)       # her own restart is acted out too
        inuse.write(self.home, self.ctx.settings, pid=4242)
        self.phone = phone.Link(self.ctx, self.home, address=lambda: "127.0.0.1", inside=lambda ip: ip.startswith("127."), port=phone_port)

    def _context(self):
        from claudia import commands, config
        from claudia.process import ProcessControl

        os.environ.update({"CLAUDIA_HOME": str(self.home), "OWNER_DISCORD_ID": "1", "FLEET_BUDGET_DIR": str(self.root / "fleet"),
                           "CLAUDIA_MEETING_ROOM": "0", "DRY_RUN": "0"})
        for key in ("DISCORD_BOT_TOKEN", "OPENAI_API_KEY", "GEMINI_API_KEY", "GOOGLE_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
            os.environ.pop(key, None)
        os.environ["ANTHROPIC_API_KEY"] = "demo-not-a-key"    # so "is the key set?" says yes; no call is ever made
        settings = config.load_settings(self.home)
        settings.dry_run = False                                # writes go to the demo folder only
        ctx = commands.build_context(settings)
        ctx.ledger.adapter = NoModel()
        ctx.proc = ProcessControl(dry_run=True)                 # never starts or stops a program
        ctx.background = self._pretend                          # never runs a real build or deploy
        return ctx

    def _pretend(self, fn, name: str) -> None:
        """Act out a build, deploy or rollback instead of running it."""
        kind, _, target = name.partition("-")
        if kind == "evolve":
            self._spawn(lambda: self._walk(target, [("building", 1), ("built", 2)]))
        elif kind == "deploy":
            self._spawn(lambda: self._walk(target, [("deploying", 0), ("shipped", 2)]))
        elif kind == "resume":
            self._spawn(lambda: self._walk(target, [("building", 0), ("built", 2)]))
        elif kind == "restart":
            self._spawn(lambda: self._come_back(target, fn))

    def _come_back(self, name: str, watch) -> None:
        """An agent that was restarted reports again after a few seconds, as another process."""
        if self.stop_event.wait(2 * self.step_s):
            return
        self.back[name] = 5000 + int(time.time()) % 60000
        if name == "Claudia":
            from claudia import inuse
            from claudia.config import load_settings
            inuse.write(self.home, load_settings(self.home), pid=self.back[name])
        watch()

    def _walk(self, pid: str, steps) -> None:
        from claudia import inbox
        for status, wait in steps:
            if self.stop_event.wait(wait * self.step_s):
                return
            try:
                p = self.ctx.store.load(pid)
                p.set_status(status, "demo")
                self.ctx.store.save(p)
            except (KeyError, ValueError, OSError):
                return
            if status in ("built", "shipped"):
                inbox.record(self.home, "claudia", f"{pid}: {'the new version is built and waiting for you to switch it on' if status == 'built' else 'switched on; I measure the result in 7 days'}. (demo)", via="discord")

    def _spawn(self, fn) -> None:
        t = threading.Thread(target=fn, daemon=True, name="claudia-demo")
        self.threads.append(t)
        t.start()

    @staticmethod
    def _answer(text: str, ctx) -> str:
        return ("This is the demo, so no AI model is called. In the real app I answer from the agents' own files, "
                "for example: \"Key is off until this evening, as planned. NineS has not answered for over an hour.\"")

    def tick(self) -> None:
        from claudia import __version__, inbox
        if not self.listening:
            return
        for name, (h, code, version, age) in AGENTS.items():
            if (age is None or name in self.back) and not (name == "Zapp" and self.zapp_off):
                beat((self.root / h if name in ("Meowth", "Claudia") else self.root / code) / "health.json", version or __version__, 0.0, pid=self.back.get(name, 4242))
        beat(self.root / "Scout" / "health.json", "0.3.0", 2.0)
        self._zapp_obeys()
        inbox.process(self.ctx, self.home, run_question=self._answer)
        self.phone.look()

    def _zapp_obeys(self) -> None:
        """Zapp notices its stop switch, finishes its step and shuts down, and its supervisor writes that down."""
        data = self.root / "Zapp" / "data"
        request, now = data / "control" / "stop.request", time.time()
        if not self.zapp_off and not self.leaving:
            watching(self.root)
        if request.exists():
            self.leaving = now
            request.unlink()
        if self.leaving and now - self.leaving > self.step_s:
            self.leaving, self.zapp_off = 0.0, True
            _j(data / "supervisor.json", {"mode": "paper", "since": now - 86400, "state": "stopped", "message": "Stopped on request.", "heartbeat": now, "pid": 4242, "child_pid": None})

    def start(self) -> "Engine":
        def loop():
            while not self.stop_event.is_set():
                try:
                    self.tick()
                    for p in self.ctx.store.by_status("approved"):
                        if not self.ctx.limits.frozen() and p.history and p.history[-1].get("note") != "demo":
                            p.history[-1]["note"] = "demo"
                            self.ctx.store.save(p)
                            self._pretend(None, f"evolve-{p.id}")
                except Exception:  # noqa: BLE001 - the pretend Claudia must not die on a half-written file
                    pass
                self.stop_event.wait(0.4)
        self._spawn(loop)
        from claudia import __version__, one
        try:
            self.held = one.hold(self.home, __version__, 0)
        except one.Already:
            self.held = None
        return self

    def stop(self) -> None:
        self.stop_event.set()
        for t in self.threads:
            t.join(timeout=2)
        self.phone.stop()
        if getattr(self, "held", None):
            self.held.close()


def temporary() -> Path:
    """A fresh demo fleet in the system's temporary folder. Returns Claudia's home in it."""
    return build(Path(tempfile.mkdtemp(prefix="claudia_demo_")) / "Fleet")

