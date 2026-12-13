"""'You already saved this topic': one line under a new note when older notes share 2+ tags."""
import bot
import processor as p
import pytest


@pytest.fixture
def notes(tmp_path, monkeypatch):
    folder = tmp_path / "notes"
    folder.mkdir()
    monkeypatch.setattr(p, "NOTES_DIR", folder)
    monkeypatch.setattr(p, "enrich_with_github", lambda r, c, t: r)
    return folder


def save(tags, n):
    data = {"title": f"Note {n}", "category": "tech", "summary": "s", "key_points": ["k"],
            "resources": [], "tags": tags, "claims": [], "other_ideas": [], "quote": "", "lesson": "",
            "habit": "", "action_items": p.clean_actions([f"Do thing {n}"])}
    return data, p.save_note(data, "transcript", "screen", f"https://x/{n}")


def test_two_shared_tags_count_and_one_does_not(notes):
    save(["claude", "coding", "ai"], 1)
    save(["claude", "coding"], 2)
    save(["claude", "cooking"], 3)                 # only one tag shared
    data, path = save(["coding", "claude"], 4)
    assert p.same_topic(path, data["tags"]) == (2, "coding")
    text = bot.format_reply(data, path)
    assert "📚 You already saved this topic: 2 older notes share its tags." in text
    assert "/tag coding" in text


def test_no_line_for_a_new_topic_or_one_tag(notes):
    save(["claude", "coding"], 1)
    data, path = save(["garden", "plants"], 2)
    assert "already saved this topic" not in bot.format_reply(data, path)
    data, path = save(["claude"], 3)
    assert p.same_topic(path, data["tags"]) == (0, "")


def test_no_notes_folder_is_fine(tmp_path, monkeypatch):
    monkeypatch.setattr(p, "NOTES_DIR", tmp_path / "missing")
    assert p.same_topic(tmp_path / "n.md", ["a", "b"]) == (0, "")
