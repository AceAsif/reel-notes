"""/review: old notes with open actions, one at a time, Keep or Drop."""
import asyncio
import os
import types
from datetime import date, timedelta

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import bot  # noqa: E402
import processor  # noqa: E402

TODAY = date.today()


def note(days: int, *actions: str, name: str = "x") -> str:
    folder = processor.NOTES_DIR
    folder.mkdir(exist_ok=True)
    day = TODAY - timedelta(days=days)
    body = "\n".join(f"- [ ] {a}" for a in actions)
    path = folder / f"{day}_1200_{name}.md"
    path.write_text(f"# Note {name}\n\n- Date: {day} 12:00\n\n## Summary\nAbout {name}.\n\n"
                    f"## Action items\n{body}\n", encoding="utf-8")
    return path.name


def test_queue_is_oldest_first_5_per_round_and_skips_reviewed():
    names = [note(100 - i, f"Do {i}", name=f"n{i}") for i in range(7)]
    note(200, name="empty")                                 # oldest, but no open action
    assert processor.review_queue() == names[:5]
    processor.mark_reviewed(names[0])
    assert processor.review_queue() == names[1:6]
    assert names[0] in processor.review_queue(TODAY + timedelta(days=30))   # comes back later


class Message:
    def __init__(self):
        self.replies = []

    async def reply_text(self, text, reply_markup=None):
        self.replies.append((text, reply_markup))


def press(data, ctx, msg):
    async def edit(*a, **k): pass
    async def answer(*a, **k): pass
    query = types.SimpleNamespace(data=data, answer=answer, message=msg,
                                  edit_message_reply_markup=edit)
    upd = types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.review_button_pressed(upd, ctx))


def test_review_keep_drop_and_round_end(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    a = note(60, "🔥 Old one", name="a")
    b = note(50, "First", "Second", name="b")
    msg = Message()
    ctx = types.SimpleNamespace(user_data={})
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.review(upd, ctx))
    text, kb = msg.replies[-1]
    assert text.startswith("🗂 Review 1/2: Note a") and "60 days ago" in text and "About a." in text
    assert "• Old one" in text and "🔥" not in text
    assert [b_.callback_data for b_ in kb.inline_keyboard[0]] == ["review:keep:0", "review:drop:0",
                                                                  "review:stop:0"]
    press("review:keep:0", ctx, msg)
    assert msg.replies[-2][0] == "✅ Kept: Note a"
    assert msg.replies[-1][0].startswith("🗂 Review 2/2: Note b")
    assert msg.replies[-1][1].inline_keyboard[0][1].text == "🗑 Drop 2"
    press("review:drop:1", ctx, msg)
    assert msg.replies[-2][0].startswith("🗑 Dropped 2 action(s) from: Note b")
    assert msg.replies[-1][0].startswith("🏁 Round done")
    assert [x["action"] for x in processor.open_actions()] == ["Old one"]     # kept one stays
    assert processor.undo_cleanup() == 2                                     # drop can be undone
    assert processor.load_state()["reviewed"].keys() == {a}                 # b is not hidden any more
    assert processor.review_queue() == [b]                                    # it comes back in /review
    press("review:keep:5", ctx, msg)
    assert msg.replies[-1][0] == "This review is old. Send /review again."


def test_card_of_a_note_without_a_date_name():
    processor.NOTES_DIR.mkdir(exist_ok=True)
    (processor.NOTES_DIR / "my own note.md").write_text("# Mine\n\n## Action items\n- [ ] Do it\n",
                                                        encoding="utf-8")
    text, _ = bot.review_card(processor.review_item("my own note.md"), 0, 1)
    assert text.startswith("🗂 Review 1/1: Mine\n\nOpen actions:")


def test_review_nothing_to_do(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    msg = Message()
    processor.NOTES_DIR.mkdir(exist_ok=True)
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.review(upd, types.SimpleNamespace(user_data={})))
    assert msg.replies[-1][0].startswith("🎉 Nothing to review")
