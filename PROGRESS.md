# Progress

Latest checkpoint first. Assignment `CLAUDIA-REBUILD-20261224-1806`.

## Run 77, final review: 4.76.1, the final review (2026-12-25)

No new features after midnight. **Repairs**: see CHANGELOG. **New checks**: Python 3.15, the Windows version of Python under Wine 9, a font
as wide as Segoe UI, the real window on the Windows version of Qt under Wine, the older Claudia app of Fleet Apps 1.6.1 on the new code, random clicks on a fleet with damaged files, and a bot that
ran from start to stop without a network.

**Coverage of the final candidate** (Linux with Python 3.11, 3.13 and 3.15; Windows Python 3.15 under Wine; a made-up fleet; no keys, no network)

| Workflow | Action and expected result | Status | Evidence |
| --- | --- | --- | --- |
| Every page and tab draws | 640x480 to 3440x1440, words at 100 to 175 %, light, dark, high contrast; nothing cut off | PASS | tests/desktop/test_window.py, test_nothing_cut_off.py, pictures looked at |
| Keyboard, focus, names | all pages by keyboard; every control has a name; Ctrl+1 to 9, Ctrl+K | PASS | tests/desktop |
| Colours | text 4.5:1, shapes 3:1 in every look | PASS | tests/desktop/test_theme.py |
| Decide | approve, reject, switch on, with the question first; "no" changes nothing | PASS | tests/desktop/test_window.py |
| Ask | a question, a command, a file for reading; answers come back once, never twice | PASS | tests/desktop, tests/unit/test_v31_inbox.py |
| Build | practice conversation to finished agent; stop, resume, plan, costs | PASS | tests/builder, tests/desktop |
| Workshop | a new agent from its shell.json to moving in | PASS | tests/unit, tests/desktop |
| Settings | one line changes, zip first, old settings back; Windows line ends | PASS | tests/desktop/test_settings_files.py, tests/unit/test_v4761_review.py |
| Start buttons | "Start Claudia" and an agent's "Start" run the start file in a window of its own | PASS after one repair | tests/unit/test_v4761_review.py, also with the Windows version of Python |
| Emergency stop | works with Claudia off; a second one works when the first fails | PASS on made-up agents | tests/unit, tests/desktop |
| Real stop of a real agent | not done, on purpose | UNTESTED | |
| Backups | make, check, compare, restore beside; damaged and hostile zips refused | PASS | tests/unit |
| Bot | starts, runs all her rounds, refuses a second one, restarts, stops | PASS without Discord | run by hand on a made-up fleet |
| Phone line | pairing, limits, refusal of strangers; 50,000 random calls | PASS on this computer | tests/unit |
| Damaged files | 4,000 rounds of random damage and clicks | PASS after two repairs | tests/unit/test_v4761_review.py |
| Command line, Discord commands, Fleet Apps | as in 3.4.1 | PASS | tests/acceptance, tests/unit; the older app opened on every page |
| Real Windows: notifications, tray, screen reader, taskbar, start with Windows, contrast theme, firewall button | needs a Windows computer | UNTESTED | |
| Real models, Oracle, Discord, iPhone | needs keys and devices | UNTESTED | |

**Measured** (this machine, 4 cores, a made-up fleet): from the start of the window to the first full page 566 ms (median of 11, 559 to
758); one change of page 6.6 ms (median of 396, 95 % under 79 ms); one answer to the phone 1.0 ms (median of 34,676, 95 % under 4.1 ms);
memory of the window 135 to 139 MB over 1,616 page changes, of the bot 37 MB, level over 6,813 simulated minutes.

## Run 77: 4.76.0, a saved setting that does not hold yet is said (2026-12-24)

**Seen**: "saved" sounded like "in force"; for a money limit that is lowered this matters. **Design.** Claudia notes what she started with;
the window compares it with the files, so it is also right after a change by hand. **Improvement.** The old and the new value and the
button that ends the difference, on one line. **Repair.** Settings that hold at once asked for a restart. **Checks (PASS).** 11 new tests;
looked at in dark and in light at 130 %, before and after a restart.

## Run 76: 4.75.0, thirty days on the agent's own page (2026-12-24)

**Seen**: the page of an agent ended at seven days; whether this week was usual could only be seen in History. **Design.** The same cells
as in History, in the same place as the week, one button. **Improvement.** The question "is this normal for it?" is answered where it comes
up. **Checks (PASS).** 5 new tests; looked at in dark and in light at 130 %.

## Run 75: 4.74.0, back to older settings (2026-12-24)

**Seen**: every change made a zip, but going back meant opening zips and comparing files. **Design.** The form is the place where settings
are read, so an older set goes there first, with the warnings a change always gets. No second way of writing the file. **Improvement.**
Two clicks and a look. **Repair.** The demo refuses AI calls by itself. **Checks (PASS).** 5 new tests; looked at in dark and in light at
130 %.

## Run 74: 4.73.0, a tour that walks with you (2026-12-24)

