"""Doing tasks by chat: intent from the (mocked) local model, then buttons. No network."""
import asyncio
import types

import pytest

import bot
import processor as p


@pytest.fixture
def notes(tmp_path, monkeypatch):
    folder = tmp_path / "notesdir"
    folder.mkdir()
    monkeypatch.setattr(p, "NOTES_DIR", folder)
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    monkeypatch.setattr(bot, "ASK_LEARNING", False)
    return folder


def make_note(title, actions, source):
    data = {"title": title, "category": "tech", "summary": "s", "key_points": ["k"], "resources": [],
            "tags": [], "claims": [], "action_items": p.clean_actions(actions),
            "quote": "", "lesson": "", "habit": ""}
    return p.save_note(data, "transcript", "screen", source)


def box(path, action):
    """The tick box of the line with this action: '- [ ]', '- [x]' or '- [-]'."""
    line = next(l for l in path.read_text(encoding="utf-8").splitlines() if action in l and l.startswith("- ["))
    return line[:5]


def ai_says(monkeypatch, intent, words=""):
    """Mock Ollama: the intent answer."""
    monkeypatch.setattr(p, "ask_ollama_json", lambda prompt, **k: {"intent": intent, "words": words})


class Chat:
    """A fake Telegram chat: send a message, press a button, see the replies."""
    def __init__(self):
        self.replies, self.edits = [], []
        self.context = types.SimpleNamespace(
            user_data={}, chat_data={}, args=None,
            bot=types.SimpleNamespace(send_chat_action=self._nothing))

    async def _nothing(self, *a, **k):
        pass

    async def _reply(self, text, reply_markup=None, **k):
        self.replies.append((text, reply_markup))

    async def _edit(self, text, reply_markup=None, **k):
        self.edits.append((text, reply_markup))

    def send(self, text):
        msg = types.SimpleNamespace(text=text, reply_text=self._reply, reply_to_message=None)
        upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1),
                                    effective_chat=types.SimpleNamespace(id=1))
        asyncio.run(bot.chat(upd, self.context))

    def press(self, data):
        query = types.SimpleNamespace(data=data, answer=self._nothing, edit_message_text=self._edit,
                                      message=types.SimpleNamespace(reply_text=self._reply))
        upd = types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1))
        asyncio.run(bot.chat_action_pressed(upd, self.context))

    def buttons(self, markup):
        return [b.callback_data for b in markup.inline_keyboard[0]]


def test_i_finished_the_hallmark_task_asks_first_then_ticks(notes, monkeypatch):
    path = make_note("Hallmark cards tips", ["Send a Hallmark card to a friend"], "https://x.com/a/status/1")
    make_note("Strix security", ["Run Strix on my repo"], "https://x.com/a/status/2")
    ai_says(monkeypatch, "done", "Hallmark")
    chat = Chat()
    chat.send("I finished the Hallmark task")
    text, markup = chat.replies[0]
    assert "Send a Hallmark card to a friend" in text and "Hallmark cards tips" in text
    assert chat.buttons(markup) == ["chatact:yes", "chatact:next", "chatact:no"]
    assert "- [ ] " in path.read_text(encoding="utf-8")                 # nothing changed yet
    chat.press("chatact:yes")
    assert chat.edits[-1][0] == "✅ Ticked: Send a Hallmark card to a friend (from Hallmark cards tips)"
    assert box(path, "Send a Hallmark card to a friend") == "- [x]"
    assert [a["action"] for a in p.open_actions()] == ["Run Strix on my repo"]


def test_skip_the_bla_one(notes, monkeypatch):
    path = make_note("BLA tools", ["Try the BLA command line"], "https://x.com/a/status/1")
    ai_says(monkeypatch, "skip", "BLA")
    chat = Chat()
    chat.send("skip the BLA one")
    assert chat.replies[0][0].startswith("Skip this action?")
    chat.press("chatact:yes")
    assert chat.edits[-1][0] == "⏭ Skipped: Try the BLA command line (from BLA tools)"
    assert box(path, "Try the BLA command line") == "- [-]"


