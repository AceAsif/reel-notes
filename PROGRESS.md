# Progress - better links for tools
Branch: feature/better-links (from main). Status: done, PR open, not merged.

## Done
- Step 1: processor.py. `tool_key` makes one key per tool (no case, spaces, hyphens, or suffixes like
  CLI/Skill/Plugin/MCP/GitHub). `fill_known_links` gives a resource with no link the link from
  tool_catalog.json or from past notes (via /tools data) before any GitHub lookup.
- Step 2: tool_catalog.json: n8n, VS Code, Docker, Supabase, Puppeteer and more. Playwright, Claude
  Code, Remotion, Ollama and Cursor were there already; "Playwright CLI" missed only the suffix.
- Step 3: `find_repo` search sends only the tool name without its suffix. Clear match: same name and
  300+ stars, or an official org (microsoft, anthropics...). Weak match (name contains the tool, 2000+
  stars): linked but "(unverified)". "plugin", "MCP" and "CLI" now count as code talk.
- Step 4: `drop_linkless_repeats`: an empty line, or a same-link line, for a tool already linked is dropped.
- Step 5: `/relink N` (bot.py `relink_cmd`, processor `relink_note`): fills "No link found" lines,
  write_text_atomic, then INDEX.md and the search index. /start, README, botfather-commands.txt.
- Step 6: chat_sim sample note "UI plugins roundup" + two /relink scenarios. Simulator: 21 of 21 pass.
- Step 7: review fixes: a note with broken text no longer stops new notes; /relink on a gone note replies.
- Tests: tests/test_better_links.py. 774 passed.
- Sandbox (no network): of the 5 example tools, Playwright CLI gets a link from the catalog. The other
  4 need a real GitHub search or a past note with their link: not checked here.

## Next step
- Owner: merge, pull, restart. Try /notes then /relink N on the "5 Claude Code Plugins" note.

# Progress - search floor fix
Branch: fix/search-floor (from main). Status: done, PR open, not merged.

- Root cause: the floor let any note with one shared exact word through ("recipe", "bread"), so
  /search banana bread recipe still listed notes whose raw meaning score was below SEARCH_MIN_SCORE.
- Fix: keep a note only if its raw cosine meaning score >= SEARCH_MIN_SCORE or its title matches.
  Exact words still help the order. Chat search uses the same ranked_search. Default now 0.6
  (real notes: unrelated up to 0.553, real matches from 0.619). .env.example and README updated.
- The settings file is loaded in bot.py before processor is imported, so the floor comes from it.
- Tests: raw 0.50-0.55 with shared words gives "No notes found" (/search and chat); 0.70 is listed;
  default 0.6. 760 passed. Simulator: all pass. Real folder count 206 before and after.
- Decision: a note that only shares a word but scores low on meaning is no longer shown.

# Progress - search cutoff and chat search
Branch: feature/search-cutoff-chat
Last updated: 2026-11-30

## Done
- Step 1: SEARCH_MIN_SCORE (default 0.5, in .env.example). A result needs an exact word, a title match,
  or a raw meaning score >= the floor. Below: "No notes found for <query>." Off when Ollama is down.
- Step 2: tools/search_scores.py prints numbers only (meaning, exact) for 3 should-match and 3
  should-not queries; --sample runs on sample notes in the sandbox.
- Step 3: chat "find the video about X", "which note talked about X", "do I have a note on X" go to the
  same search (FIND_NOTE_RE, no AI call). Tests: 756. Simulator 19/19.

## Decisions
- Default 0.5 from sample notes: unrelated queries up to 0.48, real matches from 0.53.
- The real "/search video" scenario presses Open 1: with the floor, 8 sample notes give < 6 results.

## Next step
- The user runs tools/search_scores.py on real notes and sends the numbers; then set the default.

# Progress - /search by meaning
Branch: feature/search-command
Last updated: 2026-11-30

## Done
- Step 1: processor.ranked_search(query, limit) -> (results, meaning_used): meaning 0.7 + exact 0.3;
  an exact or near-exact title (difflib ratio >= 0.85, case and punctuation ignored) gets +1 + ratio, so
  it is always first. match_reason(): best matching key point or summary line.
- Step 2: /search shows top 5 (title, date, reason), Open N buttons, More for 6-10. last_results keeps all
  10, so /note N and /delete N match. Ollama off: one line "Ollama is off, so this is an exact-word search."