**Seen**: whoever comes from 3.4.1 gets a list of 13 things, and after the first "Show me" the list is gone. **Design.** A bar under the
page, so the thing itself stays in sight. **Improvement.** From one page and a closed list to a walk through all 13. **Repair.** Found by the tour's own test: a page redrawn while it was
reading stayed empty. **Checks (PASS).**
4 new tests, all 13 stops by keyboard; looked at in dark and in light at 130 %.

## Run 73: 4.72.0, what it can cost at most (2026-12-24)

**Seen**: five limits in dollars per build, per week and per month, and nobody can add them up in the head. **Design.** One number and
three bars under them. The limit for 7 days fits five times into a month, which a test counts for every month of a year.
**Improvement.** The owner's question "what can this cost me?" has an answer where the limits are set. **Checks (PASS).** 12 new tests;
looked at in dark and in light at 130 %. No limit was changed.

## Run 72: 4.71.0, the week comes to you (2026-12-24)

**Seen**: the page "The week" answers what a busy owner wants to know, but only whoever opens it. **Design.** Four times to choose from
instead of a day and an hour, off by default because it is a new message. **Improvement.** One message a week instead of looking.
**Checks (PASS).** 10 new tests, one with the clocks going back; looked at in dark and in light at 130 %, where the first try did not
fit and was moved.

## Run 71: 4.70.0, where a build's money and time went (2026-12-24)

**Seen** at a finished build: "contract $0.30, build $0.80, final review $0.23, review $0.25" on one line. **Design.** The steps as bars in
the order of the work, the words the Spending page uses, one sentence for the outcome. **Improvement.** The dearest and the slowest step
are seen at a glance. **Checks (PASS).** 6 new tests and all that open the Builder; looked at in dark and in light at 130 %.

## Run 70: 4.69.0, when something is wrong with Claudia herself (2026-12-24)

**Seen**: a help file existed for each agent, but hers said nothing about the computer or her settings, and an error in the window went
silently into a log. **Design.** A message with one button, and one page to read before it leaves the computer. **Improvement.** From
"it does not work" to everything needed to find out why. **Repair.** Two-line messages were cut by two pixels. **Checks (PASS).** 8 new
tests; keys and long numbers looked for in the page; looked at in dark and in light at 130 %.

## Run 69: 4.68.0, what you are about to change (2026-12-24)

**Seen** while reading Settings with fresh eyes: "3 changes not saved yet" did not say which, and a slip in a money limit was easy
to save. **Design.** The old value right under the changed one, a warning colour only when a money limit goes up. **Improvement.**
Every change can be read and taken back by itself. **Checks (PASS).** 4 new tests and all that open Settings; looked at in dark and
in light at 130 % with one and with five changes.

## Run 68: 4.67.0, every agent with a good backup (2026-12-24)

**Seen** while looking at every tab: agents without a backup had to be packed one by one, and every agent got a warning about a
damaged backup that it did not have. **Design.** What is missing stands on top, with one button. **Improvement.** From six clicks
and a list to read, to one. **Repairs.** The wrong warning, and the empty zip. **Checks (PASS).** 8 new tests; the older ones for
backups and the disk; looked at in dark and in light at 130 %, before and after the click.

## Run 67: 4.66.0, what the second look was worth (2026-12-24)

**Seen.** Spending said what each step cost, never what it was good for. **Design.** Builds side by side with one square for each
find; shape says it as well as colour. **Improvement.** A cost can be judged, and saving is suggested only on evidence.
**Checks (PASS).** 14 new tests; the older ones for builds and spending; looked at in dark and in light with three and with
fourteen builds.

## Run 66: 4.65.0, a habit comes to you (2026-12-24)

**Seen.** The month shows a habit only to who opens it. **Design.** A line under "Needs you", the same words on the agent's page
with a way to the month. **Improvement.** The words say where to look, from what the records of the other agents and the
schedule already hold. **Checks (PASS).** 7 new tests, one of them that it is told once, also after a restart; looked at in dark
and in light at 115 %.

## Run 65: 4.64.0, ask from the small window (2026-12-24)

**Seen.** The small window showed that something was wrong, but every question about it needed the big one. **Design.** One line
under the agents; the answer opens below and never covers the emergency stop. **Improvement.** A question costs one line and no
change of window. **Checks (PASS).** 7 new tests; the older ones for the small window; looked at in dark at 100 % and in light at
130 %, as a list and as a strip.

## Run 64: 4.63.0, the month (2026-12-24)

**Seen.** The week shows a bad night, but nothing showed a habit, though 35 days of records lie there. **Design.** One picture:
agents down, days across, height and place say it as well as colour. **Improvement.** Habits are found by counting, with
rules strict enough that one bad night is none. **Repairs** from random damage: a line without text in the record of what was
said, and an idea for an agent that is gone. **Checks (PASS).** 18 new tests; random clicks, random damage and the pretend iPhone
(559 rounds, no error); the real bot start to end without a network; looked at in dark and light, 100 and 130 %.

## Run 63: 4.62.0, is the emergency stop ready (2026-12-24)

**Seen** while going through the stop: that its switch cannot be written (a full disk, a folder that may not be changed) was only
found out when it was pressed. **Design.** A state with a shape and words beside the red button. **Improvement.** It is looked at
with every refresh, by reading only. **Checks (PASS).** 11 new tests, one of them that nothing in the agent's folder changes; 56
older test files about stops and agents; looked at in dark and in light at 130 %.

