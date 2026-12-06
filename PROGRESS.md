# Progress - /ask with meaning search
Branch: feature/ask-meaning-search (from main, after #63). Status: in progress.

## Done
- processor.answer_question now uses ranked_search (the /search code: meaning + exact words,
  SEARCH_MIN_SCORE cutoff), top 4 notes, 1500 characters each.
- Nothing passes the cutoff: "No matching notes found", the AI is not asked.
- Ollama off (the embedding failed) or the AI fails or takes over 180 s: a clear message.
- The AI returns what each note says (JSON with a schema). Thinking tags are stripped.
  Bad note numbers and empty answers are dropped; no answer left = "Your notes don't answer that."
- bot /ask: one group per note (title, date, what it says, its open to-dos), Open N buttons
  (the same srch:open button as /search), long replies split, buttons on the last part.
- Tests: matches found, no matches, Ollama off, AI slow, short note text, long reply split.
- README and HANDOVER /ask text updated. 828 passed.

## Next step
- Chat simulator, a real-model /ask check on sample notes, ponytail review, push, PR.
