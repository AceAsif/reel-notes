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
