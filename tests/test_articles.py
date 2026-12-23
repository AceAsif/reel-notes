"""A web article link becomes a note: one page request, no login."""
import asyncio
import os
import types

import pytest

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import bot  # noqa: E402
import processor  # noqa: E402

BODY = " ".join(["Focus on one task at a time and turn off alerts for an hour."] * 8)
PAGE = (f"<html><head><title>How to focus | Blog</title><style>p{{color:red}}</style>"
        f"<script>var x = 1;</script></head><body><nav>Home About Login</nav>"
        f"<article><h1>How to focus</h1><p>{BODY}</p><p>Try it&nbsp;today.</p></article>"
        f"<footer>Copyright</footer></body></html>")


def fake_get(status=200, text=PAGE, kind="text/html; charset=utf-8"):
    def get(url, **k):
        return types.SimpleNamespace(status_code=status, text=text, headers={"Content-Type": kind})
    return get


def test_page_text_keeps_the_article_and_drops_menus_and_scripts():
    title, text = processor.page_text(PAGE)
    assert title == "How to focus | Blog"
    assert text.startswith("How to focus\nFocus on one task") and "Try it today." in text
    for junk in ("var x", "color:red", "Home About", "Copyright"):
        assert junk not in text


@pytest.mark.parametrize("get,why", [
    (fake_get(status=403), "error 403"),
    (fake_get(text="<html><body><p>Log in to read.</p></body></html>"), "almost no text"),
    (fake_get(kind="application/pdf"), "not a web page"),
])
def test_unreadable_pages_say_why(monkeypatch, get, why):
    monkeypatch.setattr(processor.requests, "get", get)
    with pytest.raises(processor.VideoNotSaved, match=why):
        processor.fetch_article("https://example.com/a")


LOGIN_FORM = ("<html><head><title>LinkedIn Login, Sign in | LinkedIn</title></head><body><main>"
              + "<p>Sign in</p><p>Email or phone</p><p>Password</p><p>Forgot password?</p>" * 6
              + "</main></body></html>")


@pytest.mark.parametrize("final_url,html", [
    ("https://www.linkedin.com/uas/login?session_redirect=x", PAGE),    # redirected to a login page
    ("https://example.com/feed/", LOGIN_FORM),                          # a login form by its title
])
def test_login_pages_make_no_note(monkeypatch, final_url, html):
    def get(url, **k):
        return types.SimpleNamespace(status_code=200, text=html, url=final_url,
                                     headers={"Content-Type": "text/html"})
    monkeypatch.setattr(processor.requests, "get", get)
    with pytest.raises(processor.VideoNotSaved, match="login or sign-in page"):
        processor.fetch_article("https://www.linkedin.com/feed/")


def test_an_article_about_signing_in_is_still_read():
    long_text = "How to sign in to your bank safely. Use a password manager. " * 60
    assert not processor.is_login_page("https://example.com/blog/sign-in-tips", "How to sign in safely", long_text)
    assert not processor.is_login_page("https://example.com/blog/focus", "How to focus | Blog", BODY)
    docs = "Set up auth with email links. " * 120                       # a docs page you linked yourself
    assert not processor.is_login_page("https://supabase.com/docs/guides/auth", "Auth | Docs", docs,
                                       "https://supabase.com/docs/guides/auth")


def test_article_note_is_saved_with_its_text_and_link(monkeypatch):
    monkeypatch.setattr(processor.requests, "get", fake_get())
    monkeypatch.setattr(processor, "enrich_with_github", lambda r, c, t: r)
    seen = {}
    def ai(prompt, **k):
        seen["prompt"] = prompt
        return {"title": "Focus tips", "category": "other", "summary": "s", "key_points": ["One task"],
                "resources": [], "action_items": [{"text": "Turn off alerts for an hour",
                                                   "priority": "high", "type": "habit"}], "claims": []}
    monkeypatch.setattr(processor, "ask_ollama_json", ai)
    processor.NOTES_DIR.mkdir(exist_ok=True)
    path, data = processor.article_note("https://example.com/blog/focus")
    text = path.read_text(encoding="utf-8")
    assert "- Source: https://example.com/blog/focus" in text and "Turn off alerts" in text
    assert "## Transcript\nHow to focus\nFocus on one task" in text
    assert "Web article: How to focus | Blog" in seen["prompt"] and "var x" not in seen["prompt"]


def test_a_web_link_goes_to_the_article_path(monkeypatch):
    calls = []
    def article_note(url):
        calls.append(url)
        raise processor.VideoNotSaved("❌ The page answered with error 404, so I made no note.")
    monkeypatch.setattr(processor, "article_note", article_note)
    monkeypatch.setattr(processor, "download_media", lambda *a: pytest.fail("not a video"))
    edits = []
    async def edit_text(t, **k):
        edits.append(t)
    status = types.SimpleNamespace(edit_text=edit_text)
    assert asyncio.run(bot.note_from_link(status, "https://example.com/x")) is None
    assert calls == ["https://example.com/x"] and edits[-1].startswith("❌ The page answered")