## Run 62: 4.61.0, before you say yes (2026-12-24)

**Seen** in the code that starts builds: a build that did not fit into the week's money was marked as failed, and the owner had to
find out why and approve again. **Design.** Small print under the steps of a proposal, and a sentence with the usual time and
price. **Improvement.** It waits for room and says until when. **Checks (PASS).** 23 new tests; looked at in light 100 % at 1200 x
820 with a full week and in dark 130 % at 1000 x 820.

## Run 61: 4.60.0, find what happened (2026-12-24)

**Seen** by damaging the builder's files 834 times: one bad line in its cost record broke the whole Builder page, and a cost
that is no number would have passed the weekly limit. **Design.** Ctrl+K has headings, marks the words and shows the piece of text
around them. **Improvement.** Versions, ideas, the conversation and notes are searched together. **Checks (PASS).** 38 new tests;
535 more damaged rounds without an error; 26,148 things gathered in 650 ms (median of 7, 554 to 823) in the background and searched
in 106 ms (101 to 114); looked at in dark, light and contrast.

## Run 60: 4.59.0, nothing cut off (2026-12-24)

**Seen** by measuring every page at 640 pixels: seven places needed more width than they had. **Design.** Tools wrap, words stand
at the middle of the button beside them. **Improvement.** A test measures every page and tab from now on. **Checks (PASS).** 7 new
tests; looked at in light 130 % at 680 x 620 and in dark at 1440 x 900.

## Run 59: 4.58.0, the small window (2026-12-24)

**Seen**: to know how the agents are, the whole window had to come to the front. **Design.** A list 240 pixels wide, or a strip 45
pixels high. **Improvement.** A glance is enough; one click leads to the detail. **Checks (PASS).** 5 new tests; looked at as a list
and as a strip in dark and in light 130 %.

## Run 58: 4.57.0, the owner's note (2026-12-24)

**Seen**: wishes such as "leave the shopping list alone" had to be said again with every request, and an idea that went against
one was scored like any other. **Design.** One note per agent, in sight where decisions are made. **Improvement.** Models get it
with every question about that agent. The locked rules stay in code. **Checks (PASS).** 9 new tests; looked at in dark.

## Run 57: 4.56.0, what takes the room (2026-12-24)

**Seen**: each release is a whole folder and nothing ever counts them; "the disk is nearly full" led nowhere. **Design.** One list
by size, one bar per kind, and the versions with whether a backup opens. **Improvement.** The question "what can go?" has an
answer, and the decision stays with the owner. **Checks (PASS).** 9 new tests; looked at in dark, light 130 %, dark contrast and at
3440 x 1400.

## Run 56: 4.55.0, the wide screen (2026-12-24)

**Seen** at 3440 x 1400: half of the Fleet page was empty, and a conversation ran from one edge to the other. **Design.** The
newest lines of the log fill the room under an agent; a conversation has a widest width. **Improvement.** What an agent is doing
is in sight without opening its log. **Checks (PASS).** 5 new tests; looked at in dark 3440 x 1400, light 2560 x 1300 and dark
1440 x 900.

## Run 55: 4.54.0, "Later" (2026-12-24)

**Seen** with seven things in "Needs you": two of them could wait, and stood in the way of the others all day. **Design.** One
sheet with ticks and times; a quiet line says how much is put off. **Improvement.** The same trouble is recognised when only its
numbers move; a worse one breaks through. **Checks (PASS).** 6 new tests; looked at in dark, light 130 % and dark contrast.

## Run 54: 4.53.0, "Check this computer" (2026-12-24)

**Why.** What this rebuild could not try on a real Windows PC (messages beside the clock, start with Windows, display scaling,
the firewall rule, Tailscale) the owner can now see with one button on that PC. **Design.** One sheet, what needs a look first,
shapes beside the colours. **Improvement.** The same list from the command line; a second start brings the window forward.
**Checks (PASS).** 18 new tests; looked at in dark 100 % and light 130 %. **Untested.** The answers of a real Windows PC.

## Run 53: 4.52.0, answers that lead somewhere (2026-12-24)

**Seen** in the conversation: "A restart usually brings it back" ended there; the owner had to find the page and the button.
**Design.** The next steps stand as buttons under the newest answer only (claudia/saying.py leads); an overview gets the one page
that shows it. A quiet search field in the heading. **Improvement.** The search reads the whole record in the background.
**Checks (PASS).** 21 new tests; looked at in dark 100 % and light 130 %. A port test that failed under load now uses ports the
system never hands out by itself.

## Run 52: 4.51.0, the Builder's first page (2026-12-24)

**Seen** by looking at every page at 1920 x 1080: the Builder's first tab was empty nine times out of ten. **Design.** One
question with a text box, a list of agents to improve, and up to four quiet boxes side by side (claudia_desktop/pages/start.py).
**Improvement.** The first message goes in by itself; stopped builds and forgotten plans have their next step beside them.
**Checks (PASS).** 6 new tests, the real conversation with practice models among them; looked at in dark 1440 x 900, light at
130 % on 900 px, and light 3440 x 1440.

