"""The long to-do list: quick win, old actions, ignored nudges (Keep or drop), weekly focus."""
import asyncio
import os
import types
from datetime import date, timedelta

import pytest

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import bot  # noqa: E402
import processor  # noqa: E402

TODAY = date.today()


def note(days_old: int, *actions: str, name: str = "x") -> None:
    """A note saved `days_old` days ago with these action lines (after '- [ ] [open] ')."""
    folder = processor.NOTES_DIR
    folder.mkdir(exist_ok=True)
    day = TODAY - timedelta(days=days_old)
    body = "\n".join(f"- [ ] [open] {a}" for a in actions)
    (folder / f"{day}_1200_{name}.md").write_text(
        f"# Note {name}\n\n- Date: {day} 12:00\n\n## Action items\n{body}\n", encoding="utf-8")


def ids_of(texts):
    return [processor.action_id(a) for a in processor.open_actions() if a["action"] in texts]


# ---- quick win ----------------------------------------------------------------

def test_quick_win_is_short_and_ai_first():
    note(1, "🔗 Look up uv", "🤖 Ask Claude to list my repos",
         "🧠 Practise typing every day", "🤖 " + "Write a very long plan " * 5,
         "🤖 Ask Claude for a name 📅 2026-01-01")
    win = processor.quick_win()
    assert win["action"] == "Ask Claude to list my repos"            # AI, short, no due date
    assert processor.quick_win(exclude=processor.action_id(win))["action"] == "Look up uv"


def test_quick_win_none_when_only_habits():
    note(1, "🧠 Practise typing every day")
    assert processor.quick_win() is None


# ---- old actions (30 days) ------------------------------------------------------

def test_old_actions_are_30_days_never_reminded_no_due_date():
    note(31, "🔗 Old one", "🔗 Old with date 📅 2030-01-01", "🔗 Old reminded", name="a")
    note(45, "🔗 Oldest", name="b")
    note(29, "🔗 Not old yet", name="c")
    reminded = next(a for a in processor.open_actions() if a["action"] == "Old reminded")
    processor.add_reminder(reminded, processor.datetime(2030, 1, 1, 9, 0))
    processor.remove_reminder(processor.action_id(reminded))         # it fired: still "reminded"
    assert [a["action"] for a in processor.old_actions(5)] == ["Oldest", "Old one"]
    assert [a["action"] for a in processor.old_actions(1)] == ["Oldest"]


def test_brief_shows_quick_win_and_up_to_3_old_with_skip_buttons():
    note(40, *[f"🔗 Old {i}" for i in range(5)], name="a")
    note(1, "🤖 Ask Claude for a list", name="b")
    text, kb = bot.brief_extra(exclude="")
    assert "⚡ Quick win" in text and "Ask Claude for a list" in text
    assert text.count("(40 days)") == 3
    data = [row[0].callback_data for row in kb.inline_keyboard]
    assert data[0].startswith("nudge:prompt:") and len(data) == 4
    assert all(d.startswith("oldskip:") for d in data[1:])
    assert len(processor.open_actions()) == 6                        # nothing skipped by showing


# ---- ignored nudges: Keep or drop ---------------------------------------------------

class FakeBot:
    def __init__(self, fail=False):
        self.sent, self.fail = [], fail

    async def send_message(self, chat_id, text, reply_markup=None):
        if self.fail:
            raise bot.NetworkError("offline")
        self.sent.append((text, reply_markup))


def test_third_ignored_nudge_asks_keep_or_drop():
    note(1, "🔗 Look up uv")
    fake = FakeBot()
    for _ in range(2):
        asyncio.run(bot.send_nudge(fake, 1, "hi"))
    assert len(fake.sent) == 2                                       # no question yet
    asyncio.run(bot.send_nudge(fake, 1, "hi"))
    text, kb = fake.sent[-1]
    assert "Keep it or drop it?" in text and "shown you this 3 times" in text
    assert [b.text for b in kb.inline_keyboard[0]] == ["👍 Keep", "🗑 Drop"]


def test_keep_or_drop_is_asked_once_and_keep_counts_from_zero():
    note(1, "🔗 Look up uv")
    fake = FakeBot()
    asks = lambda: sum("Keep it or drop it?" in t for t, _ in fake.sent)
    for _ in range(5):
        asyncio.run(bot.send_nudge(fake, 1, "hi"))
    assert asks() == 1                                    # 4th and 5th nudge: no second question
    processor.keep_nudge(processor.action_id(processor.open_actions()[0]))
    for _ in range(3):
        asyncio.run(bot.send_nudge(fake, 1, "hi"))
    assert asks() == 2                                    # after Keep: asked again 3 nudges later


def test_a_nudge_that_was_not_sent_is_not_counted():
    note(1, "🔗 Look up uv")
    with pytest.raises(bot.NetworkError):
        asyncio.run(bot.send_nudge(FakeBot(fail=True), 1, "hi"))
    assert processor.load_state().get("nudge_shown", {}) == {}


def test_reminded_action_is_not_counted():
    note(1, "🔗 Look up uv")
    action = processor.open_actions()[0]
    processor.add_reminder(action, processor.datetime(2030, 1, 1, 9, 0))
    assert processor.count_nudge(processor.action_id(action)) == 0


