# Progress - daily brief and weekly review for a long to-do list
Branch: feature/brief-long-todo (from main, after #65). Status: done, PR open, not merged.

## Done
- processor: `quick_win` (short action, max 80 characters, not a habit, no due date; one the
  AI can do if there is one; changes day by day among the 5 shortest).
- processor: `old_actions` (open 30+ days by the note's file date, no due date, never
  reminded; oldest first). "Reminded" = has a reminder now, or ever had one: `add_reminder`
  now records the id in the state file.
- processor: `count_nudge` / `keep_nudge`. Nudge counts live in the state file
  (`nudge_shown`), saved under the write lock with the atomic write. Done or skipped actions
  drop out of the counts. A reminded action is not counted.
- bot: a nudge is counted only after it was sent (/nudge, the daily brief, "Another one").
  The 3rd time: "Keep it or drop it?" with 👍 Keep and 🗑 Drop.
- bot: the daily brief sends a second short message: one quick win (🤖 Get prompt for an AI
  action) and up to 3 old actions, each with a Skip button.
- bot: the weekly review shows what was done this week (the ✅ lines DONE.md lists), 3 actions
  to focus on (high first, max 2, then a quick win, then /todo order), and up to 5 old actions
  with Skip buttons. It no longer lists the first /todo page. The focus never repeats an
  old action shown for skipping.
- Skip and Drop use `skip_with_undo`, so /undocleanup puts the last one back. The pressed
  Skip button goes away; the others stay.
- Tests: tests/test_long_todo.py. 847 passed.
- Review fix: a Skip or Drop button adds to the saved undo list (`skip_with_undo(add=True)`),
  so it no longer wipes the undo of an earlier /cleanup. A new /cleanup still starts fresh.
  848 passed.

- Chat simulator with the real local model: 24 PASS, 0 FAIL.

## Next step
- Owner: merge, then restart the bot from the tray.
- Watch the next brief and Sunday review: is the quick win small enough, and are the
  old actions right to skip? OLD_DAYS and QUICK_WIN_CHARS in processor.py tune it.
# Progress - video type detection
Branch: feature/video-type (from main, after #67). Status: done, PR open, not merged.

## Done
- processor: the note prompt asks for one type: tech, motivation, communication, funny or
  other. Same single AI call as before (the old category field). Anything else -> other.
- processor: new notes save `- Type: X` in place of `- Category: X`, and the type as the
  first tag. Old notes are not changed. Every reader takes both `Type` and `Category`:
  open_actions, INDEX.md, stats, backfill, outside-note tidy, note_sections and /plan.
- processor: communication notes: Summary, Phrases to use, Techniques, Claims to check,
  up to 2 actions that start with "Practice". Search and /plan read the new sections.
- processor: funny notes: one-line Summary, then Transcript. No actions, claims, key points
  or resources. No default action is added.
- processor: the transcript keeps one line per Whisper segment (a pause), for every new note.
  If a Whisper loop is cut out, it stays one line as before.
- bot: the reply shows `[Type: X]`, and Phrases to use / Techniques for communication.
- Tests: tests/test_video_type.py (each type, fallback, old notes, funny transcript).
  861 passed. Review fix: a name-fix hint word still counts across a pause line.

## Next step
- Owner: merge, then restart the bot from the tray.
- Send a few reels of each type and check the type the AI picks.
