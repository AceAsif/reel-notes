# Progress - Save budget warning (feature plan Jan 2027, reel-notes 7)
Branch: feature/save-budget (made from main)
Last updated: 2027-01-01

## Done
- processor.save_budget_warning(): when SAVE_BUDGET (default 10, 0 = off) or more reels were saved
  in the last 7 days and no action was done, one warning line, at most once a day (state key save_budget).
- bot.send_note_reply sends it under a new note, before "save one, do one". README and .env.example.
- Tests: 1157 pass (2 new in tests/test_processor.py).

## Next step
- Owner: review and merge, restart from the tray.

# Progress - Fitness note type
Branch: feature/fitness-type
Last updated: 2027-01-01

## Done
- Step 1: New type `fitness` (tag #fitness). The AI can pick it; a reel the AI calls motivation
  or other but that names 3+ exercise moves (`looks_like_workout`) is asked again as fitness.
  ↪ Fitness button under each note.
- Step 2: Fitness note shape: ## Workout (moves with reps or time, plus Rounds), ## Habit to try
  (one small daily step), ## Check this (health or study claims). No Lesson, no Key points.
- Step 3: The fitness habit is plain text (no `- [ ]`), so it is not in /todo, Pick 3 or the board.
- Step 4: `tools/retag_fitness.py` lists old motivation notes that are workouts (dry run by
  default; `--apply` remakes them as fitness, like the button). Tests in `tests/test_fitness.py`.

- Step 5: Real qwen3:8b check. First run: Workout came back empty. The cause: NOTE_SCHEMA has
  its own required list, and the new keys were not in it. Added workout, rounds and habit.
  Now 2 of 2 runs give all 5 moves with reps or time, plus "3 rounds". A motivation sample
  still types as motivation.
- Step 6: Retag dry run on the real notes (read only): 1 candidate out of 155 motivation notes.
  Ponytail review: nothing to fix.

## In progress
- Nothing.

## Next step
- Owner: approve the retag list, then run `python tools/retag_fitness.py --apply` with the
  bot stopped (or use the ↪ Fitness button on that note). Merge the PR, restart the bot.

## Decisions
- Fitness joins NEWS_KINDS (own short shape, no default to-do, no tool lookups).
- Fitness notes never get action items: the habit is the only step and it stays in the note.
- When the AI says motivation for a workout, the bot asks the AI once more with the type forced
  (one extra AI call, only for those reels), so the Workout fields are filled properly.

## Problems / questions for the user
- The owner approves the dry-run list before anyone runs `--apply`.