def test_show_my_todo_list_runs_the_todo_command(notes, monkeypatch):
    make_note("Strix security", ["Run Strix on my repo"], "https://x.com/a/status/2")
    ai_says(monkeypatch, "todo")
    monkeypatch.setattr(p, "chat_reply", lambda *a: pytest.fail("should not chat"))
    chat = Chat()
    chat.send("show my todo list")
    assert chat.replies[0][0] == bot.todo_page(1)[0]                    # exactly what /todo sends


@pytest.mark.parametrize("intent,expected", [("stats", lambda: bot.stats_text()),
                                             ("dupes", lambda: "👍 No duplicates: every video has one note.")])
def test_other_command_intents(notes, monkeypatch, intent, expected):
    ai_says(monkeypatch, intent)
    chat = Chat()
    chat.send("show my stats" if intent == "stats" else "any dupes?")
    assert chat.replies[0][0] == expected()


def test_find_note_uses_search(notes, monkeypatch):
    make_note("Strix security", ["Run Strix on my repo"], "https://x.com/a/status/2")
    ai_says(monkeypatch, "find_note", "strix")
    chat = Chat()
    chat.send("find my notes about strix")
    assert '🔍 Notes for "strix"' in chat.replies[0][0] and "1. Strix security" in chat.replies[0][0]


def test_show_note_opens_the_best_note(notes, monkeypatch):
    make_note("Strix security", ["Run Strix on my repo"], "https://x.com/a/status/2")
    ai_says(monkeypatch, "show_note", "strix")
    chat = Chat()
    chat.send("open the strix note")
    assert chat.replies[0][0].startswith("# Strix security")


def test_no_match_shows_the_closest_actions_as_buttons(notes, monkeypatch):
    path = make_note("Strix security", ["Run Strix on my repo"], "https://x.com/a/status/2")
    for n in range(6):
        make_note(f"Note {n}", [f"Read chapter {n}"], f"https://x.com/a/status/{10 + n}")
    ai_says(monkeypatch, "done", "guitar practice")
    chat = Chat()
    chat.send("I finished the guitar practice task")
    text, markup = chat.replies[0]
    assert "couldn't find" in text and "Is it one of these?" in text
    data = [row[0].callback_data for row in markup.inline_keyboard]
    assert data == [f"chatact:pick:{k}" for k in range(5)] + ["chatact:no"]       # 5 closest + Cancel
    assert box(path, "Run Strix on my repo") == "- [ ]"                            # nothing changed


def test_two_notes_match_each_action_is_a_button_and_a_pick_asks_first(notes, monkeypatch):
    first = make_note("Strix security", ["Run Strix on my repo"], "https://x.com/a/status/1")
    second = make_note("Strix part two", ["Read the Strix docs"], "https://x.com/a/status/2")
    ai_says(monkeypatch, "done", "Strix")
    chat = Chat()
    chat.send("done with the strix one")
    text, markup = chat.replies[0]
    assert text.startswith('2 open actions match "Strix"')
    labels = [row[0].text for row in markup.inline_keyboard]
    assert labels[-1] == "Cancel" and len(labels) == 3
    pick = next(k for k, l in enumerate(labels) if l.startswith("Read the Strix docs"))
    chat.press(f"chatact:pick:{pick}")
    assert "Read the Strix docs" in chat.edits[-1][0]                              # confirm first
    assert box(second, "Read the Strix docs") == "- [ ]"
    chat.press("chatact:yes")
    assert box(second, "Read the Strix docs") == "- [x]" and box(first, "Run Strix on my repo") == "- [ ]"


def test_one_note_with_several_actions_shows_each(notes, monkeypatch):
    make_note("Strix security", ["Run Strix on my repo", "Read the Strix report"], "https://x.com/a/status/1")
    ai_says(monkeypatch, "skip", "Strix")
    chat = Chat()
    chat.send("skip the strix one")
    labels = [row[0].text for row in chat.replies[0][1].inline_keyboard]
    assert [l.split(" (")[0] for l in labels[:-1]] == ["Run Strix on my repo", "Read the Strix report"]


def make_rich_note(title, action, source, resources=(), tags=(), summary="s"):
    data = {"title": title, "category": "tech", "summary": summary, "key_points": ["k"],
            "resources": list(resources), "tags": list(tags), "claims": [],
            "action_items": p.clean_actions([action]), "quote": "", "lesson": "", "habit": ""}
    return p.save_note(data, "transcript", "screen", source)


