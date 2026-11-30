"""Misheard names: transcript fixes (name_fixes.json), fuzzy catalog names, /fixname, heading spacing."""
import asyncio
import json
import types

import processor as p

TRANSCRIPT = ("Open cloud code and pick a model. Claude IQ is fast, sornet is smarter. "
              "My IQ score has nothing to do with it.")


def test_shipped_fixes_fix_the_three_mishearings():
    out = p.fix_names(TRANSCRIPT)
    assert "Open Claude Code" in out
    assert "Claude Haiku is fast, Sonnet is smarter" in out
    assert "My IQ score has nothing to do with it" in out       # no 'Claude'/'model' near it


def test_iq_in_an_unrelated_sentence_stays():
    for text in ("Take an IQ test today.", "High IQ people read a lot of books every single day."):
        assert p.fix_names(text) == text


def test_fix_matches_case_hyphens_and_joined_words_but_not_inside_words():
    assert p.fix_names("CLOUD-CODE and CloudCode") == "Claude Code and Claude Code"
    assert p.fix_names("soundcloud code review") == "soundcloud code review"
    assert p.fix_names("IQs and Claude") == "IQs and Claude"       # whole words only


def test_fixname_pair_is_saved_locally_and_newer_wins():
    p.add_name_fix("open claw", "OpenClaw")
    p.add_name_fix("Open Claw", "OpenClaw 2")
    saved = json.loads(p.NAME_FIXES_LOCAL_FILE.read_text(encoding="utf-8"))["fixes"]
    assert saved == [{"wrong": "Open Claw", "right": "OpenClaw 2"}]
    assert p.fix_names("try open claw now") == "try OpenClaw 2 now"


def test_punctuation_only_fix_is_ignored():
    p.NAME_FIXES_LOCAL_FILE.write_text('{"fixes": [{"wrong": "-", "right": "X"}]}', encoding="utf-8")
    assert p.fix_names("a b") == "a b"


def test_bad_fix_files_are_ignored():
    p.NAME_FIXES_LOCAL_FILE.write_text("not json", encoding="utf-8")
    assert p.fix_names("cloud code") == "Claude Code"              # shipped list still works


def test_fuzzy_name_takes_the_catalog_name_on_a_clear_match():
    out = p.fuzzy_catalog_names([{"name": "Sornet 5", "link": ""}, {"name": "Claude Kode", "link": ""},
                                 {"name": "Playwrigt", "link": ""}])
    assert [r["name"] for r in out] == ["Sonnet 5", "Claude Code", "Playwright"]


def test_fuzzy_name_leaves_unknown_short_and_unclear_names():
    cat = {"entries": {"Alpha Tool": {}, "Alphb Tool": {}, "Grok": {}}, "aliases": {}, "stoplist": []}
    names = ["Totally New App", "Grok", "Groq", "Alpha Toal", "Alpha Tool"]
    out = p.fuzzy_catalog_names([{"name": n} for n in names], cat)
    assert [r["name"] for r in out] == names                    # 'Alpha Toal' is 1 off two names


def test_new_note_gets_fixed_names(monkeypatch):
    seen = {}

    def fake_ai(prompt, schema=None, **k):
        seen.setdefault("prompt", prompt)
        return {"title": "T", "summary": "s", "category": "AI", "key_points": [], "action_items": [],
                "tags": [], "resources": [{"name": "Sornet 5", "link": ""}]}
    monkeypatch.setattr(p, "ask_ollama_json", fake_ai)
    monkeypatch.setattr(p, "enrich_with_github", lambda res, *a: res)
    data = p.summarise("Use cloud code with Sornet 5 today", "")
    assert "Sornet 5" in seen["prompt"]          # summarise itself does not fix; the callers do
    assert data["resources"][0]["name"] == "Sonnet 5"


def test_fixname_fixes_the_newest_note_and_keeps_headings_spaced(monkeypatch):
    import bot
    from test_bot import FakeMessage
    p.NOTES_DIR.mkdir(parents=True)
    old = p.NOTES_DIR / "2026-11-01_0900_old.md"
    new = p.NOTES_DIR / "2026-11-02_0900_new.md"
    old.write_text("# Old\n\nopen claw\n", encoding="utf-8")
    new.write_text("# Open Claw tips\n\n## Summary\nUse open claw.\n## Action items\n- [ ] Try it\n",
                   encoding="utf-8")
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    monkeypatch.setattr(p, "after_notes_change", lambda: None)
    msg = FakeMessage("/fixname open claw -> OpenClaw")
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.fixname_cmd(upd, types.SimpleNamespace(args="open claw -> OpenClaw".split())))
    assert msg.replies[-1] == 'OK: "open claw" -> "OpenClaw" in new notes. Fixed 2 in your newest note.'
    assert new.read_text(encoding="utf-8") == (
        "# OpenClaw tips\n\n## Summary\nUse OpenClaw.\n\n## Action items\n- [ ] Try it\n")
    assert old.read_text(encoding="utf-8") == "# Old\n\nopen claw\n"          # only the newest
    asyncio.run(bot.fixname_cmd(upd, types.SimpleNamespace(args=["nothing"])))
    assert msg.replies[-1].startswith("Send /fixname wrong -> right")


def test_tidy_headings_one_blank_line_but_not_in_the_saved_text():
    text = "# T\n## A\nx\n\n\n## B\n## Transcript\nhi\n## said, not a heading\n```\n## ocr\n```"
    assert p.tidy_headings(text) == (
        "# T\n\n## A\nx\n\n## B\n\n## Transcript\nhi\n## said, not a heading\n```\n## ocr\n```")


def test_relink_keeps_a_blank_line_before_action_items(monkeypatch):
    monkeypatch.setattr(p, "after_notes_change", lambda: None)
    monkeypatch.setattr(p, "find_repo", lambda *a: None)
    p.NOTES_DIR.mkdir(parents=True)
    note = p.NOTES_DIR / "2026-11-03_0900_n.md"
    note.write_text("# N\n\n## Resources\n- Playwright — No link found\n- — No link found\n## Action items\n"
                    "- [ ] Do it\n", encoding="utf-8")
    p.relink_note(note)
    text = note.read_text(encoding="utf-8")
    assert "\n\n## Action items\n" in text and "\n\n\n" not in text
