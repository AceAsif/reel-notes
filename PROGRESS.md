# Progress - Fixes from December Telegram testing (12 fixes)
Branch: fixes/dec-testing (from main, after #114). Status: done, PR open, not merged.

## Done
- Fix 5: priority removed (/high /low /normal, 🔥 marks, Make it high button, AI priority field).
  /todo: picks first, then oldest first. Old 🔥/🔽 marks in notes are skipped when read.
- Fix 6: /triage "Do now" adds to Pick 3. Pick 3 full: says so, changes nothing.
- Fix 3: the same command (same words) again within 60 s is skipped ('/weekly' then '/weekly.').
- Fix 10: ↩️ Undo button under a Done reply (/done and the nudge Done) puts the action back to open.
- Fix 11: /undelete remembers the last 10 deletes; with more than one it shows buttons to pick.
  An old "last_deleted" in the state file still works.
- Fix 9: /undocleanup also forgets the /review date of the notes it puts back, so they come back in /review.
- Fix 7: lookups under nudges: errors are logged, never posted. YouTube/Facebook/Instagram/TikTok
  links are skipped. GitHub: cause found: the github.com web page answers 429 to bot reads, and
  folder/file pages have little text; only bare repo links used the README. Now every GitHub link
  (repo, ?tab=, #, /tree/, /blob/) is read from raw files or the README API, never the web page.
  The lookup reply now says which to-do it is for (it can arrive late, under another nudge).
- Fix 12: each YouTube search query goes out once an hour (in-memory cache). Covers every path
  that reads a note again (redo, /relink, the relink retry when the note changed meanwhile).
  I'm not sure which path caused the 15 searches on 15 Dec (the log is private); the cache stops all of them.
- Fix 8: web links that open a login/sign-in page (by final address, title, or a short page asking
  for a password) get "can't read it, no note". Live check: linkedin.com/feed/ is caught; Wikipedia still works.
- Fix 1: Examples shown drops file paths/names and broken screen text (cut-off endings, broken
  sentences with commas, mostly-symbol noise). The AI prompt also asks for real names only.
- Fix 2: the prompt says never add own tips; a key point that names something (capitalised name)
  the reel never says or shows is removed (all kept if none would be left).
- Review fix: the login check uses the address only after a redirect (docs pages like /docs/auth are read).
- Tests: 1099 passed. Chat simulator: 25/25 PASS.
- Fix 4: /usage counts only real commands; old typo counts are hidden (state file not changed).

## Next step
- Owner: test in Telegram, update the BotFather list (high/low/normal removed), squash-merge.

## Decisions
- Fixes 5 and 6 first (they touch the most code).
- Old note files are not rewritten. A line only loses its old 🔥 when the bot rewrites it (e.g. /due).
- Lookup "Try it" now adds the action to Pick 3 (if there is room) instead of making it high.

# Progress - Examples shown line
Branch: feature/examples-shown (from main, after #98). Status: done, PR open, not merged.

## Done
- The AI gets a new field "examples_shown": on-screen items the speaker never talks about.
- `split_examples`: an item that is mostly in the transcript is not an example. A key point
  that holds an example and is mostly not spoken is removed from key points.
- The note gets `## Examples shown` (one line, "a; b; c") after Key points. The Telegram reply
  shows "🖼 Examples shown: ...". `/note` short view shows it too.
- Live check with qwen3:8b: 3 sample prompts went to Examples shown, not key points.
- Tests: 2 new in `tests/test_examples_shown.py` (1048 passed). Chat simulator: all PASS.

## Decisions
- A separate section, so no parser reads the examples as key points (the note format is a contract).

# Progress - audit fixes A (docs/AUDIT_2026-12-15.md #1, #2, #4, #5, #8, #9)
Branch: audit-fixes-a (from main, after #97). Status: done, PR open, not merged.

## Done
- #1 Nudge link: only a Resources line whose tool name is in the action. Else the reel link.
- #2 Nudge repeat: the job is marked sent before sending. A bug is logged, not raised.
- #4 open_actions skips a note that was moved or deleted mid-read.
- #5 pick_nudge looks for overdue actions in picks and all open actions (picks first).
- #8 tray.py: one lock around start/stop in watch, restart, toggle and quit.
  The icon update and the sleeps stay outside the lock.
- #9 bot.py: the two silent handlers catch only BadRequest; other bad requests are logged.
- Audit doc committed. CLAUDE.md rule 10: use checkpoint-and-report and ponytail.
- Tests: 1046 passed (5 new). Chat simulator: 25/25 PASS.

## Next step
- Issues 3, 6 and 7 from the audit, in a later PR.

## Decisions
- Issues 3, 6, 7 left for a later PR (owner's choice).
- #2: a network error still un-marks the job so it is sent at the next check (an existing
  test pins this; losing a reminder when offline is worse than one repeat).

# Progress - Pick 3 for this week
Branch: pick-3-this-week (from main, after #96). Status: done, PR open, not merged.

## Done
- New `/week`: the top 8 open actions as buttons (highest priority first). Tap up to 3,
  tap again to remove. Picks are saved in the state file, so they survive a restart.
- The Sunday review (and `/weekly`) sends the same pick buttons after the review.
  The scheduled Sunday review clears last week's picks first.
- Daily nudge and "Another one" use only open picks. When all picks are done or dropped,
  the nudge goes back to normal and the brief says "Pick 3 more: /week".
- `/todo` page 1 shows a "⭐ THIS WEEK" block with the picks and their usual /done numbers.
- Help text, README and BotFather list updated.
- Tests: 8 new in `tests/test_week_picks.py` (1040 passed). Chat simulator: 25/25 PASS.

# Progress - fix 'charmap' error on reels with emoji or non-English text
Branch: fix-charmap-utf8 (from main, after #95). Status: done, PR open, not merged.

## Done
- Cause: the tray sends the bot's output to the log file. On Windows that output is cp1252,
  so print() of a reel title with emoji or non-English letters failed with a 'charmap' error.
- `bot.main()` now sets stdout and stderr to UTF-8 (errors="replace") at start-up.
- A failed reel or video now writes the full traceback to the bot log.
- The last file write and subprocess call without an encoding now use UTF-8.
- Tests: 3 new in `tests/test_utf8.py` (1032 passed).

# Progress - /topic claims: bait line, ranking, More claims per tag; Keep or drop once
Branch: topic-claims-bait-keep-drop (from main, after #94). Status: done, PR open, not merged.

## Done
- `/topic`: "comment X and I'll send you..." claims fold into one "Engagement bait: N" line.
  The other claims rank by kind (security, then money, then product facts), then AI order.
  Top 5 shown, the rest behind "More claims (N)".
- `/topic`: each "More claims" button carries its tag, so an older message shows its own claims.
- Keep or drop: this already existed (3 shown nudges, Drop = skip, /undocleanup restores).
  It now asks once at the 3rd nudge, not on every nudge after. Keep counts from zero again.
- Tests: 4 new, 2 updated in `tests/test_topic.py` and `tests/test_long_todo.py` (1029 passed).

# Progress - /topic: next step from action items, top 5 claims
Branch: topic-steps-from-actions-more-claims (from main, after #93). Status: done, PR open, not merged.

## Done
- `/topic`: the next step is picked only from the open "- [ ]" action items of the source notes.
  The AI gets a numbered list and returns a number. Key points can no longer become the next step.
  An action that repeats a claim is left out. A bad pick falls back to the first action (/todo
  order). No open actions means no next step line.
- `/topic`: only the 5 most important claims are shown (the AI ranks them). A "More claims (N)"
  button sends the rest.
- Tests: 6 new in `tests/test_topic.py`, 2 updated in `tests/test_small_fixes.py` (1025 passed).

# Progress - small fixes: /help setup lines, focus numbers, old backups, /topic claims
Branch: small-fixes-help-focus-backup-topic (from main, after #92). Status: done, PR open, not merged.

## Done
- `/start` and `/help` no longer show the user ID and setup lines once ALLOWED_USER_ID is set.
- Weekly review "Focus next week" is numbered 1, 2, 3. Each line shows its own `/done N`.
- `backup/`: when a new backup is made, only the newest 10 `<time>_<why>` folders are kept.
  Other folders in `backup/` and the notes are never touched.
- `/topic`: the source notes' "Claims to check" are listed under the sheet. The AI is told not to
  use them for the next step, and a next step that repeats a claim is replaced.
- Tests: 8 new in `tests/test_small_fixes.py`, 1 in `tests/test_long_todo.py` (1020 passed).

# Progress - /topic cheat sheet
Branch: topic-cheat-sheet (from main, after #91). Status: done, PR open, not merged.

## Done
- `/topic claude`: the local AI merges the Summary, Key points and Resources of the 8 newest
  `#claude` notes into one page: main ideas, tools, one next step. Source notes are listed under it
  with Open buttons, like `/ask`. The transcript is not sent.
- `/topic` alone shows tag buttons, like `/tag`. A tag with no notes gets a short reply and the AI is
  not asked. AI off or empty answer reuses the `/ask` messages.
- README, `/start` text, `botfather-commands.txt` and HANDOVER #8 updated.
- Tests: 11 new in `tests/test_topic.py`, 1 routing case in `tests/test_bot.py`.

# Progress - /weekly, no repeats in /month, reply to unknown commands
Branch: weekly-command-month-unknown (from main, after #90). Status: done, PR open, not merged.

## Done
- `/weekly` sends the Sunday review now. `weekly_digest` and `/weekly` share `send_weekly_review`.
  The Sunday schedule and the sent-jobs file are not touched.
- `/month`: an action shown under "What you learned" with its lesson is not listed again under
  "What you finished". Actions whose lessons are past the first 5 still show as finished.
- A command the bot does not know gets "I don't know that command, try /help". `/help` is new and
  shows the `/start` text. The catch-all handler is added last, so real commands still win.
- README, `/start` text and `botfather-commands.txt` updated.
- Tests: 6 new in `tests/test_weekly_month_unknown.py`, 5 new routing cases in `tests/test_bot.py`,
  one `/month` test updated (999 passed).

# Progress - README: say that Threads video may not work
Branch: readme-threads-video (from main, after #85). Status: done, PR open, not merged.

## Done
- README: one clear line at the top of "Threads links": the video may not work, the bot never logs in, send the file instead.

# Progress - backup copy before /renametag and /retag
Branch: backup-before-tag-changes (from main, after #85). Status: done, PR open, not merged.

## Done
- Before /renametag or /retag changes a note, a copy goes to backup/<time>_<command>/ in the notes folder.
  Like deleted/, note_paths() never scans it. A failed copy stops the change. The reply says where the copies are.
- Tests: 1 new, 1 extended (984 passed).

# Progress - show /health in the weekly review
Branch: weekly-health (from main, after #85). Status: done, PR open, not merged.

## Done
- The weekly review ends with a health part: "Health: all good", or only the failing checks and "More: /health".
- Tests: conftest now blocks requests.get too, so no test reaches a real Ollama. 1 new test, 1 new check (984 passed).

# Progress - "You already saved this topic" under a new note
Branch: topic-overlap (from main, after #85). Status: done, PR open, not merged.

## Done
- To-do 7 from HANDOVER section 10. `same_topic` counts the other notes that share 2+ tags with the
  new note and picks the shared tag seen most. `format_reply` adds one line with the count and
  `/tag <tag>`. No line when nothing matches, the note has under 2 tags, or the folder is missing.
- Tests: 3 new in `tests/test_same_topic.py` (986 passed).
# Progress - /month shows the action next to each learning
Branch: month-learning-action (from main, after #85). Status: done, PR open, not merged.

## Done
- To-do from HANDOVER section 10: `/month` showed only the learning, not what it was about.
- `stats_between` now keeps each learning as (action, learning). `/month` shows the action with the
  learning under it, still the first 5 and "...and N more".
- Tests: `test_month_shows_what_you_learned` updated (983 passed).

# Progress - find a repo when the name has a brand word, and log every repo lookup
Branch: fix-find-repo-brand-words (from main, after #84). Status: done, PR open, not merged.

## Done
- Bug: /redo of "Claude Trader Skill for Day Trading" gave "Claude Trader Skill — No link found",
  with nothing in the log. "Trader Skill Repo" found github.com/Jakeschincariol/trader-skill.
- Traced `find_repo` against real GitHub (no token, no rate limit). With the link shown in the reel
  all four names worked. With search only: "Claude Trader Skill" and "Claude Trader Skill Repo" found
  nothing, and "Trader Skill" took the wrong repo `timercrack/trader`.
- Root cause: the search kept "Claude" in the key (`claudetrader`), so only a repo named claude-trader
  could match. The search also dropped "Skill" from the query, and `tool_key` drops it from repo
  names too, so any popular repo named "trader" matched.
- Fix (`find_repo` step 3): search the full name first, then the name without AI brand words
  (`BRAND_WORDS`: Claude, OpenAI, GPT, Gemini, ...) when 2+ words are left, then the name without its
  suffix, as before. The first two searches need the exact repo name. A "... Skill" name no longer takes
  a repo by stars alone once "Skill" is dropped, and gets no weak match. The owner never counts.
- Logs: one `repo lookup:` line per lookup (name, searches, number of candidates, found or why not:
  rejected repos, rate limit, network problem). `enrich_with_github` logs why a lookup was skipped on
  a tech note (unverified name, no code talk, course name). Only tool and repo names, never note text.
- Searches per name: 1 as before for plain, Plugin, CLI and MCP names; up to 3 for a Skill name or a name with a brand word (free API, no token, 10 searches a minute).
- Tests: 9 new in `tests/test_find_repo_brand_words.py` (983 passed). Chat simulator: 25 PASS, 0 FAIL.

# Progress - keep a reel-shown link that the AI writes a little differently
Branch: fix-shown-link-redo (from main, after #83). Status: done, PR open, not merged.

## Done
- Bug: /redo of "Claude Trader Skill for Day Trading" showed "Claude Trader Skill Repo — No link found".
- Root cause: `drop_unfit_links` gives the one-main-word rule (#81) only to a link that is in the reel
  text character for character (`in_text`). When the AI adds `.git` or `/tree/main`, or OCR splits
  `trader-skill` on a line break, the link was not "shown", so every main word had to fit, and
  "claude" is not in the repo name. `fill_known_links`, `find_repo` and the unverified label were not the cause.
- Fix: `in_text` compares squashed text (letters and digits only), and a GitHub link counts as shown
  when its owner/repo is in the text. The fit rule itself is unchanged, so the aitools link for
  "Google Summer of Code" stays dropped and catalog links stay.
- Tests: 2 new in `tests/test_link_fits.py` (974 passed). Chat simulator: 25 PASS, 0 FAIL.


# Progress - resume unfinished reels after a restart
Branch: resume-pending-jobs (from main, after #82). Status: done, PR open, not merged.

## Done
- `note_from_link` saves each link to the private `pending_jobs.json` (chat id, message id, link,
  start time, attempts) through `write_json_atomic` (temp file, then replace).
- The entry is removed when the note is saved or the user was told it failed (or already has a note).
  It is kept only when the job is stopped mid-way (the bot is shutting down).
- Startup job `resume_pending_jobs` (3 s after start): fewer than 2 attempts -> attempts + 1,
  "Bot restarted. Resuming your reel...", processed again without the "Already saved" card.
  2 attempts -> "Could not finish this reel, please send the link again". Older than 24 hours -> dropped.
- A broken file is moved aside by `load_json_backed_up` and the bot starts as normal. Bad entries are skipped.
- `run_polling()` has no `drop_pending_updates`, so links sent while the bot was off still arrive.
- Tests: 11 in `tests/test_pending_jobs.py` (972 passed). Chat simulator: 25 PASS, 0 FAIL.
- Review fix: a job is not resumed (and is removed) when its note already exists or the same
  link is already in the queue, so a crash right after saving or a link sent again while the
  bot was off never makes two notes.

# Progress - Whisper on the graphics card, with a CPU fallback
Branch: whisper-gpu (from main, after #81). Status: done, PR open, not merged.

## Done
- `WHISPER_DEVICE` (auto, cuda, cpu; default auto) and `WHISPER_COMPUTE` (default float16, GPU only).
  The CPU path is unchanged: int8. `.env` needs no change.
- Fallback: if the GPU load or transcription fails, one line `whisper: gpu failed, using cpu: <reason>`,
  the video is redone on the CPU, and the bot stays on the CPU until it restarts.
- The GPU copy of Whisper is freed after each listen step, so qwen3 keeps the card for the AI step.
  Ollama's keep_alive is unchanged.
- Timing line shows the device: "listen 2 gpu".
- Needs `nvidia-cublas-cu12` in the .venv (cuBLAS 553 MB + nvrtc 76 MB). cuDNN is not needed:
  ctranslate2 ships cudnn64_9.dll.

## Measured (54 s text-to-speech clip, qwen3:8b loaded)
- small: CPU 6.7 s, GPU 1.5-2.3 s (with load). Same words.
- medium: CPU 16.6 s, GPU 3.1-3.9 s. One word differs (Ripgrep / Ripgrip).
- GPU memory: 7030 MiB with qwen3 + nomic-embed + desktop; peak 7612 (small) / 7630 (medium) of 8151.
  qwen3 stayed 100% on the GPU, AI speed 79 tok/s before and after.
- Tests: 7 in `tests/test_whisper_gpu.py` (961 passed). Chat simulator: 25 PASS, 0 FAIL.
- Review fix: a bad video that fails on GPU and CPU does not turn the GPU off.

# Progress - keep a reel-shown link when the AI adds a word to the name
Branch: link-fit-by-source (from main, after #80). Status: done, PR open, not merged.

## Cause (code read only)
Run 2 named the line "Claude Trader Skill Repo". `drop_unfit_links` (in `summarise`) needed every
main word in the link, and "claude" is not in github.com/<user>/trader-skill, so it cleared the link.
`find_repo` then missed it too: "claudetrader" is not inside "traderskill". The link came from the
reel's own text (caption or screen), not from a past note or the GitHub search.

## Done
- `link_fits(name, link, shown=False)`: with shown=True one main word is enough when it starts a
  part of the link ('get' does not fit 'target').
- `drop_unfit_links(resources, source_text)`: shown=True only when the whole link is in the reel's
  text; a link the AI built on a shown site still needs every main word. Logs the line name and
  the link's domain when it drops a link.
- Past-note links (`known_links`) keep the all-words rule.
- `find_repo` step 2 (a GitHub link shown in the reel): full match first, then one main word of the
  repo's name (the owner is not used). The repo must still exist. GitHub search is unchanged.
- Tests: 5 more in `tests/test_link_fits.py`. 954 passed. Chat simulator: 25 PASS, 0 FAIL.

# Progress - links for well-known tools, fewer useless "(unverified)" labels
Branch: fix/generic-words-links (from main, after #79). Status: done, PR open, not merged.

## Why
"Alpaca Trading API (unverified) — No link found" had no link and a label that did not help.

## Cause (code read only)
`mark_unverified_names` marks a name "(unverified)" when the whole name is not in the speech,
screen text or caption. "Alpaca Trading API" is "Alpaca" plus generic words, so it was marked,
and a marked name gets no GitHub lookup. Alpaca was not in the catalog, and `link_fits` needed
"trading" and "api" in the link, so even a shown alpaca.markets link was dropped.

## Done
- `main_words(name)`: the name without generic words (api, trading, tool, app, skill, repo,
  guide, setup, ai, the, for, cli, mcp, plugin...), numbers and 1-2 letter bits.
- `link_fits` uses it. A name of only generic words never fits.
- "(unverified)" is kept. It means "this name is not in the reel at all, so it may be invented",
  not "heard but not seen". /tools and /relink read it too (no GitHub search, not listed).
  It is no longer added when the reel says all the name's main words. No Resources line is removed.
- Catalog: Alpaca (+ aliases Alpaca Trading API, Alpaca API, Alpaca Markets), Lovable, Replit,
  Canva, Midjourney, Stripe, TradingView, CapCut, Suno, Descript, Webflow, Airtable, Postman,
  Netlify. Left out on purpose because the name means other things too: Bolt, Gamma, Runway, Make.
- Review fixes: main words are matched as whole words ("pro" is not in "professional"); "github" and "extension" count as generic.
- Tests: 5 more in `tests/test_link_fits.py`. 949 passed.

# Progress - 15 features, December 2026 (one branch and PR each)
Status: all PRs open, none merged. Full details and Telegram test steps: docs/FEATURES_2026-12-REPORT.md.

## Done
- PRs #99 to #112: Examples shown, no Focus next week, /usage never-used
  list, notes read in a thread (audit 3), open_actions one pass (audit 6), 4 unused functions
  removed (audit 7), /review, /habit (with one habit at a time), web articles, /quiz, /triage,
  one normal to-do per reel with Make it high, a day and time for the week's picks, auto lookups.
- Each branch: full test suite and the chat simulator (25/25 PASS) before its PR.

## Next step
- Owner merges in the order in the report; ask for a rebase if a PR shows a conflict.
- Then: hide the commands chosen from /usage; HANDOVER "max 2 Practice actions" line; the weekly
  review text in a thread; pass one action list through the daily brief.

## Decisions
- This entry is at the bottom, and the feature branches (after #99) do not edit PROGRESS.md, so
  the parallel PRs do not conflict on it.
- /triage "Do" = high priority (do soon), not done. Auto lookups and Try it never tick done.
- The pick time uses the TIMEZONE setting; no city name in the public repo.
