"""Link finding for tools: reuse known links, clear GitHub matches only, no repeated empty lines, /relink."""
import processor as p


def repo(name, owner, stars):
    return {"name": name, "owner": {"login": owner}, "stargazers_count": stars,
            "html_url": f"https://github.com/{owner}/{name}", "description": "", "pushed_at": "2026-11-01"}


def search_only(items, sent=None):
    def fake(path, params=None):
        if sent is not None:
            sent.append((path, params))
        if path == "/search/repositories":
            return 200, {"items": items}
        return 404, None
    return fake


def test_tool_key_ignores_case_spaces_and_suffixes():
    assert p.tool_key("Playwright CLI") == p.tool_key("playwright") == "playwright"
    assert p.tool_key("Taste Skill") == "taste"
    assert p.tool_key("Claude-Code GitHub") == p.tool_key("claude code") == "claudecode"
    assert p.tool_key("Serena MCP Server") == "serena"
    assert p.tool_key("MCP") == "mcp"                       # nothing left: keep the name


def test_catalog_link_found_for_suffixed_name():
    out = p.fill_known_links([{"name": "Playwright CLI", "link": ""}, {"name": "n8n", "link": ""}])
    assert out[0]["link"] == "https://playwright.dev"
    assert out[1]["link"] == "https://n8n.io"


def test_link_from_an_older_note_is_reused(monkeypatch):
    p.NOTES_DIR.mkdir(parents=True)
    (p.NOTES_DIR / "2026-11-01_old.md").write_text(
        "# Old\n\n## Resources\n- Taste Skill https://github.com/someone/taste-skill\n", encoding="utf-8")
    out = p.fill_known_links([{"name": "taste", "link": ""}])
    assert out[0]["link"] == "https://github.com/someone/taste-skill"


def test_existing_link_is_never_replaced():
    out = p.fill_known_links([{"name": "Playwright", "link": "https://example.com/pw"}], known={})
    assert out[0]["link"] == "https://example.com/pw"


def test_github_search_sends_only_the_tool_name(monkeypatch):
    sent = []
    monkeypatch.setattr(p, "github_request", search_only([repo("image2code", "someone", 900)], sent))
    info = p.find_repo("Image2Code Plugin", "secret note text about my plans")
    assert info["link"] == "https://github.com/someone/image2code" and not info.get("unverified")
    assert sent == [("/search/repositories", {"q": "Image2Code in:name", "sort": "stars", "per_page": 10})]


def test_official_org_matches_with_few_stars(monkeypatch):
    monkeypatch.setattr(p, "github_request", search_only([repo("playwright-cli", "microsoft", 50)]))
    assert p.find_repo("Playwright CLI", "")["link"] == "https://github.com/microsoft/playwright-cli"


def test_small_unknown_repo_is_not_linked(monkeypatch):
    monkeypatch.setattr(p, "github_request", search_only([repo("taste", "random", 12)]))
    assert p.find_repo("Taste Skill", "") is None


def test_weak_match_is_marked_unverified(monkeypatch):
    monkeypatch.setattr(p, "github_request", search_only([repo("awesome-design-md", "someone", 5000)]))
    info = p.find_repo("Awesome Design", "")
    assert info["link"].endswith("/awesome-design-md") and info["unverified"]
    line = p.resource_line({"name": "Awesome Design", **info})
    assert "Awesome Design (unverified) https://github.com/someone/awesome-design-md" in line


def test_empty_line_for_a_linked_tool_is_dropped():
    res = [{"name": "Claude Code", "link": "https://github.com/anthropics/claude-code"},
           {"name": "Claude Code GitHub", "link": "", "unverified": True},
           {"name": "claude-code", "link": ""},
           {"name": "Other Tool", "link": ""}]
    assert [r["name"] for r in p.drop_linkless_repeats(res)] == ["Claude Code", "Other Tool"]


NOTE = """# 5 Claude Code Plugins for Better UI

## Summary
Plugins.

## Resources
- Claude Code https://github.com/anthropics/claude-code
- Claude Code GitHub (unverified) — No link found
- Taste Skill — No link found
- Playwright CLI — No link found
- Image2Code — No link found
- Mystery Thing (unverified) — No link found

## Action items
- [ ] Try one plugin

## Transcript
Five plugins.
"""


def test_relink_fills_links_and_drops_repeats(monkeypatch):
    p.NOTES_DIR.mkdir(parents=True)
    path = p.NOTES_DIR / "2026-11-30_plugins.md"
    path.write_text(NOTE, encoding="utf-8")
    monkeypatch.setattr(p, "after_notes_change", lambda: calls.append(1))
    calls, sent = [], []
    monkeypatch.setattr(p, "github_request", search_only([repo("image2code", "someone", 900)], sent))
    title, added, replaced, dropped = p.relink_note(path)
    text = path.read_text(encoding="utf-8")
    assert (title, added + replaced, dropped) == ("5 Claude Code Plugins for Better UI", 2, 1)
    assert "- Playwright CLI https://playwright.dev" in text
    assert "- Image2Code https://github.com/someone/image2code" in text   # not in the catalog: GitHub search
    assert "Claude Code GitHub" not in text
    assert "- Taste Skill — No link found" in text            # its own line, no clear match: left as it was
    assert "- Mystery Thing (unverified) — No link found" in text   # unverified: no GitHub search
    assert "- [ ] Try one plugin" in text and "Five plugins." in text
    assert calls == [1]                                         # INDEX.md and search index rebuilt
    assert all("Mystery" not in str(params) for _, params in sent)


