# Progress - YouTube finder: keep near-exact matches, check every YouTube link
Branch: fix/youtube-verify-links (from main, after #74). Status: done, PR open, not merged.

## Why
Correct videos were rejected when the AI paired a card with the wrong on-screen length
(14:06, 6:09, 4:52 instead of 3:35:37, 4:17, 11:20). Two lines ("Learning how to learn", "The
Power of Delusional Self Belief") had YouTube links the finder never checked.

## Root cause of the unchecked links
`fill_known_links` copies a link from past notes by name. Earlier runs of the same reel had saved
those video links, so the new note's lines got them before the finder ran, and the finder only
looked at lines with no link ("no resource line with that title"). The note AI is unlikely to be
the source: `drop_invented_links` removes a youtube.com link unless the reel shows that domain.

## Done
- `known_links`: never reuses a video link from a past note.
- `youtube_match`: a different length with a near-exact title (0.95) on the right channel is kept,
  returned with `verified: False` and shown "(unverified)". Low title or other channel: dropped.
- `find_youtube_links`: pairs cards with lines by `_same_video_title` (likeness or containment
  with filler words only), else by creator. Also searches lines with an unchecked YouTube link;
  replaces a link only with a surer one (`_youtube_level`).
- `mark_unchecked_youtube`: any YouTube link the finder did not set or check is "(unverified)",
  unless the reel shows that link.
- `card_lengths`: the AI's length counts only when it is within 2 OCR lines of that card's title
  and of no other card. One `youtube: lengths near` log line per card.
- `/relink`: also retries unverified or unchecked YouTube lines; writes a line now marked
  "(unverified)" too. "Watch X" to-dos get no unverified link.
- Tests: 920 passed. Review fixes: titles pair before the creator fallback; long transcript lines are not card titles.

## Notes
- No card-to-line pairing by order alone: with no title or creator match, nothing is linked.
- OCR keeps no layout, so a length can still sit near the wrong card. The unverified rule covers it.
