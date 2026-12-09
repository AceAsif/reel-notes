# Progress - match YouTube videos by creator
Branch: feature/youtube-creator-match (from main, after #72). Status: in progress.

## Why
"Life Changing YouTube Videos" got 2 of 5 links. Live checks (titles only sent):
- Naval Ravikant "How to Get Rich": the right video is result 1, but its channel is "Naval".
  The old check only looked for the creator inside the channel name, so it failed.
- Steve Cutts "Happiness": the search results sometimes have no `channel` field, only
  `uploader_id` (@steve_cutts), so the channel check failed.
- "Give Me 10 Minutes ... Dangerously Confident" (no creator): it passes the strict rule live, so it
  was lost earlier (no matching resource line, or a wrong creator from the AI). bot.log is
  private, so I could not check. The new log line will show it next time.

## Done
- `youtube_match`: creator known -> search "creator title", loose channel match (case, spaces,
  official/VEVO/TV/channel ignored, one name inside the other, channel, uploader or
  uploader_id), title likeness >= 0.6 or every word of the shorter (2+ word) title inside the
  other. Several pass -> the creator's own channel, then the closest title. No creator -> strict 0.85.
- One `youtube: not found` line per missed video: title, creator, best candidate, its channel, its
  score (or "no results" / "no resource line with that title"). Never note text.
- Live: all 3 missed videos are now found. "How to Get Rich" by Steve Cutts is rejected.
- Tests: right creator + short title, wrong channel, no creator + loose title, own channel wins,
  one-word title. 882 passed.

## Next step
- Chat simulator, review, push, PR.
