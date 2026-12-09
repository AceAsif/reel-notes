# Progress - login-only videos: clear message and one cookie retry
Branch: feature/auth-video-cookies (from main, after #73). Status: done, PR open, not merged.

## Why
A Facebook reel failed with "This video is age-restricted and requires authentication", and the
reply did not say what to do.

## Done
- `download_failed_text`: a login error (age-restricted, login required, requires authentication,
  sign in to confirm) gets a plain message, yt-dlp's cleaned reason, and "send me the file, or ask
  Muse to make the note". With no cookie setting, it also names `YTDLP_COOKIES_BROWSER`.
- `download_media`: download anonymously first. Only after a login error, and only if
  `YTDLP_COOKIES_BROWSER` or `YTDLP_COOKIES_FILE` is set, retry once with them (`cookie_opts`).
  X links never get cookies. The old run became `_ytdlp_download`, unchanged inside.
- A retry that fails to read the cookies (database locked, profile or file not found) gets its own
  message (`MSG_COOKIES_UNREADABLE`), with no reason line (it can name a profile path).
- bot.log line: `login needed, trying once with cookies (cookiesfrombrowser)`. No cookie values.
- Tests (fake yt-dlp): no cookies -> friendly message, no retry; browser cookies -> one retry;
  cookie file -> one retry; normal download -> no cookies; other error and X -> no retry; cookie
  read errors -> cookie message. conftest clears both settings, since bot.py loads the real .env.
  902 passed.
- README, `.env.example` documented. `cookies.txt` was already in `.gitignore`.

## Notes
- The old `COOKIES_FILE` setting still applies to every non-X download, as before.