def press(data, monkeypatch, buttons=None):
    """Press an inline button; returns (edited texts, replies, new keyboards)."""
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    edits, replies, boards = [], [], []
    async def answer(*a, **k): pass
    async def edit(t, **k): edits.append(t)
    async def edit_kb(kb=None, **k): boards.append(kb)
    async def reply(t, **k): replies.append(t)
    query = types.SimpleNamespace(
        data=data, answer=answer, edit_message_text=edit, edit_message_reply_markup=edit_kb,
        message=types.SimpleNamespace(reply_text=reply, reply_markup=buttons))
    upd = types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.list_button_pressed(upd, types.SimpleNamespace(user_data={})))
    return edits, replies, boards


def test_keep_resets_the_count(monkeypatch):
    note(1, "🔗 Look up uv")
    aid = ids_of(["Look up uv"])[0]
    for _ in range(3):
        processor.count_nudge(aid)
    edits, _, _ = press(f"keep:{aid}", monkeypatch)
    assert edits == ["👍 Kept. I'll count from zero again."]
    assert processor.count_nudge(aid) == 1
    assert len(processor.open_actions()) == 1


def test_drop_skips_and_undo_puts_it_back(monkeypatch):
    note(1, "🔗 Look up uv", "🔗 Keep me")
    aid = ids_of(["Look up uv"])[0]
    _, replies, boards = press(f"drop:{aid}", monkeypatch)
    assert replies[0].startswith("⏭ Skipped: Look up uv") and "/undocleanup" in replies[0]
    assert boards[0].inline_keyboard == () or boards[0].inline_keyboard == []
    assert [a["action"] for a in processor.open_actions()] == ["Keep me"]
    assert processor.undo_cleanup() == 1
    assert len(processor.open_actions()) == 2


def test_a_skip_button_keeps_the_earlier_cleanup_undo(monkeypatch):
    note(1, "🔗 Cleaned 1", "🔗 Cleaned 2", "🔗 Dropped", "🔗 Stays")
    processor.skip_with_undo(ids_of(["Cleaned 1", "Cleaned 2"]))     # like /cleanup
    press(f"drop:{ids_of(['Dropped'])[0]}", monkeypatch)
    assert processor.undo_cleanup() == 3                             # all three come back
    assert len(processor.open_actions()) == 4


def test_old_skip_button_skips_one_and_removes_only_its_button(monkeypatch):
    note(40, "🔗 Old 0", "🔗 Old 1")
    _, rows = bot.old_actions_part(processor.old_actions(5))
    keyboard = bot.InlineKeyboardMarkup(rows)
    first = rows[0][0].callback_data
    _, replies, boards = press(first, monkeypatch, keyboard)
    assert replies[0].startswith("⏭ Skipped: Old 0")
    assert [r[0].callback_data for r in boards[0].inline_keyboard] == [rows[1][0].callback_data]
    _, replies, _ = press(first, monkeypatch, keyboard)              # pressed again
    assert replies == ["This action is already done or skipped."]


# ---- weekly review ---------------------------------------------------------------------

def test_weekly_focus_is_two_high_then_a_quick_win():
    note(5, "🔥 🔗 High one", "🔥 🔗 High two", "🔥 🔗 High three",
         "🔗 " + "A long normal action with many words " * 3, "🤖 Ask Claude for a title")
    focus = bot.focus_actions(processor.open_actions())
    assert [a["action"] for a in focus] == ["High one", "High two", "Ask Claude for a title"]


def test_weekly_focus_fills_up_to_3_and_handles_few():
    note(5, "🔗 " + "A long normal action with many words " * 3, "🧠 Practise every day")
    assert len(bot.focus_actions(processor.open_actions())) == 2
    assert bot.focus_actions([]) == []


def test_weekly_review_has_done_focus_and_old_skips():
    note(40, "🔗 Old 0", name="a")
    folder = processor.NOTES_DIR
    (folder / f"{TODAY}_0900_d.md").write_text(
        f"# D\n\n## Action items\n- [x] Read the docs ✅ {TODAY}\n- [ ] [open] 🔥 🔗 Ship it\n",
        encoding="utf-8")
    sent = []
    async def send_message(chat_id, text, reply_markup=None):
        sent.append((text, reply_markup))
    ctx = types.SimpleNamespace(job=types.SimpleNamespace(chat_id=1),
                                application=types.SimpleNamespace(user_data={1: {}}),
                                bot=types.SimpleNamespace(send_message=send_message))
    asyncio.run(bot.weekly_digest(ctx))
    text, kb = sent[0]
    assert "🏆 Done this week:\n• Read the docs" in text
    assert "🎯 Focus next week:\n1. 🔥 🔗 Ship it" in text
    assert text.count("Old 0") == 1                     # offered to skip, not also a focus
    assert "Old actions to skip?" in text and "1. Old 0 (40 days)" in text
    assert kb.inline_keyboard[0][0].callback_data.startswith("oldskip:")


def test_weekly_focus_numbers_1_2_3_and_shows_the_done_number():
    note(5, "🔥 🔗 High one", *[f"🔗 {'Filler action with many words ' * 3}{i}" for i in range(6)],
         "🤖 Ask Claude for a title", name="b")
    text = bot.focus_text([])
    lines = text.split("🎯 Focus next week:\n")[1].splitlines()
    assert [line[:3] for line in lines[:3]] == ["1. ", "2. ", "3. "]
    assert lines[1] == "2. 🤖 Ask Claude for a title (/done 8)"     # its /todo number stays for /done
