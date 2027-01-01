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

## In progress
- Nothing.

## Next step
- Chat simulator, real qwen3 check, review, PR.

## Decisions
- Fitness joins NEWS_KINDS (own short shape, no default to-do, no tool lookups).
- Fitness notes never get action items: the habit is the only step and it stays in the note.
- When the AI says motivation for a workout, the bot asks the AI once more with the type forced
  (one extra AI call, only for those reels), so the Workout fields are filled properly.

## Problems / questions for the user
- The owner approves the dry-run list before anyone runs `--apply`.
