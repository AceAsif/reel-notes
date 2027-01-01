"""Tests for bot.py helpers that don't need Telegram."""
import os
import re
import sys
import types
from pathlib import Path

import pytest

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")
sys.modules.setdefault("pytesseract", types.SimpleNamespace(pytesseract=types.SimpleNamespace()))
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=None))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import bot  # noqa: E402


@pytest.mark.parametrize("text,ok", [
    ("https://www.instagram.com/reel/ABC/", True),
    ("https://www.instagram.com/p/ABC/", True),
    ("https://www.facebook.com/reel/123", True),
    ("look https://www.youtube.com/shorts/abcDEF12345 nice", True),
    ("https://youtu.be/abcDEF12345", True),
    ("https://www.youtube.com/watch?v=abcDEF12345", True),
    ("https://www.tiktok.com/@user/video/123", True),
    ("https://vm.tiktok.com/ZMabc/", True),
    ("https://www.threads.com/@ann/post/AbC123", True),
    ("https://www.threads.net/@ann/post/AbC123?xmt=x", True),
    ("https://threads.com/@ann/post/AbC123", True),
    ("look https://www.threads.net/@ann/post/AbC123 nice", True),
    ("https://notthreads.com/@ann/post/AbC123", False),
    ("https://x.com/ann/status/1234567890", True),
    ("https://twitter.com/ann/status/1234567890?s=20", True),
    ("https://mobile.twitter.com/ann/status/1234567890", True),
    ("https://www.x.com/i/status/1234567890", True),
    ("look at https://x.com/ann/status/1234567890 wow", True),
    ("https://linux.com/ann/status/1", False),
    ("https://fixupx.com/ann/status/1", False),
    ("https://vxtwitter.com/ann/status/1", False),
    ("https://www.youtube.com/@somechannel", False),
    ("https://example.com/video", False),
])
def test_link_pattern(text, ok):
    assert bool(re.search(bot.LINK_PATTERN, text)) is ok


# ---- chat mode routing and replies --------------------------------------------
import asyncio  # noqa: E402

import requests  # noqa: E402


def first_matching_handler(text):
    """Which handler would Telegram use for this message? (group 0, first match wins)"""
    from datetime import datetime
    from telegram import Chat, Message, MessageEntity, Update, User
    bot.TOKEN = "123:ABC"                       # any valid-looking token; nothing is sent
    app = bot.build_app()
    entities = ([MessageEntity("bot_command", 0, len(text.split()[0]))]
                if text.startswith("/") else None)
    msg = Message(1, datetime.now(), Chat(1, "private"), from_user=User(1, "me", False),
                  text=text, entities=entities)
    app.bot._bot_user = User(999, "Reel Notes", True, username="test_reel_bot")  # normally from Telegram
    upd = Update(1, message=msg)
    upd.set_bot(app.bot)
    msg.set_bot(app.bot)
    for h in app.handlers[0]:
        if h.check_update(upd):
            return h.callback.__name__
    return None


@pytest.mark.parametrize("text,handler", [
    ("https://www.instagram.com/reel/ABC/", "handle_link"),
    ("https://www.threads.com/@ann/post/AbC123", "handle_link"),
    ("https://x.com/ann/status/1234567890", "handle_link"),
    ("https://example.com/blog/how-to-focus", "handle_link"),          # web article
    ("  https://example.com/a?b=1  ", "handle_link"),
    ("what does https://example.com/blog say about focus?", "chat"),   # link inside a sentence
    ("what did I save about claude?", "chat"),
    ("thanks!", "chat"),
    ("/todo", "todo"),
    ("/newchat", "newchat"),
    ("/month", "month"),                       # added after the chat handler, still found
    ("/weekly", "weekly"),
    ("/topic claude", "topic"),
    ("/help", "start"),
    ("/nosuchthing", "unknown_command"),
    ("/nosuchthing@test_reel_bot", "unknown_command"),
])
def test_message_routing(text, handler):
    assert first_matching_handler(text) == handler


class FakeMessage:
    def __init__(self, text):
        self.text, self.replies, self.reply_to_message = text, [], None
    async def reply_text(self, t, reply_markup=None):
        self.replies.append(t)
        return types.SimpleNamespace(message_id=100 + len(self.replies))   # like Telegram's Message


def run_chat(text, chat_data, monkeypatch, fake):
    monkeypatch.setattr(bot.processor, "chat_reply", fake)
    msg = FakeMessage(text)
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1),
                                effective_chat=types.SimpleNamespace(id=1))
    async def typing(*a): pass
    ctx = types.SimpleNamespace(bot=types.SimpleNamespace(send_chat_action=typing),
                                chat_data=chat_data, user_data={})
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    asyncio.run(bot.chat(upd, ctx))
    return msg.replies[-1], ctx


def test_chat_reply_lists_sources_and_remembers(tmp_path, monkeypatch):
    note = tmp_path / "2026-11-13_1200_x.md"
    note.write_text("# Claude Memory Plugin\n", encoding="utf-8")
    chat_data = {}
    reply, ctx = run_chat("which plugin?", chat_data, monkeypatch,
                          lambda text, history: ("Use Claude mem.", [note]))
    assert reply.startswith("Use Claude mem.") and "1. Claude Memory Plugin" in reply
    assert ctx.user_data["last_results"] == [str(note)]
    assert chat_data["chat_history"] == [
        {"role": "user", "content": "which plugin?"},
        {"role": "assistant", "content": "Use Claude mem."}]


def test_chat_when_ollama_is_off(monkeypatch):
    def down(text, history):
        raise requests.exceptions.ConnectionError()
    reply, _ = run_chat("hi", {}, monkeypatch, down)
    assert "Is Ollama running?" in reply


def test_newchat_clears_history(monkeypatch):
    msg = FakeMessage("/newchat")
    chat_data = {"chat_history": [{"role": "user", "content": "x"}]}
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    asyncio.run(bot.newchat(types.SimpleNamespace(message=msg,
                            effective_user=types.SimpleNamespace(id=1)),
                            types.SimpleNamespace(chat_data=chat_data)))
    assert chat_data["chat_history"] == []


# ---- /todo pages ---------------------------------------------------------------

@pytest.fixture
def many_actions(tmp_path, monkeypatch):
    folder = tmp_path / "notes"
    folder.mkdir()
    monkeypatch.setattr(bot.processor, "NOTES_DIR", folder)
    monkeypatch.setattr(bot.processor, "REMINDERS_FILE", tmp_path / "r.json")
    actions = "\n".join([f"- [ ] [open] 🔥 high {i}" for i in range(3)] +
                        [f"- [ ] normal {i}" for i in range(20)])
    (folder / "2026-11-14_1200_x.md").write_text(
        f"# Note X\n\n## Action items\n{actions}\n", encoding="utf-8")


def test_todo_first_page(many_actions):
    text, kb = bot.todo_page(1)
    assert "23 open actions (page 1/3)" in text and "1. ☐ 🔗 high 0" in text
    assert "11. ☐" not in text
    assert [b.text for b in kb.inline_keyboard[0]] == ["1/3", "Next ➡️"]


def test_todo_last_page_keeps_real_numbers(many_actions):
    text, kb = bot.todo_page(3)
    assert "21. ☐ 🔗 normal 17" in text and "23. ☐ 🔗 normal 19" in text
    assert [b.text for b in kb.inline_keyboard[0]] == ["⬅️ Prev", "3/3"]


def test_todo_has_no_priority(many_actions):
    text, _ = bot.todo_page(1)
    assert "priority" not in text and "🔥" not in text and "/high" not in text


def test_todo_page_out_of_range(many_actions):
    assert "page 3/3" in bot.todo_page(99)[0]


