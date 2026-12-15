"""Emoji and non-English text never crash the bot with a Windows 'charmap' error."""
import asyncio
import io
import sys

import bot
import processor
import pytest

TITLE = "🔥 Café — 日本語 تجربة"


def cp1252_console(monkeypatch):
    """stdout and stderr like the bot's on Windows when the tray sends them to the log file."""
    out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    err = io.TextIOWrapper(io.BytesIO(), encoding="cp1252")
    monkeypatch.setattr(sys, "stdout", out)
    monkeypatch.setattr(sys, "stderr", err)
    return out, err


def test_cp1252_console_is_the_bug(monkeypatch):
    cp1252_console(monkeypatch)
    with pytest.raises(UnicodeEncodeError, match="charmap"):
        processor._log_notes(TITLE)


def test_utf8_console_prints_emoji_and_non_english_text(monkeypatch):
    out, err = cp1252_console(monkeypatch)
    bot.utf8_console()
    processor._log_notes(TITLE)
    print(TITLE, file=sys.stderr, flush=True)
    assert TITLE in out.buffer.getvalue().decode("utf-8")
    assert TITLE in err.buffer.getvalue().decode("utf-8")


class Status:
    def __init__(self):
        self.texts = []

    async def edit_text(self, text, **kwargs):
        self.texts.append(text)


def test_failed_reel_logs_the_full_traceback(monkeypatch):
    out, err = cp1252_console(monkeypatch)
    bot.utf8_console()

    def fail(url, workdir):
        raise RuntimeError(f"bad title {TITLE}")
    monkeypatch.setattr(bot.processor, "download_media", fail)
    status = Status()
    asyncio.run(bot.note_from_link(status, "https://www.facebook.com/reel/123/"))
    sys.stderr.flush()
    log = err.buffer.getvalue().decode("utf-8")
    assert "Traceback (most recent call last)" in log and f"RuntimeError: bad title {TITLE}" in log
    assert status.texts[0].startswith(f"❌ Something went wrong: bad title {TITLE}")