## Run 51: 4.50.0, a welcome after a big step up (2026-12-24)

**Seen** by opening "What's new" as the owner will, coming from 3.4.1: 50 folded versions in a narrow sheet. **Design.** A sheet
of nine cards with icons (claudia/highlights.py holds the words, claudia_desktop/tour_view.py draws them) in two columns, or one
when the text is large; text buttons in line with the text everywhere. **Improvement.** Go to finds each setting and puts the
cursor in it. **Checks (PASS).** 6 new tests; the banner, the sheet and where it leads looked at in dark 100 % and light 130 %.

## Run 50: 4.49.0, made for a wide screen (2026-12-24)

**Seen** by looking at every page at 3440 x 1440: fields 1,500 pixels from their names, Settings three screens long with two thirds
of the width empty. **Design.** Columns (claudia_desktop/widgets.py) shares panes out evenly in reading order; Facts limits the
room for names; the proposal page has a second column. **Measured.** Settings on 3440 x 1440: from a page that scrolls to
everything in view (scroll range 0). **Checks (PASS).** 13 new tests; five pages looked at in light at 3440 x 1440 and in dark at
1440 x 900.

## Run 49: 4.48.0, plain words in the conversation, and numbers that are none (2026-12-24)

**Defects,** found by damaging the files of the made-up fleet at random and checking every answer against docs/PHONE_API.md: NaN from
an agent spread into totals ("$nan"); a lone surrogate or NaN broke the answer to the phone; unreadable settings gave null where
the contract says number. **Improvement.** One reader for what other programs wrote (files.loads). **Design.** Commands and
proposal numbers read as words in the conversation; requests from the phone are marked. **Checks (PASS).** 1,534 damaged fleets
after the repair without a fault; 249 with the bot and 147 with the window's clicks before it; the page looked at in dark 100 %
and light 130 %.

## Run 48: 4.47.0, the port of the iPhone line (2026-12-24)

**Defect,** found by the thread that builds the iPhone app: 8486 is in use in the fleet, and Windows can let a second program open a
port that another one holds on all addresses. **Improvement.** Ask first, move on while no phone knows the port, tell it
otherwise. **Design.** The sheet with the QR code says when the phone has arrived, and after 20 seconds what may be in the way,
with one button. **Checks (PASS).** 10 new tests, one with a real second program on the port; the sheet looked at in dark 100 %
and light 130 %. **UNTESTED.** The firewall button on real Windows.

## Run 47: 4.46.0, the PC side of the iPhone app (2026-12-24)

**Asked for** by the owner on 2026-12-24 (the app itself is made elsewhere; docs/PHONE_API.md is the contract, version 1).
**Improvement.** claudia/phone.py answers a paired phone over Tailscale from the snapshot the window draws, and passes requests
through the inbox, so there is one set of limits. **Design.** An iPhone pane in Settings and a sheet with a QR code drawn here
(no new dependency; 213 lengths compared with another QR program, 209 of 213 read back by a camera library, the misses only at
lengths never used). **Checks (PASS).** 45 tests over real HTTP, 5 of the pane; a pretend phone from pairing to the emergency
stop; the pages looked at in dark 100 % and light 130 %. **UNTESTED.** A real iPhone, real Tailscale, the Windows firewall.

## Run 46: 4.45.0, only one Claudia, and a restart that is one (2026-12-24)

**Defects.** "Restart Claudia" started a second one next to the first; nothing prevented two; "Restarted" was said without looking;
the replaced version could vouch for the new one; a way back that failed ended without a word. **Improvement.** A lock that
belongs to the process (claudia/one.py), a record of restarts judged by process number (claudia/restarts.py). **Design.** The
restart is shown live on the agent's page, in the list and in the side bar. **Checks (PASS).** A real bot without any network:
a second one refused with code 3, a real restart through the inbox, back after 2 s; the tests named in the changelog; the
pages looked at in dark 100 % and light 130 %. **UNTESTED.** The start files on real Windows.

## Run 45: 4.44.0, once or not at all (2026-12-24)

**Defects.** Present since the inbox came in 3.1.0: a request was deleted after it had run and a failed delete was ignored, so it ran
again; and both apps took "file still there" for "not picked up", so slow work was reported as not done. The monthly limit counted
an unreadable record as $0. **Improvement.** Requests are claimed by moving them to inbox/working first; the limit fails closed.
**Design.** What she is busy with, at the bottom of the side bar on every page. **Checks (PASS).** The tests named in the
changelog; the side bar looked at in dark 100 % and light 130 %; Fleet Apps 1.6.1 reads only inbox/<id>.json and inbox/done, both unchanged.

## Run 44: 4.43.0, cannot tell is not stopped (2026-12-24)

**Defects.** Found by reading 4.27.0 and 4.23.0 again with one question: what if a file cannot be read right now? A stop of
Zapp could be called done, finally, on silence alone. A locked MOVED_TO note made an agent startable here. **Improvement.**
Both now fail to the safe side. **Design.** The stop dialog offers the next step by hand when the switch was not enough.
**Checks (PASS).** The tests named in the changelog; the dialog looked at in dark 100 % and light 130 %.
**UNTESTED.** The Task Manager button, which only exists on Windows.

