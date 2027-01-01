"""Instagram sign-in fallback: only Instagram, only after a restricted/login error, one retry.
yt-dlp is faked. No network, no real browser cookies."""
import os
from pathlib import Path

import pytest

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import processor  # noqa: E402
from tests.test_download_errors import INSTAGRAM_LOGIN, fake_ytdlp  # noqa: E402

REEL = "https://www.instagram.com/reel/DgdpybAvgHY/"
RESTRICTED = ("ERROR: [Instagram] DgdpybAvgHY: This content isn't available to everyone: "
              "It can't be seen by certain audiences.")
NO_FIREFOX = "could not find firefox cookies database in [file]"


def fails_then(first_error, second):
    """First call fails with `first_error`; the retry runs `second(opts)`."""
    def behave(opts):
        if "cookiesfrombrowser" not in opts:
            opts["logger"].error(first_error)
            return None
        return second(opts)
    return behave


def good(opts):
    (Path(opts["outtmpl"]).parent / "item_NA.mp4").write_bytes(b"video")
    return {"description": "cap", "uploader": "Ann"}


def fails(message):
    def behave(opts):
        opts["logger"].error(message)
        return None
    return behave


def raises(message):
    def behave(opts):
        raise RuntimeError(message)
    return behave


def fake_jar(monkeypatch, names):
    """Fake browser cookie jar: cookie names only, dummy values. Never the real browser."""
    import yt_dlp.cookies
    from http.cookiejar import Cookie
    jar = [Cookie(0, n, "x", None, False, ".instagram.com", True, True, "/", True, True, None,
                  False, None, None, {}) for n in names]
    monkeypatch.setattr(yt_dlp.cookies, "extract_cookies_from_browser", lambda *a, **k: jar)


@pytest.fixture
def firefox(monkeypatch):
    monkeypatch.setenv("IG_COOKIES_BROWSER", "firefox")
    fake_jar(monkeypatch, ["sessionid", "csrftoken"])       # signed in


def test_restricted_reel_retries_once_with_firefox_and_marks_sign_in(tmp_path, monkeypatch, firefox, capsys):
    calls = fake_ytdlp(monkeypatch, fails_then(RESTRICTED, good))
    slides, caption, creator = processor.download_media(REEL, tmp_path)
    assert [s.name for s in slides] == ["item_NA.mp4"] and creator["used_sign_in"] is True
    assert len(calls) == 2
    assert "cookiesfrombrowser" not in calls[0] and "cookiefile" not in calls[0]   # first try: none
    assert calls[1]["cookiesfrombrowser"] == ("firefox", None)
    assert "trying once with firefox sign-in" in capsys.readouterr().out


def test_login_error_also_uses_the_fallback(tmp_path, monkeypatch, firefox):
    calls = fake_ytdlp(monkeypatch, fails_then(INSTAGRAM_LOGIN, good))
    assert processor.download_media(REEL, tmp_path)[2]["used_sign_in"] is True
    assert len(calls) == 2


def test_profile_setting_is_passed(tmp_path, monkeypatch, firefox):
    monkeypatch.setenv("IG_COOKIES_PROFILE", "spare")
    calls = fake_ytdlp(monkeypatch, fails_then(RESTRICTED, good))
    processor.download_media(REEL, tmp_path)
    assert calls[1]["cookiesfrombrowser"] == ("firefox", "spare")


def test_a_normal_download_never_uses_the_sign_in(tmp_path, monkeypatch, firefox):
    calls = fake_ytdlp(monkeypatch, good)
    creator = processor.download_media(REEL, tmp_path)[2]
    assert len(calls) == 1 and "cookiesfrombrowser" not in calls[0]
    assert "used_sign_in" not in creator


@pytest.mark.parametrize("url", ["https://www.youtube.com/shorts/abc", "https://www.facebook.com/reel/1",
                                 "https://www.tiktok.com/@a/video/1"])
def test_other_sites_never_get_the_instagram_sign_in(tmp_path, monkeypatch, firefox, url):
    calls = fake_ytdlp(monkeypatch, fails(RESTRICTED + " login required"))
    with pytest.raises(processor.VideoNotSaved):
        processor.download_media(url, tmp_path)
    assert all("cookiesfrombrowser" not in c for c in calls)


def test_other_instagram_errors_get_no_retry(tmp_path, monkeypatch, firefox):
    calls = fake_ytdlp(monkeypatch, fails("[Instagram] x: Unable to extract video url"))
    with pytest.raises(processor.VideoNotSaved):
        processor.download_media(REEL, tmp_path)
    assert len(calls) == 1


def test_setting_off_gives_a_plain_message(tmp_path, monkeypatch):
    calls = fake_ytdlp(monkeypatch, fails(RESTRICTED))
    with pytest.raises(processor.VideoNotSaved) as err:
        processor.download_media(REEL, tmp_path)
    assert len(calls) == 1
    assert "hides this reel" in str(err.value) and "send me the video file" in str(err.value)


@pytest.mark.parametrize("second, words", [
    (raises(NO_FIREFOX), "could not find Firefox"),
    (fails(INSTAGRAM_LOGIN), "Firefox is not signed in to Instagram"),
    (fails(RESTRICTED), "still blocked"),
])
def test_retry_failure_says_which_problem(tmp_path, monkeypatch, firefox, second, words):
    calls = fake_ytdlp(monkeypatch, fails_then(RESTRICTED, second))
    with pytest.raises(processor.VideoNotSaved) as err:
        processor.download_media(REEL, tmp_path)
    assert len(calls) == 2                                   # only one retry
    text = str(err.value)
    assert words in text and "send me the video file" in text
    assert "[file]" not in text and "cookies database" not in text


def test_restricted_again_without_a_session_cookie_means_not_signed_in(tmp_path, monkeypatch, firefox):
    fake_jar(monkeypatch, ["csrftoken"])                     # Firefox has no Instagram sign-in
    fake_ytdlp(monkeypatch, fails(RESTRICTED))
    with pytest.raises(processor.VideoNotSaved) as err:
        processor.download_media(REEL, tmp_path)
    assert "not signed in to Instagram" in str(err.value)


def test_note_says_used_sign_in(tmp_path):
    data = {"title": "T", "category": "funny", "summary": "s", "used_sign_in": True}
    note = processor.save_note(dict(data), "", "", REEL, "en", "", saved_at=None)
    assert "- Download: used sign-in" in Path(note).read_text(encoding="utf-8")
