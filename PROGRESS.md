# Progress - Board: dropped page
Branch: fix/board-dropped-page
Last updated: 2026-12-26

## Done
- Step 1: A browser that drops the board page mid-load (ConnectionAbortedError, ConnectionResetError, BrokenPipeError) now ends the request quietly. `Server.handle_error` skips only these; real errors still print a traceback.
- Step 2: `/api/board` sends the "notes missing" reply only when `board_data()` fails to read the notes folder. The reply is sent outside the `try`, so a dead socket is no longer taken for a notes problem.
- Step 3: Tests in `tests/test_board.py` (dropped page x3, real error still shows). Full suite 1120 passed. Chat simulator 50 PASS.

## In progress
- Nothing.

## Next step
- Owner: merge the PR, restart the bot from the tray, refresh the board fast a few times, check bot.log has no traceback.

## Decisions
- Root cause: ConnectionAbortedError is an OSError, so `except OSError` caught the dead-socket write. Fixed by moving the send out of the `try`.

## Problems / questions for the user
- None.
