"""/add task, /add note, and the ➕ To-do button for Other ideas."""
import asyncio
import os
import sys
import types
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")
import bot  # noqa: E402
import processor as p  # noqa: E402


@pytest.fixture
def folder(tmp_path, monkeypatch):
    f = tmp_path / "drive"
    f.mkdir()
    monkeypatch.setattr(p, "NOTES_DIR", f)
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    return f


def send_add(text):
    replies = []
    async def reply_text(t, reply_markup=None): replies.append(t)
    upd = types.SimpleNamespace(message=types.SimpleNamespace(text=text, reply_text=reply_text),
                                effective_user=types.SimpleNamespace(id=1))
    ctx = types.SimpleNamespace(user_data={}, args=text.split()[1:])
    asyncio.run(bot.add(upd, ctx))
    return replies[0], ctx


def test_add_task_goes_into_one_my_to_dos_note(folder):
    reply, _ = send_add("/add task Call Sam")
    assert "To-do added: Call Sam" in reply
    send_add("/add task Buy milk")
    [note] = p.note_paths(folder)
    assert note.name.endswith("_my-to-dos.md")
    text = note.read_text(encoding="utf-8")
    assert "- [ ] [open] " in text and "\n\n## Action items\n" in text
    assert [a["action"] for a in p.open_actions()] == ["Call Sam", "Buy milk"]
    assert "My to-dos | other | open 2, done 0" in (folder / "INDEX.md").read_text(encoding="utf-8")


def test_add_note_uses_the_bot_note_format(folder):
    reply, ctx = send_add("/add note Zebra facts | Stripes help them hide.")
    assert reply.startswith("📝 Note saved: Zebra facts")
    [note] = p.note_paths(folder)
    assert ctx.user_data["last_results"] == [str(note)]
    lines = note.read_text(encoding="utf-8").split("\n")
    assert lines[0] == "# Zebra facts"
    assert [ln.split(":")[0] for ln in lines[2:4]] == ["- Date", "- Category"]
    assert "\n\n## Summary\nStripes help them hide.\n" in "\n".join(lines)
    assert [r["title"] for r in p.search_notes("stripes")] == ["Zebra facts"]
    assert "Zebra facts" in (folder / "INDEX.md").read_text(encoding="utf-8")


def test_add_task_on_two_lines_stays_one_to_do(folder):
    send_add("/add task Call Sam\nand Ann")
    assert [a["action"] for a in p.open_actions()] == ["Call Sam and Ann"]


@pytest.mark.parametrize("text", ["/add", "/add task", "/add note No bar here", "/add note | body",
                                  "/add note Title |", "/add thing x"])
def test_add_bad_format_gives_the_usage_line(folder, text):
    reply, _ = send_add(text)
    assert reply == bot.ADD_USAGE
    assert p.note_paths(folder) == []


IDEAS_NOTE = ("# Tip\n\n- Date: 2026-11-05 10:00\n- Category: tech\n\n## Summary\nS\n\n"
              "## Action items\n- [ ] [open] Main one\n\n## Other ideas\n- Try idea A\n- Try idea B\n\n"
              "## Transcript\nwords\n")


def press_idea(data):
    replies = []
    async def answer(): pass
    async def reply_text(t): replies.append(t)
    query = types.SimpleNamespace(data=data, answer=answer,
                                  message=types.SimpleNamespace(reply_text=reply_text))
    upd = types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.idea_button_pressed(upd, None))
    return replies[0]


def idea_buttons(path):
    sent = []
    async def reply_text(t, reply_markup=None): sent.append(reply_markup)
    asyncio.run(bot.send_note(types.SimpleNamespace(message=types.SimpleNamespace(reply_text=reply_text)), path))
    return [row[0].callback_data for row in sent[0].inline_keyboard] if sent[0] else []


def test_idea_button_moves_the_idea_into_action_items(folder):
    path = folder / "2026-11-05_1000_tip.md"
    path.write_text(IDEAS_NOTE, encoding="utf-8")
    first, second = idea_buttons(path)
    assert all(len(d.encode()) <= 64 for d in (first, second))
    assert "Added to your to-dos: Try idea A" in press_idea(first)
    text = path.read_text(encoding="utf-8")
    assert "## Action items\n- [ ] [open] Main one\n- [ ] [open] " in text           # kind icon may follow
    assert "Try idea A\n\n## Other ideas\n- Try idea B\n" in text
    assert "Try idea A" in [a["action"] for a in p.open_actions()]
    assert "open 2, done 0" in (folder / "INDEX.md").read_text(encoding="utf-8")
    press_idea(second)                                            # the last idea: heading goes too
    text = path.read_text(encoding="utf-8")
    assert "## Other ideas" not in text and "Try idea B\n\n## Transcript" in text
    assert idea_buttons(path) == []


def test_idea_button_pressed_twice_says_already_moved(folder):
    path = folder / "2026-11-05_1000_tip.md"
    path.write_text(IDEAS_NOTE, encoding="utf-8")
    first, _ = idea_buttons(path)
    press_idea(first)
    before = path.read_text(encoding="utf-8")
    assert "already on your to-do list" in press_idea(first)
    assert path.read_text(encoding="utf-8") == before
