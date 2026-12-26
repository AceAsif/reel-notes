"""Link check: dead links in a note are kept and marked, a network problem marks nothing, /checklinks."""
import types

import processor as p

MARK = p.BAD_LINK_MARK


def fake_github(known: dict):
    """github_request stub: path -> status (missing paths are 404)."""
    def req(path, params=None):
        status = known.get(path, 404)
        return status, ({"html_url": "https://github.com" + path[6:]} if status == 200 else None)
    return req


def fake_head(statuses: dict, calls: list):
    def head(url, **k):
        calls.append(url)
        s = statuses[url]
        if isinstance(s, Exception):
            raise s
        return types.SimpleNamespace(status_code=s, close=lambda: None)
    return head


def test_cracked_skills_fake_repo_is_marked_real_one_is_not(monkeypatch):
    monkeypatch.setattr(p, "github_request", fake_github({"/repos/nishant-Tiwari24/cracked": 200}))
    text = ("## Resources\n- Cracked Skills https://github.com/cracked-skills/cracked-skills\n"
            "- Cracked https://github.com/nishant-Tiwari24/cracked\n"
            "- Org https://github.com/cracked-skills.\n")
    new, counts = p.mark_bad_links(text)
    assert f"https://github.com/cracked-skills/cracked-skills {MARK}" in new
    assert f"https://github.com/cracked-skills. {MARK}" in new         # user page: /users/... is 404
    assert "https://github.com/nishant-Tiwari24/cracked\n" in new
    assert counts == {"checked": 3, "marked": 2, "skipped": 0}


def test_network_error_or_rate_limit_marks_nothing(monkeypatch):
    calls = []
    monkeypatch.setattr(p, "github_request", lambda path, params=None: (403, None))   # rate limit
    monkeypatch.setattr(p.requests, "head", fake_head(
        {"https://slow.example/": p.requests.exceptions.Timeout("slow")}, calls))
    text = "- A https://github.com/a/b\n- B https://slow.example/\n"
    new, counts = p.mark_bad_links(text)
    assert new == text and counts["marked"] == 0 and counts["checked"] == 2


def test_head_refused_falls_back_to_get(monkeypatch):
    calls, gets = [], []
    monkeypatch.setattr(p.requests, "head", fake_head({"https://a.example/x": 405, "https://b.example/y": 404}, calls))

    def get(url, **k):
        gets.append(url)
        return types.SimpleNamespace(status_code=200 if "a.example" in url else 404, close=lambda: None)
    monkeypatch.setattr(p.requests, "get", get)
    new, counts = p.mark_bad_links("[docs](https://a.example/x) and https://b.example/y")
    assert new == f"[docs](https://a.example/x) and https://b.example/y {MARK}"
    assert gets == ["https://a.example/x", "https://b.example/y"]


def test_login_sites_and_source_line_are_skipped(monkeypatch):
    calls = []
    monkeypatch.setattr(p.requests, "head", fake_head({}, calls))     # any request fails the test
    text = "- Source: https://example.com/reel\n- Post https://www.instagram.com/p/abc/"
    new, counts = p.mark_bad_links(text)
    assert new == text and counts == {"checked": 0, "marked": 0, "skipped": 1} and calls == []
    for url in ("https://www.instagram.com/p/x", "https://m.facebook.com/x", "https://www.linkedin.com/in/x",
                "https://vm.tiktok.com/x", "https://x.com/a/status/1"):
        assert p.link_status(url) == "skip"


def test_home_network_links_are_never_called(monkeypatch):
    calls = []
    monkeypatch.setattr(p.requests, "head", fake_head({}, calls))
    for url in ("http://192.168.1.1/reboot", "http://localhost:8080/x", "http://127.0.0.1/",
                "http://router.local/", "http://10.0.0.5/", "http://[::1]/"):
        assert p.link_status(url) == "unknown"
    assert calls == []


def test_marked_link_is_not_marked_twice(monkeypatch):
    monkeypatch.setattr(p, "link_status", lambda url: "bad")
    once, _ = p.mark_bad_links("- X https://dead.example/")
    twice, counts = p.mark_bad_links(once)
    assert twice == once == f"- X https://dead.example/ {MARK}" and counts["checked"] == 0


def test_new_note_marks_bad_links_but_not_transcript(monkeypatch):
    monkeypatch.setattr(p, "link_status", lambda url: "bad")
    data = {"title": "Cracked Skills", "category": "tool", "summary": "s", "key_points": [],
            "resources": [{"name": "Cracked", "link": "https://github.com/cracked-skills"}],
            "tags": [], "action_items": []}
    path = p.save_note(data, "see https://github.com/cracked-skills", "", "https://www.instagram.com/reel/x")
    text = path.read_text(encoding="utf-8")
    head, rest = p.note_head(text)
    assert f"https://github.com/cracked-skills {MARK}" in head
    assert MARK not in rest and "- Source: https://www.instagram.com/reel/x" in head


def test_checklinks_marks_all_notes_once_per_link(monkeypatch):
    p.NOTES_DIR.mkdir(parents=True)
    a, b = p.NOTES_DIR / "2026-12-01_0000_a.md", p.NOTES_DIR / "2026-12-02_0000_b.md"
    a.write_text("# A\n\n## Resources\n- X https://dead.example/\n\n## Transcript\nhttps://dead.example/\n",
                 encoding="utf-8")
    b.write_text("# B\n\n## Resources\n- X https://dead.example/\n- Y https://ok.example/\n"
                 "- Z https://www.tiktok.com/@x\n", encoding="utf-8")
    calls = []
    monkeypatch.setattr(p, "link_status", lambda url: calls.append(url) or ("bad" if "dead" in url else "ok"))
    monkeypatch.setattr(p, "LINK_CHECK_PAUSE", 0)
    monkeypatch.setattr(p, "after_notes_change", lambda: None)
    counts = p.check_all_links()
    assert counts == {"checked": 4, "marked": 2, "skipped": 0}       # the transcript link is not counted
    assert sorted(calls) == ["https://dead.example/", "https://ok.example/", "https://www.tiktok.com/@x"]
    assert a.read_text(encoding="utf-8").endswith("## Transcript\nhttps://dead.example/\n")
    assert f"https://dead.example/ {MARK}" in b.read_text(encoding="utf-8")


def test_checklinks_command_runs_in_background(monkeypatch):
    import asyncio
    import bot
    replies, tasks = [], []
    monkeypatch.setattr(bot, "is_allowed", lambda update: True)
    monkeypatch.setattr(bot.processor, "check_all_links", lambda: {"checked": 5, "marked": 1, "skipped": 2})

    async def reply_text(text, **k):
        replies.append(text)
    update = types.SimpleNamespace(message=types.SimpleNamespace(reply_text=reply_text))

    async def go():
        context = types.SimpleNamespace(application=types.SimpleNamespace(
            create_task=lambda coro: tasks.append(asyncio.ensure_future(coro))))
        await bot.checklinks_cmd(update, context)
        await asyncio.gather(*tasks)
    asyncio.run(go())
    assert replies[0].startswith("🔗 Checking links")
    assert replies[1] == f"🔗 Link check done: 5 checked, 1 marked {MARK}, 2 skipped (login-only sites)."
    assert bot._checklinks_running is False


def test_checklinks_is_in_help_and_botfather():
    from pathlib import Path
    assert "checklinks - " in (Path(__file__).parent.parent / "botfather-commands.txt").read_text(encoding="utf-8")
    assert "/checklinks" in Path(p.__file__).with_name("bot.py").read_text(encoding="utf-8").split("async def start")[1][:3000]
