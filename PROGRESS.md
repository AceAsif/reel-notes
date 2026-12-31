# Progress - Dec 31 fix list
Branch: fix/dec-31-fix-list
Last updated: 2026-12-31

## Done
- Step 1: /weekly finance and news lines end at a full sentence (`full_sentences`), no blank gap after the roundup.
- Step 2: A repeated command within a minute replies "Already sent above" instead of nothing.
- Step 3 + 6: Undo buttons and the /todo number map are saved in the state file (`set_state`) and loaded at start (`restore_user_data`). Undo and /done N work after a restart.
- Step 4: 8 leaked sample notes (from an old chat_sim, sources example.com/v/0-7) backed up to C:\path	oackups6-12-31-chat-sim-leak and removed from the real folder (2 live, 6 in deleted/). Pending folder had none. chat_sim now also guards the real pending folder and refuses to write sample notes outside sandbox().
- Step 5: /redo puts its hidden note back in a finally block, and at start (`unhide_redo_notes`, before pending links resume). /redo fast reads the note again just before it writes, under the write lock, so a Done tapped meanwhile is kept.
- Step 7: Removed /stats (the 7-day summary stays in the weekly review and chat) and /retag (with tag_untagged_notes). /remember is now /quiz, /remind is now /due, /undocleanup is now /undo; old names still work, hidden from /help, BotFather list and /usage. Removed unused is_due_soon. Help, README, HANDOVER, botfather-commands.txt updated.

- Step 8: Chat simulator 25/25 PASS. Ponytail review: fixed 2 findings (/due with a bad time no longer drops the old reminder; strangers get no "Already sent above").

## In progress
- Nothing.

## Next step
- Owner: merge the PR, restart the bot from the tray, run the Telegram test steps in the PR.

## Decisions
- Step 2: the reply is for every repeated command, not only /todo and /week (same guard, one line).

- Step 7: /quiz and /due already existed. So /remember is an old name for /quiz (the Wednesday "Remember this?" message still comes), and /remind is an old name for /due. /due now sets the date AND a reminder at that time (9:00 am if no time), and /due 3 off removes both. Without that, nothing could make a reminder any more.

## Problems / questions for the user
- /review and /triage overlap (reported, not changed): both walk your oldest open actions, both have Drop = skip (undone with /undo). /review goes note by note (Keep or Drop the whole note, 5 per round); /triage goes action by action (Do now / Later / Drop, 10 at a time). /cleanup and the Sunday "Old actions to skip?" list do a third version of the same job.
