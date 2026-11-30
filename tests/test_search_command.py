"""/search: meaning + exact words, title first, reasons, Open and More buttons, Ollama-off fallback."""
import asyncio
import os
import time
import types

import pytest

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


def note(folder, n, title, summary="A summary.", points=("A key point.",)):
    path = folder / f"2026-11-{n:02d}_0900_note-{n}.md"
    path.write_text(f"# {title}\n\n- Date: 2026-11-{n:02d} 09:00\n- Category: tech\n\n## Summary\n{summary}\n\n"
                    "## Key points\n" + "".join(f"- {k}\n" for k in points) + "\n## Action items\n- [ ] [open] Try it\n",
                    encoding="utf-8")
    return path


def fake_embed(close_to_query=()):
    """Notes whose text has one of `close_to_query` get the same vector as the query."""
    def embed(texts, prefix):
        return [[1.0, 0.0] if prefix.startswith("search_query") or any(c in t for c in close_to_query)
                else [0.0, 1.0] for t in texts]
    return embed


def test_exact_title_ranks_first_even_when_meaning_prefers_another(folder, monkeypatch):
    note(folder, 1, "5 Claude Code Plugins for Better UI", points=("Plugins that make the UI look better.",))
    note(folder, 2, "25 Claude Code Plugins to Boost Your Workflow",
         points=("Claude Code plugins for a faster workflow.",))
    monkeypatch.setattr(p, "embed", fake_embed(close_to_query=("Boost",)))     # meaning prefers the 25 note
    results, meaning = p.ranked_search("5 Claude Code Plugins for Better UI")
    assert meaning and [r["title"] for r in results] == [
        "5 Claude Code Plugins for Better UI", "25 Claude Code Plugins to Boost Your Workflow"]
    assert p.ranked_search("5 claude code plugins for better ui!")[0][0]["title"].startswith("5 ")  # case, punctuation
    assert p.title_match("5 Claude Code Plugins for Better UI", "25 Claude Code Plugins to Boost Your Workflow") == 0


def test_reason_is_the_best_matching_key_point_or_summary_line(folder):
    path = note(folder, 1, "Tips", summary="General advice.", points=("Use uv for Python installs.", "Sleep well."))
    assert p.match_reason(path, "python uv") == "Use uv for Python installs."
    assert p.match_reason(path, "nothing matches") == "Use uv for Python installs."   # first line if none match


class Msg:
    def __init__(self):
        self.replies = []

    async def reply_text(self, text, reply_markup=None, **kw):
        self.replies.append((text, reply_markup))


def labels(markup):
    return [b.text for row in markup.inline_keyboard for b in row] if markup else []


def search(query, user_data):
    msg = Msg()
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.search(upd, types.SimpleNamespace(args=query.split(), user_data=user_data)))
    return msg


def press(data, user_data):
    msg = Msg()

    async def ok():
        pass
    query = types.SimpleNamespace(data=data, answer=ok, message=msg)
    asyncio.run(bot.search_button_pressed(
        types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1)),
        types.SimpleNamespace(user_data=user_data)))
    return msg


def test_top_five_with_open_and_more_buttons(folder, monkeypatch):
    for n in range(1, 13):
        note(folder, n, f"Python tip {n}", points=(f"Python point number {n}.",))
    monkeypatch.setattr(p, "embed", fake_embed(close_to_query=("Python",)))
    user_data = {}
    text, markup = search("python", user_data).replies[-1]
    assert text.count("\n1. ") + text.count("\n5. ") == 2 and "\n6. " not in text
    assert "(2026-11-" in text and "Python point number" in text
    assert labels(markup) == ["Open 1", "Open 2", "Open 3", "Open 4", "Open 5", "More"]
    assert len(user_data["last_results"]) == 10                                   # /note 7 and /delete 7 work
    text, markup = press("srch:more", user_data).replies[-1]
    assert text.startswith("6. ") and "10. " in text and labels(markup) == [f"Open {n}" for n in range(6, 11)]
    opened = press("srch:open:7", user_data).replies[-1][0]
    title = p.note_sections(p.Path(user_data["last_results"][6]))["title"]
    assert opened.startswith(f"# {title}") and "## Transcript" not in opened


def test_numbers_match_note_command(folder, monkeypatch):
    note(folder, 1, "Python tip one")
    note(folder, 2, "Cooking tip")
    monkeypatch.setattr(p, "embed", fake_embed(close_to_query=("Python",)))
    user_data = {}
    search("python", user_data)
    msg = Msg()
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.note(upd, types.SimpleNamespace(args=["1"], user_data=user_data)))
    assert msg.replies[-1][0].startswith("# Python tip one")


