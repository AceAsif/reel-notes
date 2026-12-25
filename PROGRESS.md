# Progress - Actions board (version 1)
Branch: feature/actions-board
Last updated: 2026-12-25 23:30

## Done
- Step 1: `board.py`: a small web server inside the bot (127.0.0.1 only, port `BOARD_PORT`, default 47322). Columns Open / Pick 3 / Done, buttons Done / Drop / Pick, Reel link, Note button.
- Step 2: `board.html`: the page. Plain HTML, CSS and JS, no framework. Dark and light theme with a toggle (saved in the browser). Topic (tag) filter on Open.
- Step 3: `bot.py` starts the board in `main()`. `tray.py` has a new menu item "Open board".
- Step 4: `tests/test_board.py` (10 tests): endpoints, each button, Pick 3 full, security checks, tray item. Full suite passes.
- Step 5: README section and `BOARD_PORT` setting.
- Step 6: Review fixes: button changes run under the write lock (Telegram cannot reorder /todo mid-click); a bad Content-Length cannot block a thread. Chat simulator 25/25 PASS.

## In progress
- Nothing.

## Next step
- Owner: review and merge the PR, then restart the bot from the tray and test (steps in the PR).

## Decisions
- No new logic: Done = `complete_actions` + `remove_reminder` (the nudge Done), Drop = `skip_with_undo([id], True)` (the /triage Drop), Pick = `toggle_pick` (a tap in /week; Pick on a picked card unpicks it). Full Pick 3 returns a message and changes nothing.
- Open column leaves out the picks, so a card is never in two columns.
- Done column = last 7 days, the same as `/done week`.
- Note button opens the file with the default app (`os.startfile`); browsers block `file://` links from a web page. Only a real note's file name is accepted.
- Safety: server binds to 127.0.0.1 only. Requests must have a `Host` of 127.0.0.1 or localhost (stops DNS rebinding). Button POSTs need an `X-Board: 1` header (another web site can't send it without a CORS preflight, which the board never allows).
- Port already in use: the board is not started and a line goes to bot.log. The bot keeps running.
- `tray.py` line endings changed from CRLF to LF on disk (the repo rule since #116).

## Problems / questions for the user
- The new tray menu item needs the tray app itself restarted (Quit, then start the tray shortcut). "Restart bot" only restarts the bot, which is enough for the board page.
