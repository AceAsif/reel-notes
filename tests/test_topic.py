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


def write(folder, name, title, tags, points="- A point", extra=""):
    (folder / name).write_text(f"# {title}\n- Tags: {tags}\n\n## Key points\n{points}\n\n{extra}"
                               "## Transcript\nsecret transcript words\n", encoding="utf-8")


SHEET = {"main_ideas": ["Use skills", "Keep memory"], "tools": ["claude-mem"],
         "next_step": "Install claude-mem"}


def test_sheet_uses_the_8_newest_notes_and_lists_sources(notes, monkeypatch):
    for day in range(1, 11):
        write(notes, f"2026-11-{day:02d}_0900_n.md", f"Note {day}", "#claude", f"- Point {day}")
    write(notes, "2026-11-20_0900_x.md", "Other", "#python")
    prompts = []
    monkeypatch.setattr(p, "ask_ollama_json", lambda prompt, schema, timeout: prompts.append(prompt) or
                        {**SHEET, "next_step": 0})
    status, sheet, sources = p.topic_sheet("#Claude")
    assert status == "ok" and sheet == {**SHEET, "next_step": "", "claims": [], "more_claims": [], "bait": 0}
    assert [s["title"] for s in sources] == [f"Note {d}" for d in range(10, 2, -1)]   # 8, newest first
    assert sources[0]["date"] == "2026-11-10"
    assert "Point 10" in prompts[0] and "Point 2" not in prompts[0] and "Other" not in prompts[0]
    assert "secret transcript" not in prompts[0]                 # key points only, not the transcript


def test_next_step_comes_only_from_action_items(notes, monkeypatch):
    # The note lists codes as key points; the AI must not turn them into the next step.
    write(notes, "2026-11-01_0900_a.md", "Codes", "#claude", "- Try the 'godmode' code in Claude",
          "## Action items\n- [ ] [open] Read the docs\n- [ ] [open] 🔥 Make a skill\n- [x] [done] Old one\n\n")
    prompts = []
    monkeypatch.setattr(p, "ask_ollama_json", lambda prompt, schema, timeout: prompts.append(prompt) or
                        {**SHEET, "next_step": "Try the 'godmode' code in Claude"})
    sheet = p.topic_sheet("claude")[1]
    assert "ACTION ITEMS:\n1. Read the docs\n2. Make a skill\n" in prompts[0]   # /todo order, open only
    assert sheet["next_step"] == "Read the docs"           # a pick that is not a number falls back to item 1
    monkeypatch.setattr(p, "ask_ollama_json", lambda *a, **k: {**SHEET, "next_step": 2})
    assert p.topic_sheet("claude")[1]["next_step"] == "Make a skill"
    monkeypatch.setattr(p, "ask_ollama_json", lambda *a, **k: {**SHEET, "next_step": 9})
    assert p.topic_sheet("claude")[1]["next_step"] == "Read the docs"


def test_no_action_items_means_no_next_step(notes, monkeypatch):
    write(notes, "2026-11-01_0900_a.md", "Codes", "#claude", "- Try the 'godmode' code in Claude")
    monkeypatch.setattr(p, "ask_ollama_json", lambda *a, **k: {**SHEET, "next_step": 1})
    assert p.topic_sheet("claude")[1]["next_step"] == ""


def test_only_the_5_most_important_claims_are_shown(notes, monkeypatch):
    claims = "".join(f'- ⚠️ "Claim {n}"\n' for n in range(1, 8))
    write(notes, "2026-11-01_0900_a.md", "A", "#claude", extra=f"## Claims to check\n{claims}\n")
    monkeypatch.setattr(p, "ask_ollama_json", lambda *a, **k: {**SHEET, "top_claims": [7, 2, 2, 99]})
    sheet = p.topic_sheet("claude")[1]
    names = lambda items: [c.split('"')[1] for c in items]
    assert names(sheet["claims"]) == ["Claim 7", "Claim 2", "Claim 1", "Claim 3", "Claim 4"]
    assert names(sheet["more_claims"]) == ["Claim 5", "Claim 6"]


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


