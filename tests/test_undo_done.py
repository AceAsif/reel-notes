"""Undo for mistakes: ↩️ Undo under a Done reply, and /undelete for the last 10 deletes."""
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


def test_undo_and_done_numbers_work_after_a_restart(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    monkeypatch.setattr(bot, "ASK_LEARNING", False)
    note("🔗 A", "🔗 B", "🔗 C")
    sent = []
    async def reply_text(t, reply_markup=None, **k): sent.append((t, reply_markup))
    upd = types.SimpleNamespace(message=types.SimpleNamespace(reply_text=reply_text),
                                effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.todo(upd, types.SimpleNamespace(user_data={}, args=[])))   # A=1 B=2 C=3
    restarted = {}
    bot.restore_user_data(restarted)              # a fresh, empty user_data after a restart
    asyncio.run(bot.done(upd, types.SimpleNamespace(user_data=restarted, args=["1"])))
    button = sent[-1][1].inline_keyboard[0][0].callback_data
    (processor.NOTES_DIR / "2020-01-01_1200_old.md").write_text(   # the list moves (oldest first)
        "# Old\n\n- Date: 2020-01-01 12:00\n\n## Action items\n- [ ] [open] 🔗 New\n- [ ] [open] 🔗 Newer\n", encoding="utf-8")
    assert processor.open_actions()[1]["action"] != "B"   # /done 2 must still mean B
    again = {}
    bot.restore_user_data(again)                  # restart once more
    asyncio.run(bot.done(upd, types.SimpleNamespace(user_data=again, args=["2"])))
    assert sent[-1][0].startswith("✅ Done:\n• B")
    after = {}
    bot.restore_user_data(after)
    _, replies = press(button, types.SimpleNamespace(user_data=after))
    assert replies == ["↩️ Open again:\n• A"]


def test_undelete_remembers_several_and_shows_a_list(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    folder = processor.NOTES_DIR
    folder.mkdir(exist_ok=True)
    paths = []
    for i, title in enumerate(["First", "Second", "Third"]):
        path = folder / f"2026-12-0{i + 1}_1200_n{i}.md"
        path.write_text(f"# {title}\n\n## Summary\ns\n", encoding="utf-8")
        processor.delete_note(path)
        paths.append(path)
    assert [d["title"] for d in processor.deleted_notes()] == ["Third", "Second", "First"]
    sent = []
    async def reply_text(t, reply_markup=None, **k): sent.append((t, reply_markup))
    upd = types.SimpleNamespace(message=types.SimpleNamespace(reply_text=reply_text),
                                effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.undelete_cmd(upd, None))
    rows = sent[-1][1].inline_keyboard
    assert [r[0].text for r in rows] == ["↩️ Third", "↩️ Second", "↩️ First"]
    edits = []
    async def answer(*a, **k): pass
    async def edit_text(t, reply_markup=None): edits.append(t)
    query = types.SimpleNamespace(data=rows[2][0].callback_data, answer=answer, edit_message_text=edit_text)
    asyncio.run(bot.undelete_pressed(types.SimpleNamespace(
        callback_query=query, effective_user=types.SimpleNamespace(id=1)), None))
    assert edits == [f"↩️ Put back: {paths[0].name}"] and paths[0].is_file()
    assert processor.undelete_note() == paths[2] and processor.undelete_note() == paths[1]
    assert processor.undelete_note() is None


def test_undelete_still_finds_a_delete_saved_by_the_old_bot():
    folder = processor.NOTES_DIR
    (folder / "deleted").mkdir(parents=True, exist_ok=True)
    gone = folder / "deleted" / "2026-12-01_1200_old.md"
    gone.write_text("# Old\n", encoding="utf-8")
    state = processor.load_state()
    state["last_deleted"] = {"from": str(folder / "2026-12-01_1200_old.md"), "to": str(gone)}
    processor.save_state(state)
    assert processor.undelete_note() == folder / "2026-12-01_1200_old.md"
