# Progress - Link check in reel notes
Branch: feature/link-check
Last updated: 2026-12-27

## Done
- Step 1: New notes: every link the bot wrote (above `## Transcript`, not the `- Source:` line) is checked in `save_note`. A dead one is kept and marked `⚠️ not checked`. GitHub: repo (or user) must exist via the GitHub API. Other links: HEAD, then GET if HEAD fails, 6 s timeout.
- Step 2: `/checklinks` goes through all saved notes once in the background (`create_task` + thread), 1 s pause between checks, each link checked once per run, writes under `_write_lock`, then sends counts (checked, marked, skipped).
- Step 3: `/checklinks` in `/start` + `/help`, README and `botfather-commands.txt`. Tests in `tests/test_link_check.py` (9, no network). Full suite 1129 passed.
- Step 4: Review fix: links to localhost, *.local or private IPs are never called (no request into the home network). Full suite 1130 passed.
- Step 5: Chat simulator 50 PASS, 0 FAIL. PR opened.

## In progress
- Nothing.

## Next step
- Owner: merge the PR, restart the bot from the tray, run the Telegram test steps in the PR.

## Decisions
- Only a clear 404 or 410 (or GitHub API 404) marks a link. Timeout, network error, DNS error, 403, 429, 5xx and GitHub rate limit give "unknown": no mark. So an offline PC never marks links. Cost: a made-up domain that does not resolve is not marked.
- Login-only sites get no mark and no request: Instagram, Facebook, LinkedIn, TikTok, Threads, X.
- Links in the transcript, on-screen text and caption are the reel's own words: not checked.
- A link already marked is not checked again, so `/checklinks` can run many times.

## Problems / questions for the user
- Without `GITHUB_TOKEN`, GitHub allows 60 API calls an hour. A big `/checklinks` run may hit that; the rest is then "unknown" (not marked). Run it again later, or set `GITHUB_TOKEN`.