def test_resurface_message(tmp_path, monkeypatch):
    folder = tmp_path / "notes"
    folder.mkdir()
    monkeypatch.setattr(bot.processor, "NOTES_DIR", folder)
    (folder / "2020-01-01_1200_a.md").write_text(
        "# Deep Conversations\n\n## Key quote\n> Ask better questions\n", encoding="utf-8")
    text, kb, path = bot.resurface_message()
    assert "💬 Ask better questions" in text and "Deep Conversations" in text
    assert path.name.startswith("2020-01-01") and kb.inline_keyboard[0][0].callback_data == "resurf:1"


def test_resurface_message_when_no_old_notes(tmp_path, monkeypatch):
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    assert bot.resurface_message()[2] is None


def test_month_text(tmp_path, monkeypatch):
    from datetime import date
    folder = tmp_path / "notes"
    folder.mkdir()
    monkeypatch.setattr(bot.processor, "NOTES_DIR", folder)
    today = date.today().isoformat()
    (folder / f"{today}_1200_a.md").write_text(
        f"# A\n\n- Category: tech\n- Tags: #claude #github\n\n## Action items\n"
        f"- [x] 🔥 Read the Strix README ✅ {today}\n- [ ] Try Claude mem\n", encoding="utf-8")
    text = bot.month_text()
    assert "so far" in text and "#claude (1 reel)" in text
    assert "Reels saved: 1 (1 tech)" in text and "Actions done: 1" in text
    assert "• Read the Strix README" in text and "Still open: 1" in text


def test_month_text_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    assert "No reels saved" in bot.month_text()


def test_month_range():
    from datetime import date
    assert bot.processor.month_range(date(2026, 11, 14)) == (date(2026, 11, 1), date(2026, 11, 14))
    assert bot.processor.month_range(date(2026, 1, 1), previous=True) == \
        (date(2025, 12, 1), date(2025, 12, 31))


def test_photo_routes_to_screenshot_handler():
    from datetime import datetime
    from telegram import Chat, Message, PhotoSize, Update, User
    bot.TOKEN = "123:ABC"
    app = bot.build_app()
    msg = Message(1, datetime.now(), Chat(1, "private"), from_user=User(1, "me", False),
                  photo=[PhotoSize("f", "u", 100, 100)])
    upd = Update(1, message=msg)
    assert next(h.callback.__name__ for h in app.handlers[0] if h.check_update(upd)) == "handle_photo"


class FakeShot:
    def __init__(self, caption=""):
        self.caption, self.document, self.replies = caption, None, []
        self.photo = [types.SimpleNamespace(get_file=self._file)]
    async def _file(self, **k):
        async def dl(path, **k): Path(path).write_bytes(b"x")
        return types.SimpleNamespace(download_to_drive=dl)
    async def reply_text(self, t):
        self.replies.append(t)
        async def edit(x, **k): self.replies.append(x)
        return types.SimpleNamespace(edit_text=edit)


def test_album_makes_one_note(monkeypatch):
    calls = []
    def fake(paths, source, caption, **kw):
        calls.append((len(paths), source, caption))
        return Path("note.md"), {}
    monkeypatch.setattr(bot.processor, "process_videos", fake)
    monkeypatch.setattr(bot, "format_reply", lambda d, p: "saved")
    asyncio.run(bot.process_screenshots([FakeShot("my notes"), FakeShot()]))
    assert calls == [(2, "screenshot", "my notes")]


@pytest.mark.parametrize("text,handler", [("/redo", "redo"), ("/health", "health"),
                                          ("/update", "update_cmd")])
def test_new_commands_route(text, handler):
    assert first_matching_handler(text) == handler


def test_update_text():
    assert "up to date" in bot.update_text("1", "1", "")
    assert "→ 2" in bot.update_text("1", "2", "") and "Restart" in bot.update_text("1", "2", "")
    assert "failed" in bot.update_text("1", "1", "no network")


def test_weekly_health_line(monkeypatch):
    monkeypatch.setattr(bot.processor, "health_checks", lambda: [(True, "Ollama", "running")])
    assert bot.health_line() == "\n\n🩺 Health: all good"
    monkeypatch.setattr(bot.processor, "health_checks",
                        lambda: [(True, "Ollama", "running"), (False, "ffmpeg", "not found")])
    line = bot.health_line()
    assert "❌ ffmpeg: not found" in line and "Ollama" not in line and "/health" in line


def test_health_text(monkeypatch):
    monkeypatch.setattr(bot.processor, "health_checks",
                        lambda: [(True, "Ollama", "running"), (False, "ffmpeg", "not found")])
    text = bot.health_text()
    assert "1 problem found" in text and "❌ ffmpeg: not found" in text


def run_redo_button(tmp_path, monkeypatch, answer, works):
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    note = tmp_path / "2026-11-14_2106_x.md"
    note.write_text("# X\n- Source: https://www.instagram.com/reel/A/\n", encoding="utf-8")
    async def fake_link(status, url):
        if works:
            (tmp_path / "2026-11-15_0100_x.md").write_text("# X new", encoding="utf-8")
            return tmp_path / "2026-11-15_0100_x.md"
    monkeypatch.setattr(bot, "note_from_link", fake_link)
    edits = []
    async def edit(t): edits.append(t)
    async def ok(): pass
    query = types.SimpleNamespace(data=answer, answer=ok, edit_message_text=edit, message=None)
    upd = types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1))
    ctx = types.SimpleNamespace(user_data={"redo_path": str(note)})
    asyncio.run(bot.redo_button_pressed(upd, ctx))
    return note, edits


def test_redo_success_replaces_the_note_in_the_same_file(tmp_path, monkeypatch):
    note, _ = run_redo_button(tmp_path, monkeypatch, "redo:yes", True)
    assert note.read_text(encoding="utf-8").startswith("# X new")
    assert [f.name for f in bot.processor.note_paths(tmp_path)] == [note.name]          # one file
    assert not (tmp_path / "old").exists()                                  # no old/ copy


def test_redo_failure_restores_old(tmp_path, monkeypatch):
    note, _ = run_redo_button(tmp_path, monkeypatch, "redo:yes", False)
    assert note.exists() and not (tmp_path / "old").exists()


def test_redo_cancel(tmp_path, monkeypatch):
    note, edits = run_redo_button(tmp_path, monkeypatch, "redo:no", True)
    assert note.exists() and "kept" in edits[0]


_real_sleep = asyncio.sleep


async def _no_wait(s):
    await _real_sleep(0)


def test_download_retries_then_works(tmp_path, monkeypatch):
    from telegram.error import TimedOut
    monkeypatch.setattr(bot.asyncio, "sleep", _no_wait)
    tries = []
    async def get_file(**k):
        tries.append(1)
        if len(tries) < 3:
            raise TimedOut()
        async def dl(path, **k): Path(path).write_bytes(b"x")
        return types.SimpleNamespace(download_to_drive=dl)
    asyncio.run(bot.download(types.SimpleNamespace(get_file=get_file), tmp_path / "a.jpg"))
    assert len(tries) == 3 and (tmp_path / "a.jpg").exists()


def test_download_gives_clear_error(tmp_path, monkeypatch):
    from telegram.error import TimedOut
    monkeypatch.setattr(bot.asyncio, "sleep", _no_wait)
    async def get_file(**k): raise TimedOut()
    with pytest.raises(RuntimeError, match="timed out 3 times"):
        asyncio.run(bot.download(types.SimpleNamespace(get_file=get_file), tmp_path / "a.jpg"))


