# Progress - /relink replaces a wrong YouTube link that looked verified
Branch: fix/relink-replace-wrong-youtube (from main, after #75). Status: done, PR open, not merged.

## Why
An old note linked "Learning how to learn" to a 2:39 promo clip, shown as "Barbara Oakley · 2:39".
/relink treated a line with a channel and a length as verified and skipped it. The right video is
the TEDx Talks upload (17:51), which fits the full card title at 1.00.

## Done
- `relink_note`: every YouTube line in Resources is a row again and is searched with
  `recheck=True`. Returns (title, added, replaced, dropped).
- `find_youtube_links(recheck=True)`: a verified line is replaced only via `_clearly_better`: the
  new video is verified, its title score is 0.95+, and it beats the old video's own title (read by
  `youtube_title`, video ID only) by 0.2. Unreadable old title: keep. Same video: unchanged.
- One log line per replaced link: `youtube: replaced <old> -> <new>, title score a -> b`.
- `youtube_video_info` is the one page lookup; `youtube_duration` and `youtube_title` use it.
- /relink reply: "Added N link(s), replaced M wrong link(s)".
- Tests: promo vs TEDx talk (replaced), correct link with a short AI title (kept), two videos by
  the same creator with the same score (kept), unreadable old title (kept). 924 passed.
