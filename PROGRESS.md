# Progress - fuzzy names
Branch: feature/fuzzy-names (from main). Status: done, PR open, not merged.

## Done
- name_fixes.json: misheard names fixed in the transcript before the AI reads it (new notes and /redo).
  "cloud code" -> Claude Code, "sornet" -> Sonnet, "IQ" -> Haiku only next to Claude/Opus/Sonnet/model
  in the same sentence.
- Resource names one or two letters off a tool_catalog.json name get the catalog name. Only when exactly
  one name is that close. Names under 5 letters are never guessed (Grok vs Groq).
- /fixname wrong -> right: saved in name_fixes.local.json (gitignored), and fixed in the newest note.
- Every saved .md note gets exactly one blank line before each "## " heading, up to "## Transcript".
- Tests in tests/test_fuzzy_names.py. Chat sim scenarios for /fixname. 790 passed.

## Next step
- Owner: pull, restart, try /fixname on a real note. Claude does not open the real notes folder.
