"""Finance and world-news reels: their own note shape, no default to-do, the type-fix button,
and the /weekly roundup."""
import asyncio
import os
import types
from datetime import date, datetime

import pytest

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import bot  # noqa: E402
import processor as p  # noqa: E402


@pytest.fixture
def notes(tmp_path, monkeypatch):
    folder = tmp_path / "notes"
    folder.mkdir()
    monkeypatch.setattr(p, "NOTES_DIR", folder)
    monkeypatch.setattr(p, "enrich_with_github", lambda r, c, t: r)
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    return folder


def fake_ai(monkeypatch, category, actions=(), **extra):
    seen = []

    def ask(prompt, schema=None):
        seen.append(prompt)
        return {"title": "Big Money Claim", "category": category, "summary": "VOO doubles your money.",
                "key_points": ["a point"], "resources": [{"name": "Robinhood", "link": ""}],
                "claims": [{"claim": "guaranteed", "why": "no source"}], "tags": ["investing"],
                "action_items": [{"text": t, "type": "lookup"} for t in actions],
                "named": ["VOO (S&P 500 ETF)", "10% a year"], "check_this": "Past returns are not future returns.",
                "countries": ["France", "Germany"], "watch_next": "The vote next week.", **extra}
    monkeypatch.setattr(p, "ask_ollama_json", ask)
    return seen


def test_finance_note_shape_and_no_default_todo(notes, monkeypatch):
    fake_ai(monkeypatch, "finance")
    data = p.summarise("they talk about money", "", "")
    assert data["category"] == "finance" and data["tags"][0] == "finance"
    assert data["named"] == ["VOO (S&P 500 ETF)", "10% a year"]
    assert data["action_items"] == [] and not data.get("default_action")      # no invented to-do
    assert data["key_points"] == data["resources"] == data["claims"] == [] and data["countries"] == []
    text = p.save_note(data, "t", "", "src").read_text(encoding="utf-8")
    assert "## Named\n- VOO (S&P 500 ETF)\n- 10% a year" in text
    assert "## Check this\nPast returns are not future returns." in text
    assert "## Summary\nVOO doubles your money." in text
    assert "## Action items" not in text and "## Key points" not in text
    assert p.open_actions() == []                                           # not in /todo or Pick 3
    reply = bot.format_reply(data, notes / "x.md")
    assert "💰 Main claim: VOO doubles your money." in reply and "🔎 Check this:" in reply


def test_world_news_note_with_a_real_action(notes, monkeypatch):
    fake_ai(monkeypatch, "world-news", actions=["Look up the election results"])
    data = p.summarise("news", "", "")
    assert data["countries"] == ["France", "Germany"] and data["named"] == [] and data["check_this"] == ""
    text = p.save_note(data, "t", "", "src").read_text(encoding="utf-8")
    assert "## Countries\n- France\n- Germany" in text and "## Watch next\nThe vote next week." in text
    assert "## Action items\n- [ ]" in text
    assert [a["action"] for a in p.open_actions()] == ["Look up the election results"]
    assert "🌍 Countries: France, Germany" in bot.format_reply(data, notes / "x.md")


def test_forced_type_wins_over_the_ai(notes, monkeypatch):
    seen = fake_ai(monkeypatch, "tech")
    data = p.summarise("x", "", "", category="finance")
    assert data["category"] == "finance" and 'This video IS "finance"' in seen[0]
    p.summarise("x", "", "")
    assert "This video IS" not in seen[1]


def test_type_buttons_leave_out_the_current_type():
    rows = bot.type_buttons("finance").inline_keyboard
    assert [b.callback_data for b in rows[0]] == ["ntype:tech", "ntype:world-news", "ntype:fitness"]


class Msg:
    def __init__(self, text=""):
        self.text, self.edits, self.sent = text, [], []

    async def reply_text(self, text, reply_markup=None, **kwargs):
        self.sent.append(text)

    async def edit_text(self, text, **kwargs):
        self.edits.append(text)


def press(data, message):
    async def ok(*a, **k):
        return None

    async def edit(text, **kwargs):
        message.edits.append(text)
    query = types.SimpleNamespace(data=data, answer=ok, edit_message_text=edit, message=message,
                                  edit_message_reply_markup=ok)
    asyncio.run(bot.type_button_pressed(
        types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1)),
        types.SimpleNamespace(user_data={})))


def test_type_button_remakes_the_note_in_the_new_shape(notes, monkeypatch):
    fake_ai(monkeypatch, "tech")
    data = p.summarise("x", "", "")
    data["tags"] = ["tech", "my-tag"]
    path = p.save_note(data, "they talk about money", "", "src")
    assert "- Type: tech" in path.read_text(encoding="utf-8")
    message = Msg(f"📝 Big Money Claim\n\nSaved: {path.name}")
    press("ntype:finance", message)
    text = path.read_text(encoding="utf-8")
    assert "- Type: finance" in text and "- Tags: #finance #my-tag" in text
    assert "## Check this" in text and "## Key points" not in text
    assert "Main claim" in message.edits[-1]                        # the message shows the new note
    assert p.note_paths(notes) == [path]                            # same file, no copy


def test_type_button_on_a_missing_note(notes):
    message = Msg("Saved: gone.md")
    press("ntype:finance", message)
    assert "can't find that note" in message.sent[0]


def test_weekly_roundup(notes, monkeypatch):
    fake_ai(monkeypatch, "finance")
    p.save_note(p.summarise("x", "", ""), "t", "", "src", saved_at=datetime(2026, 12, 24, 9, 0))
    p.save_note(p.summarise("x", "", ""), "t", "", "src", saved_at=datetime(2026, 12, 1, 9, 0))  # too old
    fake_ai(monkeypatch, "world-news", summary="Elections were held.")
    p.save_note(p.summarise("x", "", ""), "t", "", "src", saved_at=datetime(2026, 12, 25, 9, 0))
    fake_ai(monkeypatch, "tech")
    p.save_note(p.summarise("x", "", ""), "t", "", "src", saved_at=datetime(2026, 12, 25, 10, 0))
    text = p.news_roundup(date(2026, 12, 26))
    assert text == ("\n💰 Finance claims this week:\n• VOO doubles your money.\n"
                    "\n🌍 World news this week:\n• Elections were held.")
    assert p.news_roundup(date(2027, 3, 1)) == ""


def test_roundup_line_ends_at_a_full_sentence():
    claim = ("Some investors say gold beats stocks over ten years while others say the data "
             "is cherry picked. A third sentence that is much too long to fit in the line at all.")
    assert p.full_sentences(claim) == ("Some investors say gold beats stocks over ten years while "
                                       "others say the data is cherry picked.")
    assert p.full_sentences("One. Two.") == "One. Two."
    assert p.full_sentences("x" * 200) == "x" * 200       # one long sentence is kept whole
