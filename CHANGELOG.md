# Claudia changelog (code folder)

- v4.76.1-public.1 | 2026-12-25 | The final review: no new features, only what a last read-through and new checks found. Package version: 4.76.1.
  - Settings could not be saved on Windows when claudia.toml has Windows line ends ("Claudia could not start with that ... Nothing was
    saved"). Found by running the tests with the Windows version of Python.
  - "Start Claudia" on the Tools page and "Start" in the Workshop said "Starting" on Windows and started nothing. They now run the start
    file itself, in a window of its own, as a double click does.
  - On Windows some notices showed up for a moment as small windows of their own, and the Fleet page stood still for up to 3 seconds
    while they did. Found by opening the real window on a stand-in for Windows. A part of a page now waits until it has its place.
  - In a tall window, Fleet and Proposals had an empty space between an agent (or an idea) and what happened to it before.
  - She remembered the name of every file she ever wrote, for as long as she ran (about 1.5 MB more memory a day). Now the last 200.
  - One agent whose shell.json holds an impossible file name emptied the whole Workshop list. Now only that entry is left out.
  - A damaged note about what is in use (logs/in_use.json) could stop the Settings page from drawing.
  - A backup zip with a name that begins with a slash is refused on Windows too.
  - The owner's name in logs/said.jsonl can be set by an edition of Claudia (claudia/inbox.py, OWNER); the new window reads any of them, and
    the older Claudia app in Fleet Apps gets the record as it was written.
  - The demo and the tests used the real backups folder when the settings beside the code named one. They now stay in their own folder.
  - The window's tests find the fonts of Windows, so they also say something about Windows.
  - The demo's pretend agents wait too when Windows holds on to a file that the window is reading.
  - One test of the restart was wrong on Windows and would have stopped the installer, although nothing was wrong with her.
  - The window's tests throw away the windows they made. All of them in one go took more than 15 minutes, now 3.
  - A new USER_GUIDE.txt in one order, from the first start to what she cannot do; README.md with pictures and current facts.
  - The least versions of the AI packages in requirements.txt are the same as in pyproject.toml.
  - claudia/safety.py, claudia/workshop.py, claudia/inuse.py, claudia/vault.py, claudia/inbox.py, claudia/one.py,
    claudia/phone.py, claudia_desktop/demo.py, claudia_desktop/settings_files.py, claudia_desktop/pages/ask.py, claudia_desktop/pages/settings.py,
    claudia_desktop/pages/fleet.py, claudia_desktop/pages/proposals.py, claudia_desktop/widgets.py, claudia_desktop/window.py,
    claudia_desktop/stop_view.py, claudia_desktop/phone_view.py, USER_GUIDE.txt, README.md, requirements.txt, docs/images.

- v4.76.0-public.1 | 2026-12-24 | A saved setting that does not hold yet is said. Package version: 4.76.0.
  - Claudia reads most of her settings only when she starts. A limit that was changed stood in the file while she still used the old one,
    and nothing said so once the page was closed. Now Settings says it until she was restarted: "One build: $8.00, not $5.00".
  - Quiet hours, the weekly message and "Build cosmetic changes without asking" hold at once; they no longer ask for a restart.
  - She writes down what she started with (logs/in_use.json): limits and times, never a key and nothing else from .env.
  - In the demo "Restart Claudia" is acted out too, instead of being refused.
  - claudia/inuse.py, claudia/bot.py, claudia/commands.py, claudia_desktop/settings_files.py, claudia_desktop/pages/settings.py,
    claudia_desktop/demo.py.

- v4.75.0-public.1 | 2026-12-24 | Thirty days on the agent's own page. Package version: 4.75.0.
  - Fleet, one agent: "30 days" beside "Last 7 days" shows a cell for each day of the month; a click or the arrow keys say what that
    day was like. The choice stays until it is changed back, for every agent.
  - "Beside the others" leads to the month of all agents, one below the other.
  - The month is read in the background; the page does not wait for it, and an answer for an agent that is no longer shown is not shown.
  - claudia_desktop/pages/fleet.py.

- v4.74.0-public.1 | 2026-12-24 | Back to older settings. Package version: 4.74.0.
  - Settings, "Older settings": how they were before each change made in the window, and in words what is different from now. Choosing
    one puts it into the form, with what it was under each line; nothing changes until you save. Until now the copies were zips in a
    folder, to be opened and compared by hand.
  - Keys are never part of the copies, so they stay as they are.
  - The demo now refuses any call of an AI model by itself, instead of relying on nobody asking.
  - claudia_desktop/settings_files.py, claudia_desktop/pages/settings.py, claudia_desktop/demo.py.

- v4.73.0-public.1 | 2026-12-24 | A tour that walks with you. Package version: 4.73.0.
  - After a big update, and with Ctrl+K "What Claudia can do", "Show me one by one" goes through what is worth seeing: each on the page
    where it lives, with a few words under the page and Next, Back and End. Until now one button led to one page and closed the list.
  - The list is up to date: the month, the message once a week, what it can cost at most, the help file about Claudia herself.
  - The page can be used while the tour stands under it, and short messages appear above it.
  - Repaired: a page that was still reading while the colours or the size of the words were changed stayed empty; it now reads again.
  - claudia/highlights.py, claudia_desktop/tour_view.py, claudia_desktop/worker.py, claudia_desktop/window.py, claudia_desktop/pages/fleet.py.

- v4.72.0-public.1 | 2026-12-24 | What it can cost at most. Package version: 4.72.0.
  - Settings, "Money limits": under the five limits stands what they allow together in one month at the very most, with a bar for each
    part. It moves while a limit is being changed and says what it was until now. The page Spending says the same number.
  - She says when two limits do not fit together: one build that may cost more than a whole week allows can never start. Until now that
    was only found out when a build was refused.
  - claudia/limits.py, claudia_desktop/pages/settings.py, claudia_desktop/pages/spending.py, claudia_desktop/core.py.

- v4.71.0-public.1 | 2026-12-24 | The week comes to you. Package version: 4.71.0.
  - Settings, "The week in one message": Sunday at 6 PM, Monday at 8 AM, Friday at 5 PM or Saturday at 9 AM. Claudia then sends the
    page "The week" to #claudia by herself, once. Off until you choose; no restart is needed for it.
  - If the computer was off at that time, the message comes up to 36 hours later. Quiet hours hold it back like any other news.
  - The page itself says when it comes, and leads to the choice.
  - claudia/week.py, claudia/watch.py, config/claudia.toml, claudia_desktop/pages/week.py, claudia_desktop/settings_files.py.

- v4.70.0-public.1 | 2026-12-24 | Where a build's money and time went. Package version: 4.70.0.
  - Builder, "Builds": every build shows its steps in the order of the work and in plain words, with a bar and the amount for each,
    how long it took and how often it was done. Until now that was one line of the builder's own names and numbers.
  - Under them stands what the second model found and whether the tests passed at the first try.
  - A step that stood still because the build waited for you says no time, instead of a false one.
  - claudia/builds.py, claudia_desktop/widgets.py, claudia_desktop/pages/builder.py.

- v4.69.0-public.1 | 2026-12-24 | Help when something is wrong with Claudia herself. Package version: 4.69.0.
  - Tools, "Help file about her": her errors, how she is set up, this computer and the state of the agents on one page, to paste
    into a chat with Claude. Keys are only named as there or not there. It also works while she is not running.
  - When the window trips over an unexpected error it now says so, once, with a button to that page. Until now the error was only
    written into a log that nobody opens.
  - Every help file now holds the last three different errors in full, also when they are older than the end of the log.
  - Repaired: messages of two lines at the bottom of the window lost the lowest edge of the second line.
  - claudia/helpfile.py, claudia_desktop/help_view.py, claudia_desktop/window.py, claudia_desktop/__main__.py.

- v4.68.0-public.1 | 2026-12-24 | What you are about to change. Package version: 4.68.0.
  - Settings: under each changed setting stands what it was, with "Put it back" for that one alone. Until now the page only
    counted the changes, and "Discard" threw all of them away.
  - The bar at the bottom and the question before you leave the page say the old and the new value. When a money limit goes up
    they say that Claudia may then spend more, in the colour of a warning.
  - A key is never shown: only that it is new, with one click to keep the old one.
  - claudia_desktop/pages/settings.py.

- v4.67.0-public.1 | 2026-12-24 | Every agent with a good backup, in one click. Package version: 4.67.0.
  - History, "Backups" says which running versions have no good backup, and one button packs them all. A backup of an older
    version, or one that does not open, does not count. The same as !backup all in Discord.
  - One agent that cannot be packed does not keep the next from being packed, and a nearly full disk ends it with a word.
  - Repaired: the page told every agent that "a damaged backup cannot be opened", also those whose backups are all good.
  - Repaired: packing an empty folder left an empty zip behind that then counted as a damaged backup.
  - claudia/vault.py, claudia/commands.py, claudia_desktop/pages/backups.py.

- v4.66.0-public.1 | 2026-12-24 | Is the second pair of eyes worth its money? Package version: 4.66.0.
  - Spending shows, build by build, what the model that looks for mistakes found before you could: a full square with a mark is
    serious, an open one is small. The arrow keys go from build to build.
  - Under it stands what that step cost, how many builds passed their tests at the first try, and how many the last look sent
    back. After six builds without a serious find she says that a cheaper model may do. She changes nothing: models are yours
    to choose.
  - The same words in !builds. Practice builds do not count.
  - claudia/builds.py, claudia_desktop/widgets.py (Finds), claudia_desktop/pages/spending.py, claudia_desktop/demo.py.

- v4.65.0-public.1 | 2026-12-24 | A habit comes to you by itself. Package version: 4.65.0.
  - When an agent goes down at the same time of day again and again, or ever since one version was switched on, Claudia says so
    without being asked: once in Discord, and under "Needs you" and on the agent's page until it is over.
  - She says where to look: agents that went down together point at the computer (an update, a backup, sleep), and an agent that
    starts at that hour is named with its time.
  - Found by counting in the record of who ran when. No AI model, no cost, nothing is changed.
  - claudia/month.py, claudia/watch.py, claudia_desktop/core.py, claudia_desktop/pages/fleet.py.

- v4.64.0-public.1 | 2026-12-24 | Ask from the small window. Package version: 4.64.0.
  - The small window (Ctrl+M) has a line to type in. Enter sends the question, and the answer comes up under it, while you go on
    working in something else. "Conversation" opens the whole talk in the big window, Esc clears the answer.
  - How far Claudia is stands there while you wait. When something cannot be sent, the reason stands there and your words stay.
  - At the lower edge of the screen the small window makes room upwards and goes back to its place afterwards.
  - The strip takes the line only where the screen is wide enough for it; the agents and the emergency stop come first.
  - claudia_desktop/mini.py, claudia_desktop/core.py, claudia_desktop/pages/ask.py, claudia_desktop/window.py.

- v4.63.0-public.1 | 2026-12-24 | The month: every agent, day by day, and the habits only a month shows. Package version: 4.63.0.
  - History has a new tab, "The month": one row for each agent and one cell for each of the last 30 days. A red block hangs below
    the line on a day it was down, a diamond marks a new version. Pick a day with the mouse or the arrow keys to read what
    happened, and who else was down that day.
  - Claudia looks for habits, by counting, without a model: down at the same time of day, down more often than it was, never
    down before one version and often since, or not any more.
  - The same as !month in Discord, as a question on the Ask page and in Ctrl+K.
  - Repaired: one damaged line in the record of what was said no longer empties the Ask page, and an idea for an agent that is
    not in the fleet any more no longer writes an error into the log when it is opened.
  - claudia/month.py (new), claudia_desktop/pages/month.py (new), claudia_desktop/widgets.py (Days), claudia/inbox.py,
    claudia/measure.py, claudia/commands.py.

- v4.62.0-public.1 | 2026-12-24 | Is the emergency stop ready? Now you know before you need it. Package version: 4.62.0.
  - Beside the red button stands "Stop is ready", "Stop in doubt" or "Stop would not work", with the reason for Zapp and for
    Meowth when you point at it. Claudia looks whether the stop switch can be written, whether there is room on the disk, whether
    Zapp's own supervisor is there, and whether the agent lives on another computer. She only reads: nothing is put into the
    folder of a trading agent for this.
  - A stop that would not work is the first thing in the list on the Fleet page, in Discord and on the iPhone.
  - The question before a stop says when there is a doubt, and still offers the stop.
  - "Check this computer" in Tools has a line for it.
  - claudia/emergency.py, claudia/telemetry.py, claudia/computer.py, claudia_desktop/core.py, claudia_desktop/pages/fleet.py,
    claudia_desktop/demo.py.

- v4.61.0-public.1 | 2026-12-24 | Before you say yes: how long it usually takes, what it usually costs, and what comes next. Package version: 4.61.0.
  - Every step of a proposal that is still to come has its small print: "40 min" under Built, "by herself" or "you decide" under
    Switched on, the day it is measured. Below it, in a sentence, what builds took lately, the dearest one, and what is left this
    week. It goes by the agent's own builds once three of them finished. Discord's approval card says the same.
  - Repaired: an approved build that did not fit into the week's limits was stopped as failed, and your yes was lost. It waits
    now, says why and from which day it fits, lets others pass, and starts by itself. The limits are exactly as strict as before.
    After 14 days it stops waiting and tells you. The window says it before you approve, and the iPhone app too.
  - Pointing at a step of a proposal, or going through them with the arrow keys, says what the step is for.
  - claudia/builds.py, claudia/limits.py, claudia/bot.py, claudia/triage.py, claudia/phone.py, claudia_desktop/core.py,
    claudia_desktop/widgets.py, claudia_desktop/pages/proposals.py.

- v4.60.0-public.1 | 2026-12-24 | Ctrl+K finds what happened, by any word of it. Package version: 4.60.0.
  - Type a word or two after Ctrl+K: pages and agents come first as before, then everything that holds the words: each version of
    each agent, each idea and how it ended, what you and Claudia said, and your notes. Newest first, the words marked, and Enter
    opens it where it stands. Nothing found? The last line puts your words into the question box for Claudia.
  - In Discord: !find <words>, for the owner only. No AI model is asked, so it is free and works at the monthly limit.
  - Repaired: one damaged line in the builder's record of costs, or one damaged plan, made the whole Builder page say that it
    could not read anything. The rest is shown now.
  - Repaired: a cost in that record that is no number could have switched the weekly limit of a model off without a word. Such a
    line is left out, and when most of the record cannot be read the builder stops and says which file it is.
  - Repaired: !whatsnew was refused while Claudia was paused, although it only reads.
  - claudia/find.py, claudia/commands.py, claudia/inbox.py, claudia/saying.py, claudia/limits.py, claudia/auth.py,
    claudia_desktop/window.py, claudia_desktop/widgets.py, claudia_desktop/core.py, claudia_desktop/pages/history.py,
    claudia_desktop/pages/ask.py, triumvirate/usage.py, triumvirate/ledger.py, triumvirate/service.py.

- v4.59.0-public.1 | 2026-12-24 | Nothing is cut off, however small the window or large the words. Package version: 4.59.0.
  - Every page was measured in the smallest window with words at 100, 130, 150 and 175 %. Seven places needed more width than
    they had, so buttons, boxes and lists were cut at the edge: the Logs page and its tools, the Builder's first page and its two
    buttons, History, Settings and Tools. They wrap now, and larger words ask for a somewhat wider window.
  - Words beside a button stand at its middle.
  - A problem is said without the name of the part of the program that wrote it: "map server did not answer in 10 s" instead of
    "nines.main: map server did not answer in 10 s". A request for a fix still carries the whole line.
  - The tour names your notes, the small window and the Disk tab.
  - claudia_desktop/widgets.py, claudia_desktop/window.py, claudia_desktop/pages/logs.py, claudia_desktop/pages/settings.py,
    claudia_desktop/pages/start.py, claudia_desktop/pages/builder.py, claudia/outages.py, claudia/problems.py,
    claudia/aftercare.py, claudia/week.py, claudia/highlights.py, tests/desktop/test_nothing_cut_off.py.

- v4.58.0-public.1 | 2026-12-24 | A small window that stays in sight. Package version: 4.58.0.
  - Ctrl+M, or "Small window" on the Fleet page and in the tray: every agent at a glance, always on top of what you work in. What
    is wrong stands first and is said in words, not only in colour.
  - As a list, or as a strip along the edge of a wide screen. It stays where it was put and is there again the next time.
  - A click on an agent opens it in the big window. "7 need you" goes to the next one. The emergency stop asks first, as always.
  - It shows the same look at the files as the big window, so it costs nothing extra, and it never takes the keyboard away.
  - claudia_desktop/mini.py, claudia_desktop/window.py, claudia_desktop/tray.py, claudia_desktop/pages/fleet.py,
    tests/desktop/test_small_window.py.

- v4.57.0-public.1 | 2026-12-24 | Your notes about an agent. Package version: 4.57.0.
  - "Add a note…" on an agent's page: what Claudia should keep in mind, in your words, such as "Nothing new for Key before
    January". It stands under the agent, among the facts of its proposals, and beside a new request.
  - The note goes along with every answer about that agent, every idea she scores (one that goes against it gets the lowest
    gain), every build and the help file. In Discord: `!note`, for the owner only; it also stands on the approval card.
  - It is a wish, not a lock: limits, locked settings and approvals do not depend on it. What looks like a key is not saved.
  - One small text file per agent, `notes/<agent>.txt`, which can be edited by hand too.
  - Repaired: since 4.54.0, setting a problem aside on the Logs page brought back everything that was put off with "Later", and
    the other way round, because both were kept under one name.
  - claudia/ownernote.py, claudia/commands.py, claudia/triage.py, claudia/evolve.py, claudia/answers.py, claudia/helpfile.py,
    claudia_desktop/pages/fleet.py, claudia_desktop/pages/proposals.py, claudia_desktop/window.py,
    tests/unit/test_v4570_notes.py, tests/desktop/test_owner_note.py.

- v4.56.0-public.1 | 2026-12-24 | What takes the room on the disk. Package version: 4.56.0.
  - History has a new tab, "Disk": how much each agent takes, split into the running version, the one to go back to, older
    versions, backups, logs and records. It says which old versions do not run any more and whether a good backup of each exists.
  - It only counts. Claudia deletes nothing, and says that an old folder may hold records of its own.
  - "The disk is nearly full" now leads straight there. `python -m claudia room` prints the same.
  - On a very wide window the buttons of the Backups and Disk tabs stay beside the words they belong to.
  - Measured: 82,909 files (5 GB) counted in 0.31 s, median of 5; the first time, with nothing remembered by the system, 2.4 s.
  - claudia/room.py, claudia_desktop/pages/disk.py, claudia_desktop/pages/history.py, claudia_desktop/pages/backups.py,
    claudia_desktop/core.py, claudia_desktop/widgets.py, tests/unit/test_v4560_room.py, tests/desktop/test_disk_page.py.

- v4.55.0-public.1 | 2026-12-24 | Your wide screen earns its width. Package version: 4.55.0.
  - Fleet page, from about 1,650 pixels wide: "Latest from its log" shows an agent's ten newest lines in plain words, with
    warnings and errors marked by a shape and a colour. A click, or Enter, opens the whole log.
  - "Last error in its log" reads as a sentence with its time: "could not save (today, 9:07 PM)".
  - A conversation on the Ask page stands in a readable column in the middle instead of running from edge to edge.
  - The tour names "Later" and "Check this computer".
  - claudia_desktop/core.py, claudia_desktop/widgets.py, claudia_desktop/pages/fleet.py, claudia_desktop/pages/ask.py,
    claudia/highlights.py, tests/desktop/test_latest_lines.py.

- v4.54.0-public.1 | 2026-12-24 | "Later": put off what can wait. Package version: 4.54.0.
  - "Needs you" on the Fleet page has a "Later…" button: tick what can wait and choose for how long, for an hour, until this
    evening, until tomorrow morning or for a week. A right click on one line does the same for that line.
  - What is put off leaves the list, the number beside "Fleet", Ctrl+J and the messages by the clock. It is back when its time
    is up, and at once when it becomes another problem or a more urgent one. A line under the list says how much is put
    off and shows it again.
  - Round choice buttons are now drawn round and filled in every theme.
  - claudia_desktop/aside_view.py, claudia_desktop/core.py, claudia_desktop/pages/fleet.py, claudia_desktop/window.py,
    claudia_desktop/tray.py, claudia_desktop/theme.py, tests/desktop/test_put_off.py.

- v4.53.0-public.1 | 2026-12-24 | "Check this computer". Package version: 4.53.0.
  - Tools has a new button. It looks at everything around Claudia that she cannot repair herself: Python and its parts,
    writing in her folder, room on the disk, whether one Claudia is running, whether she comes back after a restart and
    starts with Windows, Tailscale, the iPhone line and its firewall rule, the screens and their scaling, how fast the
    window draws, and the messages beside the clock. Each line says what is so, and what to do where something is not.
  - "Show a test message" proves that Windows lets her messages through. "Copy" takes the list along.
  - The same from the command line: python -m claudia computer. It changes nothing.
  - Ctrl+K, "Plan a new agent" puts the cursor straight into the Builder's question. Opening Claudia a second time now
    brings the open window to the front on Windows, instead of only making its button blink.
  - claudia/computer.py, claudia_desktop/check_view.py, claudia_desktop/pages/tools.py, claudia_desktop/window.py,
    claudia_desktop/__main__.py, claudia/__main__.py, tests/unit/test_v4530_computer.py, tests/desktop/test_check_view.py.

- v4.52.0-public.1 | 2026-12-24 | Answers that lead somewhere, and a search through everything that was said. Package version: 4.52.0.
  - Under Claudia's newest answer stand the next steps it is about: "Restart NineS…" when an agent she names is in
    trouble, "Open NineS", "Open the proposal for Key", or the page with the whole picture. Zapp and Meowth are never
    restarted from here, as before. A restart still asks first.
  - Ask Claudia has a search field (Ctrl+F). It looks through the whole record, also what was said in Discord or from the
    iPhone, by any words in any order. Esc goes back.
  - claudia/saying.py, claudia/inbox.py, claudia_desktop/pages/ask.py, tests/unit/test_v4520_leads.py,
    tests/desktop/test_search_the_talk.py, tests/unit/test_v4470_port.py.

- v4.51.0-public.1 | 2026-12-24 | The Builder's first page asks what to build. Package version: 4.51.0.
  - The Builder used to say "Nothing is being built" on an empty page. Now you write what you want in a sentence, choose
    a new agent or a better version of one you have, and start talking. The first message is already sent for you.
  - Below it: builds that stopped and wait for you (with Continue), plans you have not built yet, builds Claudia is
    running by herself, and what was finished lately with what it cost.
  - A build that still said "running" long after the computer was switched off is now shown as stopped and can be
    continued. A stopped build that was finished later no longer asks for you.
  - What you were writing stays when you change the look, and a running conversation is one click away.
  - claudia_desktop/pages/start.py, claudia_desktop/pages/builder.py, claudia_desktop/core.py, claudia_desktop/window.py,
    claudia_desktop/demo.py, triumvirate/service.py, tests/desktop/test_start_page.py.

- v4.50.0-public.1 | 2026-12-24 | A welcome that is worth reading after a big step up. Package version: 4.50.0.
  - After an update over many versions, "What's new" opened a list of fifty. Now it shows the nine things worth seeing
    first, each in one sentence with a "Show me" that goes there. "Every version" still opens the full list.
  - The same is there at any time: Ctrl+K, "What Claudia can do".
  - Ctrl+K also finds every single setting. Type "quiet" or "limit" and you land in the right field.
  - Text buttons such as "What happened?" and "All changes" now stand in line with the text above them.
  - claudia/highlights.py, claudia_desktop/tour_view.py, claudia_desktop/pages/fleet.py, claudia_desktop/pages/settings.py,
    claudia_desktop/window.py, claudia_desktop/theme.py, tests/desktop/test_tour.py, tests/desktop/test_whats_new.py.

- v4.49.0-public.1 | 2026-12-24 | Made for a wide screen. Package version: 4.49.0.
  - On a wide screen the Settings page stands in three columns, so every setting is in view at once on a 3440 x 1440
    display. The fields used to stretch across the whole screen, far from their names. The Tools page does the same.
  - A proposal's history and what became of similar ideas stand beside it when there is room, not below it.
  - Names and their values stay close together at every width.
  - Changes that belong to one version stand under one heading on an agent's page.
  - Times nearby read as you would say them: "Down since 4:56 AM", "today, 4:28 AM", "yesterday, 9:10 PM".
  - "2 orders are waiting", not "2 order(s) are waiting".
  - The keyboard walks down one column after the other, and on smaller windows nothing changes.
  - claudia_desktop/widgets.py, claudia_desktop/core.py, claudia_desktop/pages/, claudia/telemetry.py, claudia/watch.py,
    tests/desktop/test_wide_screen.py.

- v4.48.0-public.1 | 2026-12-24 | The conversation speaks plainly, and a broken number in an agent's file spoils nothing. Package version: 4.48.0.
  - Ask Claudia: what a button sent stood there as a code ("!approve P20261224-a2051f"). Now it reads "Approve. NineS:
    Shorten the daily summary to five lines". Point at it to see the command. Claudia's answers name the change as well.
  - What you asked from the phone is marked "from your iPhone".
  - An agent that writes "not a number" into its file (a common slip in trading programs) showed "$nan" on its page, and
    could turn the whole month's spending into "$nan". It now says "unknown" there and leaves everything else alone.
  - The limits themselves were never affected: they already refuse what they cannot read.
  - The iPhone line answered nothing at all when a message held half an emoji, or an unusable number stood in a file. Found
    by damaging files at random and comparing every answer with the contract: 1,534 damaged fleets, no fault left.
  - claudia/saying.py, claudia/files.py, claudia/telemetry.py, claudia/builds.py, claudia/week.py, claudia/fleet.py,
    claudia/inbox.py, claudia/phone.py, claudia_desktop/core.py, claudia_desktop/pages/ask.py,
    tests/unit/test_v4480_words.py, tests/desktop/test_words_in_the_talk.py.

- v4.47.0-public.1 | 2026-12-24 | The line to the iPhone takes no other program's port, and says what is in the way. Package version: 4.47.0.
  - The port is 8496 now. 8486, which 4.46.0 used, belongs to another program of the fleet.
  - Before Claudia opens a port she looks whether a program answers there already. Windows would let two programs share
    one, and Claudia would quietly have taken what Tailscale sends to the other.
  - If the port is taken she uses the next free one. Once a phone is connected the port stays the same, and the window
    says plainly when another program has taken it.
  - While the QR code is shown, the window says when your iPhone has reached this computer.
  - If nothing arrives within 20 seconds it says what may be in the way, with one button for the Windows firewall. It lets
    in this one port, and only your Tailscale devices. Windows asks you before anything is changed.
  - claudia/phone.py, claudia_desktop/phone_view.py, docs/PHONE_API.md, tests/unit/test_v4470_port.py,
    tests/desktop/test_phone_pane.py.

- v4.46.0-public.1 | 2026-12-24 | Claudia's side of the new iPhone app. Package version: 4.46.0.
  - New: "iPhone" on the Settings page. Switch it on, choose "Connect an iPhone", and point the Claudia app at the QR code.
    The phone then shows your agents, talks to Claudia, takes your decisions, restarts agents and can stop Zapp and Meowth.
  - It is off until you switch it on. Claudia listens only on this computer's Tailscale address, so neither your home
    network nor the internet can reach her this way, and nobody else gets so much as an answer.
  - A code lets one phone in, once, within five minutes. After five wrong tries it is void. Claudia keeps only a fingerprint
    of each phone's key. You see every phone with when it was last here, and a removed one is out at once.
  - What a phone cannot do, on purpose: change settings, money limits or keys, add money to a build, switch on a new version
    of Zapp or Meowth, or start or restart either of them. The emergency stop works, and waits for nothing else.
  - A tap that has to be sent twice, because the first answer got lost, is done once.
  - The phone uses the same limits and refusals as the window's buttons, and its requests stand in the same conversation.
  - The app itself is made separately; docs/PHONE_API.md is the agreement between the two.
  - claudia/phone.py, claudia/inbox.py, claudia/emergency.py, claudia/bot.py, claudia_desktop/phone_view.py,
    claudia_desktop/qr.py, docs/PHONE_API.md, tests/unit/test_v4460_phone.py, tests/desktop/test_phone_pane.py.

- v4.45.0-public.1 | 2026-12-24 | Only one Claudia at a time, and a restart that tells you whether the agent really came back. Package version: 4.45.0.
  - "Restart Claudia" used to start a second Claudia and leave the first one running. Two of them answer everything twice,
    and the second forgets the build the first is in the middle of. Now she first tries whether the new start would work,
    then ends, and start_claudia.bat starts her again in the same window. If it would not work she stays, and says why.
  - A second Claudia for the same folder no longer starts, whoever tries. It says that one is running and closes.
  - "Restart" of an agent answered "Restarted" the moment the start file was opened, whether the agent came up or not.
    Now Claudia watches for the first sign of life of the new process and says "back after 9 s", or that it did not come
    back, or that the old one was never stopped. The agent's page, the list and the side bar show it while it happens.
  - After a switch to a new version, the old version could vouch for the new one if nothing had stopped it. It cannot now.
  - If the way back to the old version fails too, Claudia says URGENT with what to do by hand. It used to end silently.
  - A switch that cannot write the agent's CURRENT file changes nothing, instead of leaving it half done.
  - Claudia switches her own version the same careful way: the other version has to show that it can start first.
  - The window knows at once when Claudia was closed, instead of three minutes later.
  - New: claudia bot --check looks whether she could start, and starts and sends nothing.
  - claudia/one.py, claudia/restarts.py, claudia/bot.py, claudia/deployer.py, claudia/process.py, claudia/commands.py,
    claudia/install.py, claudia/recover.py, start_claudia.bat, claudia_desktop/, tests/unit/test_v4450_restart.py.

- v4.44.0-public.1 | 2026-12-24 | A request from the window runs once or not at all, and you see on every page what Claudia is busy with. Package version: 4.44.0.
  - Claudia now takes a request out of her inbox before she starts on it. Before, she removed it afterwards: if Windows
    held the file for a moment, the same request ran again two seconds later, "more budget for a build" included.
  - Anything that took longer than 25 seconds, such as switching a version on, was reported as "Claudia did not pick this
    up. Nothing happened" while she was working on it. Now it says that she is on it, and for how long.
  - What she is doing for you stands at the bottom of the side bar, on every page, until she has answered.
  - If she is restarted in the middle of something, she says so and does not run it again by herself.
  - When her record of this month's AI cost cannot be read, she asks no paid model until it can. It used to count as $0.
    A call that could not be written down is still counted, and written down later.
  - Fleet Apps 1.6.1 needs no change and gets the same benefit: it looks at the same files.
  - claudia/inbox.py, claudia/ledger.py, claudia_desktop/core.py Desk.doing, claudia_desktop/window.py,
    tests/unit/test_v4440_once.py, tests/desktop/test_window.py.

- v4.43.0-public.1 | 2026-12-24 | After an emergency stop, not being able to look is never called "stopped". Package version: 4.43.0.
  - Claudia reads Zapp's own record to see whether a stop worked. If that record could not be read at that moment, and
    Zapp was between two heartbeats, she could say "Zapp is not running" and never look again. Now she says that she cannot
    tell, keeps looking, and after two and a half minutes asks you, loudly, to look yourself.
  - When a stop did not work, the dialog has a button to the agent's folder, and on Windows one to Task Manager.
  - An agent that was moved to the Mac mini stays refused here even while its note cannot be read. The name of the note is
    enough, so it can never be started twice over a locked file.
  - claudia/emergency.py, claudia/moved.py, claudia_desktop/stop_view.py, tests/unit/test_v4270_did_it_stop.py,
    tests/unit/test_v4230_moved.py, tests/desktop/test_stop_shown.py.

- v4.42.0-public.1 | 2026-12-24 | Coming from an older Claudia, you now see what is new, one line per version, with the details a click away. Package version: 4.42.0.
  - The first start of this window on a fleet that Claudia already looks after says so, and keeps saying so until you
    have read it. Before, only updates from 4.33.0 on were announced, so the biggest change of all went unmentioned.
  - "What's new" is a list you can fold open. With more than three versions only the first is open; the arrow, the title
    and the keyboard all open one.
  - Dialogs with a long list no longer run underneath their own buttons on a small screen or with large text.
  - Ctrl+J no longer skips an item after you have dealt with the one before it, and "Claudia is paused" opens Tools, where
    the button for it is.
  - Searching Settings finds words in any order: "size text" finds "Text size".
  - claudia/whatsnew.py, claudia_desktop/widgets.py Fold, claudia_desktop/window.py next_need, claudia_desktop/pages/fleet.py,
    tests/desktop/test_whats_new.py, tests/desktop/test_window.py.

- v4.41.0-public.1 | 2026-12-24 | Dropping files on the builder is safe now, and a first start on a small screen shows what to do. Package version: 4.41.0.
  - Several folders or files dropped together are all attached, one after the other. You are asked once first, because
    what you attach is sent to the AI models that do the work.
  - A drop is only taken while the builder waits for your next message. It can no longer be taken for the answer to a
    yes or no question, such as "Begin building?", and nothing you had typed is lost by attaching something.
  - The first steps on a new computer are easier to read, and a small window or large text has a button to them. Before,
    they never appeared there. They now say plainly that Claudia needs Discord's token to start: 4.29.0 called it optional.
  - Tabbing onto a chart shows where the keyboard is right away, starting at the newest part. An empty chart is passed over.
  - claudia_desktop/pages/builder.py, claudia_desktop/pages/fleet.py FirstSteps, claudia/firststeps.py, claudia_desktop/widgets.py KeyWalk,
    tests/desktop/test_drop.py, tests/desktop/test_chart_keyboard.py, tests/desktop/test_first_steps.py.

- v4.40.0-public.1 | 2026-12-24 | Drop a folder or a file onto a conversation with the builder to attach it. Package version: 4.40.0.
  - The same as the "Attach a folder" button, for a folder or file already sitting on the desktop or in Explorer. A clear
    outline says where to let go.
  - Not finished in this version: of several things dropped together only the first was attached, a drop while she was
    working was lost without a word, and a drop during a yes or no question was taken for the answer. Fixed in 4.41.0.
  - claudia_desktop/pages/builder.py SessionView.dragEnterEvent/dropEvent.

- v4.39.0-public.1 | 2026-12-24 | Ctrl+J goes straight to the next thing that needs you, from anywhere in the window. Package version: 4.39.0.
  - The most urgent one first; again for the next one, and once past the last it comes back to the first. It opens the
    right page and says in words what it is.
  - Nothing waiting: it says so instead of doing nothing.
  - Listed with the others under F1. claudia_desktop/window.py next_need, tests/desktop/test_window.py.

- v4.38.0-public.1 | 2026-12-24 | Ask Claudia remembers the last thing you typed, and offers what is new about her. Package version: 4.38.0.
  - Up arrow in an empty box brings back your last message, ready to change and send again, the way a chat usually works.
    It leaves a box you have already started typing in alone.
  - A new button, "What's new about you?", asks the same thing the window tells you by itself after an update.
  - claudia_desktop/pages/ask.py, tests/desktop/test_window.py.

- v4.37.0-public.1 | 2026-12-24 | Today's hour-by-hour bars join the other charts in answering the keyboard. Package version: 4.37.0.
  - On History, Today: Tab onto an agent's row and use the left and right arrow keys to go through when it should start,
    when it did, when it stopped, and when a new version began, the same words the mouse would show at that point.
  - With 4.30.0, 4.35.0 and 4.36.0, this means every chart in the window (a build's steps, the seven-day bar, today's
    bar, spending, and a proposal's before-and-after picture) can be read entirely from the keyboard.
  - claudia_desktop/widgets.py Lane, tests/desktop/test_chart_keyboard.py.

- v4.36.0-public.1 | 2026-12-24 | Every chart in the window can be explored from the keyboard now, not only pointed at. Package version: 4.36.0.
  - The seven-day bar on each agent's page, the spending columns, and a proposal's before-and-after chart: Tab onto one
    and use the left and right arrow keys to go through it, the same reading a mouse gives when it hovers over it.
  - Before this, a keyboard or screen reader user could see that a chart existed but not what any single part of it said.
  - claudia_desktop/widgets.py Strip, Bars, BeforeAfter, tests/desktop/test_chart_keyboard.py.

- v4.35.0-public.1 | 2026-12-24 | What each build step is for now works from the keyboard, not only the mouse. Package version: 4.35.0.
  - 4.30.0 let you hover a build's seven steps to hear what each one is for. Tab onto the row and use the left and right
    arrow keys to do the same: a ring marks which step is chosen, and a screen reader reads its words.
  - Any progress row without this kind of explanation is unchanged: it does not take the keyboard's attention for
    nothing.
  - claudia_desktop/widgets.py Steps, tests/desktop/test_stage_words.py.

- v4.34.0-public.1 | 2026-12-24 | "What's new" also works from Discord, and the guide finally lists every command. Package version: 4.34.0.
  - !whatsnew says what changed in Claudia lately, in plain words, the same notes the window shows after an update.
    !whatsnew 3 looks back three versions.
  - USER_GUIDE.txt and README.md now list every Discord command, including !problems, !today, !week, !backups and
    !backup, some of which had been missing from the written guide since they were added.
  - claudia/commands.py _cmd_whatsnew, tests/unit/test_v4330_whatsnew.py.

- v4.33.0-public.1 | 2026-12-24 | After an update, Claudia tells you what changed, in plain words. Package version: 4.33.0.
  - The first time the window opens after a new version, a line says which version she is on and what is new about it.
    "What's new" opens every change since the version you last saw, newest first, with the technical detail left out.
  - "Not now" hides it until next time; reading it once is enough, it does not ask again for the same version.
  - A brand new installation says nothing here: there is no older version of hers to compare with yet.
  - claudia/whatsnew.py, tests/unit/test_v4330_whatsnew.py, tests/desktop/test_whats_new.py.

- v4.32.0-public.1 | 2026-12-24 | Settings has a search box now. Package version: 4.32.0.
  - Type a word, or press Ctrl+F, and only the settings about it stay on the page. Money limits, Discord, quiet hours, the
    look of the window and every other field are searched by their own words, not just their title.
  - Ctrl+F already worked in other pages; now it works in Settings too, the one page with the most to scroll through.
  - Opening one setting from elsewhere, such as a warning about it, clears an old search first, so it is never hidden.
  - claudia_desktop/pages/settings.py, tests/desktop/test_settings_search.py.

- v4.31.0-public.1 | 2026-12-24 | The window opens in a third of the time it used to. Package version: 4.31.0.
  - Building the nine pages up front took most of the time before the window appeared. Now only Fleet, Ask and Builder,
    which must watch in the background, are built right away; the rest are built the first time you open them, once.
  - Measured on the test computer in the cloud, not on yours, 5 starts each: a median of 0.63 s (0.61 to 0.91) went to a median of 0.31 s (0.28 to 0.32) before the window shows its data.
  - Nothing else about it changed: the same pages, the same buttons, the same keyboard shortcuts, in the same place.
  - claudia_desktop/window.py _Pages, tests/desktop/test_lazy_pages.py.

- v4.30.0-public.1 | 2026-12-24 | Hovering a build's steps now says what each one is for. Package version: 4.30.0.
  - Contract, Build, Review, Fix, Verify, Last look, Release: hovering any of the seven shapes, on a proposal's build or on
    a build run, now says in one plain sentence what that step is for and whether it is done, happening now or still to come.
  - Before, these were only names; you had to know what a "Contract" or a "Last look" meant.
  - claudia_desktop/widgets.py Steps, tests/desktop/test_stage_words.py.

- v4.29.0-public.1 | 2026-12-24 | A fresh computer now gets a checklist instead of an empty page. Package version: 4.29.0.
  - Fleet, before any agent has been found, shows five steps with what is ready and what is next: settings, an AI key,
    Discord (optional), an agent folder, and Claudia running. Each one is checked, not guessed: it reads which names are
    set in .env, never a value, and never writes anything.
  - "Open Settings" and "Open .env" (or its example) open the right place; "Start Claudia" goes to Tools.
  - claudia/firststeps.py, tests/unit/test_v4290_firststeps.py, tests/desktop/test_first_steps.py.

- v4.28.0-public.1 | 2026-12-24 | Logs are read once, and the way to the trouble in them is one click. Package version: 4.28.0.
  - Every question about a log ("what keeps going wrong", the week, the help file) read all of it again. Now a log is read
    once and then only what was added. On a pretend fleet of 21 agents with a log of 200,000 lines: !problems 2.6 s to 0.03 s,
    !week 2.6 s to 0.28 s (medians of 3 after the first).
  - Logs page: the last 24 hours of a log as a bar, a column for every half hour with an error or a warning. A click, or
    F3 and Shift+F3, goes to those lines, also far back in a long log, with the lines before them in sight.
  - Defect: hiding keys looked at every variable of the computer for every line of a log. It is as strict as before and
    looks again only when they change.
  - Defect: asking for another place in a log while the first was still being read was forgotten.
  - claudia/logbook.py, tests/unit/test_v4280_logbook.py, tests/desktop/test_log_day.py.

- v4.27.0-public.1 | 2026-12-24 | Did it really stop? Package version: 4.27.0.
  - Before, an emergency stop ended with "sent". Whether the agent obeyed, nobody looked. Now somebody does.
  - In the window a sheet shows each agent and is renewed every second: stopping, stopped, or in red "has NOT stopped", with
    what to do and which programs to end by hand if its own app does not help.
  - In Discord she says once that it worked, or loudly that it did not, also in the quiet hours. A stop counts as ignored after
    150 seconds: Zapp's own supervisor ends a hanging Zapp after 90.
  - Zapp's supervisor writes down why Zapp is off. Claudia reads that now. Stopped on request is grey and calm, no longer
    "looks stopped or stuck"; if the limits changed and it waits for your confirmation, it says so in its own words.
  - She still can only stop, never start, and never ends a program herself.
  - claudia/emergency.py, claudia_desktop/stop_view.py, tests/unit/test_v4270_did_it_stop.py, tests/desktop/test_stop_shown.py.

- v4.26.0-public.1 | 2026-12-24 | High contrast. Package version: 4.26.0.
  - Two new looks in Settings, "Dark, high contrast" and "Light, high contrast": the same hues, every word at 7 to 1 or
    better (AAA, the strictest level of the web's reading rules), every outline at 4.5 to 1 or better.
  - With "Same as this computer", Windows' own contrast setting is followed, also when it changes while she is open.
  - In these looks anything you can click that is only a word is underlined, filled buttons have an edge, and the ring
    round the part the keyboard is on is thicker.
  - Ctrl+K has "High contrast", and "Light or dark" keeps the contrast you chose.
  - claudia_desktop/theme.py, tests/desktop/test_theme.py.

- v4.25.0-public.1 | 2026-12-24 | The day in one picture. Package version: 4.25.0.
  - History opens on "Today": one line that says what matters, then every agent's day from midnight to midnight. A frame
    shows when it should run, green when it did, red when it was down, a diamond where a new version began.
  - "What comes next" lists the next 24 hours: which agent starts when, when she reads the break room, the quiet hours.
  - Pointing at a bar says what it is and from when to when. A name opens that agent.
  - The same page as text: !today in Discord, "How is today going?" on the Ask page, `python -m claudia today`.
  - Right on the two days a year when the clock changes, and for hours that go over midnight.
  - claudia/today.py, claudia_desktop/pages/today.py, tests/unit/test_v4250_today.py, tests/desktop/test_today_page.py.

- v4.24.0-public.1 | 2026-12-24 | Damaged files, and files that Windows holds on to. Package version: 4.24.0.
  - Found by damaging the files of a pretend fleet at random several hundred times and by reading every place that writes one.
  - Defect: when her own state file was damaged, she started as if nothing had ever happened: not paused, no agent on hold,
    no build money spent this week. She now uses the last good copy, starts paused and says why.
  - Defect: one agent whose CURRENT file was damaged hid the whole fleet, in the window, in Discord and from her own watch.
    Now that agent alone is marked, with what is wrong. She does not switch its version until the file is right again.
  - Defect: a damaged record of version switches was replaced by an empty one at the next switch. She now refuses to switch.
  - Defect: on Windows a file cannot be replaced while another program reads it, so a write could fail now and then. She
    tries again for a moment first.
  - Settings, notes and signs of life saved by PowerShell or Notepad (UTF-16, or with a mark in front) are read.
  - Settings page: if claudia.toml is damaged, the last copy that works is offered, with its money limits, before anything
    is changed. The damaged file is kept.
  - Tools page: a line "Her files" says whether all of them can be read.
  - claudia/files.py, tests/unit/test_v4240_windows_files.py, tests/desktop/test_put_back.py.

- v4.23.0-public.1 | 2026-12-24 | Agents that live on another computer. Package version: 4.23.0.
  - When an agent is moved to the Mac mini, the move leaves a note in its old folder, MOVED_TO_MAC_MINI.txt. Claudia now
    reads that note. The agent is shown as "on the Mac mini", in grey, at the end of the list. Before, one with a CURRENT
    file was called dead, with a red message and a Restart button.
  - She never starts, switches or builds for such an agent here, whoever asks and from wherever: it must never run on two
    computers. The refusal is in the last step before a program is started, so no other way leads around it.
  - If it does run here although the note says otherwise, that is a red alarm.
  - The emergency stop still sets the switch in this folder, and now says plainly that this does not stop the agent on the
    other computer. It would have said "sent".
  - claudia/moved.py, tests/unit/test_v4230_moved.py.

- v4.22.0-public.1 | 2026-12-24 | A help file to give to Claude. Package version: 4.22.0.
  - "Help file" on an agent's page and beside a problem in Logs puts everything known about its trouble on one page: how
    it is, what keeps going wrong, when it was down and what came before, what the running version changed, its files and
    the end of its log. Paste it into a chat, with your question on top. Before, that meant opening four places.
  - You read it first and untick what should stay out. Keys, addresses, phone and long id numbers and your Windows name
    are always taken out, and money unless you tick it. Every place where something was taken out is marked. Nothing is
    sent from the window.
  - python -m claudia helpfile <agent> prints the same page. Ctrl+K finds "Key help file" and "Backups".
  - claudia/helpfile.py, claudia_desktop/help_view.py, tests/unit/test_v4220_helpfile.py, tests/desktop/test_help_file_shown.py.

- v4.21.0-public.1 | 2026-12-24 | Backups you can trust. Package version: 4.21.0.
  - History has a third part, "Backups": every version that was kept, whether its zip opens, and the room on the disk.
    Every file in every zip is read against the checksum stored beside it, so a zip that was cut short or went bad shows
    up now and not on the day it is needed. A zip that has not changed is read once.
  - "Back up now" packs an agent's running version at any time. "Take a copy out" unpacks a kept version into a folder of
    its own beside the zip, to look at or to copy files from. "Go back" is on the same line.
  - Defect fixed: Claudia zipped the old version before a switch and never looked at the zip. Now she reads it back, and
    when it does not open nothing is switched and no older backup is thrown out.
  - Once a day she looks at all of them and says so when one is damaged or less than 5 GB is free.
  - !backups [agent] and !backup <agent> (owner only); python -m claudia backups. Keys are never in a backup.
  - Quiet buttons that cannot be pressed are grey again; they kept the colour of the ones that can.
  - claudia/vault.py, tests/unit/test_v4210_backups.py, tests/desktop/test_backups_shown.py.

- v4.20.0-public.1 | 2026-12-24 | Quiet hours, and settings that do what they say. Package version: 4.20.0.
  - Settings has "Quiet hours", drawn on a bar of the day. Between them Claudia collects her news and posts one message
    in the morning, with the time beside each line. An agent with real money going down or stopping, and a switch that
    went wrong, are said at once. If you write to her at night she answers, and for half an hour everything comes
    directly. The window shows everything live. Off until you choose an hour. What is held survives a restart.
  - Six settings had no effect: the hour the break room is read, the hours between reminders, the days before a change
    is measured, the hours the other agents have to answer, the seconds to wait after switching on, and the backups kept
    per agent. They were saved and then never read. Now they do what they say. With the values as shipped, only the hour
    is different: the break room is read at 6 AM, not 24 hours after the last time.
  - The same goes for the look-back of the break room, the days a repeated idea counts as the same, and the two values
    for building without asking, which can only make that stricter.
  - claudia/quiet.py, tests/unit/test_v4200_quiet_and_settings.py, tests/desktop/test_quiet_shown.py.

- v4.19.0-public.1 | 2026-12-24 | A restart in the middle of a build leaves nothing hanging. Package version: 4.19.0.
  - When the computer or Claudia restarted during a build, the proposal said "Building" for ever: it could not be
    resumed, and what it had cost was missing from the week's budget. Now she looks at the build's own folder when she
    starts. Cut off: it becomes "Build stopped, needs you" with "Resume build", at the step it had reached. Finished
    meanwhile: "Ready to switch on". Still running by itself: she waits for it and starts nothing beside it. Never
    begun: it asks for your approval again.
  - A switch to a new version that was cut off is written down when the agent turns out to run on it, so it can be taken
    back and is measured. If the agent gives no sign of life she says so and names the command to go back.
  - None of this starts a build, spends money or switches a version. That stays your choice.
  - A stopped or running build shows its seven steps and what it has used on its proposal's page.
  - claudia/recover.py, tests/unit/test_v4190_recover.py.

- v4.18.0-public.1 | 2026-12-24 | Did the fix work? Package version: 4.18.0.
  - A change you asked for from "What keeps going wrong" or "What happened?" is followed up by counting the same problem
    again: how often in the 7 days before, how often since. Its page under Proposals says it from the first day on.
  - Better or worse is only said when chance is ruled out (an exact test that knows how long the agent ran on each side);
    before that it says "too early to say". A count in a log never undoes a version.
  - The 7-day result uses that count too. Until now such a request could not be measured at all.
  - Logs says beside a problem that a fix was already asked for, or is live and the problem still comes, with a button
    that opens the request.
  - claudia/followup.py, tests/unit/test_v4180_followup.py, tests/desktop/test_followup_shown.py.

- v4.17.0-public.1 | 2026-12-24 | The week on one page. Package version: 4.17.0.
  - History opens on "The week": one sentence that says what mattered, four numbers beside those of the week before, a
    bar for every agent with when it ran and when it was down, what is new, and what keeps going wrong. You can go back
    four weeks. The list of all changes is the second tab.
  - A problem that came often and has not come once this week is shown as gone, as long as the agent still writes its log.
  - "!week" says the same in Discord, "claudia week" on the command line, "Copy as text" in the window. It is counted on
    this computer: no AI model, no cost. What is not known (nobody looked) is said, not guessed.
  - claudia/week.py, tests/unit/test_v4170_week.py, tests/desktop/test_week_page.py.

- v4.16.0-public.1 | 2026-12-24 | Claudia works without Discord. Package version: 4.16.0.
  - Until now she ended when Discord could not be reached at start (no internet yet, an outage, a refused token), and
    nobody watched the agents. Watching, building, measuring and the buttons in the window now run from the first second;
    the line to Discord is tried again in the background, after 15 seconds at first and every 5 minutes at most.
  - News that could not be posted is kept for 12 hours while there is no line (it was 10 minutes) and then says when it
    was meant to arrive. A message Discord itself refuses is still given up after 10 minutes.
  - A token that is not accepted, or switches that are off in the Discord Developer Portal, are named in plain words.
  - Tools opens with three lines: the agents, her answers, Discord, each with whether it works. The side bar and
    "Needs you" say so too when Discord is away for more than two minutes.
  - One damaged build record no longer hides all the others.
  - claudia/link.py, tests/unit/test_v4160_without_discord.py, tests/desktop/test_no_discord.py.

- v4.15.0-public.1 | 2026-12-24 | What keeps going wrong, counted from the agents' own logs. Package version: 4.15.0.
  - Logs opens on a list of the problems that come back: the same line with other numbers and names is one problem. Each
    says how often it came this week, on how many days, and whether that is more than the week before.
  - Each one has its two weeks as bars, "Request a fix…" with the text already written, "Find it in the log", and
    "Set aside" for what you know and accept. What you set aside can be brought back.
  - "!problems" says the same in Discord, "claudia problems" on the command line, and Claudia uses it when you ask what
    is wrong. The counting is done on this computer: no AI model, no cost.
  - An error and the traceback under it are one problem, named by the traceback's last line. A log too short to compare
    claims no trend.
  - claudia/problems.py, tests/unit/test_v4150_problems.py, tests/desktop/test_problems_tab.py.

- v4.14.0-public.1 | 2026-12-24 | A new version is watched for its first days, whoever switched it on. Package version: 4.14.0.
  - Until now a new version was watched for a quarter of an hour. Claudia now compares its first four days with the week
    before: problems in the log that are new, outages of that agent alone, and far more problems a day than before.
  - It works for versions switched on outside Claudia too, because she notes when an agent starts to run another one.
  - When something is worse, the Fleet page says exactly what, with "Go back to <version>…" beside it, and Discord says
    it once. When nothing is worse, one calm line says so. She never goes back by herself.
  - A problem that existed before is not blamed on the new version, nor an outage of the whole PC. A log that does not
    reach back far enough is said to be too short, instead of calling everything in it new.
  - claudia/aftercare.py, tests/unit/test_v4140_aftercare.py, tests/desktop/test_aftercare_banner.py.

- v4.13.0-public.1 | 2026-12-24 | When an agent went down, Claudia says what came before it. Package version: 4.13.0.
  - "What happened?" on the Fleet page lists every outage of the last 7 days with a suspect: other agents that went down
    at the same moment (then it was the PC), a version switched on the day before, the last problem in the log, or a
    log that simply stops. The log lines just before are one click away, with keys hidden.
  - She notices when several outages look alike: the same problem each time, or the same time of day.
  - "Request a fix…" opens a change request that already says all this, for you to read and change first.
  - The red message in Discord names the last problem in the log. "!fleet <agent>" and her answers name the last outage.
  - An agent that went down three times in a week is on the "Needs you" list, even when it runs again.
  - Everything is worked out from files on this computer. No AI model is asked, so it costs nothing.
  - claudia/outages.py, tests/unit/test_v4130_outages.py, tests/desktop/test_outages_sheet.py.

- v4.12.0-public.1 | 2026-12-24 | What the builds cost, step by step, and what the money bought. Package version: 4.12.0.
  - Spending has a new part: how many finished versions the builds gave, what each cost, and what went into builds that
    are not finished. "!builds" says the same in one line.
  - Bars show which step takes the money: the plan, the code, looking for mistakes, fixing, testing, the last look.
  - It also says what was saved by not paying twice for text already read, and what was lost on answers cut off.
  - Claudia's own answers show where the month will end at this pace.
  - Models without spending this week are one line, not a row of empty bars.
  - Fixed: a model that self-improvement had adopted was silently replaced by the standard one in every build Claudia
    started. It is now used where it fits. It never brings another company's model into a Claude-only build.
  - Fixed: "!builds" said "done at done" for a finished build.
  - tests/unit/test_v4120_worth.py, tests/builder/test_overrides_and_modes.py, tests/desktop/test_spending_worth.py.

- v4.11.0-public.1 | 2026-12-24 | A week of every agent, not only this minute. Package version: 4.11.0.
  - Claudia looks at every agent once a minute. She now also writes down when one starts, rests or goes down.
  - The Fleet page shows the last 7 days as one strip: running, off as planned, down, and "no record" for the hours
    when Claudia herself was off. A short outage stays wide enough to see; point at it for the exact times.
  - One sentence says it in words: how much of the time it should run it did run, how often it went down, the longest
    outage and the last one. "!fleet <agent>" and Claudia's answers say the same.
  - Hours nobody looked, planned rest and a stop on purpose never count against an agent.
  - The record holds only changes, in logs/uptime.jsonl, and trims itself to 35 days when it grows past 1.5 MB.
  - Also: the list of backups you can go back to is in version order (4.9 before 4.10).
  - claudia/uptime.py, tests/unit/test_v4110_uptime.py, tests/desktop/test_uptime_strip.py.

- v4.10.0-public.1 | 2026-12-24 | Results are fairer: an outside outage no longer judges a change. Package version: 4.10.0.
  - When an agent's own log shows a time-out, a lost connection or somebody else's server failing, readings taken in
    those minutes are left out of the before-and-after comparison, on both sides. The result says how many.
  - Not when the change may be the cause: failures spread over most days, twice as common on one side, or touching more
    than a third of a side are all kept, and the result says so.
  - The chart shows left-out readings as open circles, each with its time and the reason.
  - In a test of 150 changes that did nothing, with a server down for 40 hours in the week after, the change was wrongly
    called worse 97 times before and 9 times now. Changes that cause failures all week are still caught.
  - A metric source in agents.toml may name its own pattern (outside = "...") or switch this off (outside = false).
  - claudia/outside.py, tests/unit/test_v4100_outside.py.

- v4.9.0-public.1 | 2026-12-24 | New ideas are judged with what happened to ideas like them. Package version: 4.9.0.
  - New on a proposal: "Ideas like this one, before". It shows how similar ones ended (it helped, no clear difference,
    made things worse, taken back, you said no), with the readings, one click away.
  - The scoring of new ideas now sees the same records, so a kind of change that did not help before scores lower.
    Nothing is ever dropped because of it, and no extra question is sent to a model.
  - Proposals can be sorted "Best first": what an idea may bring for the work it takes, tempered by how such ideas
    went. The window remembers the choice.
  - The gain and the work Claudia scored are now shown ("Worth it?").
  - claudia/experience.py, tests/unit/test_v490_experience.py.

- v4.8.0-public.1 | 2026-12-24 | Oracle, your own AI server, can write Claudia's words. Package version: 4.8.0.
  - New, off until you choose it: Settings, "Who writes Claudia's words". With Oracle, her answers, reading the break
    room, scoring ideas and the meeting room cost nothing and stay on your own computers. The builder is separate.
  - There is never a paid fallback. If Oracle is off, busy or refuses the key, Claudia says which, and what to do.
    Ideas waiting to be scored simply wait for the next round.
  - "Try Oracle" sends one tiny question and says how long it took, and which model answered.
  - Free answers are marked in the conversation and counted apart on Spending. The monthly limit does not stop them.
  - The key is only sent to an encrypted address or one inside your own network, and never follows a redirect.
  - New in .env: CLAUDIA_WRITER, ORACLE_URL, ORACLE_API_KEY. Without them nothing changes.

- v4.7.0-public.1 | 2026-12-24 | Keys kept in settings files stay on this computer, whatever form they are written in. Package version: 4.7.0.
  - Fixed: a key written the way settings files write it ("api_key": "...", broker_token: ..., API_KEY: str = "...")
    could reach the AI models when an agent was attached or improved, or be repeated in a log or a Discord message.
    Of eight common ways to write one, six or seven got through before; now none does. It remains a safety net: a
    short password, or one with symbols, can still be missed.
  - New: when you attach a folder in the Builder, a card says what stays on this computer: files that are never
    opened, and values that were blanked, with the file they are in.
  - Fixed: an agent that forgot to list a package it needs passed the build and failed on its first real start. It is
    now tested in an environment of its own. Practice builds still need no internet.
  - Fixed: no internet while a real build installs its tools stops the build with a plain message, before paid
    repair rounds are spent on it.
  - Fixed: "it sorts records in order" no longer counts as handling money, and "no money, but it places orders" does.
  - Fixed: an agent attached "for reference only" stayed that way in the conversation but became the one to improve
    when the build started from the saved plan.
  - Most of these fixes come from the stand-alone Triumvirate builder (now 1.3.1 inside Claudia).

- v4.6.0-public.1 | 2026-12-24 | Damaged files cannot blank a page, and a rejection can be taken back. Package version: 4.6.0.
  - Reject no longer asks "are you sure?". It waits six seconds with an Undo button (Ctrl+Z) and only then goes to
    Claudia. Closing the window sends it. Approving and switching on still ask first.
  - Fixed: one proposal, lesson or build record with damaged contents could stop its whole page, or the answers,
    from showing. What can be read is shown, the file is named under "Needs you", and a click opens its folder.
  - Fixed: a proposal whose risk level could not be read counted as harmless when it was switched on. It now counts
    as level 2, where the owner decides twice.
  - Found by feeding the window and the answers some 430 rounds of files damaged at random; the last 178 rounds,
    after the fixes, gave no error.
  - tests/unit/test_v460_damaged_files.py.

- v4.5.0-public.1 | 2026-12-24 | A workshop for agents that are still being made. Package version: 4.5.0.
  - Builder has a Workshop tab: every agent without an app of its own, found by itself. It shows whether the agent
    runs, what it reports, the end of its log, and eight steps from a folder with code to a finished agent.
  - "Let the builder finish it" starts a planning conversation with the missing steps already written down.
  - Start and Stop use the agent's own start script and stop file. Before a start the window reminds you that some
    agents may run on one computer only.
  - Reads the same `shell.json` as the Shell page of the older desktop apps, whose work this takes over. A list
    replaces the numbered bays, so nothing has to wait for a free one.
  - A shell.json can not point outside its agent's folder, also not through a link, and values whose name sounds
    like a key are not shown.
  - New claudia/workshop.py; tests/unit/test_v450_workshop.py.

- v4.4.0-public.1 | 2026-12-24 | Results you can see, and an early word when a change does harm. Package version: 4.4.0.
  - From the second day after a version is switched on, Claudia looks once a day. When it is clearly making its
    number worse she says so once, on Discord and under "Needs you". She changes nothing: going back is your
    choice, and the 7-day result still comes. An early word needs twice the readings and ten times the certainty.
  - A switched-on or measured proposal shows its readings as a chart: before, after, and the typical value of each.
  - Fixed: "Measure now" before the 7 days were over closed the measurement for good on half the evidence, and could
    even undo a cosmetic change. It now says how it is going so far and leaves the 7-day result alone.
  - tests/unit/test_v440_early_look.py.

- v4.3.0-public.1 | 2026-12-24 | Answers cost a third of what they did, and show their price. Package version: 4.3.0.
  - A question is sent with the facts it is about instead of every agent's log. On a made-up fleet of six with
    ordinary logs, a dozen everyday questions send 66% less to the model. Every agent still gets one line.
  - The answers also know more: the figures the Fleet page shows, agents nobody registered, the schedule.
  - Fixed: with many agents the logs could push the list of proposals out of the text, because it was cut at
    12,000 characters with the logs first.
  - "And Key?" or "why?" within 15 minutes of a question keeps its subject.
  - Ask Claudia shows what each answer cost and what is used of the month's allowance; where an answer came from
    is a quiet line under it. Commands and buttons stay free.
  - New tools/answer_cost.py measures it without a key; tests/unit/test_v430_answers.py.

- v4.2.0-public.1 | 2026-12-24 | Since you last looked, and told when something needs you. Package version: 4.2.0.
  - The Fleet page counts what is new since you last pressed "Got it": new versions, proposals that moved, other
    changes. "Show me" lists them and opens each one. Only short fingerprints are stored, no texts.
  - A notification when something new needs you while the window is not in front. One line for several things at
    once, never the same thing twice in half an hour, and nothing for trouble that was there when you opened it.
  - The window can keep watching from the tray after you close it (off until you choose it in Settings).
  - Times in the window read 7:05 PM, like the agents' schedules.
  - New claudia_desktop/tray.py; tests/desktop/test_news_and_tray.py.

- v4.1.0-public.1 | 2026-12-24 | See what a new version changes before you switch it on. Package version: 4.1.0.
  - A built proposal has "What it changes": a summary first, then every file and setting, line by line. The same
    view opens from History for any version, also those that were not built by Claudia.
  - The summary points at what deserves a look: files on the path to money or orders, locked files, files the
    proposal never named, tests that disappeared, new packages and new internet addresses in the code.
  - Read only. Live data, logs and environments are left out, files that may hold keys are not opened, and a line
    or setting that looks like a key is hidden.
  - Also `!diff <id>` in Discord and `python -m claudia compare OLD NEW` on the command line.
  - New claudia/compare.py; tests/unit/test_v410_compare.py.

- v4.0.0-public.1 | 2026-12-24 | Claudia has a window of her own. Package version: 4.0.0.
  A real desktop window, drawn by the program itself (no browser, no local web page, no open port),
  replaces the builder's browser page and does everything the separate Claudia desktop app did. Discord, the
  command line, the app inbox, settings files and saved records work exactly as before; nothing is converted.
  - Open it with `claudia_app.bat` (or `python -m claudia app`). Nine pages:
    Fleet, Ask Claudia, Proposals, Builder, History, Spending, Logs, Tools, Settings. `--demo` opens it on a
    made-up fleet in a temporary folder, so every button can be tried with nothing real behind it.
  - The Fleet page starts with "Needs you": agents in trouble, builds that stopped and decisions that wait, in
    order of urgency, instead of leaving you to look through every page.
  - Settings can be changed in the window. A change is loaded the way Claudia loads it before it is saved, the
    old file is zipped first, and a key can be replaced but never shown. Limits still have the same ceilings.
  - Dark and light, six text sizes, keyboard for everything (F1 lists the shortcuts, Ctrl+K goes anywhere),
    names for screen readers, status by shape as well as colour, and less movement when you ask for it.
  - A click is never lost or run late: a request she does not pick up in 25 seconds is taken back and says so.
  - Retained: every Discord command, every command-line command and exit code, the inbox and the modules the
    fleet's other apps import. Emergency stop still works when Claudia herself is off.
  - Replaced: `builder ui` opens the builder page of the window. `--port` and `--no-browser` are accepted and
    ignored. The desktop app's Changes and Deploys pages are one page, History; its Tasks page is Tools.
  - Retired: the browser page and its web server (`triumvirate/webui`), because a native window needs neither
    a port nor a token; its folder browser, because the system's own file dialog does that.
  - Fixed: a double click on a builder question could also answer the NEXT question, for example "yes" to a
    price. One click now answers one question.
  - Fixed: `monthly_topup_allowance_usd` in claudia.toml was ignored, because the code read the name without
    `_usd` (default $10). Both names count now; if both are set, the lower limit wins.
  - Fixed: some answers said "Refused: Refused:". Titles in the list of changes ended with a stray bracket.
  - New requirement: PySide6-Essentials (about 80 MB). Run setup_and_test.bat once. The bot and the command
    line run without it.
  - Tests: new tests/desktop (the real window, drawn off screen, on the demo fleet).

- v3.4.1-public.1 | 2026-12-20 | Weekly review of the agents' talk: Claudia's meeting-room desk shows what files
  on the PC already say. Package version: 3.4.1. (In the owner's fleet this change was built as 3.3.3 on the
  3.3.2 base the PC runs; here it is carried onto 3.4.0.) No command, setting or limit changes.
  - Why: in the original fleet the room spent a week of turns on three questions no agent could answer and
    that kept being sent to the owner: "an agent named Tank is running and nobody knows it, treat it as an
    intruder", "there is no release record for the versions that run", and "Zapp is not responding" (it had
    stopped at a PC restart and, by design, waits for the owner to start it).
  - New claudia/fleet_facts.py (read-only, never raises): for each agent the day its CURRENT file was written
    (`on_this_version_since`); a note that Tank is the owner's own update installer and not a room member;
    Tank's own release record (release, result, when; whether automatic installs are on, or off and why); and
    a note on Zapp when its own start-up log says it did not start because only the owner may start it. It
    reads no key, .env, settings, sign-in file, trade or balance. Without a Tank or a Zapp folder it adds nothing.
  - claudia/meeting.py: the desk carries these under `fleet_health` and `release_records`, and her voice tells
    her to state them as facts and not to ask the owner again for what they answer.
  - Tests: tests/unit/test_v341_fleet_facts.py (14 new).

- v3.4.0-public.1 | 2026-12-20 | The public copy catches up with the private line (3.3.0 to 3.4.0).
  From now on each weekly iteration is built on the owner's private fleet version first, and this repository
  gets a copy with private details removed. Package version: 3.4.0.
  - From 3.4.0 (weekly iteration 1): the trustworthy 7-day measurement, the approval-card warning and the
    lighter every-minute pass. These are the same changes as v3.2.0-public.2 below, now on the newer base.
  - From 3.3.2: Claudia's note of which Discord message carries which proposal's buttons is saved (buttons keep
    working after a restart); a heartbeat write that Windows refuses for an instant is tried again; background
    jobs are kept referenced and one that stops says why in the log.
  - From 3.3.1: agents on a schedule. New claudia/agent_schedule.py reads `_schedules\agent_schedule.toml` in
    the fleet folder. An agent that is off on purpose is shown grey and calm, a missed window is one red
    alert, an agent started every N minutes gets its own limit, and Claudia stays quiet for a few minutes
    after she starts or the PC wakes. A missing or broken schedule file never stops her.
    The meeting room file is REVISION 3 (a seat for Smith, the original fleet's security agent).
  - From 3.3.0: provider modes for builds. `anthropic_only` (the default: every build stage runs on Claude
    models) or `tri_provider` (Claude, OpenAI and Gemini). Chosen per build with
    `!evolve <agent>: <request> --anthropic-only|--tri-provider`, `!mode <id> <mode>` or
    `!settings evolve.provider_mode <mode>`; never switched silently; a build with a missing key is refused
    before any spend. A build that fails or runs out of budget is kept and offers `!topup`, `!package` and
    `!resume`. Spend is tracked per provider and per mode. Per-run and per-day action limits, the Tier 2 floor
    and the backtest gate for a trading agent are enforced in code. `!edit <id> <text>` rewrites a proposal
    that is not yet approved.
  - Not included, as before: the installer tools and manifests for the original PC, the old launchers folder
    and the PC's own logs. The owner's name, Discord ids and the broker's name are removed, so
    claudia/partners.py again differs from the private fleet's copy and its pinned hash is this copy's own.
  - setup_and_test.bat also runs the held-out checks in evals\heldout.
  - Tests: 453 passed, 1 skipped for Claudia (unit, acceptance, held-out); builder 255 passed, 1 skipped.
  - Speed check (200 proposals, 5,000 usage lines): queue reads 1.8 ms a minute, spend check 0.8 ms
    (the private 3.3.2 base measured 31.7 ms and 6.8 ms).

- v3.2.0-public.2 | 2026-12-20 | Weekly iteration 1: measurement you can trust, and a lighter every-minute pass.
  Why: the 7-day measurement is how Claudia learns whether a change helped. It used to compare plain
  averages of whatever data it could find, so it once reported a change as "worse" when the real cause was
  one holiday of slow outside servers, measured under the wrong metric's name. A Tier 0 change would have
  been rolled back on that evidence.
  - claudia/measure.py: a verdict must be earned. "better"/"worse" is only said when (1) the proposal's own
    metric has a data source (no more falling back to the agent's first metric), (2) there are at least 5
    readings before and after (`min_samples` on a metric source changes that), (3) the typical value (median)
    moved by more than chance explains (a rank test, no new packages), and (4) the result still points the same
    way when any single day is left out. Otherwise the verdict is "not measurable", "insufficient data" or
    "no clear change", with the reason in plain words, and nothing is rolled back or flagged.
  - Messages, !measure and the changelog line now give the number of readings on each side.
  - Approval cards warn up front when a change's result cannot be measured later (the agent logs no data
    for that metric), so the owner knows before approving. New proposal field `measure_note`.
  - Graduation: only "better" or "no clear change" counts as a clean Tier 1 result ("not measurable" no
    longer does).
  - Faster background pass: the proposal queue and the usage file are re-read only when a file's size or
    modified time changed. Measured with the new tools/speed_check.py (200 proposals, 5,000 usage lines):
    queue reads 26.8 ms -> 1.9 ms a minute, spend check 6.3 ms -> 0.9 ms.
  - New docs/ROADMAP.md (what each iteration did, with numbers, and what comes next).
  - Tests: 207 for Claudia (195 + 12 new in tests/unit/test_public2_trustworthy_measure.py); builder unchanged
    (233 passed, 1 skipped off Windows).
  - Numbering: first pushed as "v3.3.0" and renumbered the same day, because the private fleet already has a
    different 3.3.0. The package version stays 3.2.0, as in public.1. Not a drop-in update for the private PC copy.

- v3.2.0-public.1 | 2026-12-03 | Public edition for GitHub, made from the private 3.2.0 code.
  No behaviour was added; the changes only remove private details and make a fresh setup possible.
  - Removed: the owner's name from prompts, messages and tests (now "the owner"); Discord ids and test logs
    from the original PC; the broker's name from the meeting-room roles and the emergency-stop messages.
  - Fields that carried the owner's name now say "owner": `owners_limits` and `waiting_for_owners_approval`
    (read from the trading agents' desk files), `proposals_waiting_for_owner` (Claudia's meeting desk), and the
    speaker `owner` in logs/said.jsonl.
    (These no longer match the private fleet's files: this copy is not a drop-in update for that PC.)
  - claudia/partners.py is therefore no longer byte-identical with the private fleet's copies; its pinned hash in
    the tests was updated.
  - Removed the PC-specific upgrade files (switch_to_v3, rollback_to_v2, look_before_switching, update_claudia,
    undo_update, tools/install_v320.py and its test, the 3.2.0 install manifest and verification note).
  - New: README.md for GitHub, LICENSE (MIT), .gitignore, start_claudia.bat, config/agents.example.toml, a
    fresh .env.example (starts in DRY_RUN=1). claudia_doctor.bat now checks this folder.
  - config/claudia.toml no longer names fixed backup and run folders (defaults: next to Claudia's folder).
    config/triumvirate.toml starts with Claude Code switched off (the builder uses ANTHROPIC_API_KEY).
  - Test fixtures use made-up amounts, coins and funds; changelog examples in the tests are neutral.
  - claudia/fleet_budget.py: one comment reworded, so its pinned hash in the tests changed too.
  - .gitattributes keeps Python files LF (the pinned hashes depend on it) and .bat files CRLF.
  - start_claudia.bat has no final pause, so the hidden logon task can close and restart her.
  - The builder guide (Triumvirate_User_Guide.txt) has a note on the new layout and generic examples.

- v3.2.0 | 2026-11-26 | Claudia joins the agents' meeting room (with NineS and Key, after Zapp 6.0.0 opened
  #meeting_room).
  - New claudia/partners.py (the room's rules, REVISION 2, the same file as in Zapp 6.0.0, Meowth 1.9.3,
    Morpheus 1.2.0, NineS 1.5.0 and Key 2.2.0) and claudia/fleet_budget.py (the fleet's one daily chat budget,
    the same file as in the agents that chat). Tests pin both hashes.
  - New claudia/meeting.py: Claudia's seat. Her desk shows her version, her own model spend, the pipeline
    (frozen, stopped, proposals waiting) and the fleet's health (each agent's state and version), never keys,
    settings files, proposals' contents or anything the owner told her. One model call a turn, through her usage
    ledger (same usage.jsonl, same monthly cap) and the fleet budget as bot-to-bot talk. She has no knobs, the
    room reaches none of her commands, and she says nothing while frozen or stopped. Ideas for code go to
    the fleet folder's partners\proposals and a line in #claudia; nothing is changed.
  - The bot starts the seat once Discord is connected; the room ticks once a minute in a worker thread.
    Lines go to #meeting_room (her bot must be allowed to post there), else to #claudia. No pings.
  - New read-only !meeting [plans|memory] (also from the app's Ask Claudia page); allowed while frozen.
  - CLAUDIA_MEETING_ROOM=0 in .env keeps her out. Dry runs and tests never touch the real shared folders.
  - claudia/install.py: the home CHANGELOG line written by an update now names what that version brought
    (it always described 3.1.0).
  - (The private PC also got an installer for this version; it is not part of the public copy.)

- v3.1.0 | 2026-11-26 | The Claudia app can now do everything the #claudia channel does.
  - New app inbox (claudia/inbox.py). The app drops a small request file into Claudia\inbox; the running
    Claudia picks it up within about two seconds, runs it through the very same command handler as a message
    in #claudia (same limits, tiers, freeze and budget checks), and writes the reply back for the app.
    No new powers were added. It runs in its own thread, so it works even when Discord is unreachable.
  - A request older than 10 minutes is refused, never run late.
  - Restarting Zapp or Meowth, or changing their settings, is refused from the app: that stays in their own
    apps. The emergency stops are unchanged.
  - Everything said in #claudia (by you or by Claudia) and everything sent from the app is kept in
    logs\said.jsonl, so the app can show the conversation. App requests are also echoed to #claudia.
  - New update path between Claudia 3 versions (not part of the public copy).
  - Goes with FleetApps 1.4.0.

- v3.0.1 | 2026-11-26 | First run on Windows found one problem; fixed here.
  - The builder's adapter tests imported the `httpx` package directly. Newer Anthropic SDKs are built on
    `httpx2`, so on a fresh install `httpx` was missing and the builder's tests could not start. The tests now
    use whichever of the two each SDK is built on. No program code changed; only tests/builder/test_real_adapters.py.
  - Goes with FleetApps 1.3.1 (agent shell with six bays, plus a Windows path-guard fix).

- v3.0.0 | 2026-11-26 | Claudia 3.0.0: control panel, fleet supervisor and agent builder in one program
  Starting point: Claudia 2.0.0 with all its
  hotfixes + Triumvirate 1.2.3.
  - The builder is inside Claudia. The `triumvirate` package (now 1.3.0) sits beside `claudia` in this folder
    and reads its settings, keys, lessons and weekly spend ledger from Claudia's home folder. One .env, one
    set of caps. The old TRIUMVIRATE_DIR setting is ignored.
  - Live fleet view. Versions and status are read from each agent's own CURRENT and health.json files in
    every folder layout the fleet uses; the version numbers typed into config\agents.toml are no longer used.
    Agents nobody registered are found too.
  - Status cards tailored per agent: money, positions, limits and blocks for Zapp and Meowth; reply counts and
    speed for NineS; activity and errors for Key; pipeline state for Claudia.
  - Change tracking from every source: changelogs, version folders, CURRENT, Claudia's own deploys, the trading
    agents' own setting changes, settings backups made by the apps. Each change says where it was made.
    Nothing has to go through Claudia for her to know about it.
  - Emergency stop for Zapp and Meowth (and only those two), from Discord (!estop) and from the app. It sets
    each agent's own off switch, sells nothing, works while Claudia is frozen, and cannot be undone by Claudia.
  - Discord: !fleet, !changes, !builds, !estop. #claudia also gets a message when an agent goes quiet or comes
    back, when a stop or halt is set or cleared, and when a change made outside Claudia is noticed.
  - Command line: python -m claudia fleet | changes | builds | estop | builder ...
  - Claudia's own code, the builder and the builder's settings are locked in code: no Evolve job can change them.
  - The builder scrubs every secret-looking setting (not only the three model keys) from anything it sends out.
  - Install: setup_and_test.bat, then a switch-over from Claudia 2 (the switch-over files are not part of the
    public copy).
  - Tests: 149 for Claudia (120 from 2.0.0 + 29 new), 229 for the builder (1 skipped off Windows).
  - Not in this version: the builder's planning chat still opens in its own browser window (button on the
    Builder page); approve and start buttons for the agents stay in their own apps.