def run_due(text, monkeypatch):
    msg = FakeMessage(text)
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1))
    upd.effective_chat = types.SimpleNamespace(id=1)
    jobs = types.SimpleNamespace(get_jobs_by_name=lambda name: [], run_once=lambda *a, **k: None)
    ctx = types.SimpleNamespace(args=text.split()[1:], job_queue=jobs)
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    asyncio.run(bot.due(upd, ctx))
    return msg.replies[-1]


def test_due_command(tmp_path, monkeypatch):
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    (tmp_path / "a.md").write_text("# A\n\n## Action items\n- [ ] Learn Pandas\n", encoding="utf-8")
    assert "No actions have a due date" in run_due("/due", monkeypatch)
    reply = run_due("/due 1 in 3 days", monkeypatch)
    assert "Learn Pandas" in reply and "I'll remind you" in reply      # /due also reminds (was /remind)
    assert len(bot.processor.load_reminders()) == 1
    assert "📅" in (tmp_path / "a.md").read_text(encoding="utf-8")
    assert "Learn Pandas" in run_due("/due", monkeypatch)
    assert "don't understand" in run_due("/due 1 banana", monkeypatch)
    assert len(bot.processor.load_reminders()) == 1                     # a typo keeps the reminder
    assert "Removed" in run_due("/due 1 off", monkeypatch)
    assert bot.processor.load_reminders() == []                         # off removes the reminder too
    assert first_matching_handler("/remind 1 friday") == first_matching_handler("/due 1 friday")
    assert "/due" in first_matching_handler("/due 1 friday") or first_matching_handler("/due 1 friday") == "due"


def test_todo_shows_due_section(tmp_path, monkeypatch):
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    (tmp_path / "a.md").write_text("# A\n\n## Action items\n- [ ] 🔥 Big\n- [ ] Late 📅 2020-01-01\n",
                                   encoding="utf-8")
    text, _ = bot.todo_page(1)
    assert "1. ☐ 🔗 Big\n" in text                     # oldest first; the old 🔥 is not shown
    assert "2. ☐ 🔗 Late  ⚠️ overdue" in text
    assert "overdue" in bot.due_text()


def test_plan_notes_selection(tmp_path, monkeypatch):
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    for i in range(1, 4):
        (tmp_path / f"2026-11-1{i}_0900_n{i}.md").write_text(f"# N{i}\n- Tags: #python\n",
                                                            encoding="utf-8")
    ctx = types.SimpleNamespace(user_data={})
    paths, goal, problem = bot.plan_notes(ctx, ["1", "3", "my", "goal"])
    assert [p.name[:10] for p in paths] == ["2026-11-13", "2026-11-11"] and goal == "my goal"
    paths, _, _ = bot.plan_notes(ctx, ["#python"])
    assert len(paths) == 3
    assert "No notes tagged" in bot.plan_notes(ctx, ["#nothing"])[2]
    assert "Usage" in bot.plan_notes(ctx, ["9"])[2]
    assert bot.plan_notes(ctx, [])[0][0].name.startswith("2026-11-13")     # newest by default


def test_edited_messages_are_ignored():
    from datetime import datetime
    from telegram import Chat, Message, Update, User
    bot.TOKEN = "123:ABC"
    app = bot.build_app()
    app.bot._bot_user = User(999, "Reel Notes", True, username="test_reel_bot")
    msg = Message(1, datetime.now(), Chat(1, "private"), from_user=User(1, "me", False), text="/done 2")
    upd = Update(1, edited_message=msg)
    upd.set_bot(app.bot)
    assert sorted(app.handlers)[:3] == [-3, -2, -1]      # -3 setup lock, -2 counts usage, -1 ignores edits
    assert not any(h.check_update(upd) for h in app.handlers[-2])     # edits are not counted
    assert any(h.check_update(upd) for h in app.handlers[-1])
    normal = Update(2, message=msg)
    normal.set_bot(app.bot)
    assert not any(h.check_update(normal) for h in app.handlers[-1])
    assert any(h.check_update(normal) for h in app.handlers[-2])


def test_todo_and_notes_when_folder_missing(tmp_path, monkeypatch):
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path / "missing")
    text, kb = bot.todo_page(1)
    assert "Google Drive" in text and kb is None
    msg = FakeMessage("/notes")
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1))
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    asyncio.run(bot.notes_list(upd, types.SimpleNamespace(user_data={})))
    assert "Google Drive" in msg.replies[-1]
    sent = []
    async def send_message(chat, t): sent.append(t)
    asyncio.run(bot.send_nudge(types.SimpleNamespace(send_message=send_message), 1, "hi"))
    assert "Google Drive" in sent[0]


class FakeVideoMsg(FakeShot):
    def __init__(self, caption):
        super().__init__(caption)
        self.video = types.SimpleNamespace(file_size=1000, get_file=self._file)
        self.document = None


