# Progress - skip a reel that already has a note
Branch: feature/skip-duplicate-reels (from main, after #77). Status: done, PR open, not merged.

## Why
The same reel sent twice (other tracking bits, or a share link and a normal link) made two notes.

## Done
- Check 1, before download, was already there (`already_saved` + `find_note_by_source`, keys
  from `normalise_url`). `normalise_url` now also drops `www.` and `m.` in the plain-URL
  fallback (link index version 2, so old keys are rebuilt once).
- Check 2, right after download, before listen: `video_key(info)` makes `facebook:555` from
  yt-dlp's own extractor name and ID (the same form a normal link gets). It rides in the
  creator dict as `video_key`. A pasted link with a known key gets "You already have a note on
  this: <title>. /note 1 shows it. Send /redo 1 to make it again." The temp download is deleted.
- New private file `video_keys.json` (git-ignored): {video key: the note's Source key}, written
  only after a note is saved, and only when the two differ (share links). So a normal link to
  a video first saved from a share link is known before download.
- The same link pasted while it waits or runs: "Already in the queue."
- /redo and Save again call `note_from_link` without user_data, so they are never skipped.
  /add and /relink never download.
- The link index is loaded with the adopt-notes job (at start and every 5 minutes), so
  notes from Muse or Grok count too.
- Tests: `tests/test_skip_known.py` (tracking bits, share link after download, share-link
  note known by its normal link, failed job, /redo, two reels, queue). 937 passed.
- Chat simulator: links now run up to the download (blocked there). New scenario: a known
  reel with tracking bits gets "Already saved". 25 of 25 pass with the local model.
