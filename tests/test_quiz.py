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
    assert "🏅 Score: 0/1 · 🔥 0 right in a row (best 0)" in out


def test_quiz_score_and_streak():
    for right in (True, True, False, True):
        score = processor.record_quiz(right)
    assert score == {"right": 3, "asked": 4, "streak": 1, "best": 2}
