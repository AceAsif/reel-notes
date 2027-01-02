"""Light commands answer while a video is processing; videos still run one at a time;
two writes at the same time lose nothing."""
import asyncio
import os
import threading
import time
import types
from pathlib import Path

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import bot  # noqa: E402
import processor  # noqa: E402


class Status:
    """A status message: remembers every text it was edited to."""
    def __init__(self):
        self.texts = []

    async def edit_text(self, text, **kwargs):
        self.texts.append(text)


def slow_video(monkeypatch, release: threading.Event, running: list, most: list):
    """download_media blocks (in its thread) until `release` is set, like a long video."""
    def download_media(url, folder):
        running.append(url)
        most.append(len(running))
        release.wait(5)
        running.remove(url)
        return [Path(folder) / "reel.mp4"], "", ""
    monkeypatch.setattr(processor, "download_media", download_media)
    monkeypatch.setattr(processor, "process_videos", lambda *a, **k: (Path("n.md"), {}))
    async def no_reply(*a): pass
    monkeypatch.setattr(bot, "send_note_reply", no_reply)


def test_build_app_handles_updates_at_the_same_time():
    bot.TOKEN = "123:ABC"
    assert bot.build_app().concurrent_updates > 1


def test_todo_answers_while_a_video_is_processing(monkeypatch):
    release, running, most = threading.Event(), [], []
    slow_video(monkeypatch, release, running, most)
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    monkeypatch.setattr(bot, "todo_page", lambda *a: ("No open actions", None))
    replies = []
    async def reply_text(text, reply_markup=None):
        replies.append(text)
    upd = types.SimpleNamespace(message=types.SimpleNamespace(reply_text=reply_text),
                                effective_user=types.SimpleNamespace(id=1))
    ctx = types.SimpleNamespace(args=[], user_data={})

    async def run():
        video = asyncio.create_task(bot.note_from_link(Status(), "https://youtu.be/a"))
        while not running:                       # the video job is busy in its thread
            await asyncio.sleep(0.01)
        await asyncio.wait_for(bot.todo(upd, ctx), 2)
        assert replies == ["No open actions"] and not video.done()
        release.set()
        await video
    asyncio.run(run())


def test_second_video_is_queued_not_run_at_the_same_time(monkeypatch):
    release, running, most = threading.Event(), [], []
    slow_video(monkeypatch, release, running, most)
    first, second = Status(), Status()

    async def run():
        one = asyncio.create_task(bot.note_from_link(first, "https://youtu.be/a"))
        while not running:
            await asyncio.sleep(0.01)
        two = asyncio.create_task(bot.note_from_link(second, "https://youtu.be/b"))
        await asyncio.sleep(0.2)
        assert running == ["https://youtu.be/a"]          # the second one waits in line
        assert second.texts[0].startswith("Queued (position 1)")
        release.set()
        await asyncio.wait_for(asyncio.gather(one, two), 5)
    asyncio.run(run())
    assert max(most) == 1                                  # never two at once
    assert not any(t.startswith("Queued") for t in first.texts)
    assert second.texts[1] == "Your turn ⏳ Downloading..."
    assert not bot._video_lock.locked() and bot._video_waiting == 0


def test_busy_state_file_is_read_again_not_moved_aside(monkeypatch):
    processor.save_state({"usage": {"todo": 3}})
    real_read, calls = Path.read_text, []
    def busy_once(self, *a, **k):               # another thread is swapping the file in
        calls.append(self)
        if len(calls) == 1:
            raise PermissionError(13, "busy")
        return real_read(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", busy_once)
    assert processor.load_state() == {"usage": {"todo": 3}}
    assert not list(processor.STATE_FILE.parent.glob("*.broken-*"))


def test_two_writes_at_once_lose_nothing(monkeypatch):
    real_load = processor.load_state
    def slow_load():                            # a wide gap between read and write
        state = real_load()
        time.sleep(0.002)
        return state
    monkeypatch.setattr(processor, "load_state", slow_load)

    def count():
        for _ in range(20):
            processor.count_usage("todo")
    threads = [threading.Thread(target=count) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert processor.load_state()["usage"]["todo"] == 40


def test_nudge_reads_notes_off_the_main_loop(monkeypatch):
    """A slow notes folder (Drive syncing) must not freeze the bot: notes are read in a thread."""
    seen = []
    def pick_nudge(**k):
        seen.append(threading.current_thread() is threading.main_thread())
    monkeypatch.setattr(processor, "notes_ready", lambda: True)
    monkeypatch.setattr(processor, "pick_nudge", pick_nudge)
    async def send_message(*a, **k): pass
    asyncio.run(bot.send_nudge(types.SimpleNamespace(send_message=send_message), 1, "hi"))
    assert seen == [False]


def test_failed_link_is_listed_by_retry_and_a_retry_clears_it(monkeypatch):
    def broken(url, folder):
        raise RuntimeError("network hiccup")
    monkeypatch.setattr(processor, "download_media", broken)
    asyncio.run(bot.note_from_link(Status(), "https://youtu.be/a"))
    assert processor.failed_links()[0]["url"] == "https://youtu.be/a"
    assert processor.failed_links()[0]["error"] == "network hiccup"

    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    replies = []
    async def reply(text, reply_markup=None, **k):
        replies.append((text, reply_markup))
        return Status()
    ctx = types.SimpleNamespace(user_data={})
    upd = types.SimpleNamespace(message=types.SimpleNamespace(reply_text=reply),
                                effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.retry_cmd(upd, ctx))
    assert "1. https://youtu.be/a" in replies[0][0]
    assert replies[0][1].inline_keyboard[0][0].callback_data == "retry:0"

    release, running, most = threading.Event(), [], []
    release.set()
    slow_video(monkeypatch, release, running, most)                 # now the download works
    async def answer(*a, **k): pass
    query = types.SimpleNamespace(data="retry:0", answer=answer, message=types.SimpleNamespace(reply_text=reply))
    asyncio.run(bot.retry_button_pressed(
        types.SimpleNamespace(callback_query=query, effective_user=types.SimpleNamespace(id=1)), ctx))
    assert replies[-1][0].startswith("🔁 Trying again") and processor.failed_links() == []
