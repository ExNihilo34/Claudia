# The phone link (API version 1)

How the Claudia app on the iPhone talks to Claudia on the PC. Added in 4.46.0.

- **Off until it is switched on** in Claudia's window: Settings, "iPhone". It listens only on the PC's own Tailscale address
  (100.64.0.0/10), never on the home network or the internet. Port 8496, or the next free one; the QR code says it, so never
  build it into the app.
- **Plain HTTP inside Tailscale.** Tailscale encrypts everything between the two devices, so there is no certificate to manage.
- **JSON in, JSON out**, UTF-8. Times are ISO 8601 in UTC. Unknown fields must be ignored; fields are only ever added within version 1.
- **Every call but `hello` and `pair` needs** `Authorization: Bearer <token>`. The PC keeps only a SHA-256 of the token; the phone
  keeps the token in its Keychain. Each phone can be removed in Claudia's window, and is out from that moment on.
- **What a phone cannot do, on purpose:** change settings, money limits or keys, grant a build more money, switch anything to live
  trading, start or restart Zapp or Meowth. The emergency stop for both works.

Errors are `{"error": "<a plain sentence to show>"}` with 400 (not understood), 401 (no or unknown token: pair again), 404, 409 (not
possible now), 413 (too long), 429 (too many wrong tries; wait a minute) or 500 (her log says what went wrong).

## Connecting

The window shows a QR code and the same thing in words. The QR code holds:

    claudia://pair?host=100.101.102.103&port=8496&code=K7QM-4XRT&name=MY-PC

The code works once, for five minutes, and is void after five wrong tries. If the answer to `pair` is lost, the code is used up:
ask the window for a new one.

`GET /v1/hello` -> `{"app": "Claudia", "api": 1, "pairing": true}`

`POST /v1/pair` with `{"code": "K7QM-4XRT", "device": "My iPhone"}` -> `{"token": "...", "computer": "MY-PC", "version": "4.46.0"}`

`DELETE /v1/pair` -> `{"ok": true}`: this phone takes itself off the list.

## Looking

`GET /v1/snapshot`: everything for the first screen. Fine to ask every 5 seconds while the app is open. With `ETag` / `If-None-Match`: 304
when nothing changed.

    {"api": 1, "at": "2026-12-25T05:40:00+00:00",
     "claudia": {"running": true, "version": "4.46.0", "paused": false, "words": "Claudia is running and listening.",
                 "discord": "", "quiet": "", "doing": {"what": "Restart Key", "how": "Waiting for its first sign of life, 4 s"}},
     "needs": [{"kind": "agent", "target": "NineS", "title": "NineS", "detail": "No heartbeat for 70 min.", "tone": "bad"}],
     "agents": [{"name": "NineS", "version": "2.10.0", "state": "not responding", "tone": "bad", "headline": "6 replies in the last 24 h",
                 "heartbeat": "70 min ago", "alerts": ["..."], "can_restart": true, "can_stop": false, "stopped": false,
                 "restart": {"state": "waiting", "words": "...", "seconds": 4}}],
     "proposals": [{"id": "P20261224-31c7d0", "agent": "Zapp", "change": "...", "problem": "...", "gain": "...", "tier": 2,
                    "status": "awaiting_approval", "status_words": "Approve or reject", "tone": "accent", "tier_words": "...", "created": "...",
                    "actions": ["approve", "reject"], "note": "",
                    "choices": [{"key": "approve", "label": "Approve", "says": "...", "primary": true, "danger": false}]}],
     "spending": {"month_usd": 3.2, "month_cap": 10.0, "builds_week_usd": 1.1, "builds_week_cap": 25.0, "days": [["2026-12-24", 0.12]]}}

- `needs[].kind`: `agent`, `proposal`, `claudia` or `file`; `target` is the agent's name or the proposal's id.
- `tone`: `good`, `warn`, `bad`, `accent` (your decision), `busy` or `muted`. `doing` and `restart` may be `null`.
- `month_cap` and `builds_week_cap` are 0 when Claudia's settings cannot be read: show the amount without a limit. `needs` then says so.
- `restart.state`: `waiting`, `back`, `same`, `silent`, `unknown` or `failed`.
- Only what is offered for a proposal can be used on it. `actions` holds the three that every app knows; `choices` holds all of them
  (also `resume`, `measure` and `why`) with the words for the button and one sentence on what happens. `note` says why something is
  missing, for example that a new Zapp is switched on at the PC.
- Zapp and Meowth: `can_stop` stays true after a stop, and `stopped` turns true once it is there. If one lives on another computer,
  `state` starts with "on " and both are false: a stop from this PC cannot reach it.
- A heartbeat under a minute old is "just now", so that nothing changes while nothing happens.

`GET /v1/agents/NineS`: the same agent, and `"facts": [["Typical reply time (7 days)", "4.8 s"]]`, `"week": {"words": "...", "spans":
[{"kind": "up", "start": "...", "end": "..."}]}` (`up`, `down`, `off`, `unknown`), `"changes": [{"when": "...", "version": "2.10.0", "title": "..."}]`.

`GET /v1/messages?limit=60`: the conversation, oldest first: `{"messages": [{"key": "...", "at": "...", "who": "claudia", "text": "..."}]}`.
`who` is `owner` or `claudia` (or somebody's name). What a button sent stands there in words, not as a command.

## Doing

`POST /v1/ask` with `{"text": "How is Key doing?", "key": "<uuid>"}` -> 202 `{"id": "..."}`. A text that starts with `!` is refused here.

`POST /v1/do` with `{"action": "approve", "target": "P20261224-31c7d0", "key": "<uuid>"}` -> 202 `{"id": "..."}`

| action | target | |
|---|---|---|
| `approve`, `reject`, `deploy` | a proposal's id | as offered in its `actions`; never `deploy` for Zapp or Meowth |
| `resume`, `measure`, `why` | a proposal's id | as offered in its `choices`; `resume` stays inside the money that is left |
| `restart` | an agent, or `Claudia` | not Zapp or Meowth |
| `pause`, `resume` | none | Claudia starts nothing new / goes on |

`key` is made by the phone, once per tap. The same key sent again (a lost answer, a retry) returns the same id and does nothing twice, also when the first one has already
changed what is offered.

`GET /v1/replies/<id>` -> `{"state": "waiting"}` or `{"state": "answered", "ok": true, "text": "..."}`. Ask once a second; an answer in
words can take half a minute.

`POST /v1/stop` with `{"agents": ["Zapp", "Meowth"]}` -> `{"results": [{"agent": "Zapp", "ok": true, "words": "..."}]}`. The emergency stop. It is
set at once, whatever else Claudia is doing. It sells nothing, and only the agent's own app can start it again.

`GET /v1/stop` -> `{"stops": [{"agent": "Zapp", "state": "stopping", "title": "Zapp is stopping", "words": "...",
"sent": "..."}]}`: whether it really stopped.
`state`: `stopping`, `stopped`, `ignored`, `unknown` or `again`. Ask once a second after a stop.
