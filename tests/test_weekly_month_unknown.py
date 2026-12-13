"""/weekly on demand, /month without repeats, and a reply to unknown commands."""
import asyncio
import types

import bot
import processor as p
import pytest


@pytest.fixture
def notes(tmp_path, monkeypatch):
    folder = tmp_path / "notes"
    folder.mkdir()
    monkeypatch.setattr(p, "NOTES_DIR", folder)
    monkeypatch.setattr(p, "enrich_with_github", lambda r, c, t: r)
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    return folder


def make_note(actions):
    data = {"title": "Tool tips", "category": "tech", "summary": "s", "key_points": ["k"], "resources": [],
            "tags": ["claude"], "claims": [], "other_ideas": [], "quote": "", "lesson": "", "habit": "",
            "action_items": p.clean_actions(actions)}
    return p.save_note(data, "transcript", "screen", "https://x/1")


def tick(text):
    actions = p.open_actions()
    n = next(i for i, a in enumerate(actions, 1) if a["action"] == text)
    p.complete_actions([n])
    return actions[n - 1]["path"]


def command(text):
    replies = []

    async def reply_text(t, reply_markup=None):
        replies.append(t)
    upd = types.SimpleNamespace(message=types.SimpleNamespace(text=text, reply_text=reply_text),
                                effective_user=types.SimpleNamespace(id=1),
                                effective_chat=types.SimpleNamespace(id=1))
    return upd, replies


# ---- /weekly ----------------------------------------------------------------------------------

def test_weekly_sends_the_sunday_review_now_and_keeps_the_schedule(notes, monkeypatch):
    (notes / "2026-11-10_0900_a.md").write_text("# A\n\n## Action items\n- [ ] [open] Learn Pandas\n",
                                                encoding="utf-8")
    monkeypatch.setattr(p, "save_sent_jobs", lambda sent: pytest.fail("the sent-jobs file changed"))
    sent = []

    async def send_message(chat_id, text, reply_markup=None):
        sent.append((chat_id, text))
    upd, _ = command("/weekly")
    ctx = types.SimpleNamespace(bot=types.SimpleNamespace(send_message=send_message), user_data={})
    asyncio.run(bot.weekly(upd, ctx))
    assert sent[0][0] == 1 and sent[0][1].startswith("📅 Weekly review") and "Learn Pandas" in sent[0][1]
    assert (notes / "WEEKLY.md").read_text(encoding="utf-8").startswith("# Weekly review")
    assert ctx.user_data.get("todo_map")                 # /todo numbers in the review work after it
    assert bot.job_rules()["weekly"] == {"every": "week", "weekday": 6, "at": (9, 0)}


def test_weekly_is_only_for_the_owner(notes, monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "2")
    upd, _ = command("/weekly")
    ctx = types.SimpleNamespace(bot=types.SimpleNamespace(send_message=lambda **k: pytest.fail("sent")),
                                user_data={})
    asyncio.run(bot.weekly(upd, ctx))


# ---- /month: an action with a lesson shows once ---------------------------------------------

def test_month_does_not_repeat_a_learned_action_under_finished(notes):
    path = make_note(["Read the docs", "Try the CLI"])
    tick("Read the docs")
    tick("Try the CLI")
    p.add_learning(path.name, "Read the docs", "the quick start is enough")
    text = bot.month_text()
    assert text.count("Read the docs") == 1 and "💡 the quick start is enough" in text
    assert "🏆 What you finished:\n   • Try the CLI" in text


def test_month_has_no_finished_part_when_every_action_has_a_lesson(notes):
    path = make_note(["Read the docs"])
    tick("Read the docs")
    p.add_learning(path.name, "Read the docs", "short")
    text = bot.month_text()
    assert "What you finished" not in text and "✅ Actions done: 1" in text


def test_month_keeps_a_learned_action_that_is_not_shown_with_its_lesson(notes):
    path = make_note([f"Action {i}" for i in range(7)])
    for i in range(7):
        tick(f"Action {i}")
        p.add_learning(path.name, f"Action {i}", f"lesson {i}")
    text = bot.month_text()
    finished = text.split("🏆 What you finished:")[1].split("💡 What you learned:")[0]
    assert "Action 5" in finished and "Action 6" in finished and "Action 0" not in finished


# ---- unknown commands -----------------------------------------------------------------------

def test_unknown_command_gets_a_short_reply(notes):
    upd, replies = command("/nosuchthing")
    asyncio.run(bot.unknown_command(upd, None))
    assert replies == ["I don't know that command, try /help"]