## Run 43: 4.42.0, the news for someone coming from 3.x (2026-12-24)

**Defects.** "What's new" never spoke to an owner coming from 3.x, and would have shown 20 full entries of 42; at 130 % text
the list lay under the buttons; Ctrl+J counted by place, so it skipped one whenever something was dealt with; Settings
search only found words that stand next to each other. **Improvement.** All fixed. **Design.** Entries that fold open.
**Checks (PASS).** The tests named in the changelog; the banner and the dialog looked at in dark 100 % and light 130 %.

## Run 42: 4.41.0, what 4.29.0 to 4.40.0 left unfinished (2026-12-24)

**Defects, all mine from earlier tonight.** 4.40.0: only the first of several dropped items was attached, a drop on a busy
builder vanished, and one during "Begin building?" was sent as the answer. 4.29.0: Discord was called optional although
bot.py will not start without its token, the page was rebuilt every few seconds (losing the keyboard's place), and it
never showed below about 760 pixels. 4.36.0 and 4.37.0: charts took the keyboard without showing it. Older: attaching
something threw away a half typed message. **Improvement.** All fixed, and the wrong test counts and dates in the notes
corrected. **Design.** First steps as headings with their words under them. **Checks (PASS).** tests/desktop/test_drop.py on the
real practice conversation; the real window looked at in dark and light, 100 and 130 %. **UNTESTED.** A drag from Windows Explorer.

## Run 41: 4.40.0, drag and drop (2026-12-24)

**Improvement.** Attaching a folder meant opening a picker and finding it a second time, even though it was already in
view in Explorer. **Design.** A dashed outline over the conversation, the same accent colour used for anything
active. **Checks.** The tests passed, but with a stand-in for the conversation: they missed that several items, a busy
builder and a yes or no question were handled wrongly. See run 42.

## Run 40: 4.39.0, straight to what needs attention (2026-12-24)

**Improvement.** The list of things needing the owner already existed on Fleet; reaching the next one meant finding
that page and reading the list again. **Design.** Nothing new to look at: it reuses the same list, in the same order,
and the same page each item already opens. **Checks (PASS).** tests/desktop/test_window.py.

## Run 39: 4.38.0, Ask Claudia remembers the last message (2026-12-24)

**Improvement.** Rephrasing a question a second time meant typing it again from nothing. Up arrow now does what most
chats do. **Design.** One more button beside the others, nothing new to learn. **Checks (PASS).**
tests/desktop/test_window.py.

## Run 38: 4.37.0, the last chart, by keyboard (2026-12-24)

**Improvement.** The one chart left out of 4.36.0 was the hardest: a continuous day instead of separate parts. It now
stops at every moment something changed, in order. **Design.** One more thin line, the same colour the others use for
focus. **Checks (PASS).** tests/desktop/test_chart_keyboard.py, a look at the History page.

## Run 37: 4.36.0, every chart, by keyboard (2026-12-24)

**Improvement.** 4.30.0 and 4.35.0 taught this lesson for a build's steps; looking for the same gap elsewhere found
three more charts that only answered a mouse: the seven-day strip shown on every agent's page, the spending columns,
and a proposal's before-and-after chart. **Design.** Same visual highlight the mouse already used, now driven by
either one. **Checks (PASS).** tests/desktop/test_chart_keyboard.py, a look at the strip's ring in the real Fleet page.

## Run 36: 4.35.0, keyboard parity for build steps (2026-12-24)

**Improvement.** The hover tooltip from two versions ago was mouse only: keyboard and screen reader users had no way
to reach it. **Design.** One visible ring, drawn with the same focus colour as everywhere else, moves with the arrow
keys. **Checks (PASS).** tests/desktop/test_stage_words.py, and a look at the ring itself: distinct and in view on
every one of the seven positions.

## Run 35: 4.34.0, telling the owner, from Discord too (2026-12-24)

**Improvement.** 4.33.0 added this to the window only; whoever only uses Discord had no way to ask. Checking the
guide turned up five commands that had never been written down for the owner to find.
**Design.** Reuses exactly the same file and the same plain words as the window, so the two never say something
different. **Checks (PASS).** tests/unit/test_v4330_whatsnew.py.

## Run 34: 4.33.0, what changed, told to the owner (2026-12-24)

**Improvement.** CHANGELOG.md is precise but written for whoever changes Claudia next. Now the window reads the same
file and shows the owner only the plain sentences, for every version since the one they last used.
**Design.** A thin banner on Fleet, "What's new" opens a scrollable list, one heading per version. **Checks (PASS).**
tests/unit/test_v4330_whatsnew.py, tests/desktop/test_whats_new.py.

## Run 33: 4.32.0, a search box for Settings (2026-12-24)

**Improvement.** Settings has grown to 29 fields across seven groups; finding one meant reading the whole page.
Now typing a word leaves only the matching rows, in their own group, with a clear message when nothing matches.
**Design.** One line at the top, same style as the search on Proposals and in a log. **Checks (PASS).**
tests/desktop/test_settings_search.py.

## Run 32: 4.31.0, the window opens faster (2026-12-24)

**Improvement.** Opening the window built all nine pages before showing anything, most of which were never opened in
that session. **Measured.** 5 cold starts in the cloud test container, median 0.63 s (0.61 to 0.91) to median 0.31 s (0.28 to 0.32),
until the window shows its first data. **Design.** No visible change to the pages themselves; everything just arrives sooner. **Checks (PASS).**
tests/desktop/test_lazy_pages.py, the full suite.

## Run 31: 4.30.0, what a build step is for (2026-12-24)

**Improvement.** Hovering "Contract" or "Last look" used to say nothing useful; now each of the seven steps explains
itself in one plain sentence, wherever a build's progress is shown (a running build, a finished one, a proposal).
**Design.** No new controls: the shapes that were already there now answer a question on hover. **Checks (PASS).**
tests/desktop/test_stage_words.py.

## Run 30: 4.29.0, the first start (2026-12-24)

**Improvement.** A brand new home folder used to show an empty "No agents found" page with no clue what was missing.
Fleet now checks five things (settings, an AI key, Discord, an agent, Claudia herself) and says which are done.
**Design.** A checklist with the same shape-and-words language as the rest of the window, two buttons that open the
right place. **Checks (PASS).** tests/unit/test_v4290_firststeps.py, tests/desktop/test_first_steps.py.

## Run 29: 4.28.0, logs read once (2026-12-24)

**Improvement.** Measured on a pretend fleet of 21 agents, one log of 200,000 lines, 3 repeats after the first: !problems
median 2,588 to 30 ms, !week 2,614 to 279 ms. **Design.** The day of a log as a bar, F3 to the next trouble.
**Checks (PASS).** tests/unit/test_v4280_logbook.py (same result as reading everything), tests/desktop/test_log_day.py.

## Run 28: 4.27.0, did the emergency stop work? (2026-12-24)

**Defect.** The code that could tell was never called; a stop that Zapp ignored looked like one that worked.
**Improvement.** Every stop is followed until it is settled, in the window and in Discord. **Design.** One card per agent,
renewed every second. **Checks (PASS).** tests/unit/test_v4270_did_it_stop.py, tests/desktop/test_stop_shown.py; the
files are those of Zapp's current supervisor, read from its code. **UNTESTED.** A real stop of a real agent, on purpose.

## Run 27: 4.26.0, high contrast (2026-12-24)

**Improvement.** Readable for tired or weak eyes and on poor screens; the choice of the computer is followed.
**Design.** The same identity at 7 to 1. **Checks (PASS).** tests/desktop/test_theme.py measures every pair; looked at on
Fleet, Proposals, History and Settings in both. **UNTESTED.** The switch of a real Windows contrast theme.

## Run 26: 4.25.0, the day in one picture (2026-12-24)

**Improvement.** The schedule and the record of who ran are shown together, with what comes next. **Design.** A lane per
agent with one line for now. **Checks (PASS).** tests/unit/test_v4250_today.py, tests/desktop/test_today_page.py;
looked at in dark, light 130 % and 900 x 600.

## Run 25: 4.24.0, damaged files and Windows file locks (2026-12-24)

**Defects.** A damaged state file un-paused her; one damaged CURRENT hid the fleet; a damaged switch record was
overwritten. **Improvement.** All three fail safe. **Design.** "Her files" on Tools; "Put it back" on Settings.
**Checks (PASS).** 368 rounds of random damage without a crash of the watch; tests/unit/test_v4240_windows_files.py,
tests/desktop/test_put_back.py; tests/builder; the whole suite on Python 3.11 and 3.13.

## Run 24: 4.23.0, agents that live on another computer (2026-12-24)

**Defect.** A moved agent was called dead and could be restarted here; an emergency stop for it would have sounded as if
it had worked. **Improvement.** The move note is read everywhere. **Design.** "On the Mac mini" in the list, "Read the
note" on the page. **Checks (PASS).** tests/unit/test_v4230_moved.py, tests/desktop/test_help_file_shown.py.

## Run 23: 4.22.0, a help file to give to Claude (2026-12-24)

**Improvement.** One page with everything known about an agent's trouble, scrubbed. **Design.** A dialog with the parts to
tick, the page beside them and every removal marked. **Checks (PASS).** tests/unit/test_v4220_helpfile.py,
tests/desktop/test_help_file_shown.py.

## Run 22: 4.21.0, backups you can trust (2026-12-24)

**Defect.** The zip made before a switch was never read back. **Improvement.** Backups tab, back up now, take a copy out,
daily look, room on the disk. **Design.** Headline, disk bar and one line per version. **Checks (PASS).**
tests/unit/test_v4210_backups.py, tests/desktop/test_backups_shown.py.

## Run 21: 4.20.0, quiet hours, and settings that work (2026-12-24)

**Defect.** Six fields in Settings were saved and never read. **Improvement.** Quiet hours. **Design.** A bar of the day
under the two hours. **Checks (PASS).** tests/unit/test_v4200_quiet_and_settings.py, tests/desktop/test_quiet_shown.py.

## Run 20: 4.19.0, after a restart (2026-12-24)

**Defect.** A proposal whose build was cut off by a restart stayed "Building" for ever and its cost never reached the
weekly budget. **Design.** The seven steps of the build on the proposal. **Checks (PASS).**
tests/unit/test_v4190_recover.py. UNTESTED: a real restart of Windows during a real build.

## Run 19: 4.18.0, did the fix work (2026-12-24)

**Improvement.** Requests made from a problem could never be measured. **Design.** One plain sentence on the proposal and
on the problem. **Checks (PASS).** tests/unit/test_v4180_followup.py, tests/desktop/test_followup_shown.py.

## Run 18: 4.17.0, the week on one page (2026-12-24)

**Improvement.** How the week went had to be put together from five pages. **Design.** A new first tab on History with
number tiles and a bar per agent. **Checks (PASS).** tests/unit/test_v4170_week.py, tests/desktop/test_week_page.py;
0.05 s for the demo fleet, off the window's own thread.

## Run 17: 4.16.0, she works without Discord (2026-12-24)

**Improvement.** Without internet at start the whole program ended, watch included. **Design.** Three health lines on
Tools. **Checks (PASS).** tests/unit/test_v4160_without_discord.py, tests/desktop/test_no_discord.py; two more fuzz runs
(214 rounds of damaged files) without a failure. UNTESTED: a real Discord connection.

## Run 16: 4.15.0, what keeps going wrong (2026-12-24)

**Improvement.** Recurring trouble in the logs was visible only to somebody reading them. **Design.** A list with two
weeks of bars per problem. **Checks (PASS).** tests/unit/test_v4150_problems.py, tests/desktop/test_problems_tab.py; a
13 MB log is read in 1.1 s, off the window's own thread.

## Run 15: 4.14.0, the first days of a new version (2026-12-24)

**Improvement.** Trouble that starts hours after a switch was not noticed as such before. **Design.** One line on the
Fleet page with the way back beside it. **Checks (PASS).** tests/unit/test_v4140_aftercare.py,
tests/desktop/test_aftercare_banner.py; the window reads the demo fleet in 13 ms (median of 30).

## Run 14: 4.13.0, what came before an outage (2026-12-24)

**Improvement.** Before, finding out why an agent stopped meant reading its log by hand. **Design.** One dialog from the
strip to a written request. **Checks (PASS).** tests/unit/test_v4130_outages.py, tests/desktop/test_outages_sheet.py.

## Run 13: 4.12.0, what the builds cost (2026-12-24)

**Improvement.** A model adopted by self-improvement was lost in every build with a provider mode (reproduced before the
fix). Money per finished version and per step. **Design.** The Spending page uses its empty half; unused models are one
line. **Checks (PASS).** tests/unit/test_v4120_worth.py, tests/builder/test_overrides_and_modes.py, tests/desktop.

## Run 12: 4.11.0, a week of every agent (2026-12-24)

**Improvement.** Before, an outage was visible only while it lasted. **Design.** A 7-day strip on the Fleet page where
height says the state as well as colour. **Checks (PASS).** tests/unit/test_v4110_uptime.py, tests/desktop/test_uptime_strip.py.

## Run 11: 4.10.0, fairer results (2026-12-24)

**Improvement.** Wrong "worse" results during an outside outage: 97 of 150 before, 9 now (simulated). **Design.** Open
circles in the chart, with the reason on hover. **Checks (PASS).** tests/unit/test_v4100_outside.py, tests/desktop.

## Run 10: 4.9.0, learning from results (2026-12-24)

**Improvement.** The end of every earlier idea is looked up by its wording and used in scoring and sorting. **Design.**
A track record on each proposal; Best first. **Checks (PASS).** tests/unit/test_v490_experience.py, tests/desktop.

## Run 9: 4.8.0, Oracle as the writer (2026-12-24)

**Improvement.** Claudia's own words can come from the owner's Oracle server at $0, with no paid fallback. **Design.**
A Settings group with a Try button; free answers are marked and counted. **Checks (PASS).**
tests/unit/test_v480_oracle.py, tests/desktop/test_oracle_choice.py. **UNTESTED.** The real Oracle: the owner makes the
key, then presses Try Oracle.

## Run 8: 4.7.0, what stays on this computer (2026-12-24)

**Improvement.** Three filters (messages and logs, attached files, everything sent to a model) against eight ways to
write a key: 6, 6 and 7 leaked before, 0, 0 and 0 now. Forgotten packages and missing internet are caught in the
build. **Design.** A card in the planning conversation shows what is attached and what is held back.
**Checks (PASS).** tests/builder (all), tests/unit/test_v470_kept_here.py, tests/desktop.

## Run 7: 4.6.0, damaged files, and undo (2026-12-24)

**Improvement.** Random damage to 3 of the fleet's files at a time: 13 kinds of error before, none in the last 178
rounds. **Design.** Undo instead of a question for Reject. **Measured, no change needed.** 20 agents, 607 proposals,
20,000 spending lines, a 200,000 line log: reading everything takes 46 ms (median of 6, first 238), pages open in 6 to
42 ms. **Checks (PASS).** tests/unit/test_v460_damaged_files.py, tests/desktop.

## Run 6: 4.5.0, a workshop for agents in the making (2026-12-24)

**Improvement.** The old Shell page showed developing agents; now each one gets eight plain steps to a finished agent,
and the missing ones become the request to the builder. **Design.** Step ladder, one list instead of bays.
**Checks (PASS).** tests/unit/test_v450_workshop.py, tests/desktop; dark and light at 1280x820.
**UNTESTED.** Start on Windows (the demo and the tests never start a program).

## Run 5: 4.4.0, results you can see, sooner (2026-12-24)

**Improvement.** A harmful change used to run for 7 days before anybody heard of it. Simulation (300 each): seen on
day 2 to 3 in 70% to 92% of cases with a typical harm, false alarm 2.7%. **Design.** Before-and-after chart.
**Checks (PASS).** tests/unit/test_v440_early_look.py, tests/desktop; dark and light at 1280x820, 175% at 1366x768.

## Run 4: 4.3.0, cheaper answers that know more (2026-12-24)

**Improvement.** 12 everyday questions, same made-up fleet, old code against new: 72,891 against 24,567 characters.
**Design.** Price and source line in each answer, month's allowance on top. **Checks (PASS).**
tests/unit/test_v430_answers.py; light 900x700 and dark 1280x820 looked at. **UNTESTED.** Answers by the real model.

## Run 3: 4.2.0, since you last looked (2026-12-24)

**Improvement.** The owner had to compare the pages with memory; now one line says what changed, and a notification
says when a decision or trouble is new. **Design.** News line and list on Fleet, tray mark, 12-hour times.
**Checks (PASS).** tests/desktop/test_news_and_tray.py; dark 1280x820 and light 640x480 looked at.
**UNTESTED.** Windows' own notification and tray (the tests use a stand-in for the tray).

## Run 2: 4.1.0, see what a new version changes (2026-12-24)

**Improvement.** The owner used to say yes to a finished build without seeing what was in it. Now one click shows a
summary with warnings, then each file. **Design.** New full-size comparison view; "What it changes" sits next to
"Switch on". **Checks (PASS).** tests/unit/test_v410_compare.py, tests/desktop/test_window.py; screenshots at 1280x820.

## Run 1: 4.0.0, a window of her own (2026-12-24)

**Improvement.** One native window (PySide6, Qt widgets) for everything Claudia does. It replaces the builder's
browser page and covers the separate desktop app. Three old defects fixed on the way (see CHANGELOG.md).

**Layout choice.** Two layouts were compared on the same task, "find out what needs me and act on it", at
1280 x 900 with a fleet of six:

| | A: stacked cards, one per agent (the earlier app) | B: list with details beside it (chosen) |
| --- | --- | --- |
| Agents seen without scrolling | 2 | 6 |
| Where decisions show | on another page | at the top of the same list |
| Clicks to approve a waiting proposal | 3 (page, row, Approve) and the question | 2 (row, Approve) and the question |
| Small window | cards get longer | list first, details open over it |

**Coverage** (environment: Linux, Python 3.13, Qt off screen, demo fleet in a temporary folder)

| Workflow | Action and expected result | Status | Evidence |
| --- | --- | --- | --- |
| Every page draws | 1280x820, 640x480, 1366x768 at 175% text, 3440x1440; no page forces the window larger, no button text is cut | PASS | tests/desktop/test_window.py |
| Keyboard and names | every control has a name and can take the focus; Ctrl+1 to 9 | PASS | tests/desktop/test_window.py |
| Colours | text 4.5:1, shapes 3:1, both looks | PASS | tests/desktop/test_theme.py |
| Approve, reject, switch on | asks first; "no" sends nothing; the state changes on disk | PASS | tests/desktop/test_window.py |
| Request a change, ask a question | reaches the inbox, the answer comes back | PASS | tests/desktop/test_window.py |
| Claudia is off | buttons are grey and say why; nothing is written | PASS | tests/desktop/test_window.py, test_core.py |
| Click not picked up | taken back after 25 s | PASS | tests/desktop/test_core.py |
| Emergency stop | works while Claudia is off; one failure does not keep the second from stopping | PASS | tests/desktop |
| Settings | one line changes; zip first; bad value or no backup saves nothing; keys never shown or zipped | PASS | tests/desktop/test_settings_files.py |
| Builder | practice conversation to finished agent; one click answers one question | PASS | tests/desktop/test_window.py, tests/builder/test_sessions.py |
| Discord bot, command line, inbox, deployer | unchanged behaviour | PASS | tests/unit, tests/acceptance, evals/heldout |
| Windows: screen reader, taskbar icon, start with Windows, real display scaling | needs a Windows PC | UNTESTED | |
| Real models, real Discord | needs keys; not used in tests | N/A | |

**Decisions.** PySide6-Essentials rather than tkinter: per-pixel layout at any text size, real accessibility names,
and one toolkit for the builder and the panel. The window never edits an agent; it writes to Claudia's inbox and she
checks every command again.
