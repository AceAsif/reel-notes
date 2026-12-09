# Progress - match YouTube videos by creator, verify with channel and length
Branch: feature/youtube-creator-match (from main, after #72). Status: done, PR open, not merged.

## Why
"Life Changing YouTube Videos" got 2 of 5 links, and one link was wrong (a 2:39 clip in place of
the 17:51 TEDx Talks video). Live checks (titles and channel names only sent):
- Naval "How to Get Rich": the right video is result 1, on channel "Naval". The old check only
  looked for the creator inside the channel name.
- Steve Cutts "Happiness": search results sometimes have no `channel`, only `uploader_id`.
- "Dangerously Confident": it passes live, so it was lost before the search (no resource line, or
  a wrong creator). bot.log is private, so not checked. The new log line will show it.

## Done
- `_same_channel`: same name (filler endings like VEVO/Official/TV/Channel dropped from the
  squashed name) or the channel inside the creator's name. "Steve Cutts Fans" and "Mark Rober"
  (for "Mark") fail.
- Extraction (`VIDEO_PROMPT`) also returns the on-screen channel and length; the length becomes
  seconds (`parse_length`). Both paths already pass the screen text (new notes: transcript + OCR +
  caption; /relink: the note with its "On-screen text" section).
- `youtube_match`: accept on (a) same length (2 s / 2%) + title overlap 0.5 or contained, or
  (b) title 0.85 + on-screen channel (else creator). A differing on-screen length or channel
  rejects. Rank: same length, on-screen channel, closest title. Missing length: read from the
  video page without download (`youtube_duration`). Nothing known: strict 0.85.
- Not-found log: title, creator, on-screen channel and length, best candidate, its channel,
  length, score, and the reason.
- Tests: the five cards, card 3 clip rejected / talk taken, shorter title + same length, wrong
  length and channel, fan channel, length read from the page, AI step end to end. 890 passed.
- Live with qwen3:8b on card-style screen text: 5 of 5 cards linked, card 3 to the 17:51 talk.

- Review fix: on rule (a) a known on-screen channel must match too (no re-uploads elsewhere).
- Chat simulator with the real local model: 24 PASS, 0 FAIL.

## Next step
- Owner: merge, restart the bot from the tray, then /relink the "Life Changing YouTube Videos" note and check the `youtube:` lines in bot.log.
