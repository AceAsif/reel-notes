"""Fitness reels: their own note shape (Workout, Habit to try, Check this), found even when
the AI says motivation, and the habit stays in the note (not /todo, Pick 3 or the board)."""
import os
import subprocess
import sys
from pathlib import Path

import pytest

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import board  # noqa: E402
import bot  # noqa: E402
import processor as p  # noqa: E402

CIRCUIT = ("Do 15 push-ups, then 20 squats, 20 crunches, 30 seconds of mountain climbers "
           "and a 45 second plank. Rest one minute and repeat for 3 rounds. You've got this!")


@pytest.fixture
def notes(tmp_path, monkeypatch):
    folder = tmp_path / "notes"
    folder.mkdir()
    monkeypatch.setattr(p, "NOTES_DIR", folder)
    monkeypatch.setattr(p, "enrich_with_github", lambda r, c, t: r)
    return folder


def fake_ai(monkeypatch, first_category):
    seen = []

    def ask(prompt, schema=None):
        seen.append(prompt)
        forced = 'This video IS "fitness"' in prompt
        return {"title": "Home Circuit", "category": "fitness" if forced else first_category,
                "summary": "A quick full-body circuit.", "tags": ["workout"],
                "key_points": ["a point"], "resources": [{"name": "Some App", "link": ""}],
                "claims": [{"claim": "burns fat", "why": "no source"}],
                "action_items": [{"text": "Do the circuit every day", "type": "habit"}],
                "workout": ["Push-ups: 15 reps", "Squats: 20 reps", "Plank: 45 seconds"],
                "rounds": "3 rounds", "habit": "Every morning, do 10 push-ups.",
                "check_this": "The fat-burn claim has no source.",
                "quote": "You've got this!", "lesson": "Keep going."}
    monkeypatch.setattr(p, "ask_ollama_json", ask)
    return seen


def test_looks_like_workout():
    assert p.looks_like_workout(CIRCUIT)
    assert p.looks_like_workout("lunges, lunge, burpees and sit-ups")
    assert not p.looks_like_workout("Wake up at 5, push up your goals, squat your fears.")
    assert not p.looks_like_workout("push-ups and more push-ups and pushups")   # one move only


def test_workout_typed_as_motivation_becomes_fitness(notes, monkeypatch):
    seen = fake_ai(monkeypatch, "motivation")
    data = p.summarise(CIRCUIT, "", "")
    assert len(seen) == 2 and 'This video IS "fitness"' in seen[1]       # asked once more
    assert data["category"] == "fitness" and data["tags"][0] == "fitness"
    assert data["action_items"] == [] and data["habit"] == "" and data["lesson"] == ""
    assert data["key_points"] == data["resources"] == data["claims"] == []
    text = p.save_note(data, CIRCUIT, "", "src").read_text(encoding="utf-8")
    assert ("## Workout\n- Push-ups: 15 reps\n- Squats: 20 reps\n- Plank: 45 seconds\n"
            "- Rounds: 3 rounds\n") in text
    assert "## Habit to try\nEvery morning, do 10 push-ups.\n" in text
    assert "## Check this\nThe fat-burn claim has no source." in text
    assert "- [ ]" not in text and "## Main lesson" not in text and "## Action items" not in text
    assert "#fitness" in text
    assert p.open_actions() == []                                   # not in /todo or Pick 3
    assert board.board_data()["open"] == []                          # not on the board
    reply = bot.format_reply(data, notes / "x.md")
    assert "🏋️ Workout:\n• Push-ups: 15 reps" in reply and "• Rounds: 3 rounds" in reply
    assert "🔁 Habit to try: Every morning, do 10 push-ups." in reply
    assert "💡 Lesson" not in reply


def test_real_motivation_reel_stays_motivation(notes, monkeypatch):
    seen = fake_ai(monkeypatch, "motivation")
    data = p.summarise("Discipline beats talent. Show up every day.", "", "")
    assert len(seen) == 1 and data["category"] == "motivation"
    assert data["workout"] == [] and data["try_habit"] == "" and data["habit"]


def test_fitness_type_button():
    rows = bot.type_buttons("motivation").inline_keyboard
    assert "ntype:fitness" in [b.callback_data for b in rows[0]]
    assert "ntype:fitness" not in [b.callback_data for b in bot.type_buttons("fitness").inline_keyboard[0]]


def test_retag_script_dry_run_lists_and_changes_nothing(notes, monkeypatch):
    note = lambda kind, body: (f"# T {kind}\n\n- Date: 2026-11-02 08:00\n- Type: {kind}\n- Tags: #{kind}\n\n"
                               f"## Summary\ns\n\n## Transcript\n{body}\n\n## On-screen text\n```text\n(none)\n```\n")
    (notes / "2026-11-02_0800_a.md").write_text(note("motivation", CIRCUIT), encoding="utf-8")
    (notes / "2026-11-03_0800_b.md").write_text(note("motivation", "Believe in yourself."), encoding="utf-8")
    (notes / "2026-11-04_0800_c.md").write_text(note("tech", CIRCUIT), encoding="utf-8")
    before = {f.name: f.read_text(encoding="utf-8") for f in notes.iterdir()}
    script = Path(__file__).resolve().parent.parent / "tools" / "retag_fitness.py"
    out = subprocess.run([sys.executable, str(script)], capture_output=True, text=True, encoding="utf-8",
                         env={**os.environ, "NOTES_DIR": str(notes)}, check=True).stdout
    assert "T motivation (2026-11-02)" in out and "1 candidate" in out
    assert {f.name: f.read_text(encoding="utf-8") for f in notes.iterdir()} == before