def test_video_with_caption_saves_link_as_source(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    calls = []
    def fake(videos, source, caption):
        calls.append((source, caption))
        return Path("n.md"), {}
    monkeypatch.setattr(bot.processor, "process_videos", fake)
    monkeypatch.setattr(bot, "format_reply", lambda d, p: "ok")
    cap = "Great tip! https://www.instagram.com/reel/ABC/ #ai"
    upd = types.SimpleNamespace(message=FakeVideoMsg(cap), effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.handle_video(upd, None))
    assert calls == [("https://www.instagram.com/reel/ABC/", cap)]
    calls.clear()
    upd = types.SimpleNamespace(message=FakeVideoMsg("just words"), effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.handle_video(upd, None))
    assert calls == [("", "just words")]


# ---- /todo numbers stay the same until the next /todo ----------------------------

def test_done_uses_numbers_from_last_todo(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    def save(title, action, priority, source):
        data = {"title": title, "category": "tech", "summary": "s", "key_points": [],
                "resources": [], "tags": [], "claims": [], "quote": "", "lesson": "", "habit": "",
                "action_items": [{"text": action, "priority": priority}]}
        return bot.processor.save_note(data, "", "", source)
    old = save("Old", "Read the docs", "normal", "https://x/1")
    context = types.SimpleNamespace(args=[], user_data={})
    def update():
        return types.SimpleNamespace(message=FakeMessage(""), effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.todo(update(), context))                 # shows "1. Read the docs"
    save("New", "Install tool", "high", "https://x/2")       # a new 🔥 action moves the list
    context.args = ["1"]
    upd = update()
    asyncio.run(bot.done(upd, context))
    assert "Read the docs" in upd.message.replies[0]      # (the next reply asks what you learned)
    assert "- [x] [done] Read the docs" in old.read_text(encoding="utf-8")
    assert [a["action"] for a in bot.processor.open_actions()] == ["Install tool"]
    upd = update()                                            # number 1 is gone now
    asyncio.run(bot.done(upd, context))
    assert "No matching numbers" in upd.message.replies[-1]


# ---- catch-up of scheduled messages ------------------------------------------------

def catch_up_setup(tmp_path, monkeypatch, sent):
    monkeypatch.setattr(bot.processor, "SENT_JOBS_FILE", tmp_path / "sent.json")
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    monkeypatch.setattr(bot, "job_rules", lambda: {"nudge": {"every": "day", "at": (0, 0)}})
    bot.processor.save_sent_jobs(sent)
    calls = []
    async def fake_nudge(context): calls.append("nudge")
    monkeypatch.setitem(bot.JOB_SENDERS, "nudge", fake_nudge)
    return calls


def test_missed_nudge_is_sent_once(tmp_path, monkeypatch):
    calls = catch_up_setup(tmp_path, monkeypatch, {"nudge": "2000-01-01"})
    asyncio.run(bot.run_due_jobs(None))
    asyncio.run(bot.run_due_jobs(None))                  # the next check must not repeat it
    assert calls == ["nudge"]


def test_failing_nudge_is_marked_sent_and_not_repeated(tmp_path, monkeypatch):
    calls = catch_up_setup(tmp_path, monkeypatch, {"nudge": "2000-01-01"})
    async def broken(context):
        calls.append("nudge")
        raise ValueError("bug after the first message")
    monkeypatch.setitem(bot.JOB_SENDERS, "nudge", broken)
    asyncio.run(bot.run_due_jobs(None))                  # logged, not raised
    asyncio.run(bot.run_due_jobs(None))
    assert calls == ["nudge"] and bot.processor.load_sent_jobs()["nudge"] != "2000-01-01"


def test_first_run_sends_nothing(tmp_path, monkeypatch):
    calls = catch_up_setup(tmp_path, monkeypatch, {})
    asyncio.run(bot.run_due_jobs(None))
    assert calls == [] and "nudge" in bot.processor.load_sent_jobs()


def test_catch_up_waits_for_notes_folder_and_internet(tmp_path, monkeypatch):
    calls = catch_up_setup(tmp_path, monkeypatch, {"nudge": "2000-01-01"})
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path / "drive-not-started")
    asyncio.run(bot.run_due_jobs(None))
    assert calls == []                                   # waits: Google Drive is not up yet
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    async def offline(context): raise bot.NetworkError("no internet")
    monkeypatch.setitem(bot.JOB_SENDERS, "nudge", offline)
    asyncio.run(bot.run_due_jobs(None))
    assert bot.processor.load_sent_jobs()["nudge"] == "2000-01-01"   # not marked: tried again later


def test_job_rules_follow_settings(monkeypatch):
    monkeypatch.setattr(bot, "NUDGE_TIME", "off")
    monkeypatch.setattr(bot, "RESURFACE", "off")
    monkeypatch.setattr(bot, "YTDLP_UPDATE_TIME", "25:99")          # wrong value = off
    monkeypatch.setattr(bot, "HABIT_TIME", "off")
    assert set(bot.job_rules()) == {"weekly", "monthly", "picks"}
    monkeypatch.setattr(bot, "NUDGE_TIME", "07:30")
    assert bot.job_rules()["nudge"] == {"every": "day", "at": (7, 30)}


# ---- the reply under a new note ------------------------------------------------------

def saved_note(tmp_path, monkeypatch, actions, other_ideas=()):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    data = {"title": "Tool tips", "category": "tech", "summary": "s", "key_points": ["k"],
            "resources": [], "tags": [], "claims": [], "quote": "", "lesson": "", "habit": "",
            "other_ideas": list(other_ideas),
            "action_items": [{"text": t, "priority": "normal", "kind": "ai"} for t in actions]}
    return bot.processor.save_note(data, "", "", "https://x/1"), data


def test_new_note_reply_shows_type_icon_other_ideas_and_no_priority_button(tmp_path, monkeypatch):
    path, data = saved_note(tmp_path, monkeypatch, ["Ask Claude to plan it"], ["Try the demo"])
    text = bot.format_reply(data, path)
    assert "☐ 🤖 Ask Claude to plan it" in text
    assert "Other ideas" in text and "• Try the demo" in text
    assert "pick ONE" not in text
    sent = {}
    async def edit_text(t, **kw): sent.update(text=t, kw=kw)
    asyncio.run(bot.send_note_reply(types.SimpleNamespace(edit_text=edit_text), data, path))
    assert sent["text"] == text                      # the only buttons: change the type
    assert [b.callback_data for b in sent["kw"]["reply_markup"].inline_keyboard[0]] == [
        "ntype:finance", "ntype:world-news", "ntype:fitness"]


def test_note_without_actions_has_no_action_section_in_reply(tmp_path, monkeypatch):
    path, data = saved_note(tmp_path, monkeypatch, [])
    assert "Action items" not in bot.format_reply(data, path)


# ---- action types in /todo -------------------------------------------------------------

def test_todo_shows_type_icons_and_filters_by_type(tmp_path, monkeypatch):
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    data = {"title": "Mixed", "category": "tech", "summary": "s", "key_points": ["k"],
            "resources": [], "tags": [], "claims": [], "quote": "", "lesson": "", "habit": "",
            "action_items": [{"text": "Ask Claude to plan it", "priority": "normal", "kind": "ai"}]}
    bot.processor.save_note(data, "", "", "https://x/1")
    data.update(title="Habits", action_items=[
        {"text": "Every morning, write 3 goals", "priority": "normal", "kind": "habit"}])
    bot.processor.save_note(data, "", "", "https://x/2")
    text, _ = bot.todo_page(1)
    assert "☐ 🤖 Ask Claude to plan it" in text and "☐ 🧠 Every morning" in text
    assert "🤖 1 ai can do it" in text
    only_ai, _ = bot.todo_page(1, kind="ai")
    assert "Ask Claude" in only_ai and "Every morning" not in only_ai
    none, _ = bot.todo_page(1, kind="lookup")
    assert none.startswith("No Look up / set up actions")


# ---- /cleanup ----------------------------------------------------------------------------

def cleanup_setup(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    monkeypatch.setattr(bot.processor, "CLEANUP_UNDO_FILE", tmp_path / "undo.json")
    (tmp_path / "2026-11-01_1000_old.md").write_text(
        "# Old\n\n- Date: 2026-11-01 10:00\n- Category: tech\n\n## Action items\n"
        "- [ ] [open] 🔥 Keep me\n- [ ] Extra one\n- [ ] Comment 'FABLE' to get the link\n\n"
        "## Transcript\nx\n", encoding="utf-8")


def show_cleanup(ctx):
    sent = []
    class Msg:
        async def reply_text(self, t, reply_markup=None): sent.append((t, reply_markup))
    upd = types.SimpleNamespace(message=Msg(), effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.cleanup(upd, ctx))
    return sent


def press_cleanup(data, ctx=None):
    replies, cleared = [], []
    async def answer(): pass
    async def edit_message_reply_markup(reply_markup=None): cleared.append(True)
    async def reply_text(t): replies.append(t)
    query = types.SimpleNamespace(data=data, answer=answer,
                                  edit_message_reply_markup=edit_message_reply_markup,
                                  message=types.SimpleNamespace(reply_text=reply_text))
    upd = types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.cleanup_button_pressed(upd, ctx or types.SimpleNamespace(user_data={})))
    return replies, cleared


def test_cleanup_asks_first_then_skips(tmp_path, monkeypatch):
    cleanup_setup(tmp_path, monkeypatch)
    ctx = types.SimpleNamespace(user_data={})
    text, markup = show_cleanup(ctx)[0]
    assert "3 open actions" in text and "skip 2 and keep 1" in text
    assert [b.callback_data for b in markup.inline_keyboard[0]] == ["cleanup:yes", "cleanup:no"]
    assert len(bot.processor.open_actions()) == 3              # nothing changed yet
    replies, cleared = press_cleanup("cleanup:yes", ctx)
    assert "Skipped 2. 1 open actions left" in replies[0] and cleared
    assert [a["action"] for a in bot.processor.open_actions()] == ["Keep me"]
    replies, _ = press_cleanup("cleanup:yes", ctx)              # pressed twice
    assert "This list is old" in replies[0]


def test_old_cleanup_button_skips_only_what_it_showed(tmp_path, monkeypatch):
    cleanup_setup(tmp_path, monkeypatch)
    ctx = types.SimpleNamespace(user_data={})
    assert "skip 2" in show_cleanup(ctx)[0][0]
    (tmp_path / "2026-11-02_1000_new.md").write_text(          # a new note after the list
        "# New\n\n- Date: 2026-11-02 10:00\n- Category: tech\n\n## Action items\n"
        "- [ ] [open] 🔥 New best\n- [ ] [open] New extra\n", encoding="utf-8")
    replies, _ = press_cleanup("cleanup:yes", ctx)
    assert "Skipped 2." in replies[0]
    assert {a["action"] for a in bot.processor.open_actions()} == {"Keep me", "New best", "New extra"}


def test_cleanup_button_after_a_restart_skips_nothing(tmp_path, monkeypatch):
    cleanup_setup(tmp_path, monkeypatch)
    replies, _ = press_cleanup("cleanup:yes")                   # no list shown in this run
    assert "This list is old" in replies[0] and len(bot.processor.open_actions()) == 3


def test_cleanup_button_hides_only_telegram_bad_requests(tmp_path, monkeypatch, capsys):
    cleanup_setup(tmp_path, monkeypatch)
    def press(err):
        async def answer(): pass
        async def edit_message_reply_markup(reply_markup=None): raise err
        async def reply_text(t): pass
        query = types.SimpleNamespace(data="cleanup:no", answer=answer,
                                      edit_message_reply_markup=edit_message_reply_markup,
                                      message=types.SimpleNamespace(reply_text=reply_text))
        upd = types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1))
        asyncio.run(bot.cleanup_button_pressed(upd, types.SimpleNamespace(user_data={})))
    press(bot.BadRequest("Message is not modified"))
    assert "refused" not in capsys.readouterr().out             # the normal case stays quiet
    press(bot.BadRequest("Message is too long"))
    assert "Telegram refused an edit: Message is too long" in capsys.readouterr().out
    with pytest.raises(ValueError):                              # a real bug is not hidden
        press(ValueError("bug"))