def test_relink_with_nothing_new_writes_nothing(monkeypatch):
    p.NOTES_DIR.mkdir(parents=True)
    path = p.NOTES_DIR / "2026-11-30_x.md"
    path.write_text("# X\n\n## Resources\n- Taste Skill — No link found\n", encoding="utf-8")
    monkeypatch.setattr(p, "github_request", search_only([]))
    monkeypatch.setattr(p, "after_notes_change", lambda: (_ for _ in ()).throw(AssertionError))
    assert p.relink_note(path) == ("X", 0, 0, 0)


def test_same_tool_with_the_same_link_is_one_line():
    link = "https://github.com/anthropics/claude-code"
    res = [{"name": "Claude Code", "link": link}, {"name": "Claude Code GitHub", "link": link + "/"}]
    assert [r["name"] for r in p.drop_linkless_repeats(res)] == ["Claude Code"]


def test_relink_command_replies_with_counts(tmp_path, monkeypatch):
    import asyncio
    import types
    import bot
    from test_bot import FakeMessage
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    note = tmp_path / "2026-11-10_0900_a.md"
    note.write_text("# My Tip\n", encoding="utf-8")
    monkeypatch.setattr(bot.processor, "relink_note", lambda path: ("My Tip", 2, 1, 1))
    msg = FakeMessage("/relink 1")
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.relink_cmd(upd, types.SimpleNamespace(args=["1"], user_data={"last_results": [str(note)]})))
    assert msg.replies[-1] == "📝 My Tip\nAdded 2 link(s), replaced 1 wrong link(s), removed 1 repeated line(s). /note 1 shows it."
    asyncio.run(bot.relink_cmd(upd, types.SimpleNamespace(args=["5"], user_data={"last_results": [str(note)]})))
    assert "No note with that number" in msg.replies[-1]


def test_broken_old_note_does_not_stop_a_new_note():
    p.NOTES_DIR.mkdir(parents=True)
    (p.NOTES_DIR / "2026-11-01_bad.md").write_bytes(b"# Bad \xff\xfe\n")
    assert p.fill_known_links([{"name": "Taste", "link": ""}])[0]["link"] == ""


def test_catalog_has_the_new_design_tools():
    out = p.fill_known_links([{"name": "Awesome Design", "link": ""}, {"name": "Web Design Guidelines", "link": ""},
                              {"name": "Image2Code", "link": ""}])
    assert [r["link"] for r in out] == ["https://github.com/VoltAgent/awesome-design-md",
                                        "https://github.com/vercel-labs/agent-skills",
                                        ""]                    # Image2Code: no confirmed link, so none


def test_catalog_beats_an_older_note_and_github(monkeypatch):
    p.NOTES_DIR.mkdir(parents=True)
    (p.NOTES_DIR / "2026-11-01_old.md").write_text(
        "# Old\n\n## Resources\n- Web Design Guidelines https://github.com/someone/old-guide\n", encoding="utf-8")
    monkeypatch.setattr(p, "github_request", search_only([repo("awesome-design", "someone", 5000)]))
    out = p.clean_resources([{"name": "Web Design Guidelines", "link": "https://github.com/someone/old-guide"},
                             {"name": "Awesome Design Skill", "link": ""}])
    assert [r["link"] for r in out] == ["https://github.com/vercel-labs/agent-skills",
                                        "https://github.com/VoltAgent/awesome-design-md"]
    assert p.fill_known_links([{"name": "Web Design Guidelines", "link": ""}])[0]["link"] == \
        "https://github.com/vercel-labs/agent-skills"


def test_line_with_no_tool_name_is_dropped():
    res = [{"name": "", "link": ""}, {"name": "  ", "link": ""}, {"name": "Other Tool", "link": ""}]
    assert [r["name"] for r in p.drop_linkless_repeats(res)] == ["Other Tool"]
    assert "Other Tool" in p.resource_line(res[2])


def test_relink_puts_the_catalog_link_and_drops_nameless_lines(monkeypatch):
    p.NOTES_DIR.mkdir(parents=True)
    path = p.NOTES_DIR / "2026-11-30_ui.md"
    path.write_text("# 5 Claude Code Plugins for Better UI\n\n## Resources\n"
                    "- Awesome Design https://github.com/someone/wrong-repo  ⭐ 12\n"
                    "- — No link found\n"
                    "- Claude Code https://github.com/anthropics/claude-code\n\n## Action items\n- [ ] Try it\n",
                    encoding="utf-8")
    monkeypatch.setattr(p, "github_request", search_only([]))
    monkeypatch.setattr(p, "after_notes_change", lambda: None)
    assert p.relink_note(path) [::3] == ("5 Claude Code Plugins for Better UI", 1)
    text = path.read_text(encoding="utf-8")
    assert "- Awesome Design https://github.com/VoltAgent/awesome-design-md  ⭐ 12" in text
    assert "— No link found" not in text and "wrong-repo" not in text
    assert "- Claude Code https://github.com/anthropics/claude-code\n\n## Action items" in text   # blank line kept
    assert "- [ ] Try it" in text

