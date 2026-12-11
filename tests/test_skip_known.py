"""A reel that already has a note is skipped: before download by its link, after download by
yt-dlp's own video ID (share links). /redo always makes the note. Fake links only."""
import asyncio
import os
import types
from pathlib import Path

os.environ.setdefault("TELEGRAM_BOT_TOKEN", "test-token")

import bot  # noqa: E402
import processor  # noqa: E402

REEL = "https://www.instagram.com/reel/ABC123/"
SHARE = "https://www.facebook.com/share/r/Xy7Kq/"
FB_REEL = "https://www.facebook.com/reel/555/"


class Status:
    def __init__(self):
        self.texts = []

    async def edit_text(self, text, **kwargs):
        self.texts.append(text)


def fake_pipeline(monkeypatch, tmp_path, keys: dict, fail_first=False):
    """download_media gives each link its video key (from `keys`) and leaves a file in the
    temp folder; process_videos writes a note with that Source. Returns (downloads, made, folders)."""
    notes = tmp_path / "notes"
    notes.mkdir(exist_ok=True)
    monkeypatch.setattr(processor, "NOTES_DIR", notes)
    downloads, made, folders = [], [], []

    def download_media(url, folder):
        downloads.append(url)
        folders.append(Path(folder))
        (Path(folder) / "reel.mp4").write_bytes(b"video")
        return [Path(folder) / "reel.mp4"], "", {"name": "", "video_key": keys.get(url, "")}

    def process_videos(videos, url, caption="", creator=None, **kw):
        if fail_first and not made:
            made.append(None)
            raise RuntimeError("Ollama is not running")
        path = notes / f"2026-12-0{len(made) + 1}_0900_note-{len(made)}.md"
        path.write_text(f"# Note {len(made)}\n\n- Source: {url}\n", encoding="utf-8")
        processor.add_to_link_index(path)
        made.append(path)
        return path, {}

    monkeypatch.setattr(processor, "download_media", download_media)
    monkeypatch.setattr(processor, "process_videos", process_videos)
    async def no_reply(*a): pass
    monkeypatch.setattr(bot, "send_note_reply", no_reply)
    return downloads, made, folders


def paste(monkeypatch, url, user_data=None):
    """Paste a link in the chat. Returns (replies, status texts)."""
    monkeypatch.setattr(bot, "ALLOWED_USER_ID", "1")
    replies, status = [], Status()
    async def reply(text, reply_markup=None):
        replies.append(text)
        return status
    msg = types.SimpleNamespace(text=url, reply_text=reply)
    upd = types.SimpleNamespace(message=msg, effective_user=types.SimpleNamespace(id=1))
    asyncio.run(bot.handle_link(upd, types.SimpleNamespace(user_data={} if user_data is None else user_data)))
    return replies, status.texts


def test_video_key_from_ytdlp_info():
    assert processor.video_key({"extractor": "facebook:reel", "id": "555"}) == "facebook:555"
    assert processor.video_key({"extractor": "Instagram", "id": "ABC123"}) == "instagram:ABC123"
    assert processor.video_key({"extractor": "twitter", "id": "42"}) == "x:42"
    assert processor.video_key({"id": "1"}) == processor.video_key({"extractor": "youtube"}) == ""


def test_share_link_key_drops_www_and_tracking():
    assert (processor.normalise_url("https://www.facebook.com/share/r/Xy7Kq/?mibextid=a&fbclid=b")
            == processor.normalise_url("https://m.facebook.com/share/r/Xy7Kq"))


def test_same_reel_with_other_tracking_is_not_downloaded_again(tmp_path, monkeypatch):
    downloads, made, _ = fake_pipeline(monkeypatch, tmp_path, {})
    paste(monkeypatch, REEL + "?igsh=aaa&utm_source=ig_web")
    replies, _ = paste(monkeypatch, REEL + "?igshid=bbb&fbclid=ccc")
    assert len(downloads) == 1 and len(made) == 1
    assert replies[0].startswith("📌 Already saved")


def test_share_link_is_skipped_after_download(tmp_path, monkeypatch):
    downloads, made, folders = fake_pipeline(monkeypatch, tmp_path, {SHARE: "facebook:555"})
    paste(monkeypatch, FB_REEL)                       # note made from the normal link
    user_data = {}
    replies, texts = paste(monkeypatch, SHARE, user_data)
    assert downloads == [FB_REEL, SHARE] and len(made) == 1     # downloaded, but no second note
    assert texts[-1] == ("You already have a note on this: Note 0. /note 1 shows it. "
                         "Send /redo 1 to make it again.")
    assert user_data["last_results"] == [str(made[0])]
    assert not folders[-1].exists()                   # the download is deleted


def test_note_from_a_share_link_is_known_by_its_normal_link(tmp_path, monkeypatch):
    downloads, made, _ = fake_pipeline(monkeypatch, tmp_path, {SHARE: "facebook:555"})
    paste(monkeypatch, SHARE)
    replies, _ = paste(monkeypatch, FB_REEL + "?mibextid=x")
    assert downloads == [SHARE] and replies[0].startswith("📌 Already saved")   # no download


def test_failed_job_does_not_block_a_retry(tmp_path, monkeypatch):
    downloads, made, _ = fake_pipeline(monkeypatch, tmp_path, {SHARE: "facebook:555"}, fail_first=True)
    _, texts = paste(monkeypatch, SHARE)
    assert texts[-1].startswith("❌ Something went wrong")
    assert not processor.VIDEO_KEYS_FILE.exists() and bot._links_in_line == []
    paste(monkeypatch, SHARE)
    assert len(downloads) == 2 and made[-1] is not None and made[-1].is_file()


def test_redo_is_never_skipped(tmp_path, monkeypatch):
    downloads, made, _ = fake_pipeline(monkeypatch, tmp_path, {REEL: "instagram:ABC123"})
    paste(monkeypatch, REEL)
    status = Status()
    assert asyncio.run(bot.note_from_link(status, REEL)) == made[-1]    # no user_data: /redo
    assert len(made) == 2 and not any("already have" in t for t in status.texts)


def test_two_different_reels_both_get_notes(tmp_path, monkeypatch):
    other = "https://www.instagram.com/reel/XYZ789/"
    downloads, made, _ = fake_pipeline(
        monkeypatch, tmp_path, {REEL: "instagram:ABC123", other: "instagram:XYZ789"})
    paste(monkeypatch, REEL)
    paste(monkeypatch, other)
    assert downloads == [REEL, other] and len(made) == 2


def test_link_already_in_the_queue(tmp_path, monkeypatch):
    downloads, made, _ = fake_pipeline(monkeypatch, tmp_path, {})
    monkeypatch.setattr(bot, "_links_in_line", [processor.normalise_url(REEL)])
    replies, _ = paste(monkeypatch, REEL + "?igsh=zz")
    assert replies == ["Already in the queue."] and downloads == []