def test_cleanup_cancel_changes_nothing(tmp_path, monkeypatch):
    cleanup_setup(tmp_path, monkeypatch)
    replies, _ = press_cleanup("cleanup:no")
    assert "nothing changed" in replies[0] and len(bot.processor.open_actions()) == 3


def test_cleanup_command_is_registered():
    assert first_matching_handler("/cleanup") is not None


def test_weekly_review_hint_only_when_the_list_is_long(tmp_path, monkeypatch):
    cleanup_setup(tmp_path, monkeypatch)
    assert bot.cleanup_hint() == ""                              # only 3 open
    monkeypatch.setattr(bot, "CLEANUP_HINT_OVER", 2)
    assert "/cleanup" in bot.cleanup_hint() and "skip 2" in bot.cleanup_hint()


def test_undocleanup_command(tmp_path, monkeypatch):
    cleanup_setup(tmp_path, monkeypatch)
    sent = []
    class Msg:
        async def reply_text(self, t, reply_markup=None): sent.append(t)
    upd = types.SimpleNamespace(message=Msg(), effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.undo_cleanup_cmd(upd, None))
    assert "Nothing to undo" in sent[0]
    ctx = types.SimpleNamespace(user_data={})
    show_cleanup(ctx)
    replies, _ = press_cleanup("cleanup:yes", ctx)
    assert "/undo " in replies[0] and len(bot.processor.open_actions()) == 1
    asyncio.run(bot.undo_cleanup_cmd(upd, None))
    assert "Put back 2 of 2" in sent[1] and len(bot.processor.open_actions()) == 3
    assert first_matching_handler("/undo") is not None
    assert first_matching_handler("/undocleanup") == first_matching_handler("/undo")   # old name works


# ---- nudge with details, Get prompt, save one do one ---------------------------------------

def two_notes(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    base = {"category": "tech", "summary": "About memory", "resources": [], "tags": [], "claims": [],
            "quote": "", "lesson": "", "habit": ""}
    bot.processor.save_note({**base, "title": "Memory tools", "key_points": ["Stored as Markdown", "Works offline"],
                             "resources": [{"name": "Mem", "link": "https://github.com/a/mem"}],
                             "action_items": [{"text": "Ask Claude to set up memory",
                                               "kind": "ai"}]}, "t", "s", "https://x/1")
    return bot.processor.open_actions()[0]


def test_nudge_shows_link_points_and_buttons(tmp_path, monkeypatch):
    action = two_notes(tmp_path, monkeypatch)
    text, markup = bot.nudge_message(action, "☀️ Morning")
    assert "🤖 Ask Claude to set up memory" in text and "🔥" not in text and "🔗 Link: https://github.com/a/mem" in text
    assert "• Stored as Markdown" in text and "• Works offline" in text
    labels = [b.text for row in markup.inline_keyboard for b in row]
    assert "📖 Open note" in labels and "🤖 Get prompt" in labels
    assert all(len(b.callback_data.encode()) <= 64 for row in markup.inline_keyboard for b in row)


def test_nudge_has_no_prompt_button_for_a_habit(tmp_path, monkeypatch):
    action = two_notes(tmp_path, monkeypatch)
    action["kind"] = "habit"
    labels = [b.text for row in bot.nudge_message(action, "hi")[1].inline_keyboard for b in row]
    assert "📖 Open note" in labels and "🤖 Get prompt" not in labels


def press_nudge(data):
    sent, edits = [], []
    async def answer(): pass
    async def reply_text(t, reply_markup=None): sent.append(t)
    async def edit_message_text(t, reply_markup=None): edits.append(t)
    query = types.SimpleNamespace(data=data, answer=answer, edit_message_text=edit_message_text,
                                  message=types.SimpleNamespace(reply_text=reply_text))
    upd = types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.nudge_button_pressed(upd, None))
    return sent, edits


def test_open_note_and_get_prompt_buttons_keep_the_nudge(tmp_path, monkeypatch):
    action = two_notes(tmp_path, monkeypatch)
    aid = bot.processor.action_id(action)
    sent, edits = press_nudge(f"nudge:note:{aid}")
    assert "## Key points" in sent[0] and not edits
    sent, edits = press_nudge(f"nudge:prompt:{aid}")
    assert "Copy" in sent[0] and sent[1].startswith("ACT AS:") and "Ask Claude to set up memory" in sent[1]
    assert not edits and len(bot.processor.open_actions()) == 1          # nothing was ticked


def test_prompt_command_uses_the_numbers_you_saw(tmp_path, monkeypatch):
    two_notes(tmp_path, monkeypatch)
    sent = []
    class Msg:
        async def reply_text(self, t, reply_markup=None): sent.append(t)
    upd = types.SimpleNamespace(message=Msg(), effective_user=types.SimpleNamespace(id=1))
    ctx = types.SimpleNamespace(args=["1"], user_data={})
    asyncio.run(bot.prompt_cmd(upd, ctx))
    assert sent[1].startswith("ACT AS:")
    sent.clear()
    asyncio.run(bot.prompt_cmd(upd, types.SimpleNamespace(args=[], user_data={})))
    assert "/prompt 3" in sent[0]
    sent.clear()
    asyncio.run(bot.prompt_cmd(upd, types.SimpleNamespace(args=["9"], user_data={})))
    assert "can't find" in sent[0]
    assert first_matching_handler("/prompt 1") is not None


def test_save_one_do_one_message_after_a_new_note(tmp_path, monkeypatch):
    old = two_notes(tmp_path, monkeypatch)
    path, data = saved_note(tmp_path, monkeypatch, ["Fresh action"])
    replies = []
    async def edit_text(t, **kw): pass
    async def reply_text(t, reply_markup=None): replies.append((t, reply_markup))
    status = types.SimpleNamespace(edit_text=edit_text, reply_text=reply_text)
    asyncio.run(bot.send_note_reply(status, data, path))
    text, markup = replies[0]
    assert "not ticked any action for 7 days" in text and "Ask Claude to set up memory" in text
    assert [b.text for b in markup.inline_keyboard[0]] == ["✅ Done", "❌ Drop it", "📖 Open note"]
    asyncio.run(bot.send_note_reply(status, data, path))                   # same day: not again
    assert len(replies) == 1


