# Progress - YouTube links for videos a reel mentions
Branch: feature/youtube-links (from main, after #70). Status: done, PR open, not merged.

## Done
- processor: the prompt lists a video the reel tells you to watch as a resource (exact title,
  optional "creator"), with a "Watch <title> by <creator>" action.
- processor: `find_youtube_links` runs after `fill_known_links` and `enrich_with_github`. A video
  is a linkless resource named in a "Watch ..." action. yt-dlp `ytsearch5`, flat, no download,
  10 s socket timeout, max 6 searches per note. Title + creator only (name fixes first).
  Accepted only with title likeness >= 0.85 (also tried without brackets and channel name) and,
  when a creator is known, the same channel. Any error: skipped, "No link found" stays.
- `resource_line` shows `Title <link> · Channel · 12:34`. The link is added to the "Watch ..." to-do.
- `/relink` runs the same finder. It puts the link only on the resource line: to-do lines stay
  the same, so reminder ids (a hash of the to-do text) keep working. (Review fix 1.)
- `tool_type`: a YouTube link is type "video", so videos stay out of `/tools`. (Review fix 2.)
- Tests: tests/test_youtube_links.py (good match, weak match, channel mismatch, no results,
  timeout, 6-search cap, name fixes, new note, /relink). conftest blocks real YouTube search.
  873 passed.
- Docs: README and HANDOVER give the privacy rule (only tool names, video titles and creator
  names go to GitHub and YouTube search, never note text). CLAUDE.md edit was blocked for the
  agent: the owner must change rule 5 by hand.

- Chat simulator with the real local model: 24 PASS, 0 FAIL.

## Next step
- Owner: merge, then restart the bot from the tray.
