# Progress - links for well-known tools, fewer useless "(unverified)" labels
Branch: fix/generic-words-links (from main, after #79). Status: done, PR open, not merged.

## Why
"Alpaca Trading API (unverified) — No link found" had no link and a label that did not help.

## Cause (code read only)
`mark_unverified_names` marks a name "(unverified)" when the whole name is not in the speech,
screen text or caption. "Alpaca Trading API" is "Alpaca" plus generic words, so it was marked,
and a marked name gets no GitHub lookup. Alpaca was not in the catalog, and `link_fits` needed
"trading" and "api" in the link, so even a shown alpaca.markets link was dropped.

## Done
- `main_words(name)`: the name without generic words (api, trading, tool, app, skill, repo,
  guide, setup, ai, the, for, cli, mcp, plugin...), numbers and 1-2 letter bits.
- `link_fits` uses it. A name of only generic words never fits.
- "(unverified)" is kept. It means "this name is not in the reel at all, so it may be invented",
  not "heard but not seen". /tools and /relink read it too (no GitHub search, not listed).
  It is no longer added when the reel says all the name's main words. No Resources line is removed.
- Catalog: Alpaca (+ aliases Alpaca Trading API, Alpaca API, Alpaca Markets), Lovable, Replit,
  Canva, Midjourney, Stripe, TradingView, CapCut, Suno, Descript, Webflow, Airtable, Postman,
  Netlify. Left out on purpose because the name means other things too: Bolt, Gamma, Runway, Make.
- Review fixes: main words are matched as whole words ("pro" is not in "professional"); "github" and "extension" count as generic.
- Tests: 5 more in `tests/test_link_fits.py`. 949 passed.