- Step 3: tests/test_search_command.py (fake embedder): title rank, reason, Open/More, /note numbers,
  Ollama off, 200 notes < 3 s. Simulator: /search strix (Open 1), /search video (More). README line.
- Tests: 743. Simulator 16/16. Real embedder on 200 sandbox notes: about 2.15 s per /search.

## Decisions
- /start and the BotFather list keep "/search strix": the command text did not change.

# Progress - search index follows every note change
Branch: feature/search-index-sync (from fix/redo-filename: both change after_notes_change)
Last updated: 2026-11-30

## Done
- Step 1: every place that rebuilt INDEX.md/DONE.md now calls after_notes_change(): save, pending sync,
  tick/skip, learning, undo, backfill (redo, delete, undelete already did). It runs the incremental
  sync_search_index(): new or changed notes are embedded; a tick only updates the file stamp.
- Step 2: tests/test_search_index_sync.py (fake embedder): save, tick/skip/undo (0 embeds), redo,
  delete/undelete, Ollama off. Tests: 737. Simulator 14/14. Real folder count unchanged (198).

- Step 3: review fix. /done, /skip, chat tick, /cleanup and /undocleanup run in a thread, so a slow
  embed never freezes the bot.

## Decisions
- If Ollama is off, the save still works; the next change or search catches the index up.

# Progress - /redo replaces the note in place
Branch: fix/redo-filename
Last updated: 2026-11-30

## Done
- Step 1: checked /redo (normal and fast). Same file name, no _2 or .redo copy, INDEX.md and DONE.md right.
  Bug: the search index kept the old title until the next search. replace_note now calls
  after_notes_change() (INDEX.md, DONE.md, search index).
- Step 2: tests/test_redo_in_place.py (both flows, fake embedder). conftest now also redirects
  SEARCH_INDEX_FILE; a test checks every *_FILE path is in the temp folder.
- Step 3: chat_sim press() message has edit_text; scenario "/redo fast strix". Tests: 732. Simulator 14/14.

## Decisions
- A normal /redo writes today's date in the Date line (the file name keeps the old date). Not changed.

# Progress - simulator leak and two /delete fixes
Branch: fix/sim-leak
Last updated: 2026-11-29

## Done
- Step 1: leak. tools/chat_sim.py write_sample_notes(folder) ignored `folder` and saved through
  processor.save_note into processor.NOTES_DIR. Called outside sandbox() (a one-off dry-run command on
  29 Nov), that was the real folder: 8 sample notes 2026-01-01_0900..0907. It now sets NOTES_DIR = folder.
- Guard: processor.PROTECTED_NOTES_DIR + guard_write() in write_text_atomic, sync_pending, delete/undelete.
  conftest protects the configured notes folder for every test and points NOTES_DIR at tmp; sandbox() too.
- Step 2: /note N and /delete N with no list use the newest notes (same order as /notes).
- Step 3: Yes, delete replies "🗑️ Deleted: <title>. /undelete brings it back." Gone text only if gone.
- Tests: 729. Simulator: 13 of 13. Real folder file count 194 before and after the run.

## Problems / questions for the user
- The 8 sample notes are still in the real folder. The user deletes them (Claude may not open it).

# Progress - fixes after the notes-index backfill
Branch: fix/after-backfill
Last updated: 2026-11-29

## Done
- Step 1: count check. The parsers give the same open count before and after the backfill (tested).
  Found one change: '- [ ]  Two' (two spaces) became ' Two', a new id. set_status now strips it.
- Step 2: hide_status() removes [open]/[done]/[skipped] from /note, short note, full note and chat context.
- Step 3: /delete N (Yes / Cancel) moves the note to deleted/; /undelete puts the last one back.
  INDEX.md, DONE.md and the search index are rebuilt. deleted/ is never scanned (note_paths is top-level).
- Step 4: screenshots with nothing to learn ask "Save it as a note?" (Save / Discard). Videos unchanged.
- Step 5: graphify-out/ in .gitignore; /start, README, BotFather list. Tests: 721. Simulator: 13 of 13.
- Step 6: review fixes. Status pattern takes one or more spaces (already-backfilled lines read
  right again); a failed screenshot Save replies "Could not save, please send it again." Tests: 723.

