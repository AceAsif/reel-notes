# Progress - Muse notes and Threads hint
Branch: feature/muse-notes-threads-hint (from main). Status: done, PR open, not merged.

## Done
- Threads failure message now says: send the video file, or ask Muse to make the note.
- At start (5 s after launch) the bot tidies notes written into the notes folder by someone else
  (e.g. Muse): adds '# Title' (from the file name) and missing Date / Category / Source lines,
  turns to-dos under Action items / Habit to try into '- [ ] [open]' lines, adds a blank line
  before each '## ' heading, and renames files without a date to 'YYYY-MM-DD_HHMM_slug.md'.
  Then INDEX.md, DONE.md and the search index are rebuilt. Bot notes are not changed.
- A 'Date:' with no time (2026-11-05) is now read too.
- Tests in tests/test_outside_notes.py. 795 passed.

## Next step
- Owner: pull, restart from the tray, check a Muse note shows in /notes and /search.
