# Progress - catalog links win
Branch: fix/catalog-links (from main). Status: done, PR open, not merged.

## Done
- tool_catalog.json: Awesome Design and Web Design Guidelines. Image2Code left out: no proof it is part of taste-skill.
- processor.py: catalog names match like links do (tool_key), so "Awesome Design Skill" gets the
  catalog link. The catalog link beats a link from an older note or GitHub search.
- /relink N now also swaps a wrong link for the catalog link, and drops "- — No link found" lines.
- Root cause of "- — No link found": /relink turned the blank line at the end of Resources into it.
  A blank line now stays blank.
- Tests in tests/test_better_links.py. 778 passed.

## Next step
- Owner: pull, restart, then /relink N on "5 Claude Code Plugins for Better UI" to put the catalog
  link in that note. Claude does not open the real notes folder.