## Problems / questions for the user
- The 182 -> 191 jump is not explained by the parsers. See the status report: please run the check.

# Progress - notes folder for an outside AI reader
Branch: feature/notes-index
Last updated: 2026-11-29

## Done
- Step 1: header order in new notes: title, Date, Category, Tags, Source (then Creator, Language, Slides).
- Step 2: every to-do shows [open], [done] or [skipped] after the checkbox. set_status() on tick, skip,
  /cleanup; strip_status() in every parser. Undo puts the exact old line back.
- Step 3: INDEX.md and DONE.md rebuilt after save, /redo, tick, skip, learning, undo and pending sync.
  WEEKLY.md written by the weekly review. All three via write_text_atomic, pending folder if needed.
- Step 4: note_paths() leaves out INDEX.md, DONE.md, WEEKLY.md everywhere notes are listed.
- Step 5: tools/backfill_notes.py (dry run by default, --apply writes). Tests: 715.

## Next step
- The user runs the dry run on real notes, then --apply.

## Decisions
- No delete command exists, so "delete" is covered by /redo (it removes the extra file).
- The backfill is a script, not a bot command, so it can show a dry run.
- /done now also lists notes waiting in the pending folder (DONE.md uses the same list).

# Progress - completion phrases and the /done list
Branch: feature/done-list
Last updated: 2026-11-29

## Done
- Step 1: chat. "I have downloaded X", "I've set up X", "I installed X" (COMPLETION_RE) run the whole-message
  matcher with no AI call. A clear match with score >= 6 asks "Tick this action?" (Yes / Not this one).
  No match: normal chat. Nothing is ticked without Yes.
- Step 2: /done with no number lists ticked actions, newest first, 10 per page with Next. /done week: last
  7 days. Each line: date, action, note title, learning. Skipped actions are left out.
- Step 3: /start, README, botfather-commands.txt. Tests: 707. Simulator: 12 of 12 (2 new scenarios).

# Progress - chat ticks match the whole message
Branch: fix/chat-tick-matching
Last updated: 2026-11-29

## Done
- Step 1: root cause. Chat passed only the AI keyword ("Claude") to match_actions, and created/create did
  not match. Now the whole message is scored too, with light stemming; ties go to the newer note.
- Step 2: clear_winner: one match, or best score >= 1.5x the next, shows only that action (Yes / Not this
  one). Otherwise the top 5. The Yes confirm is unchanged.
- Step 3: regression test and a simulator scenario for this exact case. Tests: 699. Simulator: 10 of 10.

# Progress - safe writes for notes and state files
Branch: fix/safe-writes
Last updated: 2026-11-28

## Done
- Step 1: processor.py. New `write_text_atomic(path, text)`: temp file in the same folder, then
  os.replace. `write_json_atomic` calls it. Every in-place note write uses it (12 places: tick, skip,
  priority, learning, save_note, cleanup undo, replace_note, carry_over).
- Step 2: processor.py. New `load_json_backed_up`: when reminders, bot state or sent jobs can't be
  read, it logs a WARNING and moves the file to `<name>.broken-<time>` (moved, so reads do not pile up copies) before going on with empty.
  `*.broken-*` added to .gitignore.
- Step 3: tests: a failed swap leaves the old note intact; a broken reminders file is backed up.
  Tests: 698 passed.

## Next step
- Owner: merge. If a `.broken-` file ever shows up, open it to get the old reminders back.

## Decisions
- Temp files are `<name>.tmp` next to the target, so os.replace stays on one drive.

# Progress - search by meaning, PR 1: the index
Branch: feature/search-index
Last updated: 2026-11-28

## Done
- Step 1: processor.py. New `write_json_atomic` (temp file + os.replace). The link index uses it too.
- Step 2: processor.py. `search_index.json` holds `{model, notes: {file: {hash, vector}}}`. `sync_search_index`
  embeds only new or changed notes (title, summary, key points, resources; no transcript), drops deleted
  ones, and rebuilds when `EMBED_MODEL` (default nomic-embed-text) changes or the file is broken.
  `embed` adds "search_document: " / "search_query: ".
- Step 3: processor.py. `meaning_search`: 0.7 x cosine + 0.3 x exact-word score (scaled to 0-1 by the top
  score). If Ollama is down it falls back to exact words.