def test_word_only_in_resources_matches(notes):
    make_rich_note("Claude Code Makes Premium Websites", "Build a landing page with Claude Code",
                   "https://x.com/a/status/1", resources=[{"name": "hallmark",
                                                          "link": "https://github.com/Nutlope/hallmark"}])
    make_rich_note("Strix security", "Run Strix on my repo", "https://x.com/a/status/2")
    assert [a["action"] for a in p.match_actions("I have completed the Hallmark task")] == \
        ["Build a landing page with Claude Code"]


def test_word_only_in_file_name_summary_or_tags_matches(notes):
    path = make_rich_note("Weekly planning tips", "Plan next week on Sunday", "https://x.com/a/status/1")
    path.rename(path.with_name("2026-01-01_0900_orbit-planner.md"))
    make_rich_note("Sleep better", "Go to bed at ten", "https://x.com/a/status/2", summary="A zenith routine.")
    make_rich_note("Morning", "Drink water first", "https://x.com/a/status/3", tags=["hydration"])
    assert [a["action"] for a in p.match_actions("orbit")] == ["Plan next week on Sunday"]
    assert [a["action"] for a in p.match_actions("zenith")] == ["Go to bed at ten"]
    assert [a["action"] for a in p.match_actions("hydration")] == ["Drink water first"]


def test_action_and_title_matches_rank_above_resource_matches(notes):
    make_rich_note("Video tools", "Install the editor", "https://x.com/a/status/1",
                   resources=[{"name": "Remotion", "link": "https://www.remotion.dev"}])
    make_rich_note("Remotion basics", "Make a 10 second intro", "https://x.com/a/status/2")
    assert [a["action"] for a in p.match_actions("remotion")] == ["Make a 10 second intro", "Install the editor"]


def test_filler_words_alone_match_nothing(notes):
    make_rich_note("Strix security", "Run Strix on my repo", "https://x.com/a/status/1")
    assert p.match_actions("I have completed the task") == []


def test_cancel_changes_nothing(notes, monkeypatch):
    path = make_note("Hallmark cards tips", ["Send a Hallmark card"], "https://x.com/a/status/1")
    before = path.read_text(encoding="utf-8")
    ai_says(monkeypatch, "done", "hallmark")
    chat = Chat()
    chat.send("I finished the Hallmark task")
    chat.press("chatact:no")
    assert chat.edits[-1][0] == "OK, nothing changed." and path.read_text(encoding="utf-8") == before
    chat.press("chatact:yes")                                            # an old button: still nothing
    assert path.read_text(encoding="utf-8") == before


def test_fuzzy_match_on_a_typo(notes):
    make_note("Hallmark cards tips", ["Send a Hallmark card"], "https://x.com/a/status/1")
    assert [a["action"] for a in p.match_actions("the halmark task")] == ["Send a Hallmark card"]


def test_odd_intent_from_the_model_is_chat(monkeypatch):
    monkeypatch.setattr(p, "ask_ollama_json", lambda prompt, **k: {"intent": "delete_everything", "words": 3})
    assert p.detect_intent("show me everything") == {"intent": "chat", "words": "3"}


def test_chat_reply_never_claims_an_action(notes, monkeypatch):
    sent = {}
    def fake_post(url, json, timeout):
        sent["system"] = json["messages"][0]["content"]
        return types.SimpleNamespace(raise_for_status=lambda: None, json=lambda: {
            "message": {"content": sent["reply"]}})
    monkeypatch.setattr(p.requests, "post", fake_post)
    for claim in ("Great job! I've marked the Hallmark task as done.", "Your task has been completed.",
                  "The Hallmark task is marked.", "It has been ticked off.", "That one is now done.",
                  "Done! Nice work.", "You're all set."):
        sent["reply"] = claim
        reply, _ = p.chat_reply("well done me", [])
        assert reply == "I can't change tasks in chat. Try: I finished <task>, or /done.", claim
    assert "never say you marked" in sent["system"].lower().replace("\n  ", " ")


@pytest.mark.parametrize("reply", [
    "Well done! Strix scans code for security bugs.", "The note says Strix is open source.",
    "You can mark it with /done 2."])
def test_normal_replies_are_not_taken_as_claims(reply):
    assert not p.CLAIMED_ACTION_RE.search(reply)


