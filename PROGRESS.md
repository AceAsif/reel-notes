# Progress - Instagram sign-in fallback
Branch: feature/ig-cookie-fallback
Last updated: 2027-01-01

## Done
- Step 1: `processor.download_media`: Instagram links that fail with "isn't available to everyone /
  certain audiences" or a login error get ONE retry with `cookiesfrombrowser=(IG_COOKIES_BROWSER,
  IG_COOKIES_PROFILE)`. First try never uses it. Other sites never get it. Off when unset.
- Step 2: The note gets `- Download: used sign-in` when the retry worked.
- Step 3: Clear failure messages: browser/profile not found, not signed in to Instagram, still
  blocked. Each ends with "Or send me the video file." Restricted + setting off: plain message.
- Step 4: Tests in `tests/test_ig_sign_in.py` (yt-dlp faked). `.env.example`, README, CLAUDE.md.

## In progress
- nothing

## Next step
- Owner: sign in to a spare Instagram account in Firefox, add `IG_COOKIES_BROWSER=firefox` to
  `.env`, review and merge the PR, restart the bot, test with the DgdpybAvgHY reel.

## Decisions
- The old generic `YTDLP_COOKIES_BROWSER` retry stays as it was (off unless set). The new
  Instagram setting is separate and takes over for Instagram only.
- "Not signed in" = a login error after the retry, or the restricted error again with no
  Instagram `sessionid` cookie in the browser (checked by NAME only, never the value).
  "Still blocked" = the restricted error again while signed in.
- Step 5: ponytail-review found the "not signed in vs still blocked" mix-up; fixed as above.
  Chat simulator: all PASS.
- The Telegram reply is not changed; the "used sign-in" line is in the note and bot.log.

## Problems / questions for the user
- Not tested against real Instagram (no sign-in allowed here).