- Step 4: the index file added to .gitignore, the hook lists and CLAUDE.md. Embeds in batches of 32, saved after each.
- Step 5: audit fix. Reminders, bot state, sent jobs and cleanup undo now save through write_json_atomic,
  so a power cut cannot leave half a file (which loaded as empty and wiped reminders).
- Step 6: smoke test on real Ollama: 175 notes in 15 s, 2.5 MB. Small words (STOPWORDS) no longer count in
  the exact-word score; "how to stay motivated" now finds the habit notes.
- Step 7: meaning scores min-max scaled before mixing; "free" and "ai" skipped in exact words; a note
  is re-read only when mtime or size changes (title kept in the index); keep_alive 30m. Real eval
  (3 local queries, not in git): top-3 hits 2/3 -> 3/3, search 4.7 s -> 2.5 s. Tests: 696 passed.

## Next step
- PR 2: call sync after save, /redo and cleanup. PR 3: /search command. PR 4: chat.
- Owner: run `ollama pull nomic-embed-text`.

## Decisions
- No bot code yet, so the chat simulator was not run.
- Only notes in the top notes folder are indexed (same as search_notes).

# Progress - /redo keeps one file, and links inside a repo join the repo line
Branch: fix/redo-and-repo-links
Last updated: 2026-11-28

## Done
- Step 1: the problem. /redo moved the old note into an `old/` folder inside the notes folder and saved
  the new note under a new name, so a notes app showed two copies.
- Step 2: processor.py. New `replace_note(old, old_text, new)`: the new text goes into the old file (same
  name, same place), done and skipped to-dos and learnings are carried over, the just-saved file is
  removed, and on any error the old text is put back. Used by /redo fast (`redo_from_saved`) and by the
  full /redo button (bot.py). `archive_note` and `OLD_DIR_NAME` are gone. The link index sees the
  file list change and rebuilds, so the video points at the same file. Full /redo now also keeps done
  and skipped actions (before, it did not). Existing `old/` folders are not touched.
- Step 3: processor.py. New `fold_repo_links`: a link inside a GitHub repo (blob/, tree/...) joins that
  repo's resource line as "· also: <link>". The repo's own link leads. /tools still reads the line.
- Step 4: tests for replace_note (keeps file and history, rolls back), the bot /redo button, fast /redo
  (same file, no second copy, link index), repo links. Tests: 677 passed.

## Next step
- Owner: merge, pull, restart. Try /redo on a note and check there is still one file.

## Decisions
- The file name stays the same even when the AI gives a new title (the title inside changes).
# Progress - chat task matching finds words anywhere in the note
Branch: fix/chat-task-matching
Last updated: 2026-11-28

## Done
- Step 1: the problem. "I have completed the Hallmark task" found nothing: `match_actions` only looked at the
  action text and the note title, and "Hallmark" was only in a resource link (github.com/Nutlope/hallmark).
- Step 2: processor.py. `match_actions` now looks at the action text and title (3 points a word), the file
  name without its date (2), and the summary, tags and resource names and links (1). Small typos still
  match. Filler words are ignored (the, task, one, I, have, completed, finished, done, skip...).
  Any match counts; the best come first, up to 5.
- Step 3: new `closest_actions`: when nothing matches, the 5 open actions most like the words.
- Step 4: bot.py. One match: "Tick this off?" with Yes / Not this one / Cancel (as before). Several
  matches (one note or many): one button per action (up to 5) and Cancel. No match: "Is it one of these?"
  with the 5 closest actions and Cancel. Pressing an action button only shows the Yes / Cancel question
  for it; a task changes only after "Yes".
- Step 5: tools/chat_sim.py sample notes: Hallmark only in Resources, "orbit" only in the file name,
  "Remotion" in two notes. Scenarios can press several buttons ("A >> B"). New scenarios for each.
- Step 6: tests (resources, file name, summary, tags, ranking, filler words, pick list, one note with two
  actions, 5 closest + Cancel). Tests: 666 passed. Simulator (local qwen3:8b): 9 of 9 pass.

- Step 7: merged main (PR #39, no more empty Action items). Only PROGRESS.md had a conflict; both
  logs are kept (main's is in git history).

## Next step
- Owner: merge, pull, restart. Say "I have completed the Hallmark task".

## Decisions
- An action button asks Yes / Cancel before it ticks, so one wrong tap changes nothing.
