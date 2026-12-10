# Progress - audit fixes: OCR text cap, temp files, backfill ticks
Branch: fix/audit-ocr-tmp-backfill (from main, after #76). Status: done, PR open, not merged.

## Why
From the repo audit (findings 1-3).

## Done
- `ocr_lines`: on-screen text is kept up to `SCREEN_MAX` (15000) instead of 6000, so later
  cards and names reach the AI. A cut writes one `ocr: on-screen text cut` log line.
- `write_text_atomic`: when the swap fails (the sync app holds the file), the temp file is
  deleted before the error goes up. No stray `.tmp` in the notes folder.
- `backfill_notes(apply=True)`: each note is read again just before it is written and the
  backfill is rebuilt on that text, so a tick made meanwhile is kept. The tool already refuses
  to run while the tray runs; this covers a bot started without the tray.
- Tests: long OCR text (kept and logged), failed swap (no temp file), tick during backfill (kept),
  note deleted during backfill (skipped).
  A note deleted while the backfill runs is skipped, never written back. 928 passed.