@pytest.mark.parametrize("message,asks_ai", [
    ("hello", False), ("what is Strix used for?", False), ("thanks!", False),
    ("I finished the Hallmark task", True), ("I have completed it", True), ("skip the BLA one", True),
    ("show my todo list", True), ("what tools do I have", True), ("how did I do this week?", True),
    ("which videos did I save twice", True)])
def test_intent_ai_is_only_asked_when_a_task_word_is_there(monkeypatch, message, asks_ai):
    calls = []
    monkeypatch.setattr(p, "ask_ollama_json", lambda prompt, **k: calls.append(1) or {"intent": "todo"})
    result = p.detect_intent(message)
    assert bool(calls) is asks_ai
    if not asks_ai:
        assert result == {"intent": "chat", "words": ""}


def test_normal_chat_still_works_and_changes_nothing(notes, monkeypatch):
    path = make_note("Hallmark cards tips", ["Send a Hallmark card"], "https://x.com/a/status/1")
    ai_says(monkeypatch, "chat")
    monkeypatch.setattr(p, "chat_reply", lambda m, h: ("Hello! Nice to see you.", []))
    chat = Chat()
    chat.send("hello")
    assert chat.replies == [("Hello! Nice to see you.", None)]
    assert box(path, "Send a Hallmark card") == "- [ ]"


def test_ai_down_falls_back_to_chat(notes, monkeypatch):
    monkeypatch.setattr(p, "chat_reply", lambda m, h: ("ok", []))         # requests.post fails in tests
    chat = Chat()
    chat.send("hello")
    assert chat.replies == [("ok", None)]


def test_whole_message_finds_the_download_claude_code_action(tmp_path, monkeypatch):
    """Real bug: "Claude" alone matched 5 other actions and missed this one."""
    folder = tmp_path / "n"
    folder.mkdir()
    monkeypatch.setattr(p, "NOTES_DIR", folder)
    for i, (title, action) in enumerate([("Claude tips", "Try Claude projects"),
                                          ("Claude skills", "Install a Claude skill"),
                                          ("Claude for SEO", "Fix SEO with Claude"),
                                          ("Claude memory", "Turn on Claude memory"),
                                          ("Claude mods", "Make a Claude mod"),
                                          ("Claude Code first steps",
                                           "Download Claude Code and create a new folder for your project.")]):
        (folder / f"2026-11-0{i + 1}_0900_n{i}.md").write_text(
            f"# {title}\n\n## Action items\n- [ ] {action}\n", encoding="utf-8")
    said = "I have downloaded Claude Code and created a new folder for my project. Mark it as done."
    found = p.match_actions(f"Claude {said}")
    assert found[0]["action"].startswith("Download Claude Code") and p.clear_winner(found)
    assert not p.clear_winner(p.match_actions("Claude"))   # one keyword: a list, newest first
    assert p.match_actions("Claude")[0]["title"] == "Claude Code first steps"


# ---- "I have downloaded X": a completion phrase asks to tick, never ticks by itself ----------

def test_completion_phrase_asks_before_ticking(notes, monkeypatch):
    path = make_note("Claude Code first steps", ["Download Claude Code"], "https://x.com/a/status/1")
    make_note("Strix security", ["Run Strix on my repo"], "https://x.com/a/status/2")
    monkeypatch.setattr(p, "ask_ollama_json", lambda *a, **k: pytest.fail("no AI call needed"))
    chat = Chat()
    chat.send("I have downloaded Claude Code")
    text, markup = chat.replies[0]
    assert text.startswith("Tick this action?") and "Download Claude Code" in text
    assert chat.buttons(markup) == ["chatact:yes", "chatact:next", "chatact:no"]
    assert box(path, "Download Claude Code") == "- [ ]"                   # nothing changed yet
    chat.press("chatact:yes")
    assert box(path, "Download Claude Code") == "- [x]"


@pytest.mark.parametrize("text", ["I've set up the Strix repo", "I installed Strix on my repo"])
def test_other_completion_phrases(notes, text):
    make_note("Strix security", ["Set up Strix on my repo"], "https://x.com/a/status/1")
    chat = Chat()
    chat.send(text)
    assert chat.replies[0][0].startswith("Tick this action?")


