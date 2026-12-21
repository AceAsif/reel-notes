"""A link reused by name, or put on a line by the AI, must fit the name. A wrong link is worse than none."""
import processor as p


def old_note(line):
    p.NOTES_DIR.mkdir(parents=True, exist_ok=True)
    (p.NOTES_DIR / "2026-11-01_old.md").write_text(f"# Old\n\n## Resources\n- {line}\n", encoding="utf-8")


def test_link_fits_the_name():
    assert p.link_fits("Google Summer of Code", "https://summerofcode.withgoogle.com")
    assert p.link_fits("Taste Skill", "https://github.com/someone/taste-skill")
    assert p.link_fits("Lovable AI", "https://lovable.dev")              # 'AI' says nothing
    assert not p.link_fits("Google Summer of Code", "https://aitools.example.in")
    assert not p.link_fits("Google Summer of Code", "https://google.com")    # 'summer', 'code' missing
    assert not p.link_fits("Relay Example", "https://github.com/someone/hallmark")
    assert not p.link_fits("X", "https://example.com")


def test_unfit_link_from_an_older_note_is_dropped():
    old_note("Sprint Planner https://aitools.example.in")
    out = p.fill_known_links([{"name": "Sprint Planner", "link": ""}])
    assert out[0]["link"] == ""
    assert "No link found" in p.resource_line(out[0])


def test_fitting_link_from_an_older_note_is_kept():
    old_note("Sprint Planner https://sprintplanner.example.com")
    out = p.fill_known_links([{"name": "Sprint Planner", "link": ""}])
    assert out[0]["link"] == "https://sprintplanner.example.com"


def test_catalog_link_wins_over_a_wrong_older_note():
    old_note("Google Summer of Code https://aitools.example.in")
    out = p.fill_known_links([{"name": "Google Summer of Code", "link": ""}])
    assert out[0]["link"] == "https://summerofcode.withgoogle.com"


def test_the_three_new_catalog_entries_resolve():
    out = p.fill_known_links([{"name": n, "link": ""} for n in ("Manychat", "Outreachy", "Google Summer of Code")],
                             known=None)
    assert [r["link"] for r in out] == ["https://manychat.com", "https://www.outreachy.org",
                                        "https://summerofcode.withgoogle.com"]
    kept = p.clean_resources([{"name": "Outreachy", "link": ""}, {"name": "Manychat", "link": ""}])
    assert [r["link"] for r in kept] == ["https://www.outreachy.org", "https://manychat.com"]


def test_ai_link_on_the_wrong_line_is_dropped():
    out = p.drop_unfit_links([
        {"name": "Sprint Planner", "link": "https://aitools.example.in"},     # the creator's own site
        {"name": "Strix", "link": "https://strix.ai/docs"},
        {"name": "Some Talk", "link": "https://www.youtube.com/watch?v=abcdefghijk"},   # the YouTube finder checks it
    ])
    assert [r["link"] for r in out] == ["", "https://strix.ai/docs", "https://www.youtube.com/watch?v=abcdefghijk"]


def test_summarise_drops_a_caption_link_on_the_wrong_line(monkeypatch):
    monkeypatch.setattr(p, "ask_ollama_json", lambda *a, **k: {
        "title": "Programs", "category": "career", "summary": "Two programs.",
        "resources": [{"name": "Google Summer of Code", "link": "https://aitools.example.in"},
                      {"name": "Sprint Planner", "link": "https://aitools.example.in"}],
        "action_items": [{"text": "Apply to Google Summer of Code", "priority": "normal", "type": "lookup"}]})
    data = p.summarise("Apply to Google Summer of Code and try Sprint Planner.", "",
                       "All my tools: aitools.example.in")
    links = {r["name"]: r["link"] for r in data["resources"]}
    assert links["Google Summer of Code"] == "https://summerofcode.withgoogle.com"
    assert links["Sprint Planner"] == ""


def test_generic_words_do_not_count():
    assert p.link_fits("Alpaca Trading API", "https://alpaca.markets")
    assert p.link_fits("Trader Skill Repo", "https://github.com/someone/trader-skill")
    assert not p.link_fits("Trading API", "https://tradingapi.example.com")     # only generic words
    assert not p.link_fits("AI Tools", "https://aitools.example.in")
    assert not p.link_fits("Alpaca Trading API", "https://tradingapi.example.com")


def test_alpaca_comes_from_the_catalog():
    out = p.clean_resources([{"name": "Alpaca Trading API", "link": ""}])
    assert out[0]["name"] == "Alpaca"
    assert p.fill_known_links(out)[0]["link"] == "https://alpaca.markets"


