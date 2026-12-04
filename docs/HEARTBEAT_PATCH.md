# Heartbeat patch for your agents

Claudia's Deployer decides whether a new version of an agent is healthy by
watching that agent's `health.json` file. After every deploy she restarts the
agent and waits up to **15 minutes** for a heartbeat that is newer than the
restart. If none appears, she **rolls the agent back** to the previous version.

**Apply this patch to every agent before its first deploy.** Without it, every
deploy of that agent will be rolled back.

## What the patch does

1. Every 60 seconds the agent writes a fresh timestamp (and its version) to
   `health.json` in its own folder.
2. When the agent starts, it posts `<Agent> vX.Y.Z up` in its own Discord
   channel. This message is useful for you to see, and it also counts as a
   fallback heartbeat.

The helper never sends anything over the network, never reads `.env`, and
only writes the single file `health.json`.

## Step 1: copy the helper

Copy this file:

    <Claudia's folder>\claudia\heartbeat.py

into the agent's own folder, next to its main script, for example:

    C:\AI Agent\Key\heartbeat.py

(Copying is safer than importing it from Claudia's folder: the agent keeps
working even if Claudia is moved or switched off.)

## Step 2: add the five lines

Near the top of the agent's main script (the file its `.bat` starts), after
its other imports, add:

```python
from pathlib import Path
import heartbeat  # copied from Claudia's claudia\heartbeat.py
AGENT_VERSION = "1.0.0"  # change to the agent's real version
AGENT_FOLDER = Path(__file__).resolve().parent
heartbeat.start(AGENT_FOLDER, AGENT_VERSION)
```

`heartbeat.start` runs in a background (daemon) thread: it does not block the
agent and it stops when the agent stops. It writes `health.json` immediately,
then every 60 seconds.

## Step 3: the "up" message

In the agent's Discord `on_ready` handler (or wherever it first knows it is
connected), post one line in its own channel:

```python
await channel.send(f"Key v{AGENT_VERSION} up")
```

Use the agent's own name (for example `MyAgent`).

## Step 4: check it

1. Start the agent as usual.
2. Within a minute, `health.json` should appear in the agent's folder. Open it
   in Notepad: it holds a recent date and time.
3. In Claudia's folder, run:

       .venv\Scripts\python.exe -m claudia doctor

   Doctor lists any agent whose `health.json` is missing or stale.

## Notes

- If the agent's entry in `config/agents.toml` sets `heartbeat_path`, Claudia
  watches that file instead. Otherwise she watches `health.json` inside the
  folder the agent's `CURRENT` file points to (or the registered folder if
  there is no `CURRENT` yet). With the patch above, the file is always written
  to the folder the running script lives in, which is the right one.
- Versions built by Triumvirate start from the agent's existing code, so the
  patch carries over automatically into each new version folder.
- Do not delete `health.json` by hand while a deploy is running.