# ---- usage counter ----------------------------------------------------------------------------

def test_usage_name():
    assert bot.usage_name("/todo high") == "todo"
    assert bot.usage_name("/Todo@Reel_bot") == "todo"
    assert bot.usage_name("/weekly.") == "weekly"
    assert bot.usage_name("https://www.instagram.com/reel/abc/") == "(link)"
    assert bot.usage_name("what did I save about AI?") == "(chat)"


def test_count_use_counts_the_name_only(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    bot.TOKEN = "123:ABC"
    ctx = types.SimpleNamespace(application=bot.build_app())
    for text in ("/ask my secret question", "/tdoo", "/makeitup now"):   # typos are not counted
        upd = types.SimpleNamespace(message=types.SimpleNamespace(text=text),
                                    effective_user=types.SimpleNamespace(id=1))
        asyncio.run(bot.count_use(upd, ctx))
    assert bot.processor.load_state()["usage"] == {"ask": 1}
    assert "secret" not in str(bot.processor.load_state())
    assert "1× /ask" in bot.processor.usage_text()
    assert first_matching_handler("/usage") is not None


def test_usage_lists_never_used_commands(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    bot.processor.count_usage("todo")
    bot.processor.count_usage("tdoo")                  # an old count of a typo is not shown
    bot.TOKEN = "123:ABC"
    sent = []
    async def reply_text(text, **k):
        sent.append(text)
    upd = types.SimpleNamespace(message=types.SimpleNamespace(reply_text=reply_text),
                                effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.usage(upd, types.SimpleNamespace(application=bot.build_app())))
    unused = sent[0].split("candidates to hide:\n")[1].split()
    assert "/usage" in unused and "/todo" not in unused
    assert not {"/retag", "/stats", "/remember", "/remind", "/undocleanup"} & set(unused)   # gone or old names
    assert "tdoo" not in sent[0] and "1× /todo" in sent[0]


def test_same_command_within_a_minute_runs_once(monkeypatch):
    bot._last_command.clear()
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    clock = [1000.0]
    monkeypatch.setattr(bot.time, "monotonic", lambda: clock[0])
    replies = []
    async def reply_text(text, **k):
        replies.append(text)
    def send(text):
        upd = types.SimpleNamespace(message=types.SimpleNamespace(text=text, reply_text=reply_text),
                                    effective_chat=types.SimpleNamespace(id=1),
                                    effective_user=types.SimpleNamespace(id=1))
        try:
            asyncio.run(bot.skip_repeat(upd, None))
            return "ran"
        except bot.ApplicationHandlerStop:
            return "skipped"
    assert send("/weekly") == "ran"
    assert send("/weekly.") == "skipped"                 # the same command, a moment later
    assert replies == ["Already sent above ☝️"]     # not silent
    assert send("/done 2") == "ran" and send("/done 3") == "ran"   # other words: runs
    clock[0] += 61
    assert send("/done 3") == "ran"                      # a minute later: runs again


# ---- "Already saved" warning with a Save again button ------------------------------

def run_link(tmp_path, monkeypatch, url):
    """Paste a link. Returns (replies, downloads, user_data)."""
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    (tmp_path / "2026-11-14_2106_x.md").write_text(
        "# X\n- Source: https://www.instagram.com/reel/ABC/\n", encoding="utf-8")
    downloads, replies = [], []
    async def fake_link(status, u, user_data=None): downloads.append(u)
    monkeypatch.setattr(bot, "note_from_link", fake_link)
    async def reply(text, reply_markup=None):
        replies.append((text, reply_markup))
    msg = types.SimpleNamespace(text=url, reply_text=reply)
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1))
    ctx = types.SimpleNamespace(user_data={})
    asyncio.run(bot.handle_link(upd, ctx))
    return replies, downloads, ctx.user_data


def test_new_link_is_downloaded(tmp_path, monkeypatch):
    replies, downloads, _ = run_link(tmp_path, monkeypatch, "https://www.instagram.com/reel/NEW/")
    assert downloads == ["https://www.instagram.com/reel/NEW/"]
    assert not any("Already saved" in t for t, _ in replies)


@pytest.mark.parametrize("url", ["https://www.instagram.com/reel/ABC/",
                                 "https://www.instagram.com/reel/ABC?igsh=zz9&utm_source=x"])
def test_same_link_warns_with_save_again_button(tmp_path, monkeypatch, url):
    replies, downloads, data = run_link(tmp_path, monkeypatch, url)
    assert downloads == []                                  # nothing downloaded
    text, markup = replies[0]
    assert text.startswith("📌 Already saved\n📝 X\n📄 2026-11-14_2106_x.md\n"
                           "🕒 Saved 14 Nov 2026, 21:06\n📁 In the notes folder")
    assert [b.callback_data for b in markup.inline_keyboard[0]] == ["again:yes", "again:show", "again:no"]
    assert data["save_again_url"] == url and data["save_again_when"] == "14 Nov 2026, 21:06"


def test_already_saved_says_pending_folder(tmp_path, monkeypatch):
    monkeypatch.setattr(bot.processor, "PENDING_DIR", tmp_path / "pending")
    (tmp_path / "pending").mkdir()
    (tmp_path / "pending" / "2026-11-20_0905_y.md").write_text(
        "# Y\n- Source: https://www.instagram.com/reel/PEN/\n", encoding="utf-8")
    replies, downloads, _ = run_link(tmp_path, monkeypatch, "https://www.instagram.com/reel/PEN/")
    assert downloads == [] and "📁 In the pending folder" in replies[0][0]


def press_save_again(monkeypatch, answer, user_data):
    """Press a button on the warning. Returns (downloads, edits, sent messages)."""
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    downloads, edits, sent = [], [], []
    async def fake_link(status, u): downloads.append(u)
    monkeypatch.setattr(bot, "note_from_link", fake_link)
    async def edit(t, reply_markup=None): edits.append((t, reply_markup))
    async def send(t, reply_markup=None, **kw): sent.append((t, reply_markup))
    async def ok(): pass
    query = types.SimpleNamespace(data=answer, answer=ok, edit_message_text=edit,
                                  message=types.SimpleNamespace(reply_text=send))
    upd = types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.save_again_pressed(upd, types.SimpleNamespace(user_data=user_data)))
    return downloads, edits, sent


def saved_data(tmp_path, body="# X\n- Source: https://x.com/a/status/1\n"):
    note = tmp_path / "2026-11-14_2106_x.md"
    note.write_text(body, encoding="utf-8")
    return {"save_again_url": "https://x.com/a/status/1", "save_again_path": str(note),
            "save_again_when": "14 Nov 2026, 21:06"}


def test_save_again_downloads(tmp_path, monkeypatch):
    downloads, _, _ = press_save_again(monkeypatch, "again:yes", saved_data(tmp_path))
    assert downloads == ["https://x.com/a/status/1"]


def test_save_again_cancel_says_which_note_was_kept(tmp_path, monkeypatch):
    data = saved_data(tmp_path)
    downloads, edits, _ = press_save_again(monkeypatch, "again:no", data)
    assert downloads == [] and data == {}
    assert edits[0][0] == "Kept the old note: 2026-11-14_2106_x.md, saved 14 Nov 2026, 21:06. Nothing downloaded."


