"""YouTube links for videos a reel mentions: a fake yt-dlp search, no network."""
from datetime import datetime

import processor as p

HIT = {"id": "abc123def45", "title": "How I Learn Anything Fast", "channel": "Ali Abdaal", "duration": 754}


def fake_search(results, sent=None):
    def search(query):
        if sent is not None:
            sent.append(query)
        return [dict(r) for r in results]
    return search


def video(name="How I Learn Anything Fast", **extra):
    return {"name": name, "link": "", **extra}


def test_good_match_gets_link_channel_and_length(monkeypatch):
    sent = []
    monkeypatch.setattr(p, "youtube_search", fake_search([HIT], sent))
    res = p.find_youtube_links([video()], ["Watch How I Learn Anything Fast by Ali Abdaal"])
    assert res[0]["link"] == "https://www.youtube.com/watch?v=abc123def45"
    assert sent == ["How I Learn Anything Fast Ali Abdaal"]     # only title and creator are sent
    line = p.resource_line(res[0])
    assert line == "How I Learn Anything Fast https://www.youtube.com/watch?v=abc123def45 · Ali Abdaal · 12:34"
    assert p.add_watch_link("Watch How I Learn Anything Fast by Ali Abdaal", res) == \
        "Watch How I Learn Anything Fast by Ali Abdaal: https://www.youtube.com/watch?v=abc123def45"


def test_weak_title_or_other_channel_is_rejected(monkeypatch):
    weak = {**HIT, "title": "Learn Anything in 20 Hours"}
    monkeypatch.setattr(p, "youtube_search", fake_search([weak]))
    res = p.find_youtube_links([video()], ["Watch How I Learn Anything Fast"])
    assert res[0]["link"] == "" and "No link found" in p.resource_line(res[0])
    monkeypatch.setattr(p, "youtube_search", fake_search([{**HIT, "channel": "Copy Cat Clips"}]))
    res = p.find_youtube_links([video(creator="Ali Abdaal")], ["Watch How I Learn Anything Fast"])
    assert res[0]["link"] == ""


def test_title_with_channel_and_brackets_still_matches(monkeypatch):
    dressed = {**HIT, "title": "Ali Abdaal - How I Learn Anything Fast (Full Video) | Study Tips"}
    monkeypatch.setattr(p, "youtube_search", fake_search([dressed]))
    res = p.find_youtube_links([video(creator="Ali Abdaal")], ["Watch How I Learn Anything Fast"])
    assert res[0]["link"].endswith("abc123def45")


def test_no_results_keeps_no_link(monkeypatch):
    monkeypatch.setattr(p, "youtube_search", fake_search([]))
    res = p.find_youtube_links([video()], ["Watch How I Learn Anything Fast"])
    assert res[0]["link"] == ""


def test_timeout_is_skipped(monkeypatch):
    def slow(query):
        raise TimeoutError("read timed out")
    monkeypatch.setattr(p, "youtube_search", slow)
    res = p.find_youtube_links([video()], ["Watch How I Learn Anything Fast"])
    assert res[0]["link"] == ""


def test_only_videos_named_in_a_watch_action_are_searched(monkeypatch):
    sent = []
    monkeypatch.setattr(p, "youtube_search", fake_search([], sent))
    p.find_youtube_links([{"name": "Claude Code", "link": ""}, video(unverified=True)],
                         ["Try Claude Code", "Watch How I Learn Anything Fast"])
    assert sent == []                                     # a tool, and a title the reel never said


def test_at_most_six_searches_per_note(monkeypatch):
    sent = []
    monkeypatch.setattr(p, "youtube_search", fake_search([], sent))
    names = [f"Great Talk Number {n}" for n in range(8)]
    p.find_youtube_links([video(n) for n in names], [f"Watch {n}" for n in names])
    assert len(sent) == p.YOUTUBE_MAX_SEARCHES == 6


