"""/quiz: one multiple-choice question from an older note (local AI, mocked here)."""
import asyncio
import os
import types
from datetime import date, timedelta

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import bot  # noqa: E402
import processor  # noqa: E402

TODAY = date.today()


def note(days: int, points: list[str], name: str) -> None:
    folder = processor.NOTES_DIR
    folder.mkdir(exist_ok=True)
    day = TODAY - timedelta(days=days)
    body = "\n".join(f"- {p}" for p in points)
    (folder / f"{day}_1200_{name}.md").write_text(f"# Note {name}\n\n## Key points\n{body}\n",
                                                  encoding="utf-8")


def ai_answer(answer=1, options=("Two", "Three", "Five")):
    return lambda prompt, **k: {"question": "How many tasks at once?", "options": list(options),
                                "answer": answer, "why": "One task is the point."}


def test_quiz_note_is_older_and_has_two_points():
    note(1, ["New one", "Too new"], "new")
    note(10, ["Only one point"], "thin")
    note(10, ["Comment FOCUS to get my guide", "One real point"], "bait")   # bait does not count
    note(5, ["Do one task", "Turn off alerts"], "good")
    path, points = processor.quiz_note(pick=lambda paths: None)
    assert path.name.endswith("_good.md") and points == ["Do one task", "Turn off alerts"]


def test_make_quiz_keeps_the_right_answer_after_shuffle(monkeypatch):
    note(5, ["Do one task", "Turn off alerts"], "good")
    monkeypatch.setattr(processor, "ask_ollama_json", ai_answer())
    for _ in range(5):
        q = processor.make_quiz()
        assert q["options"][q["answer"]] == "Three" and sorted(q["options"]) == ["Five", "Three", "Two"]
        assert q["title"] == "Note good"


def test_bad_ai_answers_give_no_quiz(monkeypatch):
    note(5, ["Do one task", "Turn off alerts"], "good")
    for bad in (ai_answer(answer=3), ai_answer(answer=True), ai_answer(options=("A", "B")),
                ai_answer(options=("Same", "same", "Other")), lambda p, **k: {}):
        monkeypatch.setattr(processor, "ask_ollama_json", bad)
        assert processor.make_quiz() is None


class Status:
    def __init__(self, sink):
        self.sink = sink

    async def edit_text(self, text, reply_markup=None):
        self.sink.append((text, reply_markup))


def test_quiz_flow_right_and_wrong(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    note(5, ["Do one task", "Turn off alerts"], "good")
    monkeypatch.setattr(processor, "ask_ollama_json", ai_answer())
    monkeypatch.setattr(processor.random, "shuffle", lambda x: None)      # keep A/B/C order
    shown = []
    async def reply_text(text, reply_markup=None):
        return Status(shown)
    user_data = {}
    upd = types.SimpleNamespace(message=types.SimpleNamespace(reply_text=reply_text),
                                effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.quiz(upd, types.SimpleNamespace(user_data=user_data)))
    text, kb = shown[-1]
    assert text == "🧩 How many tasks at once?\n\nA. Two\nB. Three\nC. Five"
    assert [b.callback_data for b in kb.inline_keyboard[0]] == ["quiz:0", "quiz:1", "quiz:2"]

    edits = []
    async def edit_message_text(t, reply_markup=None):
        edits.append((t, reply_markup))
    async def answer(*a, **k): pass
    query = types.SimpleNamespace(data="quiz:0", answer=answer, edit_message_text=edit_message_text,
                                  message=types.SimpleNamespace(text=text, reply_text=reply_text))
    ctx = types.SimpleNamespace(user_data=user_data)
    asyncio.run(bot.quiz_button_pressed(
        types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1)), ctx))
    out, kb = edits[-1]
    assert "❌ Not quite. The answer is B.\nB. Three\nOne task is the point.\n📝 From: Note good" in out
    assert kb.inline_keyboard[0][0].callback_data == "quiz:next"
    assert user_data["last_results"][0].endswith("_good.md")


def test_record_quiz_steps_through_the_gaps():
    path = str(processor.NOTES_DIR / "2026-11-01_1200_x.md")
    day = date(2027, 1, 1)
    assert processor.record_quiz(path, True, day) == {"step": 0, "next": "2027-01-02"}     # first right: 1 day
    assert processor.record_quiz(path, True, day)["next"] == "2027-01-04"                  # 3 days
    processor.record_quiz(path, True, day)
    assert processor.record_quiz(path, True, day)["next"] == "2027-01-22"                  # 21 days
    assert processor.record_quiz(path, True, day)["next"] == "2027-01-22"                  # stays at 21
    assert processor.record_quiz(path, False, day) == {"step": 0, "next": "2027-01-02"}    # wrong: back to 1


def test_due_notes_come_first_then_new_then_recent():
    note(5, ["Do one task", "Turn off alerts"], "recent")
    note(6, ["Plan the day", "Write it down"], "fresh")
    note(7, ["Drink water", "Walk daily"], "due")
    names = {p.name.split("_")[-1]: str(p) for p in processor.NOTES_DIR.glob("*.md")}
    processor.record_quiz(names["due.md"], True, TODAY - timedelta(days=2))       # due yesterday
    processor.record_quiz(names["recent.md"], True, TODAY)                        # due tomorrow
    path, _ = processor.quiz_note(pick=lambda paths: None)
    assert path.name.endswith("_due.md")
    processor.record_quiz(names["due.md"], True, TODAY)                           # now not due
    assert processor.quiz_note(pick=lambda paths: None)[0].name.endswith("_fresh.md")