def test_generic_words_added_to_a_said_name_are_not_unverified():
    said = "I use Alpaca to place trades from Python."
    out = p.mark_unverified_names([{"name": "Alpaca Trading API", "link": ""},
                                   {"name": "Zorblax Trading API", "link": ""},
                                   {"name": "Trading API", "link": ""}], said)
    assert [bool(r.get("unverified")) for r in out] == [False, True, True]
    assert p.resource_line(out[0]) == "Alpaca Trading API — No link found"
    assert p.resource_line(out[1]) == "Zorblax Trading API (unverified) — No link found"


def test_a_word_inside_a_longer_word_is_not_said():
    out = p.mark_unverified_names([{"name": "Pro Editor", "link": ""}], "the professional editor")
    assert out[0].get("unverified")


def test_github_in_a_name_does_not_block_its_link():
    assert p.link_fits("Claude Code GitHub", "https://claude.ai/code")
    assert p.link_fits("GitHub Copilot", "https://github.com/features/copilot")
    assert not p.link_fits("GitHub", "https://github.com")


SHOWN = "Get it here: github.com/someone/trader-skill"


def test_reel_shown_link_needs_one_main_word(capsys):
    out = p.drop_unfit_links([
        {"name": "Claude Trader Skill Repo", "link": "https://github.com/someone/trader-skill"},
        {"name": "Trader Skill Repo", "link": "https://github.com/someone/trader-skill"},
        {"name": "Google Summer of Code", "link": "https://aitools.example.in"},
    ], SHOWN + "\nAll my tools: aitools.example.in")
    assert [r["link"] for r in out] == ["https://github.com/someone/trader-skill"] * 2 + [""]
    logged = capsys.readouterr().out
    assert 'link dropped by fit rule: "Google Summer of Code" (aitools.example.in)' in logged
    assert "All my tools" not in logged                      # no note text in the log


def test_link_built_on_a_shown_site_needs_every_main_word():
    out = p.drop_unfit_links([{"name": "Claude Trader Skill", "link": "https://github.com/x/trader-bot"}],
                             "see github.com for more")     # only the site is in the text
    assert out[0]["link"] == ""


def test_one_word_must_start_a_part_of_the_link():
    assert not p.link_fits("Get Planner", "https://github.com/x/target", shown=True)
    assert p.link_fits("Claude Trader Skill", "https://github.com/x/trader-skill", shown=True)


def test_past_note_link_with_one_fitting_word_is_dropped():
    old_note("Claude Trader Skill Repo https://github.com/someone/trader-skill")
    out = p.fill_known_links([{"name": "Claude Trader Skill Repo", "link": ""}])
    assert out[0]["link"] == ""


def test_find_repo_takes_a_shown_repo_with_one_main_word(monkeypatch):
    monkeypatch.setattr(p, "repo_info", lambda o, r: {"link": f"https://github.com/{o}/{r}", "stars": 3})
    monkeypatch.setattr(p, "github_request", lambda *a, **k: (0, None))
    assert p.find_repo("Claude Trader Skill Repo", SHOWN)["link"] == "https://github.com/someone/trader-skill"
    assert p.find_repo("Google Summer of Code", "github.com/someone/trader-skill") is None
    # the owner does not count: 'someone' is not a word of the repo's name
    assert p.find_repo("Someone Planner", "github.com/someone/trader-skill") is None


def test_shown_link_kept_when_the_ai_writes_it_a_little_differently():
    # the reel shows the repo; the AI adds .git or a deeper path, or OCR split the name on a line break
    link = "https://github.com/Jakeschincariol/trader-skill"
    for ai_link, text in [(link, "Repo: github.com/Jakeschincariol/trader-skill"),
                          (link + ".git", "Repo: github.com/Jakeschincariol/trader-skill"),
                          (link + "/tree/main", "Repo: github.com/Jakeschincariol/trader-skill"),
                          (link, "Repo: github.com/Jakeschincariol/trader\nskill")]:
        out = p.drop_unfit_links([{"name": "Claude Trader Skill Repo", "link": ai_link}], text)
        assert out[0]["link"] == ai_link, (ai_link, text)


def test_shown_repo_does_not_vouch_for_another_repo():
    out = p.drop_unfit_links([{"name": "Claude Trader Skill Repo", "link": "https://github.com/x/trader-skill"}],
                             "Repo: github.com/Jakeschincariol/trader-skill")
    assert out[0]["link"] == ""
