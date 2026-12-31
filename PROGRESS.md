# Progress - Dec 31 fix list
Branch: fix/dec-31-fix-list
Last updated: 2026-12-31

## Done
- Step 1: /weekly finance and news lines end at a full sentence (`full_sentences`), no blank gap after the roundup.
- Step 2: A repeated command within a minute replies "Already sent above" instead of nothing.

## In progress
- Nothing.

## Next step
- Step 3: Undo button survives a bot restart.

## Decisions
- Step 2: the reply is for every repeated command, not only /todo and /week (same guard, one line).

## Problems / questions for the user
- None yet.
