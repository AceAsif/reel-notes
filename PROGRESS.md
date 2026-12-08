# Progress - YouTube videos found by their own AI step
Branch: feature/youtube-extract (from main, after #71). Status: in progress.

## Why
A reel that listed YouTube videos got "No link found" for all of them: the finder only
searched videos named in a "Watch ..." to-do, and qwen3:8b wrote none.

## Done
- processor: `link_youtube_videos` runs a small local AI step (`VIDEO_PROMPT`, `VIDEO_SCHEMA`)
  that lists {title, creator} from the spoken and on-screen text. It runs only when a resource
  has no link and the text mentions YouTube, a video, watch, TED, a talk, a podcast or similar.
- processor: `find_youtube_links` takes that list (no "Watch ..." to-do needed). Same strict
  rules: title likeness >= 0.85, channel must match when a creator is known, max 6 searches.
  The link goes on the matching resource line. No new to-dos; the note prompt no longer asks
  for a "Watch ..." action.
- One `youtube:` line in bot.log per run: extracted / searched / linked, or why it was skipped.
- `/relink` runs the same step on the note text.
- Claims: the prompt says never to list a claim about a YouTube video being free, public or
  available, and `clean_claims` drops such claims (`FREE_VIDEO_CLAIM_RE`).
- Tests: tests/test_youtube_links.py rewritten (fake AI and fake search). 877 passed.
- Docs: README and HANDOVER.

## Next step
- Chat simulator, review, push, PR.
