"""/redo (normal and fast) replaces the note in place, and INDEX.md, DONE.md and the search index follow."""
import asyncio
import json
import os
import types
from datetime import datetime

import pytest

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import bot  # noqa: E402
import processor as p  # noqa: E402

OLD = datetime(2026, 10, 5, 9, 30)


@pytest.fixture
def folder(tmp_path, monkeypatch):
    f = tmp_path / "drive"
    f.mkdir()
    monkeypatch.setattr(p, "NOTES_DIR", f)
    monkeypatch.setattr(p, "enrich_with_github", lambda r, c, t: r)
    monkeypatch.setattr(p, "embed", lambda texts, prefix: [[float(len(t))] for t in texts])   # fake embedder
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    return f


def data(title, summary, actions):
    return {"title": title, "category": "tech", "summary": summary, "key_points": ["k"], "resources": [],
            "tags": ["python"], "claims": [], "quote": "", "lesson": "", "habit": "",
            "action_items": p.clean_actions(list(actions))}


def old_note():
    path = p.save_note(data("Old Title", "old summary", ["Read the docs", "Write a test"]),
                       "saved transcript", "saved screen", "https://www.instagram.com/reel/ABC/", saved_at=OLD)
    p.complete_actions([n for n, a in enumerate(p.open_actions(), 1) if a["action"] == "Read the docs"], "x")
    p.sync_search_index()
    return path


def check_replaced(folder, path):
    assert [x.name for x in p.note_paths(folder)] == [path.name]           # same name, no second copy
    assert not list(folder.glob("*.redo")) and not list(folder.glob("*.tmp"))
    text = path.read_text(encoding="utf-8")
    assert text.startswith("# New Title") and "- [x] [done] 🔗 Read the docs" in text
    index = (folder / "INDEX.md").read_text(encoding="utf-8")
    assert "New Title" in index and "Old Title" not in index and index.count("\n- ") == 1
    assert "| Read the docs | New Title" in (folder / "DONE.md").read_text(encoding="utf-8")
    entries = json.loads(p.SEARCH_INDEX_FILE.read_text(encoding="utf-8"))["notes"]
    assert list(entries) == [path.name] and entries[path.name]["title"] == "New Title"


def press(answer, path, message=None):
    edits = []

    async def edit(t, **k):
        edits.append(t)

    async def ok():
        pass

    msg = message or types.SimpleNamespace(edit_text=edit, reply_text=edit)
    query = types.SimpleNamespace(data=answer, answer=ok, edit_message_text=edit, message=msg)
    asyncio.run(bot.redo_button_pressed(
        types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1)),
        types.SimpleNamespace(user_data={"redo_path": str(path)})))
    return edits


def test_normal_redo_replaces_the_note_in_place(folder, monkeypatch):
    path = old_note()

    async def from_link(status, url):            # the real save_note, as after a download
        return p.save_note(data("New Title", "new summary", ["Read the docs", "Try it"]),
                           "t", "s", url)
    monkeypatch.setattr(bot, "note_from_link", from_link)
    press("redo:yes", path)
    check_replaced(folder, path)


def test_fast_redo_replaces_the_note_in_place(folder, monkeypatch):
    path = old_note()
    monkeypatch.setattr(p, "ask_ollama_json", lambda prompt, schema=None: dict(
        data("New Title", "new summary", []), action_items=[{"text": "Try it", "priority": "normal"}]))
    monkeypatch.setattr(bot, "send_note_reply", lambda *a: asyncio.sleep(0))
    press("redo:fast", path)
    check_replaced(folder, path)