FULL_NOTE = ("# Tip\n- Source: https://x.com/a/status/1\n\n## Summary\nShort summary.\n\n"
             "## Key points\n- One\n\n## Resources\n- Strix https://github.com/u/strix\n\n"
             "## Action items\n- [ ] Try it\n\n## Transcript\nthe whole transcript\n\n"
             "## On-screen text\nscreen words\n")


def test_show_old_note_is_short_with_a_full_note_button(tmp_path, monkeypatch):
    data = saved_data(tmp_path, FULL_NOTE)
    downloads, edits, sent = press_save_again(monkeypatch, "again:show", data)
    assert downloads == [] and edits == [] and len(sent) == 1
    text, markup = sent[0]
    assert text == ("# Tip\n## Summary\nShort summary.\n\n## Key points\n- One\n\n"
                    "## Resources\n- Strix https://github.com/u/strix\n\n## Action items\n- [ ] Try it")
    assert "Transcript" not in text and "screen words" not in text
    assert markup.inline_keyboard[0][0].callback_data == "again:full"
    assert data["save_again_url"]                           # Save again still works after this


def test_full_note_button_sends_transcript_and_screen_text(tmp_path, monkeypatch):
    _, _, sent = press_save_again(monkeypatch, "again:full", saved_data(tmp_path, FULL_NOTE))
    text = "\n".join(t for t, _ in sent)
    assert "the whole transcript" in text and "screen words" in text
    assert all(m is None for _, m in sent)                  # no more buttons


def test_full_note_splits_a_long_note(tmp_path, monkeypatch):
    body = "# Long\n## Transcript\n" + "word " * 2000 + "\n" + "\n".join(f"- point {i}" for i in range(400))
    _, _, sent = press_save_again(monkeypatch, "again:full", saved_data(tmp_path, body))
    assert len(sent) > 1 and all(len(t) <= 4096 for t, _ in sent)
    assert "".join(t for t, _ in sent).replace("\n", "") == body.replace("\n", "")   # nothing lost


def test_show_old_note_when_file_is_missing_offers_save_again(tmp_path, monkeypatch):
    data = saved_data(tmp_path)
    Path(data["save_again_path"]).unlink()
    _, edits, sent = press_save_again(monkeypatch, "again:show", data)
    text, markup = edits[0]
    assert sent == [] and "moved or is missing: 2026-11-14_2106_x.md" in text
    assert markup.inline_keyboard[0][0].callback_data == "again:yes"


def test_tools_command_says_when_there_are_none(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    monkeypatch.setattr(bot.processor, "all_tools", lambda: [])
    replies = []
    async def reply(text, **kw): replies.append(text)
    upd = types.SimpleNamespace(message=types.SimpleNamespace(reply_text=reply),
                                effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.tools(upd, None))
    assert replies == ["🧰 No tools found in your notes yet."]


@pytest.mark.parametrize("args,shown", [([], {"Strix", "Fable 5.2", "Claude"}),
                                        (["all"], {"Strix", "Fable 5.2", "Claude", "Python", "NVIDIA"})])
def test_tools_shows_tool_model_repo_and_all_shows_everything(monkeypatch, args, shown):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    monkeypatch.setattr(bot.processor, "all_tools", lambda: [
        ("Claude", "https://claude.ai", 3, "tool"), ("Strix", "https://github.com/u/strix", 2, "repo"),
        ("Fable 5.2", "No repo found", 2, "model"), ("Python", "https://www.python.org", 1, "language"),
        ("NVIDIA", "No repo found", 1, "company")])
    replies = []
    async def reply(text, **kw): replies.append(text)
    upd = types.SimpleNamespace(message=types.SimpleNamespace(reply_text=reply),
                                effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.tools(upd, types.SimpleNamespace(args=args)))
    text = "\n".join(replies)
    assert {n for n in ("Strix", "Fable 5.2", "Claude", "Python", "NVIDIA") if n in text} == shown
    assert ("[language]" in text) == bool(args)
    if args:
        assert text.startswith("🧰 Everything in your notes: 5\n"
                               "tool 1, model 1, repo 1, language 1, course 0, company 1, channel 0, other 0\n")
    else:
        assert text.startswith("🧰 Tools in your notes: 3\n")


def test_reply_says_when_a_default_action_was_added(tmp_path):
    data = {"title": "T", "category": "tech", "summary": "s", "key_points": [], "resources": [],
            "action_items": [{"text": "Review this note", "priority": "normal", "kind": "lookup"}],
            "default_action": True}
    assert "⚠️ No action found, added a default" in bot.format_reply(data, tmp_path / "n.md")
    data.pop("default_action")
    assert "No action found" not in bot.format_reply(data, tmp_path / "n.md")


def _lock_update(text, user=5):
    replies = []

    async def reply_text(t, **k):
        replies.append(t)
    msg = types.SimpleNamespace(text=text, reply_text=reply_text)
    return types.SimpleNamespace(effective_message=msg, callback_query=None,
                                 effective_user=types.SimpleNamespace(id=user)), replies


def test_no_id_set_only_start_works(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "")
    upd, replies = _lock_update("/start")
    asyncio.run(bot.setup_lock(upd, None))            # /start passes through
    assert replies == []
    asyncio.run(bot.start(types.SimpleNamespace(message=upd.effective_message,
                                                effective_user=upd.effective_user), None))
    assert "5" in replies[0]                          # it shows your ID
    for text in ("/search x", "hello", None):
        upd, replies = _lock_update(text)
        with pytest.raises(bot.ApplicationHandlerStop):
            asyncio.run(bot.setup_lock(upd, None))
        assert replies == ["Set ALLOWED_USER_ID first. Send /start to see your ID."]
    assert not bot.is_allowed(upd)


def test_id_set_lets_only_that_user_in(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "5")
    upd, replies = _lock_update("/search x")
    asyncio.run(bot.setup_lock(upd, None))            # the lock is off
    assert replies == [] and bot.is_allowed(upd)
    assert not bot.is_allowed(_lock_update("/search x", user=6)[0])


def test_weekly_review_writes_weekly_md(tmp_path, monkeypatch):
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    (tmp_path / "2026-11-10_0900_a.md").write_text("# A\n\n## Action items\n- [ ] [open] Learn Pandas\n",
                                                   encoding="utf-8")
    sent = []

    async def send_message(chat_id, text, reply_markup=None):
        sent.append(text)

    ctx = types.SimpleNamespace(job=types.SimpleNamespace(chat_id=1),
                                application=types.SimpleNamespace(user_data={1: {}}),
                                bot=types.SimpleNamespace(send_message=send_message))
    asyncio.run(bot.weekly_digest(ctx))
    weekly = (tmp_path / "WEEKLY.md").read_text(encoding="utf-8")
    assert weekly.startswith("# Weekly review") and "Learn Pandas" in weekly and "Learn Pandas" in sent[0]
    assert "🩺 Health problems:" in sent[0] and "❌ Ollama: not running" in sent[0]   # no Ollama in tests
    assert [a["action"] for a in bot.processor.open_actions()] == ["Learn Pandas"]   # not a note


def test_delete_asks_first_then_moves_the_note(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    moved = []
    monkeypatch.setattr(bot.processor, "delete_note", lambda path: moved.append(path))
    note = tmp_path / "2026-11-10_0900_a.md"
    note.write_text("# A\n", encoding="utf-8")
    msg = FakeMessage("/delete 1")
    user_data = {"last_results": [str(note)]}
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.delete_cmd(upd, types.SimpleNamespace(args=["1"], user_data=user_data)))
    assert "Delete this note?" in msg.replies[-1] and moved == []
    edited = []

    async def answer():
        pass

    async def edit(text):
        edited.append(text)

    for data in ("del:no", "del:yes"):
        user_data["delete_path"] = str(note)
        query = types.SimpleNamespace(data=data, answer=answer, edit_message_text=edit)
        asyncio.run(bot.delete_button_pressed(
            types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1)),
            types.SimpleNamespace(user_data=user_data)))
    assert edited[0] == "OK, nothing deleted." and "Deleted" in edited[1] and moved == [note]


