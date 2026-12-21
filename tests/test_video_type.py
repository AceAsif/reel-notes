"""Video type: tech, motivation, communication, funny or other (fake AI answers, no network)."""
import sys
from datetime import date, datetime
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import bot  # noqa: E402
import processor as p  # noqa: E402

FUNNY_TRANSCRIPT = "Why did the cat sit on the laptop?\nTo keep an eye on the mouse.\nI'll see myself out."


@pytest.fixture
def folder(tmp_path, monkeypatch):
    f = tmp_path / "drive"
    f.mkdir()
    monkeypatch.setattr(p, "NOTES_DIR", f)
    monkeypatch.setattr(p, "PENDING_DIR", tmp_path / "pending")
    monkeypatch.setattr(p, "CLEANUP_UNDO_FILE", tmp_path / "cleanup_undo.json")
    monkeypatch.setattr(p, "LINK_INDEX_FILE", tmp_path / "link_index.json")
    monkeypatch.setattr(p, "enrich_with_github", lambda r, c, t: r)
    monkeypatch.setattr(p, "all_tags", lambda: [])
    return f


def answer(kind, **extra):
    return {"title": f"A {kind} reel", "category": kind, "tags": ["ideas"],
            "summary": "Line one.\nLine two.", "key_points": ["Point one"], "resources": [],
            "action_items": [{"text": "Try the main idea", "priority": "high", "type": "habit"},
                             {"text": "Say it to a friend", "priority": "normal", "type": "habit"},
                             {"text": "Write it down", "priority": "low", "type": "habit"}],
            "claims": [{"claim": "Works 100%", "why": "No source"}], **extra}


def make_note(monkeypatch, reply, transcript="spoken words"):
    monkeypatch.setattr(p, "ask_ollama_json", lambda prompt, **k: dict(reply))
    data = p.summarise(transcript, "screen words", "")
    path = p.save_note(data, transcript, "screen words", "https://example.com/r",
                       saved_at=datetime(2026, 12, 7, 10, 0))
    return data, path, path.read_text(encoding="utf-8")


def headings(text):
    return [ln for ln in text.splitlines() if ln.startswith("## ")]


def blank_before_headings(text):
    lines = text.splitlines()
    return all(lines[i - 1] == "" for i, ln in enumerate(lines) if ln.startswith("## "))


@pytest.mark.parametrize("kind", ["tech", "motivation", "other"])
def test_tech_motivation_and_other_keep_the_usual_note(folder, monkeypatch, kind):
    data, path, text = make_note(monkeypatch, answer(kind))
    assert f"- Type: {kind}\n" in text and "- Category:" not in text
    assert f"#{kind}" in text.splitlines()[4]                       # the type is a tag
    assert headings(text)[:1] == ["## Summary"]
    assert "## Key points" in text and "## Resources" in text and "## Action items" in text
    assert len(data["action_items"]) == 1                          # one main action, as before
    assert blank_before_headings(text)
    assert p.open_actions()[0]["action"] == "Try the main idea"


def test_communication_note_has_phrases_techniques_and_one_practice_item(folder, monkeypatch):
    reply = answer("communication", phrases=["Tell me more about that.", "What made you pick it?"])
    data, path, text = make_note(monkeypatch, reply)
    assert "- Type: communication" in text and "#communication" in text
    assert headings(text)[:5] == ["## Summary", "## Phrases to use", "## Techniques",
                                  "## Claims to check", "## Action items"]
    assert "- Tell me more about that." in text and "- Point one" in text
    assert "## Key points" not in text and "## Resources" not in text
    todo = [a["action"] for a in p.open_actions()]
    assert len(todo) == 1 and todo[0].startswith("Practice")       # the 2nd is an other idea
    assert data["other_ideas"][0] == "Say it to a friend"
    assert blank_before_headings(text)
    assert p.plan_parts(path)["key_points"] == ["Point one"]       # /plan still reads it
    reply_text = bot.format_reply(data, path)
    assert "[Type: communication]" in reply_text and "Phrases to use" in reply_text


def test_funny_note_keeps_the_transcript_and_has_no_actions(folder, monkeypatch):
    data, path, text = make_note(monkeypatch, answer("funny"), FUNNY_TRANSCRIPT)
    assert "- Type: funny" in text and "#funny" in text
    assert data["action_items"] == [] and data["summary"] == "Line one. Line two."
    assert headings(text)[:2] == ["## Summary", "## Transcript"]
    assert "## Action items" not in text and "## Claims to check" not in text
    assert "## Transcript\n" + FUNNY_TRANSCRIPT + "\n" in text     # full text, line by line
    assert p.open_actions() == []
    assert blank_before_headings(text)
    assert "[Type: funny]" in bot.format_reply(data, path)


@pytest.mark.parametrize("bad", ["comedy", "", None, "programming", ["tech"]])
def test_unknown_type_falls_back_to_other(folder, monkeypatch, bad):
    data, _, text = make_note(monkeypatch, answer("tech", category=bad))
    assert data["category"] == "other" and "- Type: other" in text


def test_old_category_notes_still_read_the_same(folder):
    old = folder / "2026-11-01_1000_old.md"
    old.write_text("# Old\n\n- Date: 2026-11-01 10:00\n- Category: motivation\n- Tags: #x\n"
                   "- Source: -\n\n## Summary\nS\n\n## Key points\n- K\n\n## Action items\n"
                   "- [ ] [open] Walk every morning\n", encoding="utf-8")
    new = folder / "2026-11-02_1000_new.md"
    new.write_text("# New\n\n- Date: 2026-11-02 10:00\n- Type: communication\n- Tags: #x\n"
                   "- Source: -\n\n## Summary\nS\n", encoding="utf-8")
    assert p.backfill_text(old, old.read_text(encoding="utf-8")) == old.read_text(encoding="utf-8")
    assert p.backfill_text(new, new.read_text(encoding="utf-8")) == new.read_text(encoding="utf-8")
    assert p.tidy_outside_note(new.read_text(encoding="utf-8"), new) == new.read_text(encoding="utf-8")
    assert p.open_actions()[0]["kind"] == "habit"                  # guessed from the old Category
    assert "| Old | motivation |" in p.index_text() and "| New | communication |" in p.index_text()
    assert p.plan_parts(old)["category"] == "motivation"
    assert p.plan_parts(new)["category"] == "communication"
    cats = p.stats_between(date(2026, 11, 1), date(2026, 11, 2))["categories"]
    assert cats == {"motivation": 1, "communication": 1}


def test_transcript_keeps_one_line_per_speech_segment(monkeypatch, tmp_path):
    segs = [SimpleNamespace(text=" Why did the cat sit on the laptop? "),
            SimpleNamespace(text=" To keep an eye on the mouse. ")]
    model = SimpleNamespace(transcribe=lambda *a, **k: (segs, SimpleNamespace(language="en")))
    monkeypatch.setattr(p, "has_audio", lambda v: True)
    monkeypatch.setattr(p, "get_whisper", lambda: model)
    assert p.transcribe(tmp_path / "v.mp4") == (
        "Why did the cat sit on the laptop?\nTo keep an eye on the mouse.", "en")


def test_name_fix_hint_works_across_a_pause_line():
    fixes = [{"wrong": "IQ", "right": "Haiku", "near": ["claude"]}]
    assert p.fix_names("the new Claude model is called\nIQ 4.5", fixes) == \
        "the new Claude model is called\nHaiku 4.5"
    assert p.fix_names("[Slide 1] Claude\n\n[Slide 2] IQ test", fixes).endswith("IQ test")
