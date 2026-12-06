# Progress - light commands answer while a video is processing
Branch: feature/concurrent-updates (from main, after #64). Status: done, PR open, not merged.

## Done
- bot: `concurrent_updates(True)` in build_app, so /todo, /done, /search, /ask, ticks and
  buttons answer while a video is processing.
- bot: one video at a time. `video_turn` (an asyncio lock) wraps links, video files,
  screenshots and /redo. A job that must wait shows "Queued (position N)"; when its turn
  comes, the status shows its "Processing..." text again.
- The heavy work was already in `asyncio.to_thread`. Writers that ran on the event loop
  (/high, /due, /renametag, reminders, the usage count, the "save one" check, /redo's
  replace) now run in a thread too, so the loop never waits on a file lock.
- processor: one `threading.RLock` around every function that reads, changes and writes a
  note or a state file (notes, INDEX.md, DONE.md, reminders, cleanup undo, state, name fixes).
  The search index sync has its own lock. Atomic writes stay; the temp file name now has
  the thread id, so two threads never share a temp file.
- Windows: a file another thread is reading or swapping in is busy for a moment
  (PermissionError). The atomic write and the state-file read now try again a few times.
  Before, a busy state file was moved aside as "broken" and read as empty.
- Tests (tests/test_concurrency.py): /todo answers while a slow video runs, a second video
  is queued (never two at once), two threads counting at once lose nothing (without the lock
  it lost 23 of 40), a busy state file is read again and not moved aside. 833 passed.

- Review fixes: /retag reads the note again under the lock after the AI call, so a tick made
  meanwhile is kept (test added). /relink checks under the lock that the note did not change
  during the link lookup; if it did, it runs again. 834 passed.
- Known, not fixed: a full /redo hides the note (.redo) while it waits in the queue too.
  A full search-index rebuild (after an embed model change) holds the write lock.

- Chat simulator with the real local model: 24 PASS, 0 FAIL.

## Next step
- Owner: merge, then restart the bot from the tray.
- Try it: send a reel link, then /todo straight away; send a second link and see "Queued".
