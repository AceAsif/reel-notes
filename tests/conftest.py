"""Shared test setup: no test may read or write the bot's real private files."""
import sys
import types
from pathlib import Path

import pytest

sys.modules.setdefault("pytesseract", types.SimpleNamespace(pytesseract=types.SimpleNamespace()))
sys.modules.setdefault("faster_whisper", types.SimpleNamespace(WhisperModel=None))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session", autouse=True)
def real_notes_folder_is_protected():
    """No test may write into the real notes folder from .env (or the default 'notes')."""
    import os
    from dotenv import dotenv_values
    import processor
    real = dotenv_values(ROOT / ".env").get("NOTES_DIR") or os.getenv("NOTES_DIR") or str(ROOT / "notes")
    processor.PROTECTED_NOTES_DIR = Path(real)
    processor.PROTECTED_PENDING_DIR = processor.PENDING_DIR
    yield
    processor.PROTECTED_NOTES_DIR = processor.PROTECTED_PENDING_DIR = None


@pytest.fixture(autouse=True)
def private_files_in_tmp(tmp_path, monkeypatch):
    import processor
    for name, file in (("STATE_FILE", "state.json"), ("CLEANUP_UNDO_FILE", "undo.json"),
                       ("SENT_JOBS_FILE", "sent.json"), ("REMINDERS_FILE", "reminders.json"),
                       ("LINK_INDEX_FILE", "link_index.json"), ("SEARCH_INDEX_FILE", "search_index.json"),
                       ("NAME_FIXES_LOCAL_FILE", "name_fixes.local.json"), ("VIDEO_KEYS_FILE", "video_keys.json"),
                       ("PENDING_JOBS_FILE", "pending_jobs.json"), ("ZIP_DIR", "zips")):
        monkeypatch.setattr(processor, name, tmp_path / "private" / file, raising=False)
    monkeypatch.setattr(processor, "PENDING_DIR", tmp_path / "private" / "pending", raising=False)
    monkeypatch.setattr(processor, "NOTES_DIR", tmp_path / "private" / "notes_folder", raising=False)
    # no test may reach a real Ollama on this PC: a test that needs the AI mocks requests.post itself
    def no_network(*a, **k):
        raise processor.requests.exceptions.ConnectionError("no network in tests")
    monkeypatch.setattr(processor.requests, "post", no_network)
    monkeypatch.setattr(processor.requests, "get", no_network)     # /health and the weekly review ask Ollama
    monkeypatch.setattr(processor.requests, "head", no_network)    # the link check
    monkeypatch.setattr(processor, "youtube_search", no_network)   # a test that needs it fakes it
    processor._youtube_cache.clear()                                # no search result from another test
    monkeypatch.setattr(processor, "youtube_duration", lambda video_id: 0)
    # bot.py loads the real .env: no test may read this PC's browser cookies
    for name in ("YTDLP_COOKIES_BROWSER", "YTDLP_COOKIES_FILE", "IG_COOKIES_BROWSER", "IG_COOKIES_PROFILE"):
        monkeypatch.delenv(name, raising=False)
    (tmp_path / "private").mkdir()
