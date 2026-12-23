"""/triage: 10 open actions at a time, oldest first, Do / Later / Drop each, Next 10."""
import asyncio
import os
import types
from datetime import date, timedelta

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import bot  # noqa: E402
import processor  # noqa: E402

TODAY = date.today()


def note(days: int, *actions: str, name: str) -> None:
    folder = processor.NOTES_DIR
    folder.mkdir(exist_ok=True)
    day = TODAY - timedelta(days=days)
    body = "\n".join(f"- [ ] {a}" for a in actions)
    (folder / f"{day}_1200_{name}.md").write_text(f"# {name}\n\n## Action items\n{body}\n", encoding="utf-8")


def test_oldest_first_ten_and_later_hides_for_30_days():
    note(5, *[f"New {i}" for i in range(6)], name="new")
    note(90, "🔥 Old high", *[f"Old {i}" for i in range(5)], name="old")
    page = processor.triage_actions()
    assert [a["action"] for a in page] == ["Old high", *[f"Old {i}" for i in range(5)],
                                           *[f"New {i}" for i in range(4)]]
    processor.mark_triaged(processor.action_id(page[0]))
    assert processor.triage_actions()[0]["action"] == "Old 0"
    assert processor.triage_actions(today=TODAY + timedelta(days=30))[0]["action"] == "Old high"


class Msg:
    def __init__(self):
        self.replies = []

    async def reply_text(self, text, reply_markup=None):
        self.replies.append((text, reply_markup))


def press(data, msg, ctx, edits):
    async def answer(*a, **k): pass
    async def edit_text(t, reply_markup=None):
        edits.append((t, reply_markup))
    async def edit_markup(m): pass
    query = types.SimpleNamespace(data=data, answer=answer, message=msg, edit_message_text=edit_text,
                                  edit_message_reply_markup=edit_markup)
    asyncio.run(bot.triage_button_pressed(
        types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1)), ctx))


def test_do_later_drop_and_next(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    note(60, *[f"Task {i:02d}" for i in range(12)], name="a")
    msg, edits = Msg(), []
    ctx = types.SimpleNamespace(user_data={})
    asyncio.run(bot.triage(types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1)), ctx))
    text, kb = msg.replies[-1]
    assert "1. 🔗 Task 00 · 60d" in text and "10. 🔗 Task 09" in text and "Task 10" not in text
    assert [b.text for b in kb.inline_keyboard[0]] == ["1 ✅ Do now", "1 ⏳ Later", "1 🗑 Drop"]
    ids = [b.callback_data.split(":")[2] for b in (row[0] for row in kb.inline_keyboard[:3])]

    press(f"tri:do:{ids[0]}", msg, ctx, edits)
    press(f"tri:later:{ids[1]}", msg, ctx, edits)
    press(f"tri:drop:{ids[2]}", msg, ctx, edits)
    text, kb = edits[-1]
    assert "1. 🔗 Task 00 · 60d  → ⭐ Picked for this week" in text and "2. 🔗 Task 01 · 60d  → ⏳ Later" in text
    assert "3. 🔗 Task 02 · 60d  → 🗑 Dropped" in text
    assert kb.inline_keyboard[0][0].text == "4 ✅ Do now"                 # handled rows lose their buttons
    left = {a["action"]: processor.action_id(a) for a in processor.open_actions()}
    assert processor.week_picks() == [left["Task 00"]] and "Task 02" not in left and "Task 01" in left
    assert processor.undo_cleanup() == 1

    press("tri:next:0", msg, ctx, edits)
    text, _ = msg.replies[-1]
    assert text.splitlines()[2].startswith("1. 🔗 Task 10") and "Task 09" not in text
    press("tri:next:0", msg, ctx, edits)
    assert msg.replies[-1][0].startswith("🎉 Nothing left to triage")


def test_do_now_when_pick_3_is_full_changes_nothing(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    note(60, *[f"Task {i:02d}" for i in range(5)], name="a")
    for a in processor.open_actions()[1:4]:
        processor.toggle_pick(processor.action_id(a))
    msg, edits = Msg(), []
    ctx = types.SimpleNamespace(user_data={})
    asyncio.run(bot.triage(types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1)), ctx))
    first = next(a for a in processor.open_actions() if a["action"] == "Task 00")
    aid = processor.action_id(first)
    picks = processor.week_picks()
    press(f"tri:do:{aid}", msg, ctx, edits)
    assert msg.replies[-1][0].startswith("⭐ Pick 3 is full")
    assert processor.week_picks() == picks and edits == []
    assert aid not in processor.load_state().get("triaged", {})        # not hidden from /triage
