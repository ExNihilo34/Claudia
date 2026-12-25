# Claudia

Claudia is a supervisor for a small fleet of personal AI agents that run on one Windows PC and talk on
Discord. She watches every agent, keeps track of every change made to them, and can build improved versions
of an agent with a built-in three-model builder (Claude, ChatGPT and Gemini). She never trades, never buys
anything, and never edits an agent's code directly: every change is a new, versioned folder that the owner
approves.

> **Status:** a personal project, published as-is. It was written for one owner's fleet (agents called
> Zapp, Meowth, Morpheus, NineS and Key) and some status cards are tailored to those agents. The design is
> general and the code is tested, but expect to adapt it to your own agents.

## What she does

| Job | In short |
| --- | --- |
| **Watches the fleet** | Reads each agent's own files every minute (`CURRENT`, `health.json`, changelog) and posts in Discord when an agent goes quiet, comes back, or starts running a different version. |
| **Tracks changes** | Every change to every agent, wherever it was made (by hand, by an installer, by the agent's own settings, or by her), with where it came from. |
| **Evolve pipeline** | Reads improvement ideas from the agents' `#break-room` chat (Scribe), sorts them by risk (Triage), asks the owner, has the builder make a new version, deploys it with a backup, waits for a fresh heartbeat, and rolls back by herself if none comes. Then she measures the result for 7 days, and only calls it better or worse when the evidence is solid (enough readings, more than chance, not one freak day). |
| **Agent builder** | The `triumvirate` package: plan a new agent in a conversation with three models, see a cost estimate, then build, review, test and package it. |
| **Meeting room** | Takes a seat in `#meeting_room`, where the agents talk things over. She can talk, advise and write proposals; nothing said there can change anything. |
| **Her window** | A native desktop window for all of it: what needs you, the fleet, proposals, the builder, history, spending, logs and settings. |
| **Emergency stop** | For the two trading agents only: sets each agent's own off switch. It stops; it never sells and never restarts. |

## Safety rules (enforced in code)

- Owner-only commands are checked against `OWNER_DISCORD_ID`.
- Changes are sorted into risk tiers by the files they touch (`config/tiers.toml`). Anything that touches
  money, orders or a broker is Tier 2 and always waits for the owner.
- `config/locked.toml` lists files no automated job may ever touch: keys, `.env` files, trading risk
  settings, and Claudia's own code and settings. It can only be edited by hand.
- Hard spending caps: per build, per week, and for her own model use per month.
- `DRY_RUN=1` rehearses everything (builds, deploys, restarts, stops) without doing it.
- Secrets are only read from `.env`, are scrubbed from anything sent to a model, and are hidden from tests.

## What you need

- Windows 10 or 11 and **Python 3.11 or newer** (python.org, tick "Add python.exe to PATH").
- A **Discord bot** for Claudia and a Discord server with the channels `#claudia` and `#break-room`
  (`#meeting_room` is optional).
- An **Anthropic API key** for Claudia's own replies. The builder and the Evolve pipeline also need an
  **OpenAI** and a **Gemini** key (every build uses all three). Without those two she still watches the fleet.

## Quick start

1. Download or clone this repository into a folder of its own inside a parent folder for your agents, for
   example `C:\Agents\Claudia`. Claudia keeps some things next to her own folder: build runs
   (`Triumvirate_runs`), user guides (`Guides`), deploy backups, and each agent the builder makes.
2. Double-click **`setup_and_test.bat`**. It creates a private Python environment in `.venv` and runs every
   test offline (no keys, no cost). It should end with `ALL TESTS PASSED`.
3. Copy **`.env.example`** to **`.env`** and fill it in. Keep `DRY_RUN=1` for now.
4. Copy **`config/agents.example.toml`** to **`config/agents.toml`** and describe your agents.
5. Double-click **`claudia_doctor.bat`**. It lists anything that is still missing.
6. Double-click **`start_claudia.bat`**, then type `!help` in `#claudia`.

Your agents should write a heartbeat file so Claudia can tell they are alive: see
[`docs/HEARTBEAT_PATCH.md`](docs/HEARTBEAT_PATCH.md).

## Using her

**In her window:** double-click `claudia_app.bat`. `claudia_app.bat --demo` opens it on a made-up fleet in a
temporary folder, so you can try every button with nothing real behind it. F1 lists the keyboard shortcuts.
The window is drawn with Qt (PySide6, LGPL); it uses no browser and opens no port.

**In Discord (`#claudia`):** `!fleet`, `!changes`, `!problems`, `!today`, `!week`, `!month`, `!backups`, `!backup`,
`!builds`, `!meeting`, `!queue`, `!status`, `!usage`, `!whatsnew`, and for the owner `!approve`, `!reject`,
`!evolve <agent>: <request>`, `!set`, `!restart`, `!freeze`, `!unfreeze`, `!deploy`, `!rollback`, `!estop`.
`!help` lists them all.

**From the command line** (in this folder):

```
.venv\Scripts\python.exe -m claudia fleet | changes | builds | doctor | bot
.venv\Scripts\python.exe -m claudia app [--demo] [--page builder]
```

**The builder on its own:** `start_triumvirate.bat` (chat in a console window), `start_triumvirate_ui.bat`
(in Claudia's window), `demo_offline.bat` (a free practice run with pretend models). Its full guide is
[`Triumvirate_User_Guide.txt`](Triumvirate_User_Guide.txt); its settings, model choices and weekly caps are in
`config/triumvirate.toml`.

## Files

| Path | What it is |
| --- | --- |
| `claudia/` | Claudia herself: Discord bot, supervisor, Evolve pipeline, deployer, meeting-room seat. |
| `claudia_desktop/` | Her window. `core.py` reads the fleet and talks to her inbox (no drawing); `pages/` has one file per page. |
| `triumvirate/` | The built-in agent builder. |
| `config/` | Her settings: `claudia.toml` (caps, model, schedule), `tiers.toml`, `locked.toml`, `triumvirate.toml`, and your `agents.toml`. |
| `tests/`, `evals/heldout/` | `unit`, `acceptance` and held-out checks (Claudia), `desktop` (her window) and `builder` (the builder). All offline. |
| `docs/` | How to add the heartbeat to an agent, and `ROADMAP.md`: what each weekly iteration changed and what is next. |
| `tools/` | `speed_check.py`: the yardstick each iteration uses to prove it got faster. |
| `.env` | Your keys and ids. Never committed (see `.gitignore`). |
| `logs/`, `state.json`, `memory/`, `proposals/` | Created while she runs. Never committed. |

By default the agents' shared files (chat budget, meeting room) live in `C:\AI Agent\fleet`; set
`FLEET_BUDGET_DIR` in `.env` to use another folder. Deploy backups and builder runs go next to Claudia's folder
unless `config/claudia.toml` says otherwise. If you move the builder runs, set `triumvirate_runs_dir` in
`config/claudia.toml` and `runs_dir` in `config/triumvirate.toml` to the same folder.

## Tests

```
setup_and_test.bat
```

or by hand: `python -m pytest tests/unit tests/acceptance tests/desktop evals/heldout --import-mode=importlib` and
`python -m pytest tests/builder --import-mode=importlib` (the builder's
tests take a few minutes). Expected: 453 passed with 1 skipped, and 255 passed with 1 skipped off Windows.

## Disclaimer

This software comes with no warranty (see [LICENSE](LICENSE)). It can start and stop programs on your PC and
spend money on model APIs within the caps you set. It is not financial software: it does not trade, but it
supervises agents that may. Use `DRY_RUN=1` until you trust your setup.

## License

MIT. See [LICENSE](LICENSE).