def test_completion_phrase_without_a_match_is_normal_chat(notes, monkeypatch):
    make_note("Strix security", ["Run Strix on my repo"], "https://x.com/a/status/1")
    monkeypatch.setattr(p, "chat_reply", lambda text, history: ("Nice!", []))
    chat = Chat()
    chat.send("I have cooked pasta tonight")
    assert chat.replies[0][0].startswith("Nice!")
    assert p.COMPLETION_RE.search("I wanted to ask about Strix") is None


# ---- /done with no number: what you finished --------------------------------------------------

def test_done_list_newest_first_with_learning_and_pages(notes):
    lines = [f"- [x] Task {i} ✅ 2026-11-{i + 1:02d}" for i in range(12)]
    lines.insert(1, "  - 💡 Learned: it was easy")              # under Task 0
    lines.append("- [-] Skipped one ❌ 2026-11-20")
    (notes / "2026-11-01_0900_a.md").write_text("# My note\n\n## Action items\n" + "\n".join(lines) + "\n",
                                                encoding="utf-8")
    items = p.done_actions()
    assert [d["action"] for d in items][:2] == ["Task 11", "Task 10"] and len(items) == 12
    assert items[-1]["learned"] == "it was easy"
    page2 = p.done_list_text(items, 1, False)
    assert "page 2 of 2" in page2 and "Task 0" in page2 and "💡 it was easy" in page2
    assert "Skipped" not in page2
    text, buttons = bot.done_page(0, False)
    assert buttons.inline_keyboard[0][0].callback_data == "donelist:1:0"
    assert bot.done_page(1, False)[1] is None


def test_done_week_only_last_7_days(notes):
    today = __import__("datetime").date.today()
    old = today - __import__("datetime").timedelta(days=10)
    (notes / "2026-11-01_0900_a.md").write_text(
        f"# N\n\n## Action items\n- [x] New ✅ {today}\n- [x] Old ✅ {old}\n", encoding="utf-8")
    assert [d["action"] for d in p.done_actions(today - __import__("datetime").timedelta(days=6))] == ["New"]
    chat = Chat()
    chat.context.args = ["week"]
    msg = types.SimpleNamespace(text="/done week", reply_text=chat._reply)
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.done(upd, chat.context))
    assert "New" in chat.replies[0][0] and "Old" not in chat.replies[0][0]


# ---- /creators: whose reels you acted on ------------------------------------------------------

def test_creator_scores_count_done_and_open_per_creator(notes):
    note = "# {t}\n\n- Creator: {c}\n\n## Action items\n{a}\n\n## Transcript\n- [ ] not an action\n"
    (notes / "2026-11-01_0900_a.md").write_text(note.format(t="A", c="Ann (@ann) https://x.test/ann",
        a="- [x] Did it ✅ 2026-11-02\n- [ ] Later"), encoding="utf-8")
    (notes / "2026-11-02_0900_b.md").write_text(note.format(t="B", c="Ann (@ann)",
        a="- [x] Also ✅ 2026-11-03\n- [-] Skipped ❌ 2026-11-03"), encoding="utf-8")
    (notes / "2026-11-03_0900_c.md").write_text(note.format(t="C", c="Bob", a="- [ ] Open one"), encoding="utf-8")
    (notes / "2026-11-04_0900_d.md").write_text("# D\n\n## Action items\n- [x] No creator ✅ 2026-11-05\n",
                                                encoding="utf-8")
    rows = p.creator_scores()
    assert rows == [{"creator": "Ann (@ann)", "notes": 2, "done": 2, "open": 1},
                    {"creator": "Bob", "notes": 1, "done": 0, "open": 1}]
    text = p.creators_text(rows)
    assert "Ann (@ann): 2 done, 1 open, 2 notes" in text and "Bob: 0 done, 1 open, 1 note" in text
    assert p.creators_text([]) == "No creator names in your notes yet."


def test_creators_command_replies(notes):
    (notes / "2026-11-01_0900_a.md").write_text("# A\n\n- Creator: Ann\n\n## Action items\n- [ ] X\n",
                                                encoding="utf-8")
    chat = Chat()
    msg = types.SimpleNamespace(text="/creators", reply_text=chat._reply, reply_to_message=None)
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1),
                                effective_chat=types.SimpleNamespace(id=1))
    asyncio.run(bot.creators(upd, chat.context))
    assert "Ann: 0 done, 1 open, 1 note" in chat.replies[0][0]
