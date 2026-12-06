# Progress - /ask with meaning search
Branch: feature/ask-meaning-search (from main, after #63). Status: done, PR open, not merged.

## Done
- processor.answer_question now uses ranked_search (the /search code: meaning + exact words,
  SEARCH_MIN_SCORE cutoff), top 4 notes, 1500 characters each.
- Nothing passes the cutoff: "No matching notes found", the AI is not asked.
- Ollama off (the embedding failed) or the AI fails or takes over 180 s: a clear message.
- The AI returns what each note says (JSON with a schema). Thinking tags are stripped.
  Bad note numbers, odd items and empty answers are dropped; none left = "Your notes don't answer that."
- bot /ask: one group per note (title, date, what it says, its open to-dos), Open N buttons
  (the same srch:open button as /search), long replies split, buttons on the last part.
- Chat simulator: its sandbox now keeps the search index in the temp folder too (it used the
  real one when a scenario searched by meaning).
- Tests: matches found, no matches, Ollama off, AI slow, short note text, long reply split.
- README and HANDOVER /ask text updated. 828 passed. Chat simulator: 24 PASS, 0 FAIL.
- Real model on sample notes: right note found in about 5 s; a cooking question gets "No matching
  notes found" with no AI call.

## Next step
- Owner: merge, then restart the bot from the tray.
- Watch: the 0.6 cutoff is strict for long questions ("how do I make an intro video?" found no
  note on the thin sample notes). If real questions miss, lower SEARCH_MIN_SCORE in .env.
