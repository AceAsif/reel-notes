# Progress - light commands answer while a video is processing
Branch: feature/concurrent-updates (from main, after #64). Status: in progress.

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
- 828 passed.

## Next step
- Tests for: /todo answers during a slow video, a second video is queued, two writes at once.
- Chat simulator, ponytail review, push, PR.
