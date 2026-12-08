# Progress - YouTube links for videos a reel mentions
Branch: feature/youtube-links (from main, after #70). Status: in progress.

## Done
- processor: the prompt lists a video the reel tells you to watch as a resource (exact title,
  optional "creator"), with a "Watch <title> by <creator>" action.
- processor: `find_youtube_links` runs after `fill_known_links` and `enrich_with_github`. A video
  is a linkless resource named in a "Watch ..." action. yt-dlp `ytsearch5`, flat, no download,
  10 s socket timeout, max 6 searches per note. Title + creator only (name fixes first).
  Accepted only with title likeness >= 0.85 (also tried without brackets and channel name) and,
  when a creator is known, the same channel. Any error: skipped, "No link found" stays.
- `resource_line` shows `Title <link> · Channel · 12:34`. The link is added to the "Watch ..." to-do.
- `/relink` runs the same finder and adds the link to the open "Watch ..." to-do (before a due date).
- Tests: tests/test_youtube_links.py (good match, weak match, channel mismatch, no results,
  timeout, 6-search cap, name fixes, new note, /relink). conftest blocks real YouTube search.
  871 passed.
- Docs: README and HANDOVER give the privacy rule (only tool names, video titles and creator
  names go to GitHub and YouTube search, never note text). CLAUDE.md edit was blocked for the
  agent: the owner must change rule 5 by hand.

## Next step
- Chat simulator, review, push, PR.
