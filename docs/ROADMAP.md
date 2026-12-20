# Claudia roadmap: one iteration a week

Each week one iteration ships: the single change that most improves how well Claudia does her job
(effective) or how little time and money she uses doing it (efficient). Every iteration must prove itself
with numbers, keep every existing test passing, and add tests for what it changed.

## Version numbers

The owner's private fleet runs its own, newer line of Claudia (3.3.x, with features this public copy does not
have yet). To keep the two from being confused, public iterations are numbered after the private version they
are based on: `3.2.0-public.2` is the second public edition based on 3.2.0.

## The yardsticks

| What | How it is measured |
| --- | --- |
| Tests | `python -m pytest tests/unit tests/acceptance` and `tests/builder` |
| Speed of the every-minute pass | `python tools/speed_check.py` (200 proposals, 5,000 usage lines) |
| Model spend per job | prompt size and calls per Scribe / Triage / answer / meeting turn (to be added to the speed check) |

## Done

| Version | Date | What changed | Proof |
| --- | --- | --- | --- |
| 3.2.0-public.2 | 2026-12-20 | The 7-day measurement only gives a verdict it can stand behind (right metric, enough readings, more than chance, not one freak day). Approval cards warn when a result cannot be measured. Unchanged files are no longer re-read every minute. | 12 new tests, 207 + 233 pass. Queue reads 26.8 -> 1.9 ms a minute; spend check 6.3 -> 0.9 ms. The real false alarm that prompted this (one holiday of slow outside servers) now reads "no clear change". |

## Next candidates (best first; re-ranked every week)

1. **Spend less on the model for the same answers.** `answers.py` sends health, changelogs and logs for
   every question; send only what the question is about. Add tokens-per-job to the speed check first so
   the saving is a number.
2. **Measure sooner when the evidence is already clear.** Today every result waits the full 7 days. A
   clearly worse change could be caught after 2 to 3 days with the same rules; a clear improvement could
   graduate sooner.
3. **Ignore readings that an outside failure explains.** Let a metric source name a log pattern (for
   example a timeout line) whose minutes are left out of the comparison.
4. **One fleet scan a minute.** The watch pass, `!fleet`, the meeting desk and the answers each walk the
   agents' folders separately; share one snapshot.
5. **Lessons from results.** Feed "better / worse / no clear change" back into Triage's scoring, so
   proposals of a kind that has not helped before rank lower.
6. **Builder cost.** Route build stages to cheaper models where past runs show the review stages never
   changed the outcome.
