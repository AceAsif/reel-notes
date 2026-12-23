"""↩️ Undo under a Done reply puts a mistaken Done back to open."""
import asyncio
import os
import types
from datetime import date, timedelta

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import bot  # noqa: E402
import processor  # noqa: E402


def note(*actions: str) -> None:
    folder = processor.NOTES_DIR
    folder.mkdir(exist_ok=True)
    day = date.today() - timedelta(days=1)
    body = "\n".join(f"- [ ] [open] {a}" for a in actions)
    (folder / f"{day}_1200_x.md").write_text(
        f"# Note x\n\n- Date: {day} 12:00\n\n## Action items\n{body}\n", encoding="utf-8")


def press(data, ctx):
    edits, replies = [], []
    async def answer(*a, **k): pass
    async def edit_text(t, reply_markup=None): edits.append((t, reply_markup))
    async def edit_markup(m): pass
    async def reply_text(t, reply_markup=None, **k):
        replies.append(t)
        return types.SimpleNamespace(message_id=len(replies))
    query = types.SimpleNamespace(data=data, answer=answer, edit_message_text=edit_text,
                                  edit_message_reply_markup=edit_markup,
                                  message=types.SimpleNamespace(reply_text=reply_text))
    upd = types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1))
    handler = bot.undo_done_pressed if data.startswith("undone:") else bot.nudge_button_pressed
    asyncio.run(handler(upd, ctx))
    return edits, replies


def test_undo_puts_a_done_back_to_open(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    monkeypatch.setattr(bot, "ASK_LEARNING", False)
    note("🔗 Read the docs 📅 2030-01-05", "🔗 Other one")
    path = processor.note_paths(processor.NOTES_DIR)[0]
    before = path.read_text(encoding="utf-8")
    aid = processor.action_id(processor.open_actions()[0])
    ctx = types.SimpleNamespace(user_data={})
    edits, _ = press(f"nudge:done:{aid}", ctx)
    text, markup = edits[-1]
    assert text.startswith("✅ Done: Read the docs") and len(processor.open_actions()) == 1
    button = markup.inline_keyboard[0][0]
    assert button.text == "↩️ Undo"
    _, replies = press(button.callback_data, ctx)
    assert replies == ["↩️ Open again:\n• Read the docs"]
    assert path.read_text(encoding="utf-8") == before            # exactly as it was, due date kept
    _, replies = press(button.callback_data, ctx)                  # a second tap does nothing
    assert replies[0].startswith("I can't undo that any more")
    assert len(processor.open_actions()) == 2


def test_done_command_reply_has_undo(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    monkeypatch.setattr(bot, "ASK_LEARNING", False)
    note("🔗 A", "🔗 B")
    sent = []
    async def reply_text(t, reply_markup=None, **k): sent.append((t, reply_markup))
    ctx = types.SimpleNamespace(user_data={}, args=["1", "2"])
    upd = types.SimpleNamespace(message=types.SimpleNamespace(reply_text=reply_text),
                                effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.done(upd, ctx))
    assert processor.open_actions() == []
    _, replies = press(sent[-1][1].inline_keyboard[0][0].callback_data, ctx)
    assert replies == ["↩️ Open again:\n• A\n• B"] and len(processor.open_actions()) == 2
