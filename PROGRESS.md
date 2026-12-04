# Progress - /add and the Other idea button
Branch: feature/add-and-idea-button (from main). Status: done, PR open, not merged.

## Done
- CLAUDE.md and HANDOVER.md: open PRs with `gh pr create` (gh api only if a hook blocks it).
- /add task <text>: adds an [open] to-do to one note, "My to-dos" (made the first time).
- /add note <title> | <text>: saves a note in the bot's format (save_note), so INDEX.md and the
  search index are updated. Wrong format: one usage line.
- /note view: each "## Other ideas" line gets a "➕ To-do" button. It moves the line into
  "## Action items" as an [open] to-do. The empty heading is removed. Pressed again: "already on
  your to-do list".
- /start text, README and botfather-commands.txt list /add.
- /add keeps a to-do or title on one line (a line break would hide part of it).
- Tests in tests/test_add.py. 813 passed.

## Next step
- Owner: pull, restart from the tray, update the BotFather command list.
