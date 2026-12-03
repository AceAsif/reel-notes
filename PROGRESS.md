# Progress - audit fixes (cleanup, reminders, yt-dlp timeout)
Branch: fix/audit-cleanup-reminders (from main). Status: done, PR open, not merged.

## Done
- /cleanup saves the to-do ids it showed. "Yes" skips only those that are still open.
  An old button after a restart says "This list is old. Send /cleanup again."
- A renamed outside note (Muse) moves its saved state to the new to-do ids: reminders.json,
  the /cleanup undo file, the /todo and /cleanup lists in memory, and the reminder jobs.
  Done/skipped and priority live in the note text, so they move with it.
- adopt_outside_notes now also runs every 5 minutes (from run_due_jobs), not only at start.
- A reminder whose to-do can't be found (and is not done or skipped) is logged and sent as
  "Reminder for a to-do I can't find".
- yt-dlp now has socket_timeout=30.
- Tests: tests/test_outside_notes.py, tests/test_bot.py, tests/test_download_errors.py. 802 passed.

## Next step
- Owner: pull, restart from the tray.
