"""Small fixes: /start setup lines, old backup cleanup, claims in the /topic cheat sheet."""
import asyncio
import types

import bot
import processor as p
import pytest


def start_text(monkeypatch, allowed):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", allowed)
    sent = []

    async def reply_text(text, **kw):
        sent.append(text)
    upd = types.SimpleNamespace(message=types.SimpleNamespace(reply_text=reply_text),
                                effective_user=types.SimpleNamespace(id=42))
    asyncio.run(bot.start(upd, types.SimpleNamespace(args=[])))
    return sent[0]


def test_start_hides_setup_lines_once_the_id_is_set(monkeypatch):
    text = start_text(monkeypatch, "42")
    assert "42" not in text and "ALLOWED_USER_ID" not in text and text.startswith("Hi! Send me")


def test_start_shows_setup_lines_before_the_id_is_set(monkeypatch):
    text = start_text(monkeypatch, "")
    assert "Your Telegram user ID is 42" in text and "ALLOWED_USER_ID" in text


# ---- old backups ---------------------------------------------------------------------

def test_backup_keeps_only_the_newest_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(p, "NOTES_DIR", tmp_path)
    monkeypatch.setattr(p, "BACKUP_KEEP", 3)
    root = tmp_path / p.BACKUP_SUBDIR
    for day in range(1, 6):
        (root / f"2026-11-0{day}_090000_retag").mkdir(parents=True)
        (root / f"2026-11-0{day}_090000_retag" / "n.md").write_text("x", encoding="utf-8")
    (root / "my own folder").mkdir()                       # not a backup name: left alone
    note = tmp_path / "2026-12-01_0900_a.md"
    note.write_text("# A\n", encoding="utf-8")
    new = root / "2026-12-01_090000_renametag"
    p.backup_note(note, new)
    left = sorted(d.name for d in root.iterdir())
    assert left == ["2026-11-04_090000_retag", "2026-11-05_090000_retag",
                    "2026-12-01_090000_renametag", "my own folder"]
    assert note.exists() and (new / note.name).exists()     # the note itself is never touched


def test_second_backup_in_the_same_change_does_not_prune(tmp_path, monkeypatch):
    monkeypatch.setattr(p, "NOTES_DIR", tmp_path)
    calls = []
    monkeypatch.setattr(p, "prune_backups", lambda: calls.append(1))
    folder = p.new_backup_folder("retag")
    for name in ("a", "b"):
        (tmp_path / f"{name}.md").write_text("x", encoding="utf-8")
        p.backup_note(tmp_path / f"{name}.md", folder)
    assert calls == [1]


# ---- /topic claims -------------------------------------------------------------------

def topic_note(folder, name, claims, actions=()):
    lines = "\n".join(f'- ⚠️ "{c}" — not checked' for c in claims)
    todo = "\n".join(f"- [ ] [open] {a}" for a in actions)
    (folder / name).write_text(f"# {name}\n- Tags: #claude\n\n## Key points\n- A point\n\n"
                               f"## Action items\n{todo}\n\n"
                               f"## Claims to check\n{lines}\n", encoding="utf-8")


@pytest.fixture
def notes(tmp_path, monkeypatch):
    monkeypatch.setattr(p, "NOTES_DIR", tmp_path)
    topic_note(tmp_path, "2026-11-02_0900_a.md", ["Claude Code makes you 10x faster"],
               ["Use Claude Code to be 10x faster today", "Install claude-mem"])
    topic_note(tmp_path, "2026-11-01_0900_b.md", ["Claude Code makes you 10x faster",
                                                   "Opus never makes mistakes"])
    return tmp_path


def test_topic_carries_claims_and_tells_the_ai(notes, monkeypatch):
    prompts = []
    monkeypatch.setattr(p, "ask_ollama_json", lambda prompt, schema, timeout: prompts.append(prompt) or
                        {"main_ideas": ["Use skills"], "tools": [], "next_step": 1})
    status, sheet, _ = p.topic_sheet("claude")
    assert status == "ok" and sheet["next_step"] == "Install claude-mem"
    assert sheet["claims"] == ['"Claude Code makes you 10x faster" — not checked (note 1)',
                               '"Opus never makes mistakes" — not checked (note 2)']   # no repeats
    assert "UNVERIFIED CLAIMS:\n1. \"Claude Code makes you 10x faster\"" in prompts[0]


def test_topic_never_offers_an_action_that_repeats_a_claim(notes, monkeypatch):
    prompts = []
    monkeypatch.setattr(p, "ask_ollama_json", lambda prompt, schema, timeout: prompts.append(prompt) or
                        {"main_ideas": ["Use skills"], "tools": [], "next_step": 1})
    sheet = p.topic_sheet("claude")[1]
    assert "ACTION ITEMS:\n1. Install claude-mem\n\n" in prompts[0]      # the 10x action is left out
    assert sheet["next_step"] == "Install claude-mem"


def test_a_step_that_only_names_the_tool_is_kept():
    claim = '"Claude Code makes you 10x faster" — not checked (note 1)'
    assert not p.acts_on_claim("Install Claude Code", claim)            # 2 of 4 words: kept
    assert p.acts_on_claim("Use Claude Code to be 10x faster today", claim)


def test_bot_shows_claims_under_the_sheet(notes, monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    sheet = {"main_ideas": ["Use skills"], "tools": [], "next_step": "Try it",
             "claims": ['"Opus never makes mistakes" (note 2)']}
    monkeypatch.setattr(p, "topic_sheet", lambda tag: ("ok", sheet, [{"path": notes / "a.md",
                                                                        "title": "A", "date": "2026-11-02"}]))
    out = []

    class Msg:
        async def reply_text(self, text, **kw):
            out.append(text)
            return self

        async def edit_text(self, text, **kw):
            out[-1] = text
    upd = types.SimpleNamespace(message=Msg(), effective_user=types.SimpleNamespace(id=1),
                                effective_chat=types.SimpleNamespace(id=1))
    asyncio.run(bot.topic(upd, types.SimpleNamespace(args=["claude"], user_data={})))
    assert "⚠️ Claims to check (not verified):\n• \"Opus never makes mistakes\" (note 2)" in out[-1]
