"""On-screen text the speaker never talks about goes to one "Examples shown" line."""
import sys
import types
from pathlib import Path

sys.modules.setdefault("pytesseract", types.SimpleNamespace(pytesseract=types.SimpleNamespace()))
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=None))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import processor as p  # noqa: E402

TRANSCRIPT = "Use Claude Code with plan mode. Always review the plan before you accept it."


def _note(monkeypatch, tmp_path, answer):
    monkeypatch.setattr(p, "NOTES_DIR", tmp_path)
    monkeypatch.setattr(p, "enrich_with_github", lambda r, c, t: r)
    monkeypatch.setattr(p, "ask_ollama_json", lambda *a, **k: dict(answer))
    data = p.summarise(TRANSCRIPT, "Write a haiku about cats\nPlan a trip to Rome", "")
    return data, p.save_note(data, TRANSCRIPT, "", "https://x.com/a").read_text(encoding="utf-8")


def test_unspoken_screen_items_go_to_one_line(monkeypatch, tmp_path):
    data, text = _note(monkeypatch, tmp_path, {
        "title": "Plan mode", "category": "tech", "summary": "s",
        "key_points": ["Review the plan before you accept it", "Write a haiku about cats",
                       "Keep your API key in the settings file",   # shares only 'api': kept
                       "Example prompts include: Write a haiku about cats, Plan a trip to Rome"],
        "examples_shown": ["Write a haiku about cats", "Plan a trip to Rome", "API",
                           "Review the plan before you accept"],   # spoken: not an example
        "resources": [], "action_items": [{"text": "Try plan mode", "priority": "high",
                                           "type": "lookup"}], "claims": []})
    assert data["examples_shown"] == ["Write a haiku about cats", "Plan a trip to Rome", "API"]
    kept = ["Review the plan before you accept it", "Keep your API key in the settings file"]
    assert data["key_points"] == kept
    assert "## Examples shown\nWrite a haiku about cats; Plan a trip to Rome; API\n" in text
    assert p.note_sections(tmp_path / next(f.name for f in tmp_path.glob("*.md")))[
        "Key points"] == [f"- {k}" for k in kept]


def test_no_examples_no_section(monkeypatch, tmp_path):
    _, text = _note(monkeypatch, tmp_path, {
        "title": "Plan mode", "category": "tech", "summary": "s", "key_points": ["k"],
        "resources": [], "action_items": [], "claims": []})
    assert "Examples shown" not in text