def test_name_fixes_run_before_the_search(monkeypatch):
    sent = []
    monkeypatch.setattr(p, "youtube_search", fake_search([], sent))
    p.find_youtube_links([video("cloud code in 10 minutes")], ["Watch cloud code in 10 minutes"])
    assert sent == ["Claude Code in 10 minutes"]


def test_new_note_links_the_video_and_its_watch_action(monkeypatch, tmp_path):
    monkeypatch.setattr(p, "NOTES_DIR", tmp_path / "drive")
    monkeypatch.setattr(p, "enrich_with_github", lambda r, c, t: r)
    monkeypatch.setattr(p, "all_tags", lambda: [])
    monkeypatch.setattr(p, "youtube_search", fake_search([HIT]))
    reply = {"title": "Learn faster", "category": "motivation", "tags": ["learning"], "summary": "S.",
             "key_points": ["P"], "claims": [],
             "resources": [{"name": "How I Learn Anything Fast", "link": "", "creator": "Ali Abdaal"}],
             "action_items": [{"text": "Watch How I Learn Anything Fast by Ali Abdaal",
                               "priority": "normal", "type": "lookup"}]}
    monkeypatch.setattr(p, "ask_ollama_json", lambda prompt, **k: dict(reply))
    said = "watch How I Learn Anything Fast by Ali Abdaal"
    data = p.summarise(said, "", "")
    text = p.save_note(data, said, "", "https://example.com/r",
                       saved_at=datetime(2026, 12, 8, 10, 0)).read_text(encoding="utf-8")
    assert "- How I Learn Anything Fast https://www.youtube.com/watch?v=abc123def45 · Ali Abdaal · 12:34" in text
    assert "Watch How I Learn Anything Fast by Ali Abdaal: https://www.youtube.com/watch?v=abc123def45" in text


NOTE = """# Learn faster

## Resources
- How I Learn Anything Fast — No link found
- Some Tool — No link found

## Action items
- [ ] Watch How I Learn Anything Fast by Ali Abdaal 📅 2026-12-20
- [x] Watch How I Learn Anything Fast again
"""


def test_relink_runs_the_youtube_finder(monkeypatch):
    p.NOTES_DIR.mkdir(parents=True)
    path = p.NOTES_DIR / "2026-12-08_learn.md"
    path.write_text(NOTE, encoding="utf-8")
    monkeypatch.setattr(p, "github_request", lambda path, params=None: (404, None))
    monkeypatch.setattr(p, "after_notes_change", lambda: None)
    sent = []
    monkeypatch.setattr(p, "youtube_search", fake_search([HIT], sent))
    assert p.relink_note(path) == ("Learn faster", 1, 0)
    text = path.read_text(encoding="utf-8")
    assert sent == ["How I Learn Anything Fast Ali Abdaal"]
    assert "- How I Learn Anything Fast https://www.youtube.com/watch?v=abc123def45 · Ali Abdaal · 12:34" in text
    assert "- [x] Watch How I Learn Anything Fast again\n" in text
    assert "- Some Tool — No link found" in text


def test_relink_leaves_todo_lines_so_reminders_still_match(monkeypatch):
    p.NOTES_DIR.mkdir(parents=True)
    path = p.NOTES_DIR / "2026-12-08_learn.md"
    path.write_text(NOTE, encoding="utf-8")
    monkeypatch.setattr(p, "github_request", lambda path, params=None: (404, None))
    monkeypatch.setattr(p, "after_notes_change", lambda: None)
    monkeypatch.setattr(p, "youtube_search", fake_search([HIT]))
    before = [a["id"] for a in p.open_actions()]
    p.relink_note(path)
    assert "- [ ] Watch How I Learn Anything Fast by Ali Abdaal 📅 2026-12-20\n" in path.read_text(encoding="utf-8")
    assert [a["id"] for a in p.open_actions()] == before


def test_youtube_video_is_not_a_tool():
    assert p.tool_type("How I Learn Anything Fast", "https://www.youtube.com/watch?v=abc123def45") == "video"
    assert "video" not in p.TOOL_TYPES_SHOWN
    assert p.tool_type("Claude Code", "https://github.com/anthropics/claude-code") == "repo"
