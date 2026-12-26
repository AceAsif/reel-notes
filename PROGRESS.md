# Progress - Finance and world news reel notes
Branch: feature/finance-news-notes
Last updated: 2026-12-26 19:30

## Done
- Step 1: Two new note types the local AI can pick: `finance` and `world-news` (prompt, schema, `NOTE_CATEGORIES`, `NEWS_KINDS`).
- Step 2: Note shapes. Finance: Summary (= main claim), Named (stocks/ETFs/numbers), Check this. World news: Summary (= what happened), Countries, Watch next. No key points, resources, claims or tool lookups for these.
- Step 3: Actions only when real. `ensure_action` adds no default to-do for finance/news; the Action items section is left out when empty, so the note is not in /todo or Pick 3.
- Step 4: Type-fix buttons under each new note (Tech / Finance / World news, minus the current type). A tap re-makes the note from its saved text with the forced type (`redo_from_saved(path, category)`), same file, type tag swapped.
- Step 5: /weekly gets a roundup of the week's finance claims and world news (`news_roundup`).
- Step 6: Tests in `tests/test_finance_news.py`; one old test updated. README updated.
- Step 7: Real qwen3:8b check (VOO, crypto, trade-deal, Ollama samples): all four typed right. Prompt examples made generic (the model copied them), new fields required and placed next to summary (Named was empty before).
- Step 8: Chat simulator 25/25 PASS. Ponytail review: Named and Countries added to search weights and AI search sections.

## In progress
- Nothing.

## Next step
- Owner: test in Telegram (steps in the PR), merge, pull main in the local folder, then restart the bot from the tray.

## Decisions
- "Short reels only": no new length check. The bot already refuses videos over `MAX_MINUTES` (10). The type choice runs for every reel, as tech did.
- The note keeps the `## Summary` heading (it holds the main claim / what happened). Search, /topic, embeddings and the weekly roundup all read Summary, so the note contract does not change. New headings: Named, Check this, Countries, Watch next.
- Tags: the type is the first tag, so `#finance` and `#world-news` show in the board's topic filter.
- The type button finds the note from the "Saved: <file>" line of the message, so it still works after a bot restart. No extra state file.
- A plain /redo fast keeps your tags exactly; only a type change swaps the old type tag for the new one.
- Roundup: up to 5 lines per type, 150 characters each, last 7 days.

## Problems / questions for the user
- None.
