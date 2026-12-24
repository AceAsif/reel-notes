"""Auto lookups: a 🔗 look-up action's page is read and summed up by the local AI (mocked here),
then Try it / Drop it. Nothing is ticked without a tap."""
import asyncio
import os
import types
from datetime import date

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import bot  # noqa: E402
import processor  # noqa: E402

README = "# Strix\n" + "Strix is an open-source AI tool that tests your app for security holes. " * 8


def note(resource: str = "- Strix — https://github.com/usestrix/strix", action: str = "🔗 Find the Strix GitHub repo and read its README") -> None:
    folder = processor.NOTES_DIR
    folder.mkdir(exist_ok=True)
    (folder / f"{date.today()}_1200_s.md").write_text(
        f"# Strix\n\n- Source: https://www.instagram.com/reel/ABC/\n\n## Key points\n- k\n\n"
        f"## Resources\n{resource}\n\n## Action items\n- [ ] {action}\n", encoding="utf-8")


def fake_get(seen, status=200, text=README):
    def get(url, **k):
        seen.append(url)
        return types.SimpleNamespace(status_code=status, text=text, headers={"Content-Type": "text/plain"})
    return get


def test_repo_readme_is_read_and_summed_up(monkeypatch):
    note()
    seen, prompts = [], []
    monkeypatch.setattr(processor.requests, "get", fake_get(seen))
    def ai(prompt, **k):
        prompts.append(prompt)
        return {"lines": ["It finds security holes.", "Install: pipx install strix-agent", "", "Free.",
                          "Needs Docker.", "Sixth line is cut."]}
    monkeypatch.setattr(processor, "ask_ollama_json", ai)
    action = processor.open_actions()[0]
    found = processor.lookup_summary(action)
    assert seen == ["https://raw.githubusercontent.com/usestrix/strix/HEAD/README.md"]
    assert found == {"link": "https://github.com/usestrix/strix", "title": "usestrix/strix",
                     "lines": ["It finds security holes.", "Install: pipx install strix-agent", "Free.",
                               "Needs Docker.", "Sixth line is cut."]}
    assert "Strix is an open-source" in prompts[0] and "read its README" in prompts[0]


def test_no_page_link_means_no_lookup(monkeypatch):
    note(resource="- Strix — No link found")             # only the reel: nothing to read
    monkeypatch.setattr(processor.requests, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError))
    assert processor.lookup_summary(processor.open_actions()[0]) is None


def test_unreadable_page_is_skipped_quietly_under_a_nudge(monkeypatch):
    note(resource="- Hallmark — https://example.com/hallmark", action="🔗 Set up Hallmark from its site")
    monkeypatch.setattr(processor.requests, "get", fake_get([], status=403))
    with __import__("pytest").raises(processor.LookupFailed):
        processor.lookup_summary(processor.open_actions()[0])          # the reason is still known
    sent = []
    async def send(text, **k):
        sent.append(text)
    asyncio.run(bot.send_lookup(send, processor.open_actions()[0]))
    assert sent == []                                                  # but nothing is posted


@__import__("pytest").mark.parametrize("link", [
    "https://www.youtube.com/watch?v=abc", "https://youtu.be/abc", "https://www.facebook.com/x/videos/1",
    "https://m.facebook.com/watch?v=1"])
def test_video_and_social_links_are_not_looked_up(monkeypatch, link):
    note(resource=f"- Talk — {link}", action="🔗 Watch the talk")
    monkeypatch.setattr(processor.requests, "get", lambda *a, **k: (_ for _ in ()).throw(AssertionError))
    assert processor.lookup_summary(processor.open_actions()[0]) is None


@__import__("pytest").mark.parametrize("link,first", [
    ("https://github.com/Leonxlnx/taste-skill", "Leonxlnx/taste-skill/HEAD/README.md"),
    ("https://github.com/Leonxlnx/taste-skill?tab=readme-ov-file", "Leonxlnx/taste-skill/HEAD/README.md"),
    ("https://github.com/Leonxlnx/taste-skill/tree/main/skills", "Leonxlnx/taste-skill/main/skills/README.md"),
    ("https://github.com/Leonxlnx/taste-skill/blob/main/skills/taste/SKILL.md",
     "Leonxlnx/taste-skill/main/skills/taste/SKILL.md"),
])
def test_github_links_never_read_the_web_page(monkeypatch, link, first):
    seen = []
    monkeypatch.setattr(processor.requests, "get", fake_get(seen))
    title, text = processor.lookup_page(link)
    assert seen == ["https://raw.githubusercontent.com/" + first] and text == README
    assert title.startswith("Leonxlnx/taste-skill")


def test_github_readme_with_another_name_comes_from_the_api(monkeypatch):
    seen = []
    def get(url, **k):
        seen.append(url)
        ok = "api.github.com" in url
        return types.SimpleNamespace(status_code=200 if ok else 404, text=README if ok else "", headers={})
    monkeypatch.setattr(processor.requests, "get", get)
    assert processor.lookup_page("https://github.com/a/b")[1] == README
    assert "github.com/a/b" not in [u.split("://")[1] for u in seen]   # never the 429-prone page


def test_nudge_adds_lookup_then_try_it_picks_it_and_never_done(monkeypatch):
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    note()
    monkeypatch.setattr(processor.requests, "get", fake_get([]))
    monkeypatch.setattr(processor, "ask_ollama_json", lambda p, **k: {"lines": ["It finds security holes."]})
    sent = []
    async def send_message(chat_id, text, reply_markup=None, **k):
        sent.append((text, reply_markup))
    asyncio.run(bot.send_nudge(types.SimpleNamespace(send_message=send_message), 1, "🎯 One action:"))
    text, kb = sent[-1]
    assert text.startswith("🔎 I looked it up: usestrix/strix\nFor: Find the Strix GitHub repo and read its README\n"
                           "• It finds security holes.\n🔗 https://github.com/usestrix/strix")
    data = [b.callback_data for b in kb.inline_keyboard[0]]
    assert data[0].startswith("lookup:try:") and data[1].startswith("lookup:drop:")

    replies = []
    async def reply_text(t, reply_markup=None):
        replies.append((t, reply_markup))
    async def answer(*a, **k): pass
    async def edit_markup(m): pass
    query = types.SimpleNamespace(data=data[0], answer=answer, edit_message_reply_markup=edit_markup,
                                  message=types.SimpleNamespace(reply_text=reply_text))
    asyncio.run(bot.lookup_button_pressed(types.SimpleNamespace(
        callback_query=query, effective_user=types.SimpleNamespace(id=1)), None))
    action = processor.open_actions()[0]                   # still open: Try it is not Done
    assert processor.action_id(action) in processor.week_picks()
    assert replies[-1][0].startswith("⭐ Good. Added to your 3 for this week")
    assert replies[-1][1].inline_keyboard[0][0].callback_data == f"nudge:done:{processor.action_id(action)}"


def test_other_kinds_are_not_looked_up(monkeypatch):
    note(action="🤖 Ask Claude to explain Strix")
    monkeypatch.setattr(processor, "lookup_summary", lambda a: (_ for _ in ()).throw(AssertionError))
    async def send(*a, **k): raise AssertionError
    asyncio.run(bot.send_lookup(send, processor.open_actions()[0]))