def test_screenshot_save_failure_says_send_it_again(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")

    def broken(*a):
        raise OSError("disk full")

    monkeypatch.setattr(bot.processor, "save_note", broken)
    bot._held_shots["k"] = {"held": ("t", "s", "screenshot", "en", "")}
    edited = []

    async def answer():
        pass

    async def edit(text):
        edited.append(text)

    query = types.SimpleNamespace(data="shot:save:k", answer=answer, edit_message_text=edit)
    asyncio.run(bot.shot_button_pressed(
        types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1)),
        types.SimpleNamespace(user_data={})))
    assert edited == ["Could not save, please send it again."]


def test_note_and_delete_without_notes_first_use_the_newest_notes(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    monkeypatch.setattr(bot.processor, "NOTES_DIR", tmp_path)
    (tmp_path / "2026-11-10_0900_old.md").write_text("# Old one\n", encoding="utf-8")
    (tmp_path / "2026-11-11_0900_new.md").write_text("# New one\n", encoding="utf-8")
    msg = FakeMessage("/note 1")
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.note(upd, types.SimpleNamespace(args=["1"], user_data={})))   # after a restart
    assert msg.replies[-1].startswith("# New one")
    user_data = {}
    asyncio.run(bot.delete_cmd(upd, types.SimpleNamespace(args=["2"], user_data=user_data)))
    assert "Old one" in msg.replies[-1] and user_data["delete_path"].endswith("old.md")


def test_yes_delete_names_the_note_and_gone_only_when_gone(tmp_path, monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    monkeypatch.setattr(bot.processor, "delete_note", lambda path: path.unlink())
    note = tmp_path / "2026-11-10_0900_a.md"
    note.write_text("# My Tip\n", encoding="utf-8")
    edited = []

    async def answer():
        pass

    async def edit(text):
        edited.append(text)

    def press(user_data):
        query = types.SimpleNamespace(data="del:yes", answer=answer, edit_message_text=edit)
        asyncio.run(bot.delete_button_pressed(
            types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1)),
            types.SimpleNamespace(user_data=user_data)))

    press({"delete_path": str(note)})
    press({"delete_path": str(note)})
    press({})
    assert edited == ["🗑️ Deleted: My Tip. /undelete brings it back.",
                      "That note is gone already. Run /notes again.", "Please send /delete again."]


# ---- /ask: grouped answer, Open buttons, split -------------------------------------------

def run_ask(monkeypatch, result):
    monkeypatch.setattr(bot.processor, "answer_question", lambda q: result)
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    sent = []
    async def edit_text(t, **kw): sent.append((t, kw.get("reply_markup")))
    async def reply_text(t, **kw):
        if t.startswith("🤔"):
            return types.SimpleNamespace(edit_text=edit_text)
        sent.append((t, kw.get("reply_markup")))
    upd = types.SimpleNamespace(message=types.SimpleNamespace(reply_text=reply_text),
                                effective_user=types.SimpleNamespace(id=1),
                                effective_chat=types.SimpleNamespace(id=1))
    ctx = types.SimpleNamespace(args=["which", "tools?"], user_data={})
    asyncio.run(bot.ask(upd, ctx))
    return sent, ctx


def group(path, says="It says this.", actions=("Install it",)):
    return {"path": path, "title": "Claude Memory", "date": "2026-11-13", "says": says,
            "actions": list(actions)}


def test_ask_shows_groups_actions_and_open_buttons(tmp_path, monkeypatch):
    a, b = tmp_path / "a.md", tmp_path / "b.md"
    sent, ctx = run_ask(monkeypatch, ("ok", [group(a), group(b, actions=())]))
    assert len(sent) == 1
    text, buttons = sent[0]
    assert "1. Claude Memory  (2026-11-13)\nIt says this.\n   To do:\n   • Install it" in text
    assert "2. Claude Memory" in text and text.count("To do:") == 1
    assert [x.callback_data for x in buttons.inline_keyboard[0]] == ["srch:open:1", "srch:open:2"]
    assert ctx.user_data["last_results"] == [str(a), str(b)]    # what the Open buttons read


@pytest.mark.parametrize("status", ["no_notes", "not_found", "ai_off"])
def test_ask_no_answer_messages(monkeypatch, status):
    sent, ctx = run_ask(monkeypatch, (status, []))
    assert sent == [(bot.ASK_MESSAGES[status], None)] and "last_results" not in ctx.user_data
    assert "No matching notes found" in bot.ASK_MESSAGES["no_notes"]
    assert "Ollama" in bot.ASK_MESSAGES["ai_off"]


def test_ask_long_reply_is_split_and_buttons_go_last(tmp_path, monkeypatch):
    groups = [group(tmp_path / f"{n}.md", says="x" * 1500) for n in range(4)]
    sent, _ = run_ask(monkeypatch, ("ok", groups))
    assert len(sent) > 1 and all(len(t) <= 4000 for t, _ in sent)
    assert [m is not None for _, m in sent] == [False] * (len(sent) - 1) + [True]
    assert sum(t.count("x" * 1500) for t, _ in sent) == 4                    # nothing lost


def test_command_clean_up_old_names_and_removed_commands():
    assert first_matching_handler("/remember") == first_matching_handler("/quiz")
    assert first_matching_handler("/remind 1 friday") == first_matching_handler("/due 1 friday")
    assert first_matching_handler("/undocleanup") == first_matching_handler("/undo")
    unknown = first_matching_handler("/not_a_command")
    assert first_matching_handler("/stats") == unknown and first_matching_handler("/retag") == unknown
    listed = {line.split(" - ")[0] for line in
              open(bot.Path(bot.__file__).with_name("botfather-commands.txt"), encoding="utf-8")}
    assert not {"stats", "retag", "remember", "remind", "undocleanup"} & listed and "undo" in listed


def test_quiet_hours(monkeypatch):
    q = bot.processor.in_quiet_hours
    assert q((23, 0), (22, 0), (7, 0)) and q((6, 59), (22, 0), (7, 0))
    assert not q((7, 0), (22, 0), (7, 0)) and not q((12, 0), (22, 0), (7, 0))
    assert q((13, 30), (13, 0), (14, 0)) and not q((14, 0), (13, 0), (14, 0))
    monkeypatch.setattr(bot, "QUIET_HOURS", "22:00-07:00")
    assert bot.quiet_hours() == ((22, 0), (7, 0))
    for wrong in ("off", "22:00", "late-early"):
        monkeypatch.setattr(bot, "QUIET_HOURS", wrong)
        assert bot.quiet_hours() is None


def test_quiet_hours_hold_back_a_missed_nudge(tmp_path, monkeypatch):
    calls = catch_up_setup(tmp_path, monkeypatch, {"nudge": "2000-01-01"})
    monkeypatch.setattr(bot, "QUIET", ((0, 0), (23, 59)))
    monkeypatch.setattr(bot.processor, "in_quiet_hours", lambda *a: True)
    asyncio.run(bot.run_due_jobs(None))
    assert calls == [] and bot.processor.load_sent_jobs()["nudge"] == "2000-01-01"
    monkeypatch.setattr(bot.processor, "in_quiet_hours", lambda *a: False)
    asyncio.run(bot.run_due_jobs(None))                  # after quiet hours it goes out
    assert calls == ["nudge"]
