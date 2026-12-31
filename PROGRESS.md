# Progress - Dec 31 fix list
Branch: fix/dec-31-fix-list
Last updated: 2026-12-31

## Done
- Step 1: /weekly finance and news lines end at a full sentence (`full_sentences`), no blank gap after the roundup.
- Step 2: A repeated command within a minute replies "Already sent above" instead of nothing.
- Step 3 + 6: Undo buttons and the /todo number map are saved in the state file (`set_state`) and loaded at start (`restore_user_data`). Undo and /done N work after a restart.
- Step 4: 8 leaked sample notes (from an old chat_sim, sources example.com/v/0-7) backed up to C:\path	oackups6-12-31-chat-sim-leak and removed from the real folder (2 live, 6 in deleted/). Pending folder had none. chat_sim now also guards the real pending folder and refuses to write sample notes outside sandbox().
- Step 5: /redo puts its hidden note back in a finally block, and at start (`unhide_redo_notes`, before pending links resume). /redo fast reads the note again just before it writes, under the write lock, so a Done tapped meanwhile is kept.

## In progress
- Nothing.

## Next step
- Step 7: Command clean-up and is_due_soon.

## Decisions
- Step 2: the reply is for every repeated command, not only /todo and /week (same guard, one line).

## Problems / questions for the user
- None yet.
