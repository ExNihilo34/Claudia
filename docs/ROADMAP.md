# Claudia roadmap: one iteration a week

Each week one iteration ships: the single change that most improves how well Claudia does her job
(effective) or how little time and money she uses doing it (efficient). Every iteration must prove itself
with numbers, keep every existing test passing, and add tests for what it changed.

## Version numbers

Each iteration is built first on the owner's private fleet version (for example 3.4.0), then published here
with private details removed. A public edition is named after the private version it is made from:
`3.4.0-public.1` is the first public edition of 3.4.0. (`3.2.0-public.1` and `.2` were made from 3.2.0.)

## The yardsticks

| What | How it is measured |
| --- | --- |
| Tests | `python -m pytest tests/unit tests/acceptance evals/heldout --import-mode=importlib` and `tests/builder` |
| Speed of the every-minute pass | `python tools/speed_check.py` (200 proposals, 5,000 usage lines) |
| Model spend per job | prompt size and calls per Scribe / Triage / answer / meeting turn (to be added to the speed check) |

## Done

| Version | Date | What changed | Proof |
| --- | --- | --- | --- |
| 3.2.0-public.2 | 2026-12-20 | The 7-day measurement only gives a verdict it can stand behind (right metric, enough readings, more than chance, not one freak day). Approval cards warn when a result cannot be measured. Unchanged files are no longer re-read every minute. | 12 new tests, 207 + 233 pass. Queue reads 26.8 -> 1.9 ms a minute; spend check 6.3 -> 0.9 ms. The real false alarm that prompted this (one holiday of slow outside servers) now reads "no clear change". |
| 3.4.0-public.1 | 2026-12-20 | The public copy caught up with the private line: provider modes for builds, kept-and-resumable failed builds, agents on a schedule, three reliability fixes, with the measurement rebuild on top. | 453 passed + 1 skipped, builder 255 + 1 skipped. Queue reads 1.8 ms a minute, spend check 0.8 ms. |
| 3.4.1-public.1 | 2026-12-20 | From the weekly review of the agents' talk: Claudia's meeting-room desk shows file facts (what Tank is and what it installed, since when each agent is on its version, why a stopped Zapp waits for the owner), so the room stops sending those questions to the owner. | 14 new tests; unit, acceptance and held-out all pass. In the week reviewed, 3 recurring questions took up most of 65 room messages. |
| 4.0.0-public.1 | 2026-12-24 | A native window for everything Claudia does; the browser page is gone. Three old defects fixed on the way. | tests/desktop: the real window on a made-up fleet, every page in four sizes and both looks. |
| 4.1.0-public.1 | 2026-12-24 | See what a new version changes (files, settings, risks) before switching it on. | 9 new tests; the demo's built version shows 4 files, 2 settings and no warnings in one click. |
| 4.2.0-public.1 | 2026-12-24 | What is new since you last looked, and a notification when something needs you, also from the tray. | 7 new tests: nothing new right after looking, no repeat within half an hour, first start is silent. |
| 4.3.0-public.1 | 2026-12-24 | A question is sent with what it is about; the price of an answer is shown. | tools/answer_cost.py, 12 questions on the demo fleet: 72,891 to 24,567 characters in total (66% less); 18 new tests that the needed facts are still there. |
| 4.4.0-public.1 | 2026-12-24 | A daily look warns early when a change clearly does harm; results come with a chart of the readings. | 8 new tests. Simulated, 300 changes per line: harm of about 40% seen on day 2 to 3 in 70% (6 readings a day) to 92% (12 a day); changes that did nothing raised a false alarm in 2.7%. |
| 4.5.0-public.1 | 2026-12-24 | A workshop: agents still being made, what each one lacks, and the builder one click away. | 15 new tests, among them paths and links that try to leave the folder. |
| 4.6.0-public.1 | 2026-12-24 | Damaged records no longer blank a page; a rejection can be undone for six seconds. | 14 new tests; random damage to 3 files at a time, 178 rounds without an error (13 different errors before). |
| 4.7.0-public.1 | 2026-12-24 | Keys in settings files no longer reach a model, a log or a message; the Builder says what stays on this computer. | Eight ways to write a key: 6 or 7 got through each of the three filters before, none now. Builder suite passes, with the stand-alone builder's new tests. |
| 4.8.0-public.1 | 2026-12-24 | Oracle, the owner's own AI server, can write Claudia's words: free, private, no paid fallback. Off until chosen. | 36 new tests against a stand-in server: 10 kinds of failure, unsafe addresses, a redirect, no paid model asked. |
| 4.9.0-public.1 | 2026-12-24 | New ideas are shown, scored and sorted with how similar ideas ended. | 16 new tests; 600 proposals indexed and sorted well under a second. |
| 4.10.0-public.1 | 2026-12-24 | Readings that an outside failure explains are left out of a result, and shown as open circles. | 11 new tests. 150 changes that did nothing, with a server down 40 hours: 97 wrongly called worse before, 9 now; of 100 that caused failures, at least 90 are still caught. |
| 4.11.0-public.1 | 2026-12-24 | The last 7 days of every agent as a strip on the Fleet page, with outages, planned rest and hours without a record. | 13 new tests, among them: a down agent is not blamed for hours Claudia was off, and a one-minute outage can still be seen. |
| 4.12.0-public.1 | 2026-12-24 | What the builds cost per step and per finished version; adopted model choices now survive the provider mode. | 9 new tests, among them: finished, unfinished and the rest add up to the total, and an adopted model never brings another vendor into a Claude-only build. |
| 4.13.0-public.1 | 2026-12-24 | What came before every outage, what several of them have in common, and a request for a fix that is already written. | 11 new tests, among them: a traceback is named by its last line, keys in the log stay hidden, and outages around midnight count as the same time of day. |
| 4.14.0-public.1 | 2026-12-24 | The first four days of a new version are compared with the week before, with the way back beside the reason. | 10 new tests, among them: an old problem is not blamed on the new version, and Claudia says it once even over restarts. |
| 4.15.0-public.1 | 2026-12-24 | Problems that come back, counted over two weeks from every log, each with a ready-written request. | 8 new tests, among them: a traceback and its error line count once, and keys in a log line never reach the list. |
| 4.16.0-public.1 | 2026-12-24 | She starts and works without Discord; late news says when it was meant. | 11 new tests, one of them the real start with a Discord that cannot be reached. |
| 4.17.0-public.1 | 2026-12-24 | The week on one page: who ran, what is new, what got better or worse, what it cost. | 11 new tests, among them: a problem counts as gone only while its agent still writes. |
| 4.18.0-public.1 | 2026-12-24 | After a fix goes live its problem is counted again, so "did it work?" has an answer. | 15 new tests, among them: an agent that was switched off has not been cured. |
| 4.19.0-public.1 | 2026-12-24 | Builds and switches that a restart cut off are settled at the next start, their cost counted. | 12 new tests for builds and switches that a restart cut off. |
| 4.20.0-public.1 | 2026-12-24 | Quiet hours with one message in the morning; six settings that had no effect now work. | 21 new tests for quiet hours and for the settings that had no effect. |
| 4.21.0-public.1 | 2026-12-24 | Backups: each zip is read to the end, before a switch and once a day; back up now, take a copy out. | 17 new tests for the backups: cut, flipped, empty and unsafe zips, a full disk, and a switch that stops. |
| 4.22.0-public.1 | 2026-12-24 | Help file: all that is known about an agent's trouble on one page, without keys or money, to give to Claude. | 28 new tests for the help file, most of them for what must never be in it. |
| 4.23.0-public.1 | 2026-12-24 | Agents that live on another computer are shown as such and never started, switched or built for here. | 15 new tests for moved agents: calm, alarmed when running twice, never started here, an honest emergency stop. |
| 4.24.0-public.1 | 2026-12-24 | Damaged files are named, never taken for "nothing happened"; damaged settings can be put back from the Settings page. | 28 new tests: damaged state, history, CURRENT and settings files; files held open by another program; UTF-16 files; putting settings back. |
| 4.25.0-public.1 | 2026-12-24 | "Today": when each agent should work, when it did, and what comes next, in one picture and as !today. | 10 new tests for the day: windows, over midnight, clock change, down now, nothing recorded, pointing at a lane. |
| 4.26.0-public.1 | 2026-12-24 | High contrast looks, light and dark, that follow the setting of Windows. | 7 new checks of colours and the choice of look; every pair of colours is measured. |
| 4.27.0-public.1 | 2026-12-24 | After an emergency stop Claudia looks whether the agent really stopped, and says so loudly if it did not. | 18 new tests for the way from "sent" to "stopped", for one that hangs, and for odd files, which never count as stopped. |
| 4.28.0-public.1 | 2026-12-24 | A log is read once, then only what was added; its last day is a bar that leads to the lines with trouble. | 19 new tests; twelve random logs that grow, rotate and break off say the same as reading all of it each time. !problems 2.6 s to 0.03 s. |
| 4.29.0-public.1 | 2026-12-24 | Fleet, on a brand new computer, now shows what is ready and what is next, instead of a blank page. | 7 new tests: 5 for the plain check (a fresh folder, keys and Discord found, Oracle as the writer, a value never leaks, a damaged .env), 2 for the window (the checklist appears, and disappears once an agent is found). |
| 4.30.0-public.1 | 2026-12-24 | Hovering any step of a build says, in one sentence, what that step is for. | 2 new tests: every stage has its own words, hovering shows the right words and whether it is done, now or still to come, for the first, middle and last step. |
| 4.31.0-public.1 | 2026-12-24 | The window builds only what is needed first, so it opens in about a third of the time. | 5 new tests: which pages exist at first, a page is built once and kept, the Go to list names every page without building it, closing only checks the pages that were opened, changing the look still works. |
| 4.32.0-public.1 | 2026-12-24 | Settings can be searched, so a long page is quick to find your way in. | 6 new tests: typing hides what does not match, a word that matches nothing says so, clearing it shows everything again, Ctrl+F moves the cursor there, money and Discord fields are found by their own words, opening a named setting clears a stale search. |
| 4.33.0-public.1 | 2026-12-24 | After an update, the window says in plain words what changed since you last looked. | 6 for reading the changelog (order, the technical list left out, wrapped lines, only newer versions, a missing file), 5 for the window (nothing on a first start, a banner after an update, nothing once caught up, opening it marks it seen, "not now" does not). |
| 4.34.0-public.1 | 2026-12-24 | What changed in Claudia can be asked for in Discord too, and the written guide lists every command. | 1 new: the Discord command answers in the right words, and refuses something that is not a number. |
| 4.35.0-public.1 | 2026-12-24 | Hearing what a build step is for works from the keyboard too, not only by hovering with a mouse. | 2 new: arrow keys move the highlighted step and read its words, a plain progress row without words stays out of the way. |
| 4.36.0-public.1 | 2026-12-24 | Every chart answers the keyboard too: arrow keys go through it, the same words a mouse would show. | 4 new: the seven-day strip, spending bars, and the before-and-after chart each answer arrow keys with the right words; an empty strip does nothing rather than crash. |
| 4.37.0-public.1 | 2026-12-24 | Today's hour-by-hour bars answer the keyboard too, finishing the set started with a build's steps. | 1 new: today's bar stops at every start, stop and new version in order, each with its own words. |
| 4.38.0-public.1 | 2026-12-24 | Up arrow in Ask Claudia brings back your last message, and a button asks what is new about her. | 3 new: Up arrow fills an empty box with the last message, it leaves a box alone that already has words in it, the new button is offered. |
| 4.39.0-public.1 | 2026-12-24 | Ctrl+J jumps straight to the next thing that needs you, from any page. | 2 new: Ctrl+J visits each thing in order and wraps back to the first; with nothing waiting it says so. |
| 4.40.0-public.1 | 2026-12-24 | A folder or file can be dragged straight onto a conversation with the builder, instead of finding it again in a dialog. | 2 new, but one used a stand-in for the conversation and so missed three faults; replaced in 4.41.0. |
| 4.41.0-public.1 | 2026-12-24 | Drops on the builder are asked about, complete, and never taken for an answer; the first steps are right and reach small windows; charts show the keyboard at once. | 10 new, 7 of them drops on the real practice conversation (three things at once, saying no, a half typed message, a yes or no question, a busy builder, the text box, no conversation). |
| 4.42.0-public.1 | 2026-12-24 | The jump from 3.x is announced and easy to read; Ctrl+J, Settings search and dialogs on small screens do what they promise. | 5 new: the announcement stays until read, the list folds and stays clear of the buttons at 130 %, Ctrl+J with items leaving and arriving, words in any order, the opening words of a note. |
| 4.43.0-public.1 | 2026-12-24 | A stop is only called done when that was seen; a moved agent stays refused even when its note is locked. | 6 new: an empty, a wrong and an unreadable record, no sign of life at all, the dialog that says "look yourself", a locked note. |
| 4.44.0-public.1 | 2026-12-24 | A request from the window or Fleet Apps runs once, and cannot be reported as "nothing happened" while it runs. The monthly AI limit holds when its record cannot be read. | 9 new: an undeletable request, a locked one, one taken back too late and in time, a restart in the middle, an unreadable and an unwritable record of the month, Oracle still asked, the side bar. |
| 4.45.0-public.1 | 2026-12-24 | Only one Claudia runs at a time and she can restart herself. A restart is followed until the agent is really back, and the old version can no longer vouch for the new one. | 35 new: a second Claudia refused by a real second process, the trial start, what a heartbeat proves, a switch whose files cannot be written, a handover to another version of herself, and the window while an agent restarts. |
| 4.46.0-public.1 | 2026-12-24 | The line to the iPhone app: off by default, only over Tailscale, one code per phone, the same limits as the buttons, no way to money limits, keys, settings or live trading. | 50 new, over real HTTP on this computer: off by default, strangers, codes that are wrong, old or used, removed phones, a tap sent twice, everything a phone may not do, both emergency stops, damaged files, the QR code and the Settings page. |
| 4.47.0-public.1 | 2026-12-24 | The line to the iPhone never shares a port with another program, and the window helps when the phone cannot get through. | 10 new: a port another program holds, a port a phone already knows, the narrow firewall rule, somebody at the door, and the sheet when nobody comes. |
| 4.48.0-public.1 | 2026-12-24 | The conversation says in words what a button sent and what an answer is about. A number that is none is shown as unknown, wherever it comes from. | 23 new: every command a button can send has words, decisions name the agent and the change, NaN from an agent, half an emoji, missing limits, and the mark for the iPhone. |
| 4.49.0-public.1 | 2026-12-24 | A wide screen is used: settings and tools in columns, a proposal beside its history, names near their values. | 13 new: how many columns fit, even columns in reading order, hidden panes, names near values at three widths, the two pages at 3440 and 1100 pixels, today and yesterday. |
| 4.50.0-public.1 | 2026-12-24 | After a step over many versions, nine things worth seeing with a button to each, instead of a list of fifty. Ctrl+K finds single settings. | 6 new: every highlight leads to a page that exists, only what is new since then, the way to the full list, a few versions stay a list, and a setting found from Ctrl+K. |

## Next candidates (best first; re-ranked every week)

1. **One fleet scan a minute.** The watch pass, `!fleet`, the meeting desk and the answers each walk the
   agents' folders separately; share one snapshot.
2. **Builder cost.** Route build stages to cheaper models where past runs show the review stages never
   changed the outcome.
