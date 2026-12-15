"""Pick 3 for this week: /week buttons, the nudge uses picks, /todo block, Sunday reset."""
import asyncio
import os
import types
from datetime import date, timedelta

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import bot  # noqa: E402
import processor  # noqa: E402

TODAY = date.today()


def note(*actions: str, name: str = "x") -> None:
    folder = processor.NOTES_DIR
    folder.mkdir(exist_ok=True)
    day = TODAY - timedelta(days=1)
    body = "\n".join(f"- [ ] [open] {a}" for a in actions)
    (folder / f"{day}_1200_{name}.md").write_text(
        f"# Note {name}\n\n- Date: {day} 12:00\n\n## Action items\n{body}\n", encoding="utf-8")


def aid(text: str) -> str:
    return next(processor.action_id(a) for a in processor.open_actions() if a["action"] == text)


def test_picker_shows_top_8_highest_first_and_ticks_picks():
    note(*[f"🔗 Normal {i}" for i in range(9)], "🔥 🔗 Urgent")
    text, kb = bot.week_picker()
    labels = [row[0].text for row in kb.inline_keyboard]
    assert len(labels) == 8 and labels[0] == "☐ Urgent"
    assert "0/3 picked" in text
    processor.toggle_pick(aid("Urgent"))
    text, kb = bot.week_picker()
    assert kb.inline_keyboard[0][0].text == "✅ Urgent" and "1/3 picked" in text


def test_toggle_up_to_3_and_tap_again_removes():
    note(*[f"🔗 A{i}" for i in range(5)])
    assert [processor.toggle_pick(aid(f"A{i}")) for i in range(4)] == [True, True, True, None]
    assert processor.toggle_pick(aid("A1")) is False                   # untick
    assert processor.toggle_pick(aid("A3")) is True                    # slot is free again
    assert [a["action"] for a in processor.picked_actions()] == ["A0", "A2", "A3"]


def test_a_done_pick_frees_its_slot():
    note(*[f"🔗 A{i}" for i in range(4)])
    for i in range(3):
        processor.toggle_pick(aid(f"A{i}"))
    processor.complete_actions([1], "x")                               # A0 done
    assert processor.toggle_pick(aid("A3")) is True


def test_picks_survive_a_restart_and_reset_on_sunday():
    note("🔗 A0", "🔗 A1")
    processor.toggle_pick(aid("A1"))
    assert processor.load_state()["week_picks"] == [aid("A1")]        # saved in the state file
    sent = []
    async def send_message(chat_id, text, reply_markup=None):
        sent.append((text, reply_markup))
    ctx = types.SimpleNamespace(job=types.SimpleNamespace(chat_id=1),
                                application=types.SimpleNamespace(user_data={1: {}}),
                                bot=types.SimpleNamespace(send_message=send_message))
    asyncio.run(bot.weekly_digest(ctx))
    assert processor.week_picks() == []
    text, kb = sent[-1]
    assert text.startswith("⭐ Pick 3") and kb.inline_keyboard[0][0].callback_data.startswith("week:")


def test_nudge_uses_only_picks_and_falls_back_when_all_done():
    note("🔥 🔗 High 0", "🔥 🔗 High 1", "🔗 Low pick")
    processor.toggle_pick(aid("Low pick"))
    for d in range(5):
        assert processor.pick_nudge(today=TODAY + timedelta(days=d))["action"] == "Low pick"
    assert processor.pick_nudge(after=aid("Low pick"))["action"] == "High 0"   # no loop on 1 pick
    processor.complete_actions([3], "-")                               # dropped
    assert processor.pick_nudge()["action"].startswith("High")


def test_overdue_action_beats_open_picks():
    late = TODAY - timedelta(days=2)
    note("🔗 My pick", f"🔗 Pay the bill 📅 {late}")
    processor.toggle_pick(aid("My pick"))
    assert processor.pick_nudge()["action"] == "Pay the bill"


def test_daily_nudge_suggests_picking_again_when_all_picks_done():
    note("🔗 A0", "🔗 A1")
    processor.toggle_pick(aid("A0"))
    processor.complete_actions([1], "x")
    sent = []
    async def send_message(chat_id, text, reply_markup=None):
        sent.append(text)
    ctx = types.SimpleNamespace(job=types.SimpleNamespace(chat_id=1),
                                bot=types.SimpleNamespace(send_message=send_message))
    asyncio.run(bot.daily_nudge(ctx))
    assert "A1" in sent[0] and "Pick 3 more: /week" in sent[-1]


def test_todo_shows_this_week_block_with_real_numbers():
    note("🔥 🔗 High", "🔗 Middle", "🔗 Last")
    processor.toggle_pick(aid("Last"))
    text, _ = bot.todo_page()
    block = text.split("━━ ⭐ THIS WEEK ━━\n", 1)[1].split("\n\n", 1)[0]
    assert block == "3. ☐ 🔗 Last"
    assert "⭐" not in bot.todo_page(level="high")[0]


def test_week_button_press_ticks_and_full_shows_alert(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    note(*[f"🔗 A{i}" for i in range(4)])
    answers, edits = [], []
    def press(data):
        async def answer(text=None, **k): answers.append(text)
        async def edit(t, **k): edits.append(k["reply_markup"])
        query = types.SimpleNamespace(data=data, answer=answer, edit_message_text=edit)
        upd = types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1))
        asyncio.run(bot.week_button_pressed(upd, types.SimpleNamespace(user_data={})))
    for i in range(3):
        press(f"week:{aid(f'A{i}')}")
    assert edits[-1].inline_keyboard[2][0].text == "✅ A2"
    press(f"week:{aid('A3')}")
    assert "already have 3" in answers[-1] and len(edits) == 3