def test_ollama_off_falls_back_to_exact_words(folder, monkeypatch):
    note(folder, 1, "Strix security", points=("Strix finds bugs.",))
    note(folder, 2, "Cooking")

    def down(texts, prefix):
        raise p.requests.exceptions.ConnectionError("Ollama is off")
    monkeypatch.setattr(p, "embed", down)
    results, meaning = p.ranked_search("strix")
    assert not meaning and [r["title"] for r in results] == ["Strix security"]
    text, markup = search("strix", {}).replies[-1]
    assert text.startswith(bot.OLLAMA_OFF_LINE) and "1. Strix security" in text and labels(markup) == ["Open 1"]
    assert search("nothing", {}).replies[-1][0].startswith(bot.OLLAMA_OFF_LINE)


def test_search_on_200_notes_is_fast(folder, monkeypatch):
    for n in range(200):
        path = folder / f"2026-{1 + n % 12:02d}-{1 + n % 28:02d}_{n:04d}_note.md"
        path.write_text(f"# Note {n} about topic {n % 17}\n\n- Category: tech\n\n## Summary\nSummary {n}.\n\n"
                        f"## Key points\n- Point about python {n}\n- Another point\n\n## Transcript\n"
                        + "words " * 300 + "\n", encoding="utf-8")
    monkeypatch.setattr(p, "embed", lambda texts, prefix: [[1.0, float(len(t) % 7)] for t in texts])
    p.sync_search_index()                                                          # first build, done once
    started = time.perf_counter()
    search("python topic", {})
    assert time.perf_counter() - started < 3


def vec_embed(query_vec, note_vecs):
    """Query gets query_vec; a note gets the first vector whose key is in its text."""
    def embed(texts, prefix):
        if prefix.startswith("search_query"):
            return [query_vec for _ in texts]
        return [next((v for k, v in note_vecs.items() if k in t), [0.0, 1.0]) for t in texts]
    return embed


def test_below_the_floor_says_no_notes_found(folder, monkeypatch):
    note(folder, 1, "Claude Code plugins", points=("Plugins for Claude Code.",))
    note(folder, 2, "Stay motivated", points=("Small wins keep you going.",))
    # cosine with the query: 0.45 for both notes, below the 0.5 floor; no exact words
    monkeypatch.setattr(p, "embed", vec_embed([1.0, 0.0], {"Claude": [0.45, 0.893], "motivated": [0.45, 0.893]}))
    monkeypatch.setattr(p, "SEARCH_MIN_SCORE", 0.5)
    assert p.ranked_search("banana bread recipe") == ([], True)
    text, markup = search("banana bread recipe", {}).replies[-1]
    assert text == '🔍 No notes found for "banana bread recipe".' and markup is None


def test_above_the_floor_or_with_a_title_match_is_shown(folder, monkeypatch):
    note(folder, 1, "Remotion basics", points=("Make videos with code.",))
    note(folder, 2, "Pasta night", points=("Cook pasta.",))
    note(folder, 3, "Knitting", points=("Banana bread is not here.",))     # has the word "banana"
    monkeypatch.setattr(p, "embed", vec_embed([1.0, 0.0], {"Remotion": [0.8, 0.6], "Pasta": [0.3, 0.954],
                                                          "Knitting": [0.2, 0.98]}))
    monkeypatch.setattr(p, "SEARCH_MIN_SCORE", 0.5)
    titles = [r["title"] for r in p.ranked_search("AI video tools")[0]]
    assert titles == ["Remotion basics"]                                          # 0.8 kept, 0.3 dropped
    assert [r["title"] for r in p.ranked_search("banana")[0]] == ["Remotion basics"]  # shared word not enough
    assert [r["title"] for r in p.ranked_search("knitting")[0]] == ["Knitting", "Remotion basics"]  # title 0.2 kept, first


def raw_embed(cosines):
    """Each note's raw cosine with the query, keyed by a word in its text."""
    def embed(texts, prefix):
        if prefix.startswith("search_query"):
            return [[1.0, 0.0] for _ in texts]
        c = [next(v for k, v in cosines.items() if k in t) for t in texts]
        return [[v, (1 - v * v) ** 0.5] for v in c]
    return embed


