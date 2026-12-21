"""One habit at a time, checked each evening for 7 days."""
import asyncio
import os
import types
from datetime import date, timedelta

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import bot  # noqa: E402
import processor  # noqa: E402

TODAY = date.today()


def note(*actions: str) -> None:
    folder = processor.NOTES_DIR
    folder.mkdir(exist_ok=True)
    body = "\n".join(f"- [ ] {a}" for a in actions)
    (folder / f"{TODAY}_1200_h.md").write_text(f"# H\n\n## Action items\n{body}\n", encoding="utf-8")


def aid(text: str) -> str:
    return next(processor.action_id(a) for a in processor.open_actions() if a["action"] == text)


class Msg:
    def __init__(self):
        self.replies, self.edits = [], []

    async def reply_text(self, text, reply_markup=None):
        self.replies.append((text, reply_markup))


def press(data: str, msg: Msg) -> None:
    async def answer(*a, **k): pass
    async def edit(text, reply_markup=None):
        msg.edits.append((text, reply_markup))
    query = types.SimpleNamespace(data=data, answer=answer, message=msg, edit_message_text=edit)
    asyncio.run(bot.habit_button_pressed(
        types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1)), None))


def callbacks(kb) -> list[str]:
    return [b.callback_data for row in kb.inline_keyboard for b in row]


def test_picker_offers_only_habits_and_one_is_active(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    note("🧠 Walk every morning", "🧠 Read 10 pages each night", "🔗 Look up uv")
    text, kb = bot.habit_picker()
    assert "Pick ONE habit" in text and len(kb.inline_keyboard) == 2
    msg = Msg()
    press(f"habit:pick:{aid('Walk every morning')}", msg)
    assert msg.edits[-1][0].startswith("🧠 Your habit, day 1/7: Walk every morning")
    press(f"habit:pick:{aid('Read 10 pages each night')}", msg)        # replaces it: one at a time
    assert processor.active_habit()["action"]["action"] == "Read 10 pages each night"


def test_seven_days_then_habit_now(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    note("🧠 Walk every morning")
    processor.start_habit(aid("Walk every morning"), TODAY - timedelta(days=6))   # today is day 7
    for d in range(6):
        processor.log_habit(d % 2 == 0, TODAY - timedelta(days=6 - d))
    msg = Msg()
    press("habit:yes", msg)
    assert msg.edits[-1][0].endswith("Day 7/7, done 4 of 7 days.")
    text, kb = msg.replies[-1]
    assert text.startswith("🏁 7 days of: Walk every morning") and "did it 4 of 7" in text
    assert callbacks(kb) == ["habit:done", "habit:again", "habit:drop"]
    press("habit:done", msg)
    assert msg.edits[-1][0] == "🎉 Walk every morning is a habit now. Ticked as done."
    assert processor.open_actions() == [] and processor.active_habit() is None


def test_evening_check_asks_once_a_day_and_drop_can_be_undone(monkeypatch):
    note("🧠 Walk every morning")
    sent = []
    async def send_message(chat_id, text, reply_markup=None):
        sent.append((text, reply_markup))
    ctx = types.SimpleNamespace(job=types.SimpleNamespace(chat_id=1),
                                bot=types.SimpleNamespace(send_message=send_message))
    asyncio.run(bot.habit_check(ctx))
    assert sent == []                                                  # no habit picked: no message
    processor.start_habit(aid("Walk every morning"))
    asyncio.run(bot.habit_check(ctx))
    assert callbacks(sent[-1][1])[:2] == ["habit:yes", "habit:no"]
    processor.log_habit(False)
    asyncio.run(bot.habit_check(ctx))
    assert len(sent) == 1                                              # answered today: no repeat
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    msg = Msg()
    press("habit:drop", msg)
    assert msg.edits[-1][0].startswith("🗑 Dropped: Walk every morning")
    assert processor.undo_cleanup() == 1


def test_habit_job_is_scheduled_and_can_be_turned_off(monkeypatch):
    assert bot.job_rules()["habit"] == {"every": "day", "at": (20, 0)}
    monkeypatch.setattr(bot, "HABIT_TIME", "off")
    assert "habit" not in bot.job_rules()
