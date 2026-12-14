"""/topic: one cheat sheet from the newest notes with one tag."""
import asyncio
import types

import bot
import processor as p
import pytest
import requests


@pytest.fixture
def notes(tmp_path, monkeypatch):
    folder = tmp_path / "notes"
    folder.mkdir()
    monkeypatch.setattr(p, "NOTES_DIR", folder)
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    return folder


def write(folder, name, title, tags, points="- A point"):
    (folder / name).write_text(f"# {title}\n- Tags: {tags}\n\n## Key points\n{points}\n\n"
                               "## Transcript\nsecret transcript words\n", encoding="utf-8")


SHEET = {"main_ideas": ["Use skills", "Keep memory"], "tools": ["claude-mem"],
         "next_step": "Install claude-mem"}


def test_sheet_uses_the_8_newest_notes_and_lists_sources(notes, monkeypatch):
    for day in range(1, 11):
        write(notes, f"2026-11-{day:02d}_0900_n.md", f"Note {day}", "#claude", f"- Point {day}")
    write(notes, "2026-11-20_0900_x.md", "Other", "#python")
    prompts = []
    monkeypatch.setattr(p, "ask_ollama_json", lambda prompt, schema, timeout: prompts.append(prompt) or SHEET)
    status, sheet, sources = p.topic_sheet("#Claude")
    assert status == "ok" and sheet == {**SHEET, "claims": []}
    assert [s["title"] for s in sources] == [f"Note {d}" for d in range(10, 2, -1)]   # 8, newest first
    assert sources[0]["date"] == "2026-11-10"
    assert "Point 10" in prompts[0] and "Point 2" not in prompts[0] and "Other" not in prompts[0]
    assert "secret transcript" not in prompts[0]                 # key points only, not the transcript


def test_unknown_tag_does_not_ask_the_ai(notes, monkeypatch):
    monkeypatch.setattr(p, "ask_ollama_json", lambda *a, **k: pytest.fail("AI asked"))
    assert p.topic_sheet("nothing") == ("no_notes", {}, [])


@pytest.mark.parametrize("reply,status", [({}, "not_found"), ({"main_ideas": [" "]}, "not_found")])
def test_empty_ai_answer(notes, monkeypatch, reply, status):
    write(notes, "2026-11-01_0900_a.md", "A", "#claude")
    monkeypatch.setattr(p, "ask_ollama_json", lambda *a, **k: reply)
    assert p.topic_sheet("claude")[0] == status


def test_ai_down(notes, monkeypatch):
    write(notes, "2026-11-01_0900_a.md", "A", "#claude")

    def down(*a, **k):
        raise requests.ConnectionError("off")
    monkeypatch.setattr(p, "ask_ollama_json", down)
    assert p.topic_sheet("claude")[0] == "ai_off"


# ---- bot ----------------------------------------------------------------------------------------

class Msg:
    def __init__(self):
        self.replies, self.markups = [], []

    async def reply_text(self, text, reply_markup=None, **kw):
        self.replies.append(text)
        self.markups.append(reply_markup)
        return self

    async def edit_text(self, text, reply_markup=None, **kw):
        self.replies[-1] = text
        self.markups[-1] = reply_markup


def run(args, monkeypatch, result=None):
    if result is not None:
        monkeypatch.setattr(p, "topic_sheet", lambda tag: result)
    msg = Msg()
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1),
                                effective_chat=types.SimpleNamespace(id=1))
    ctx = types.SimpleNamespace(args=args, user_data={})
    asyncio.run(bot.topic(upd, ctx))
    return msg, ctx


def test_bot_shows_sheet_sources_and_open_buttons(notes, monkeypatch, tmp_path):
    sources = [{"path": tmp_path / f"{n}.md", "title": f"Note {n}", "date": "2026-11-0" + str(n)}
               for n in range(1, 6)]
    msg, ctx = run(["#Claude"], monkeypatch, ("ok", SHEET, sources))
    text = msg.replies[-1]
    assert text.startswith("📚 #claude cheat sheet")
    assert "• Use skills" in text and "Tools: claude-mem" in text and "Next step: Install claude-mem" in text
    assert "From 5 note(s):" in text and "5. Note 5  (2026-11-05)" in text
    rows = msg.markups[-1].inline_keyboard
    assert [len(r) for r in rows] == [4, 1] and rows[0][0].callback_data == "srch:open:1"
    assert ctx.user_data["last_results"] == [str(s["path"]) for s in sources]


@pytest.mark.parametrize("result,words", [
    (("no_notes", {}, []), "No notes tagged #nope"),
    (("ai_off", {}, []), "local AI is off"),
    (("not_found", {}, []), "don't answer"),
])
def test_bot_short_replies(notes, monkeypatch, result, words):
    msg, _ = run(["nope"], monkeypatch, result)
    assert words in msg.replies[-1]


def test_topic_alone_shows_tag_buttons(notes, monkeypatch):
    write(notes, "2026-11-01_0900_a.md", "A", "#claude")
    msg, _ = run([], monkeypatch)
    assert "Pick a tag" in msg.replies[-1]
    assert msg.markups[-1].inline_keyboard[0][0].callback_data == "topic:claude"


def test_topic_alone_with_no_tags(notes, monkeypatch):
    msg, _ = run([], monkeypatch)
    assert msg.replies[-1].startswith("No tags yet")