def test_real_note_scores_banana_bread_finds_nothing_even_with_shared_words(folder, monkeypatch):
    # real notes: unrelated queries reach 0.50-0.55 raw; min-max spread would turn 0.55 into 1.0
    for n, (word, cos) in enumerate([("Alpha", 0.50), ("Beta", 0.52), ("Gamma", 0.53), ("Delta", 0.55)], 1):
        note(folder, n, f"{word} tips", points=(f"A recipe with bread for {word}.",))   # shares exact words
    monkeypatch.setattr(p, "embed", raw_embed({"Alpha": 0.50, "Beta": 0.52, "Gamma": 0.53, "Delta": 0.55}))
    monkeypatch.setattr(p, "SEARCH_MIN_SCORE", 0.6)
    assert p.ranked_search("banana bread recipe") == ([], True)
    assert search("banana bread recipe", {}).replies[-1][0] == '🔍 No notes found for "banana bread recipe".'
    msg = Msg()                                                                    # chat search, same rule
    msg.text, msg.reply_to_message = "do I have a note on banana bread recipe?", None
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1),
                                effective_chat=types.SimpleNamespace(id=1))
    asyncio.run(bot.chat(upd, types.SimpleNamespace(user_data={}, chat_data={})))
    assert msg.replies[-1][0] == '🔍 No notes found for "banana bread recipe".'


def test_real_note_scores_a_close_note_is_listed(folder, monkeypatch):
    note(folder, 1, "Remotion basics", points=("Make videos with code.",))
    note(folder, 2, "Pasta night", points=("Cook pasta.",))
    monkeypatch.setattr(p, "embed", raw_embed({"Remotion": 0.70, "Pasta": 0.52}))
    monkeypatch.setattr(p, "SEARCH_MIN_SCORE", 0.6)
    text, markup = search("AI video tools", {}).replies[-1]
    assert "1. Remotion basics" in text and "Pasta night" not in text and labels(markup) == ["Open 1"]


def test_default_floor_is_0_6(monkeypatch):
    import importlib
    monkeypatch.delenv("SEARCH_MIN_SCORE", raising=False)
    try:
        assert importlib.reload(p).SEARCH_MIN_SCORE == 0.6
    finally:
        importlib.reload(p)


def test_the_floor_comes_from_the_settings(monkeypatch):
    import importlib
    monkeypatch.setenv("SEARCH_MIN_SCORE", "0.42")
    try:
        assert importlib.reload(p).SEARCH_MIN_SCORE == 0.42
    finally:
        monkeypatch.delenv("SEARCH_MIN_SCORE")
        importlib.reload(p)


@pytest.mark.parametrize("message, words", [
    ("find the video about Claude Code plugins", "Claude Code plugins"),
    ("Find me the reel on staying motivated?", "staying motivated"),
    ("which note talked about AI video tools", "AI video tools"),
    ("Which video was about Remotion?", "Remotion"),
    ("do I have a note on Strix", "Strix"),
    ("Do I have any notes about python?", "python"),
    ("I finished the video about Remotion", ""),
    ("what is Strix used for?", ""),
    ("show me the note about Strix", ""),                       # "show" opens one note (show_note)
])
def test_find_note_phrases(message, words):
    assert p.find_note_words(message) == words


def test_chat_find_phrase_uses_the_same_search_without_the_ai(folder, monkeypatch):
    note(folder, 1, "Strix security", points=("Strix finds bugs.",))
    monkeypatch.setattr(p, "embed", vec_embed([1.0, 0.0], {"Strix": [1.0, 0.0]}))
    monkeypatch.setattr(p, "detect_intent", lambda m: pytest.fail("no AI call for a find phrase"))
    msg = Msg()
    msg.text, msg.reply_to_message = "do I have a note on Strix?", None
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1),
                                effective_chat=types.SimpleNamespace(id=1))
    user_data = {}
    asyncio.run(bot.chat(upd, types.SimpleNamespace(user_data=user_data, chat_data={})))
    text, markup = msg.replies[-1]
    assert text.startswith('🔍 Notes for "Strix":') and labels(markup) == ["Open 1"]
    assert user_data["last_results"][0].endswith("note-1.md")


def test_score_script_prints_numbers_only(monkeypatch, capsys):
    import sys
    from pathlib import Path
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
    import search_scores
    monkeypatch.setattr(p, "enrich_with_github", lambda r, c, t: r)
    monkeypatch.setattr(p, "embed", lambda texts, prefix: [[1.0, 0.1 * (len(t) % 7)] for t in texts])
    assert search_scores.main(["--sample", "strix scanner"]) == 0
    out = capsys.readouterr().out
    assert "[query] strix scanner" in out and "meaning  exact" in out
    titles = [t for t, *_ in __import__("chat_sim").SAMPLE_NOTES]
    assert not any(t in out for t in titles)                                     # no titles, no note text
