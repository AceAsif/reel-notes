"""Links still being processed are kept in pending_jobs.json, so a restart resumes them.
The file is in a temp folder (conftest). Fake links only."""
import asyncio
import json
import os
import types
from datetime import datetime, timedelta

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import bot  # noqa: E402
import processor  # noqa: E402

REEL = "https://www.instagram.com/reel/ABC123/"


def write_jobs(jobs):
    processor.PENDING_JOBS_FILE.write_text(json.dumps(jobs), encoding="utf-8")


def job(attempts=0, hours_ago=1, message_id=7):
    started = (datetime.now() - timedelta(hours=hours_ago)).isoformat(timespec="seconds")
    return {"chat_id": 1, "message_id": message_id, "url": REEL, "started": started, "attempts": attempts}


def test_save_and_remove():
    a = processor.add_pending_job(1, 7, REEL)
    b = processor.add_pending_job(1, 8, REEL)
    saved = json.loads(processor.PENDING_JOBS_FILE.read_text(encoding="utf-8"))
    assert [j["message_id"] for j in saved] == [7, 8] and saved[0]["attempts"] == 0
    processor.drop_pending_job(a)
    assert [j["message_id"] for j in processor._load_pending_jobs()] == [8]
    processor.drop_pending_job(b)
    assert processor._load_pending_jobs() == []
    assert not list(processor.PENDING_JOBS_FILE.parent.glob("*.tmp"))   # written via temp file


def test_two_attempts_then_give_up():
    write_jobs([job(attempts=0, message_id=1), job(attempts=1, message_id=2), job(attempts=2, message_id=3)])
    resume, give_up = processor.pending_jobs_on_startup()
    assert [(j["message_id"], j["attempts"]) for j in resume] == [(1, 1), (2, 2)]
    assert [j["message_id"] for j in give_up] == [3]
    # resumed jobs stay with their new count, so a crash during the resume still counts
    assert [j["attempts"] for j in processor._load_pending_jobs()] == [1, 2]


def test_older_than_24_hours_is_dropped():
    write_jobs([job(hours_ago=25), job(hours_ago=23, message_id=9)])
    resume, give_up = processor.pending_jobs_on_startup()
    assert [j["message_id"] for j in resume] == [9] and give_up == []
    assert [j["message_id"] for j in processor._load_pending_jobs()] == [9]


def test_corrupt_file_is_ignored_safely():
    processor.PENDING_JOBS_FILE.write_text("{not json", encoding="utf-8")
    assert processor.pending_jobs_on_startup() == ([], [])
    write_jobs([{"url": REEL}, "junk", job(message_id=5)])     # bad entries are skipped
    resume, _ = processor.pending_jobs_on_startup()
    assert [j["message_id"] for j in resume] == [5]


class FakeBot:
    def __init__(self):
        self.sent = []

    async def send_message(self, chat_id, text, **kw):
        self.sent.append(text)
        return types.SimpleNamespace(chat_id=chat_id, message_id=100 + len(self.sent),
                                     edit_text=lambda *a, **k: asyncio.sleep(0))


def run_startup(monkeypatch):
    """Run the startup job with a fake bot. Returns (messages sent, links resumed)."""
    resumed = []

    async def fake_note_from_link(status, url, user_data=None, job=None):
        resumed.append((url, job["attempts"], user_data))

    monkeypatch.setattr(bot, "note_from_link", fake_note_from_link)

    async def go():
        tasks = []
        app = types.SimpleNamespace(create_task=lambda c: tasks.append(asyncio.ensure_future(c)))
        fake = FakeBot()
        await bot.resume_pending_jobs(types.SimpleNamespace(bot=fake, application=app))
        await asyncio.gather(*tasks)
        return fake.sent

    return asyncio.run(go()), resumed


def test_resume_on_startup(monkeypatch):
    write_jobs([job(attempts=0, message_id=1), job(attempts=2, message_id=2)])
    sent, resumed = run_startup(monkeypatch)
    assert any(t.startswith("Could not finish this reel, please send the link again") for t in sent)
    assert any(t.startswith("Bot restarted. Resuming your reel...") for t in sent)
    assert resumed == [(REEL, 1, None)]          # no user_data: no "Already saved" card or skip


def test_no_resume_when_note_exists_or_link_in_line(monkeypatch):
    other = "https://www.instagram.com/reel/XYZ/"
    write_jobs([job(message_id=1), {**job(message_id=2), "url": other}])
    monkeypatch.setattr(processor, "find_note_by_source", lambda url: "note.md" if url == REEL else None)
    monkeypatch.setattr(bot, "_links_in_line", [processor.normalise_url(other)])
    assert run_startup(monkeypatch) == ([], [])
    assert processor._load_pending_jobs() == []


def test_startup_with_broken_file_does_nothing(monkeypatch):
    processor.PENDING_JOBS_FILE.write_text("\x00\x01", encoding="utf-8")
    assert run_startup(monkeypatch) == ([], [])


def note_pipeline(monkeypatch, tmp_path, fail=None):
    notes = tmp_path / "notes"
    notes.mkdir()
    monkeypatch.setattr(processor, "NOTES_DIR", notes)
    monkeypatch.setattr(processor, "download_media",
                        lambda url, folder: ([folder / "reel.mp4"], "", {"name": "", "video_key": ""}))

    def process_videos(videos, url, caption="", creator=None, **kw):
        assert processor._load_pending_jobs(), "the job is saved while it runs"
        if fail:
            raise fail
        path = notes / "note.md"
        path.write_text(f"# Note\n\n- Source: {url}\n", encoding="utf-8")
        return path, {}

    monkeypatch.setattr(processor, "process_videos", process_videos)
    async def no_reply(*a): pass
    monkeypatch.setattr(bot, "send_note_reply", no_reply)


def status():
    return types.SimpleNamespace(chat_id=1, message_id=7, edit_text=lambda *a, **k: asyncio.sleep(0))


def test_job_removed_when_note_saved(monkeypatch, tmp_path):
    note_pipeline(monkeypatch, tmp_path)
    assert asyncio.run(bot.note_from_link(status(), REEL))
    assert processor._load_pending_jobs() == []


def test_job_removed_after_failure_message(monkeypatch, tmp_path):
    note_pipeline(monkeypatch, tmp_path, fail=RuntimeError("Ollama is not running"))
    assert asyncio.run(bot.note_from_link(status(), REEL)) is None
    assert processor._load_pending_jobs() == []


def test_job_kept_when_bot_stops_mid_job(monkeypatch, tmp_path):
    note_pipeline(monkeypatch, tmp_path, fail=asyncio.CancelledError())
    try:
        asyncio.run(bot.note_from_link(status(), REEL))
    except asyncio.CancelledError:
        pass
    assert [j["url"] for j in processor._load_pending_jobs()] == [REEL]


def test_updates_sent_while_off_are_not_dropped():
    import inspect
    assert "drop_pending_updates" not in inspect.getsource(bot)