def test_more_claims_button_sends_the_rest(notes, monkeypatch, tmp_path):
    sheet = {**SHEET, "claims": ['"C1" (note 1)'], "more_claims": ['"C6" (note 1)', '"C7" (note 2)']}
    msg, ctx = run(["claude"], monkeypatch, ("ok", sheet, [{"path": tmp_path / "a.md", "title": "A",
                                                             "date": "2026-11-01"}]))
    more = msg.markups[-1].inline_keyboard[-1][0]
    assert (more.text, more.callback_data) == ("More claims (2)", "topicmore:claude")
    assert '"C6"' not in msg.replies[-1]
    assert press_more("topicmore:claude", ctx) == [
        '⚠️ More claims to check (not verified):\n• "C6" (note 1)\n• "C7" (note 2)']


def press_more(data, ctx):
    query = types.SimpleNamespace(message=Msg(), answer=lambda: asyncio.sleep(0), data=data)
    upd = types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1),
                                effective_chat=types.SimpleNamespace(id=1))
    asyncio.run(bot.topic_more_pressed(upd, ctx))
    return query.message.replies


def test_more_claims_on_an_older_message_shows_its_own_tag(notes, monkeypatch, tmp_path):
    src = [{"path": tmp_path / "a.md", "title": "A", "date": "2026-11-01"}]
    _, ctx = run(["claude"], monkeypatch, ("ok", {**SHEET, "claims": ['"C1"'], "more_claims": ['"Claude 6"']}, src))
    monkeypatch.setattr(p, "topic_sheet", lambda tag: ("ok", {**SHEET, "claims": ['"P1"'],
                                                             "more_claims": ['"Python 6"']}, src))
    ctx.args = ["python"]
    asyncio.run(bot.topic(types.SimpleNamespace(message=Msg(), effective_user=types.SimpleNamespace(id=1),
                                                effective_chat=types.SimpleNamespace(id=1)), ctx))
    assert '"Claude 6"' in press_more("topicmore:claude", ctx)[0]     # the older message's button
    assert '"Python 6"' in press_more("topicmore:python", ctx)[0]
    assert press_more("topicmore", ctx) == ["No more claims. Run /topic again."]   # old tagless button


def test_bait_claims_fold_into_one_line_and_useful_claims_come_first(notes, monkeypatch):
    claims = ('- ⚠️ "Comment AI and I\'ll send you the link"\n'
              '- ⚠️ "It writes nice poems"\n'
              '- ⚠️ "This model is 10x faster"\n'
              '- ⚠️ "DM me GUIDE to get the free guide"\n'
              '- ⚠️ "Save $500 a month with it"\n'
              '- ⚠️ "Your API key is safe in the prompt"\n')
    write(notes, "2026-11-01_0900_a.md", "A", "#claude", extra=f"## Claims to check\n{claims}\n")
    monkeypatch.setattr(p, "ask_ollama_json", lambda *a, **k: SHEET)
    sheet = p.topic_sheet("claude")[1]
    assert [c.split('"')[1] for c in sheet["claims"]] == [
        "Your API key is safe in the prompt", "Save $500 a month with it",
        "This model is 10x faster", "It writes nice poems"]
    assert sheet["bait"] == 2 and sheet["more_claims"] == []


def test_bot_shows_one_bait_line(notes, monkeypatch, tmp_path):
    msg, _ = run(["claude"], monkeypatch, ("ok", {**SHEET, "claims": [], "more_claims": [], "bait": 5},
                                           [{"path": tmp_path / "a.md", "title": "A", "date": "2026-11-01"}]))
    assert "⚠️ Claims to check (not verified):\n• Engagement bait: 5 'comment for a link' line(s)" in msg.replies[-1]


def test_no_more_claims_button_when_5_or_fewer(notes, monkeypatch, tmp_path):
    msg, _ = run(["claude"], monkeypatch, ("ok", {**SHEET, "claims": ['"C1"'], "more_claims": []},
                                           [{"path": tmp_path / "a.md", "title": "A", "date": "2026-11-01"}]))
    assert all(b.callback_data.startswith("srch:") for r in msg.markups[-1].inline_keyboard for b in r)


def test_topic_alone_shows_tag_buttons(notes, monkeypatch):
    write(notes, "2026-11-01_0900_a.md", "A", "#claude")
    msg, _ = run([], monkeypatch)
    assert "Pick a tag" in msg.replies[-1]
    assert msg.markups[-1].inline_keyboard[0][0].callback_data == "topic:claude"


def test_topic_alone_with_no_tags(notes, monkeypatch):
    msg, _ = run([], monkeypatch)
    assert msg.replies[-1].startswith("No tags yet")
