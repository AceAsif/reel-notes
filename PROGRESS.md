# Progress - no wrong link on a Resources line
Branch: fix/safe-link-reuse (from main, after #78). Status: done, PR open, not merged.

## Why
A new note had "Google Summer of Code https://aitools.shikharjaiswal.in", an unrelated site.
"Outreachy" had "No link found".

## Where the link came from (code read only)
Not the catalog (no entry) and not GitHub (it only gives github.com repos). Either the AI put
a URL from the reel's caption or screen on that line (`drop_invented_links` only checks that the
domain appeared somewhere in the reel), or `fill_known_links` copied it by name from a past note.

## Done
- `link_fits(name, link)`: the name's main words (tool_key, or every word of 3+ letters except
  filler like "of", "AI", "app") must be in the link's domain or path.
- `known_links`: a past note's link is reused only when it fits. Catalog links are always used.
- `drop_unfit_links` runs in `summarise` right after `drop_invented_links`: an AI link that does
  not fit its line is dropped. YouTube links are left to the YouTube finder. A catalog name gets
  its catalog link back in `clean_resources`.
- GitHub lookup (`find_repo`) already needs the repo name to match; not changed.
- Catalog: Manychat, Outreachy, Google Summer of Code (type "tool", so they show on notes).
- Tests: `tests/test_link_fits.py` (7). 944 passed.

## Not changed
- /tools still lists the links it finds in old notes. It only shows them; it adds none to a note.
- Old notes are not changed. /relink fills empty lines with the new rule, but it does not remove
  a wrong link that is already on a line.
