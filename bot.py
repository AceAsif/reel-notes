"""Telegram bot: send it a reel video, get back a note with action items."""
import asyncio
import contextlib
import datetime
import functools
import os
import re
import sys
import tempfile
import time
import traceback
from pathlib import Path
from zoneinfo import ZoneInfo

from dotenv import load_dotenv

load_dotenv()  # must run before importing processor so it sees .env values

import requests  # noqa: E402
from telegram import ForceReply, InlineKeyboardButton, InlineKeyboardMarkup, Update  # noqa: E402
from telegram.constants import ChatAction  # noqa: E402
from telegram.error import BadRequest, NetworkError, TimedOut  # noqa: E402
from telegram.ext import (  # noqa: E402
    Application,
    ApplicationHandlerStop,
    TypeHandler,
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    MessageHandler,
    filters,
)

import board  # noqa: E402
import processor  # noqa: E402
import threads_link  # noqa: E402

TOKEN = os.environ["TELEGRAM_BOT_TOKEN"]
ALLOWED_USER_ID = os.getenv("ALLOWED_USER_ID", "").strip()
TIMEZONE = ZoneInfo(os.getenv("TIMEZONE", "UTC"))
YTDLP_UPDATE_TIME = os.getenv("YTDLP_UPDATE_TIME", "03:30").strip().lower()
MAX_BYTES = 20 * 1024 * 1024  # Telegram bots can only download files up to 20 MB


def is_allowed(update: Update) -> bool:
    """Only you can use the bot. With no ALLOWED_USER_ID nobody can (only /start, to get your ID)."""
    return bool(ALLOWED_USER_ID) and str(update.effective_user.id) == ALLOWED_USER_ID


async def setup_lock(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs first. Until ALLOWED_USER_ID is set, everything except /start gets a short refusal."""
    if ALLOWED_USER_ID:
        return
    msg = update.effective_message
    if msg and (msg.text or "").split("@")[0].split(" ")[0] == "/start":
        return
    if msg:
        await msg.reply_text("Set ALLOWED_USER_ID first. Send /start to see your ID.")
    elif update.callback_query:
        await update.callback_query.answer("Set ALLOWED_USER_ID first.")
    raise ApplicationHandlerStop


def format_reply(data: dict, note_path: Path) -> str:
    lang = data.get("language", "en")
    lang_tag = f"  🌐 {lang}→en" if lang != "en" else ""
    if processor.slide_total(data) > 1:
        lang_tag += f"  🎞 {processor.slide_summary(data)}"
    parts = [f"📝 {data['title']}  [Type: {data['category']}]{lang_tag}"]
    if data.get("tags"):
        parts.append("🏷 " + " ".join(f"#{t}" for t in data["tags"]))
    label = {"finance": "💰 Main claim: ", "world-news": "📰 What happened: "}.get(data["category"], "")
    parts += ["", label + data["summary"]]
    if data.get("named"):
        parts += ["", "📊 Named: " + "; ".join(data["named"])]
    if data.get("workout"):
        rounds = [f"• Rounds: {data['rounds']}"] if data.get("rounds") else []
        parts += ["", "🏋️ Workout:", *[f"• {m}" for m in data["workout"]], *rounds]
    if data.get("try_habit"):
        parts += ["", f"🔁 Habit to try: {data['try_habit']}"]
    if data.get("check_this"):
        parts += ["", f"🔎 Check this: {data['check_this']}"]
    if data.get("countries"):
        parts += ["", "🌍 Countries: " + ", ".join(data["countries"])]
    if data.get("watch_next"):
        parts += ["", f"👀 Watch next: {data['watch_next']}"]
    if data.get("quote"):
        tail = "" if data.get("quote_exact") else "  (paraphrased)"
        parts += ["", f"💬 “{data['quote']}”{tail}"]
    if data.get("lesson"):
        parts += ["", f"💡 Lesson: {data['lesson']}"]
    if data.get("habit"):
        parts += ["", f"🔁 Habit to try: {processor.habit_prefix(data)}{data['habit']}"]
    if data.get("phrases"):
        parts += ["", "🗣 Phrases to use:", *[f"• “{p}”" for p in data["phrases"]]]
    if data["key_points"]:
        label = "Techniques:" if data["category"] == "communication" else "Key points:"
        parts += ["", label, *[f"• {p}" for p in data["key_points"]]]
    if data.get("examples_shown"):
        parts += ["", "🖼 Examples shown: " + "; ".join(data["examples_shown"])]
    if data["resources"]:
        parts += ["", "Resources:"]
        parts += [f"• {processor.resource_line(r, data['category'])}" for r in data["resources"]]
    if data.get("claims"):
        parts += ["", "⚠️ Claims to check:"]
        parts += [f"• “{c['claim']}”" + (f" — {c['why']}" if c["why"] else "")
                  for c in data["claims"]]
    if data["action_items"]:
        parts += ["", "✅ Action items:"]
        parts += [f"☐ {processor.kind_icon(a.get('kind', ''))}{a['text']}"
                  for a in data["action_items"]]
        if data.get("default_action"):
            parts.append(processor.DEFAULT_ACTION_NOTICE)
    if data.get("other_ideas"):
        parts += ["", "💭 Other ideas (not on your to-do list):",
                  *[f"• {i}" for i in data["other_ideas"]]]
    parts += ["", f"Saved: {note_path.name}"]
    count, tag = processor.same_topic(note_path, data.get("tags", []))
    if count:
        parts.append(f"📚 You already saved this topic: {count} older note{'s' * (count != 1)}"
                     f" share its tags. Time to act on it? See /tag {tag}")
    if processor.is_pending(note_path):
        parts.append("⚠️ Your notes folder is not ready (is Google Drive running?). "
                     "This note is saved on this PC and moves there when it is back.")
    if data.get("timings"):
        parts.append(f"⏱ {processor.timing_text(data['timings'])}")
    return "\n".join(parts)[:4000]  # Telegram message limit is 4096


TYPE_LABELS = {"tech": "💻 Tech", "finance": "💰 Finance", "world-news": "🌍 World news",
               "fitness": "🏋️ Fitness"}


def type_buttons(kind: str) -> InlineKeyboardMarkup:
    """Under each new note: change its type if the AI guessed wrong."""
    return InlineKeyboardMarkup([[InlineKeyboardButton(f"↪ {label}", callback_data=f"ntype:{k}")
                                  for k, label in TYPE_LABELS.items() if k != kind]])


async def type_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A type button under a note: make the note again in that type's shape, from its saved
    text (no download). The note is found by the 'Saved: <file>' line of the message."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    kind = query.data.split(":", 1)[1]
    m = re.search(r"^Saved: (.+)$", query.message.text or "", re.M)
    path = processor.find_note_file(m.group(1).strip()) if m else None
    if kind not in TYPE_LABELS or path is None:
        await query.edit_message_reply_markup(reply_markup=None)
        await query.message.reply_text("I can't find that note any more. Try /redo fast.")
        return
    text = f"↪ Making the note again as {TYPE_LABELS[kind]} ⏳ (no download)"
    await query.edit_message_text(text)
    try:
        async with video_turn(query.message, text):
            new_path, data = await asyncio.to_thread(processor.redo_from_saved, path, kind)
    except processor.RedoNotPossible as exc:
        await query.edit_message_text(str(exc))
        return
    except Exception as exc:
        await query.edit_message_text(f"❌ Something went wrong: {exc}\nThe old note was not changed.")
        return
    await send_note_reply(query.message, data, new_path)


async def send_note_reply(status, data: dict, note_path: Path) -> None:
    """Show the finished note. If you have ticked nothing for a week, also ask about
    ONE older action ("save one, do one"). That never blocks or delays the note."""
    await status.edit_text(format_reply(data, note_path), reply_markup=type_buttons(data.get("category", "")))
    reply = getattr(status, "reply_text", None)
    if reply is None or not processor.notes_ready():
        return
    try:
        action = await asyncio.to_thread(processor.save_one_candidate, exclude=note_path)
        if action:
            aid = processor.action_id(action)
            await reply(
                "💪 Saved! You have not ticked any action for 7 days.\n"
                f"How about this older one?\n\n"
                f"{processor.kind_icon(action['kind'])}{action['action']}\n📌 From: {action['title']}",
                reply_markup=InlineKeyboardMarkup([[
                    InlineKeyboardButton("✅ Done", callback_data=f"nudge:done:{aid}"),
                    InlineKeyboardButton("❌ Drop it", callback_data=f"nudge:skip:{aid}"),
                    InlineKeyboardButton("📖 Open note", callback_data=f"nudge:note:{aid}")]]))
    except Exception as err:                         # a side message must never break the note
        print(f"save-one message failed: {err!r}")


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    setup = "" if ALLOWED_USER_ID else (f"Your Telegram user ID is {update.effective_user.id}\n"
                                        "Put it in .env as ALLOWED_USER_ID, then restart me.\n\n")
    await update.message.reply_text(
        "Hi! " + setup +
        "Send me a reel, carousel, YouTube Short, TikTok, Threads or X video link (or a video, or a link to a web article) and I'll turn it into a note.\n\n"
        "Actions: /todo  /triage (10 old ones: do, later or drop)  /cleanup  /undo  /prompt 3  /done 2  /done (what you finished)  /done week  /skip 3  /due 3 friday (a date and a reminder)  /focus 25 (a timer for today's action; /focus 25 3 for action 3)  /nudge  /week (pick 3 for this week)  /habit (one habit, 7 days)  /review (old notes: keep or drop)\n"
        "Notes: /add task text  /add note title | text  /ask question  /notes  /note 1  /file 1  /delete 1  /undelete  /plan 1 3  /plan #python  /quiz  /search strix  /tools  /tools all  /dupes\n"
        "Tags: /tags  /tag python  /topic claude  /renametag old new\n"
        "Fix: /redo (make the newest note again)  /redo fast 2 (from the saved text, no download)  "
        "/relink 2 (find missing links again)  /checklinks (mark dead links in all notes)  /fixname cloud code -> Claude Code  "
        "/health  /update  /weekly (the Sunday review now)  /help\n\n"
        "Or just talk to me! Ask anything about your notes, e.g. \"what did I save about Claude?\", or tell me \"I have downloaded Claude Code\" to tick it off (/newchat starts over)\n\n"
        "Every morning I'll send one action to do, and every Sunday a weekly review."
    )


async def unknown_command(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if is_allowed(update):
        await update.message.reply_text("I don't know that command, try /help")


# ---- One video at a time -----------------------------------------------------
# Messages are handled at the same time (concurrent updates), so /todo, /done and buttons
# answer while a video is processing. Whisper and Ollama need the whole PC, so videos,
# screenshots and /redo still run one at a time: the next one waits in line.
_video_lock = asyncio.Lock()
_video_waiting = 0


@contextlib.asynccontextmanager
async def video_turn(status, text: str):
    """Wait for the jobs before this one. While it waits, the status message shows its
    place in line; when its turn comes, the status shows `text` again."""
    global _video_waiting
    queued = _video_lock.locked() or _video_waiting > 0
    _video_waiting += 1
    try:
        if queued:
            await status.edit_text(f"Queued (position {_video_waiting}) ⏳ "
                                   "I'll start when the one before it is done.")
        await _video_lock.acquire()
    finally:
        _video_waiting -= 1
    try:
        if queued:
            await status.edit_text(text)
        yield
    finally:
        _video_lock.release()


async def handle_video(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_allowed(update):
        return
    msg = update.message
    media = msg.video or msg.document
    if media.file_size and media.file_size > MAX_BYTES:
        await msg.reply_text("That file is over 20 MB, which is Telegram's limit for bots.")
        return

    # If the caption has the reel link and we've seen it before, don't redo it
    link = re.search(LINK_PATTERN, msg.caption or "")
    if link and await already_saved(msg, link.group(0)):
        return

    text = "Got it ⏳ Processing... this can take a minute or two."
    status = await msg.reply_text(text)
    try:
        async with video_turn(status, text):
            with tempfile.TemporaryDirectory() as tmp:
                video_path = Path(tmp) / "reel.mp4"
                await download(media, video_path)
                # Heavy work runs in a thread so the bot stays responsive
                note_path, data = await asyncio.to_thread(
                    processor.process_videos, [video_path],
                    link.group(0) if link else "", msg.caption or "")
    except Exception as exc:  # show the error so you can fix it
        traceback.print_exc()        # the full error goes to the bot log
        await status.edit_text(f"❌ Something went wrong: {exc}")
        return

    await send_note_reply(status, data, note_path)


async def download(media, path: Path, tries: int = 3) -> None:
    """Download a Telegram photo/video, retrying when the connection is slow."""
    for attempt in range(1, tries + 1):
        try:
            tg_file = await media.get_file(read_timeout=60)
            await tg_file.download_to_drive(path, read_timeout=120)
            return
        except (TimedOut, NetworkError):
            if attempt == tries:
                raise RuntimeError("Telegram download timed out 3 times. "
                                   "Check your internet and send it again.")
            await asyncio.sleep(3 * attempt)


# ---- Screenshots → notes -------------------------------------------------
# Telegram sends an album as separate messages with the same media_group_id.
# We collect them for a moment, then make ONE note from all of them.
ALBUM_WAIT = 2.5          # seconds to wait for the rest of an album
MAX_SCREENSHOTS = 10
_albums: dict[str, list] = {}


async def handle_photo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_allowed(update):
        return
    msg = update.message
    if msg.media_group_id:
        album = _albums.setdefault(msg.media_group_id, [])
        album.append(msg)
        if len(album) == 1:                      # first photo: wait for the others
            context.job_queue.run_once(process_album, ALBUM_WAIT,
                                       data=msg.media_group_id,
                                       name=f"album-{msg.media_group_id}")
        return
    await process_screenshots([msg])


async def process_album(context: ContextTypes.DEFAULT_TYPE) -> None:
    msgs = _albums.pop(context.job.data, [])
    if msgs:
        await process_screenshots(msgs)


async def process_screenshots(msgs: list) -> None:
    first = msgs[0]
    msgs = msgs[:MAX_SCREENSHOTS]
    caption = next((m.caption for m in msgs if m.caption), "") or ""
    link = re.search(LINK_PATTERN, caption)
    source = link.group(0) if link else "screenshot"
    if link and await already_saved(first, source):
        return
    count = f"{len(msgs)} screenshots" if len(msgs) > 1 else "screenshot"
    text = f"Got the {count} 📸 Reading the text... this takes about a minute."
    status = await first.reply_text(text)
    try:
        async with video_turn(status, text):
            with tempfile.TemporaryDirectory() as tmp:
                paths = []
                for i, m in enumerate(msgs, start=1):
                    media = m.photo[-1] if m.photo else m.document   # biggest photo size
                    ext = Path(getattr(media, "file_name", "") or "x.jpg").suffix or ".jpg"
                    path = Path(tmp) / f"shot{i}{ext.lower()}"
                    await download(media, path)
                    paths.append(path)
                note_path, data = await asyncio.to_thread(
                    processor.process_videos, paths, source, caption, check_screenshots=True)
    except Exception as exc:
        await status.edit_text(f"❌ Something went wrong: {exc}")
        return
    if note_path is None:                        # nothing to learn found: ask before saving
        key = f"{first.chat_id}-{first.message_id}"
        _held_shots[key] = data
        await status.edit_text("This looks like a plain screenshot. Save it as a note?",
                               reply_markup=InlineKeyboardMarkup([[
                                   InlineKeyboardButton("💾 Save", callback_data=f"shot:save:{key}"),
                                   InlineKeyboardButton("🗑 Discard", callback_data=f"shot:discard:{key}")]]))
        return
    await send_note_reply(status, data, note_path)


# shortcut: held screenshots live in memory, so a bot restart forgets them (send it again).
_held_shots: dict[str, dict] = {}


async def shot_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Save or Discard for a screenshot with nothing to learn found."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    _, what, key = query.data.split(":", 2)
    data = _held_shots.pop(key, None)
    if data is None:
        await query.edit_message_text("I don't have this screenshot any more. Please send it again.")
        return
    if what == "discard":
        await query.edit_message_text("OK, not saved.")
        return
    try:
        path = await asyncio.to_thread(processor.save_note, data, *data.pop("held"))
    except Exception as exc:
        print(f"screenshot save failed: {exc!r}", flush=True)
        await query.edit_message_text("Could not save, please send it again.")
        return
    await send_note_reply(query.message, data, path)


LINK_PATTERN = (r"https?://\S*(instagram\.com|facebook\.com|fb\.watch|"
                r"youtube\.com/(shorts|watch)|youtu\.be|tiktok\.com|"
                r"(?<![\w-])threads\.(?:com|net)|(?<![\w-])(?:x|twitter)\.com)\S*")


# A message that is only a link to any other web page: the page's text becomes a note.
# A link inside a sentence stays a chat message.
ARTICLE_PATTERN = r"^\s*https?://\S+\s*$"


def saved_when(path: Path, text: str) -> str:
    """When the note was saved: its Date line or file name (PC clock), else the file time in TIMEZONE."""
    saved = processor._note_date(path, text.splitlines()[:12])
    if saved is None:
        saved = datetime.datetime.fromtimestamp(path.stat().st_mtime, TIMEZONE)
    return f"{saved:%d %b %Y, %H:%M}"


def saved_note_details(path: Path) -> tuple[str, str]:
    """('📝 title / 📄 file / 🕒 saved ... / 📁 folder' text, saved date and time)."""
    text = path.read_text(encoding="utf-8")
    title = text.split("\n", 1)[0].lstrip("# ").strip() or path.stem
    when = saved_when(path, text)
    folder = "pending folder (waiting on this PC)" if processor.is_pending(path) else "notes folder"
    return f"📝 {title}\n📄 {path.name}\n🕒 Saved {when}\n📁 In the {folder}", when


SAVE_AGAIN_BUTTON = InlineKeyboardButton("💾 Save again", callback_data="again:yes")
CANCEL_AGAIN_BUTTON = InlineKeyboardButton("Cancel", callback_data="again:no")


async def already_saved(msg, url: str, context=None) -> bool:
    """Reply and return True if this reel already has a note: which note, when, and where.
    With context (a pasted link), offer Save again / Show old note / Cancel."""
    existing = processor.find_note_by_source(url)
    if not existing:
        return False
    details, when = saved_note_details(existing)
    if context is None:                           # video or screenshots: the file can't be kept
        await msg.reply_text(
            f"📌 Already saved\n{details}\n\n"
            "To make a fresh note, delete that file from the notes folder and send it again.")
        return True
    context.user_data.update(save_again_url=url,  # a URL can be longer than callback_data allows
                             save_again_path=str(existing), save_again_when=when)
    buttons = InlineKeyboardMarkup([[SAVE_AGAIN_BUTTON,
                                     InlineKeyboardButton("📖 Show old note", callback_data="again:show"),
                                     CANCEL_AGAIN_BUTTON]])
    await msg.reply_text(f"📌 Already saved\n{details}\n\nPress Save again to make a new note anyway.",
                         reply_markup=buttons)
    return True


async def save_again_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    data = context.user_data
    path = Path(data.get("save_again_path") or ".")
    if query.data in ("again:show", "again:full"):  # keep the link: Save again still works after this
        if not path.is_file():
            await query.edit_message_text(
                f"⚠️ The old note was moved or is missing: {path.name}\n"
                "Press Save again to make a new note.",
                reply_markup=InlineKeyboardMarkup([[SAVE_AGAIN_BUTTON, CANCEL_AGAIN_BUTTON]]))
            return
        text = path.read_text(encoding="utf-8")
        full = query.data == "again:full"
        parts = processor.split_messages(
            (processor.hide_status(text) if full else processor.short_note(text)).splitlines())
        for i, part in enumerate(parts):
            more = None if full or i < len(parts) - 1 else InlineKeyboardMarkup(
                [[InlineKeyboardButton("📄 Full note", callback_data="again:full")]])
            await query.message.reply_text(part, disable_web_page_preview=True, reply_markup=more)
        return
    url = data.pop("save_again_url", "")
    data.pop("save_again_path", None)
    when = data.pop("save_again_when", "")
    if query.data != "again:yes":
        await query.edit_message_text(
            f"Kept the old note: {path.name}, saved {when}. Nothing downloaded." if when
            else "OK, kept the old note. Nothing downloaded.")
        return
    if not url:
        await query.edit_message_text("I lost that link. Send it again.")
        return
    await query.edit_message_text("Got the link ⏳ Downloading...")
    await note_from_link(query.message, url)


async def handle_link(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """You paste a reel link (or a web article link); the bot makes the note."""
    if not is_allowed(update):
        return
    msg = update.message
    url = (re.search(LINK_PATTERN, msg.text) or re.search(ARTICLE_PATTERN, msg.text)).group(0).strip()
    if processor.normalise_url(url) in _links_in_line:
        await msg.reply_text("Already in the queue.")
        return
    if await already_saved(msg, url, context):
        return

    status = await msg.reply_text("Got the link ⏳ Downloading...")
    await note_from_link(status, url, context.user_data)


def known_note_text(path: Path, user_data: dict) -> str:
    """The reply when a downloaded video already has a note. /note 1 and /redo 1 then open it."""
    user_data["last_results"] = [str(path)]
    title = path.read_text(encoding="utf-8").split("\n", 1)[0].lstrip("# ").strip() or path.stem
    return f"You already have a note on this: {title}. /note 1 shows it. Send /redo 1 to make it again."


_links_in_line: list[str] = []       # link keys waiting or running (a list: one link can be in twice)


async def note_from_link(status, url: str, user_data: dict | None = None,
                         job: dict | None = None) -> Path | None:
    """Download + process a link, editing the status message as it goes.
    With user_data (a pasted link) it stops after the download when the video already has a
    note: a share link only shows its video ID then. /redo and Save again pass none, so they
    always make the note. The link stays in pending_jobs.json until it is done, so a restart
    resumes it (`job` is that entry when resuming)."""
    if not re.search(LINK_PATTERN, url):         # not a video site: a web article
        return await note_from_article(status, url)
    key = processor.normalise_url(url)
    _links_in_line.append(key)
    # getattr: test stand-ins for the status message have no chat
    job = job or processor.add_pending_job(getattr(status, "chat_id", 0), getattr(status, "message_id", 0), url)
    stopped = False
    try:
        async with video_turn(status, "Your turn ⏳ Downloading..."):
            with tempfile.TemporaryDirectory() as tmp:
                started = time.perf_counter()
                videos, caption, creator = await asyncio.to_thread(
                    processor.download_media, url, Path(tmp))
                download_seconds = time.perf_counter() - started
                video_key = (creator or {}).get("video_key", "")
                known = user_data is not None and await asyncio.to_thread(
                    processor.find_note_by_key, video_key)
                if known:                                # the temp folder (download) is deleted
                    await status.edit_text(known_note_text(known, user_data))
                    return None
                if len(videos) > 1:
                    photos = sum(v.suffix.lower() in processor.IMAGE_EXTS for v in videos)
                    kinds = processor.slide_summary(
                        {"video_count": len(videos) - photos, "photo_count": photos})
                    await status.edit_text(
                        f"Found {kinds} in this post ⏳ Processing all of them "
                        f"(about {len(videos) - photos + 1} min)...")
                else:
                    await status.edit_text("Downloaded ⏳ Processing...")
                note_path, data = await asyncio.to_thread(
                    processor.process_videos, videos, url, caption, creator)
                if data.get("timings") is not None:      # show the download time too
                    data["timings"] = {"download": download_seconds, **data["timings"]}
                    processor.log_timing(f"download only, {url}", {"download": download_seconds})
                await asyncio.to_thread(processor.remember_video_key, video_key, url)  # saved only
    except (threads_link.ThreadsError, processor.VideoNotSaved) as exc:   # message is ready
        await status.edit_text(str(exc))
        return None
    except Exception as exc:
        traceback.print_exc()        # the full error goes to the bot log
        await status.edit_text(
            f"❌ Something went wrong: {exc}\n\n"
            "If it's a login/cookies error, see COOKIES_FILE in .env, "
            "or send me the video file instead."
        )
        return None
    except BaseException:            # the bot is stopping mid-job: keep it so the restart resumes it
        stopped = True
        raise
    finally:
        _links_in_line.remove(key)
        if not stopped:
            processor.drop_pending_job(job)

    await send_note_reply(status, data, note_path)
    return note_path


async def note_from_article(status, url: str) -> Path | None:
    """A web page → a note (one request, no login). Uses the same queue as videos (the AI)."""
    key = processor.normalise_url(url)
    _links_in_line.append(key)
    try:
        async with video_turn(status, "Your turn ⏳ Reading the page..."):
            await status.edit_text("Reading the page ⏳ Making the note...")
            note_path, data = await asyncio.to_thread(processor.article_note, url)
    except processor.VideoNotSaved as exc:
        await status.edit_text(str(exc))
        return None
    except Exception as exc:
        traceback.print_exc()
        await status.edit_text(f"❌ Something went wrong with that page: {exc}")
        return None
    finally:
        _links_in_line.remove(key)
    await send_note_reply(status, data, note_path)
    return note_path


# ---- /redo ------------------------------------------------------------------

async def redo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/redo = make your newest note again. /redo 2 (after /notes) or /redo llm wiki.
    /redo fast ... = the same, but from the text saved in the note (no download)."""
    if not is_allowed(update):
        return
    words = list(context.args or [])
    fast = bool(words) and words[0].lower() == "fast"
    args = " ".join(words[1:] if fast else words).strip()
    path = None
    if args.isdigit():
        paths = context.user_data.get("last_results", [])
        n = int(args)
        if 1 <= n <= len(paths):
            path = Path(paths[n - 1])
    else:
        path = processor.find_note_for_redo(args)
    if not path or not path.exists():
        await update.message.reply_text(
            "I couldn't find that note. Try /redo (newest note), /redo llm wiki, "
            "or /notes then /redo 2")
        return
    title = path.read_text(encoding="utf-8").split("\n", 1)[0].lstrip("# ")
    if fast:
        if processor.saved_inputs(path) is None:
            await update.message.reply_text(processor.MSG_NO_SAVED_TEXT)
            return
        context.user_data["redo_path"] = str(path)
        buttons = InlineKeyboardMarkup([[
            InlineKeyboardButton("⚡ Yes, redo it", callback_data="redo:fast"),
            InlineKeyboardButton("Cancel", callback_data="redo:no")]])
        await update.message.reply_text(
            f"Make this note again from its saved text with {processor.OLLAMA_MODEL}? "
            f"No download, so it is fast.\n\n📝 {title}\n\n"
            "The new text replaces the note in the same file. It keeps its date and tags. "
            "Done and skipped actions and your learnings are kept. "
            "Open actions are made new by the AI (their due dates and reminders are not kept).",
            reply_markup=buttons)
        return
    source = processor.note_source(path)
    if not re.search(LINK_PATTERN, source):
        await update.message.reply_text(
            f"“{path.name}” wasn't made from a link, so I can't download it again. "
            "Send the video or screenshots again instead, or use /redo fast to make it "
            "again from the text saved in the note.")
        return
    context.user_data["redo_path"] = str(path)
    buttons = InlineKeyboardMarkup([[InlineKeyboardButton("🔁 Yes, redo it", callback_data="redo:yes"),
                                     InlineKeyboardButton("Cancel", callback_data="redo:no")]])
    await update.message.reply_text(
        f"Make this note again with {processor.OLLAMA_MODEL}?\n\n📝 {title}\n{source}\n\n"
        "The new text replaces the note in the same file. "
        "Done and skipped actions and your learnings are kept.", reply_markup=buttons)


async def redo_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    path = Path(context.user_data.pop("redo_path", "") or ".")
    if query.data not in ("redo:yes", "redo:fast"):
        await query.edit_message_text("OK, kept the note as it is.")
        return
    if not path.is_file():
        await query.edit_message_text("That note is gone. Run /redo again.")
        return
    if query.data == "redo:fast":
        text = "⚡ Making the note again from its saved text ⏳ (no download)"
        await query.edit_message_text(text)
        try:
            async with video_turn(query.message, text):
                new_path, data = await asyncio.to_thread(processor.redo_from_saved, path)
        except processor.RedoNotPossible as exc:
            await query.edit_message_text(str(exc))
            return
        except Exception as exc:
            await query.edit_message_text(f"❌ Something went wrong: {exc}\nThe old note was not changed.")
            return
        await send_note_reply(query.message, data, new_path)
        return
    url = processor.note_source(path)
    await query.edit_message_text("🔁 Making the note again ⏳ Downloading...")
    old = path.with_suffix(".redo")          # hide it so the duplicate check doesn't stop us
    path.replace(old)
    try:
        new_note = await note_from_link(query.message, url)
    finally:                                # also when the bot stops midway (a hard stop: see start)
        old.replace(path)                   # the old file back in its place
    if new_note:                            # same file name: the new text replaces the old
        await asyncio.to_thread(processor.replace_note, path, path.read_text(encoding="utf-8"), new_note)


# ---- /health and yt-dlp updates ----------------------------------------------

def health_text() -> str:
    checks = processor.health_checks()
    lines = [f"{'✅' if ok else '❌'} {name}: {detail}" for ok, name, detail in checks]
    bad = sum(not ok for ok, _, _ in checks)
    head = "🩺 All good!" if not bad else f"🩺 {bad} problem{'s' if bad > 1 else ''} found:"
    return head + "\n\n" + "\n".join(lines)


def health_line() -> str:
    """The weekly review's health part: one line when all is fine, else only the problems."""
    bad = [f"❌ {name}: {detail}" for ok, name, detail in processor.health_checks() if not ok]
    if not bad:
        return "\n\n🩺 Health: all good"
    return "\n\n🩺 Health problems:\n" + "\n".join(bad) + "\nMore: /health"


async def health(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    if not is_allowed(update):
        return
    await update.message.reply_text(await asyncio.to_thread(health_text))


def update_text(old: str, new: str, err: str) -> str:
    if err:
        return f"⚠️ yt-dlp update failed ({old}):\n{err}"
    if old == new:
        return f"✅ yt-dlp is up to date ({new})."
    return (f"⬆️ yt-dlp updated: {old} → {new}\n"
            "Restart me from the tray icon (Quit, then open again) to use it.")


async def update_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/update = update yt-dlp now (new Instagram/Facebook changes break old versions)."""
    if not is_allowed(update):
        return
    status = await update.message.reply_text("Checking for a new yt-dlp ⏳")
    await status.edit_text(update_text(*await asyncio.to_thread(processor.update_ytdlp)))


async def daily_ytdlp_update(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs every night. Only messages you if something changed or failed."""
    old, new, err = await asyncio.to_thread(processor.update_ytdlp)
    if err or old != new:
        await context.bot.send_message(context.job.chat_id, update_text(old, new, err))


TODO_PAGE_SIZE = 10


def todo_page(page: int = 1, kind: str | None = None) -> tuple[str, InlineKeyboardMarkup | None]:
    """One page of /todo (10 actions). Numbers are the real /todo numbers, so
    /done 23 works from any page. Your ⭐ picks come first, then oldest first.
    kind='ai' (or 'habit', 'lookup') shows only that type."""
    if not processor.notes_ready():
        return processor.notes_missing_text(), None
    all_actions = list(enumerate(processor.open_actions(), start=1))
    if not all_actions:
        return "🎉 No open action items.", None
    items = [(n, a) for n, a in all_actions if kind is None or a["kind"] == kind]
    if not items:
        return f"No {processor.KIND_LABEL[kind]} actions. See everything with /todo", None
    pages = (len(items) + TODO_PAGE_SIZE - 1) // TODO_PAGE_SIZE
    page = max(1, min(page, pages))
    shown = items[(page - 1) * TODO_PAGE_SIZE: page * TODO_PAGE_SIZE]

    picks = set(processor.week_picks())
    headings = {True: "⭐ THIS WEEK", False: "📋 OLDEST FIRST"}
    def group(a):
        return processor.action_id(a) in picks
    reminded = {r["action_id"] for r in processor.load_reminders()}
    what = f"{processor.kind_icon(kind)}" if kind else ""
    kinds = {k: sum(a["kind"] == k for _, a in all_actions) for k in processor.KIND_ICON}
    lines = [f"📋 {len(items)} open {what}actions"
             + (f" (page {page}/{pages})" if pages > 1 else "") + ":",
             " · ".join(f"{processor.KIND_ICON[k]} {kinds[k]} {processor.KIND_LABEL[k].lower()}"
                        for k in processor.KIND_ICON)]
    current_group, current_title = None, None
    for n, a in shown:
        if group(a) != current_group:           # picks / the rest
            current_group, current_title = group(a), None
            lines += ["", f"━━ {headings[current_group]} ━━"]
        if a["title"] != current_title:         # reel title inside the section
            current_title = a["title"]
            lines += [f"📌 {current_title}"]
        bell = " 🔔" if (processor.action_id(a) in reminded
                        or processor.legacy_action_id(a) in reminded) else ""
        due = f"  {processor.due_label(a['due'])}" if a["due"] else ""
        lines.append(f"{n}. ☐ {processor.kind_icon(a['kind'])}{a['action']}{due}{bell}")
    lines += ["", "/done 2 · /skip 3 · /due 3 friday · /week (pick 3)",
              "Only 🤖: /todo ai · 🧠: /todo habit · 🔗: /todo lookup",
              "Too many? /cleanup"]

    keyboard = None
    if pages > 1:
        tag = kind or "all"
        row = []
        if page > 1:
            row.append(InlineKeyboardButton("⬅️ Prev", callback_data=f"todo:{tag}:{page - 1}"))
        row.append(InlineKeyboardButton(f"{page}/{pages}", callback_data=f"todo:{tag}:{page}"))
        if page < pages:
            row.append(InlineKeyboardButton("Next ➡️", callback_data=f"todo:{tag}:{page + 1}"))
        keyboard = InlineKeyboardMarkup([row])
    return "\n".join(lines)[:4000], keyboard


def remember_todo(user_data: dict | None) -> None:
    """Save the list as shown now. /done 3, /due 3... then mean the action
    you SAW as number 3, even if a new note or a new day has moved the list."""
    if user_data is not None:
        user_data["todo_map"] = [processor.action_id(a) for a in processor.open_actions()]
        processor.set_state("todo_map", user_data["todo_map"])     # kept after a restart


def restore_user_data(user_data: dict) -> None:
    """At start: the last /todo numbers and the Undo buttons from before the restart."""
    state = processor.load_state()
    for key in ("todo_map", "undo_done"):
        if state.get(key):
            user_data[key] = state[key]


def shown_numbers(context, numbers: list[int]) -> list[int]:
    """Numbers from your last /todo → where those actions are in the list now."""
    user_data = getattr(context, "user_data", None) or {}
    return processor.current_numbers(user_data.get("todo_map"), numbers)


def due_text() -> str:
    """Overdue + due this week, for the weekly review ('' if nothing has a date)."""
    overdue, coming = processor.dated_actions()
    lines = []
    if overdue:
        lines += ["", f"⚠️ {len(overdue)} overdue:"]
        lines += [f"{n}. {a['action']} ({a['due']:%a %d %b})" for n, a in overdue]
    if coming:
        lines += ["", f"📅 Due this week ({len(coming)}):"]
        lines += [f"{n}. {a['action']}  {processor.due_label(a['due'])}" for n, a in coming]
    return "\n".join(lines)


async def todo(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/todo, /todo 2 (page 2), /todo ai (only 🤖), /todo habit 2."""
    if not is_allowed(update):
        return
    args = [a.lower() for a in (context.args or [])]
    kind = next((a for a in args if a in processor.KIND_ICON), None)
    page = next((int(a) for a in args if a.isdigit()), 1)
    text, keyboard = await asyncio.to_thread(todo_page, page, kind)
    await asyncio.to_thread(remember_todo, getattr(context, "user_data", None))
    await update.message.reply_text(text, reply_markup=keyboard)


async def todo_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """⬅️ / ➡️ page buttons under /todo."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    _, tag, page = query.data.split(":")
    kind = next((x for x in tag.split(",") if x in processor.KIND_ICON), None)   # old buttons: "high,ai"
    text, keyboard = await asyncio.to_thread(todo_page, int(page), kind)
    await asyncio.to_thread(remember_todo, getattr(context, "user_data", None))
    try:
        await query.edit_message_text(text, reply_markup=keyboard)
    except BadRequest as err:                   # "not modified": same page pressed again
        log_bad_request(err)


# ---- "What did you learn?" after a Done ---------------------------------------------------------
ASK_LEARNING = os.getenv("ASK_LEARNING", "on").strip().lower() != "off"     # "off" = never ask
LEARN_QUESTION = ("💡 What did you learn? Reply to this message with one line.\n"
                  "(Reply \"skip\" if there is nothing.)")
MAX_LEARN_QUESTIONS = 20          # questions the bot remembers (in memory only)


async def ask_learning(message, context, action: dict) -> None:
    """After a Done, ask for one line. The answer only counts when you REPLY to this question,
    so a normal chat message is never taken by mistake. Nothing happens if you ignore it."""
    if not ASK_LEARNING:
        return
    try:
        question = await message.reply_text(
            LEARN_QUESTION, reply_markup=ForceReply(input_field_placeholder="One line..."))
    except (NetworkError, TimedOut):
        return                                        # no internet: the Done is already saved
    waiting = context.user_data.setdefault("learn_q", {})
    waiting[question.message_id] = {"note": action["path"].name, "text": action["action"]}
    while len(waiting) > MAX_LEARN_QUESTIONS:         # forget the oldest questions
        waiting.pop(next(iter(waiting)))


async def save_learning(update: Update, context: ContextTypes.DEFAULT_TYPE, key: int) -> None:
    """Your reply to the question: save it under the done action."""
    waiting = context.user_data["learn_q"]
    learning = processor.clean_learning(update.message.text)
    if not learning:                                  # "skip", or nothing to save
        waiting.pop(key, None)
        await update.message.reply_text("OK, no problem.")
        return
    try:
        saved = await asyncio.to_thread(processor.add_learning, waiting[key]["note"],
                                        waiting[key]["text"], learning)
    except OSError:                                   # notes folder not reachable: try again later
        await update.message.reply_text(processor.notes_missing_text() + "\nReply again later.")
        return
    waiting.pop(key, None)
    await update.message.reply_text("💡 Saved in the note. Well done!" if saved
                                    else "I could not find that action in the note any more.")


async def mark_actions(update: Update, context: ContextTypes.DEFAULT_TYPE,
                       mark: str, command: str, heading: str) -> None:
    """Shared code for /done (mark 'x') and /skip (mark '-')."""
    if not is_allowed(update):
        return
    numbers = [int(x) for x in re.findall(r"\d+", " ".join(context.args or []))]
    if not numbers and command == "done":                # /done or /done week: what you finished
        week = "week" in [a.lower() for a in context.args or []]
        text, buttons = done_page(0, week)
        await update.message.reply_text(text, reply_markup=buttons)
        return
    if not numbers:
        await update.message.reply_text(
            f"Usage: /{command} 2  or  /{command} 1 3 4  (numbers come from /todo)")
        return
    now_numbers = shown_numbers(context, numbers)
    before = await asyncio.to_thread(processor.open_actions)
    picked = [before[n - 1] for n in sorted(set(now_numbers)) if 1 <= n <= len(before)]
    changed = await asyncio.to_thread(processor.complete_actions, now_numbers, mark)
    if not changed:
        await update.message.reply_text("No matching numbers. Send /todo to see the list.")
        return
    remaining = len(await asyncio.to_thread(processor.open_actions))
    reply = [heading, *[f"• {t}" for t in changed], "",
             f"{remaining} open items left. Your numbers stay the same until you "
             "send /todo again."]
    await update.message.reply_text("\n".join(reply),
                                    reply_markup=undo_button(context, picked) if mark == "x" else None)
    if mark == "x" and len(picked) == 1:              # one Done: ask what you learned
        await ask_learning(update.message, context, picked[0])


MAX_UNDO = 20          # Done replies that keep a working Undo button (also in the state file)


def undo_button(context, actions: list[dict]) -> InlineKeyboardMarkup | None:
    """'↩️ Undo' under a Done reply: puts these actions back to open."""
    user_data = getattr(context, "user_data", None)
    if user_data is None or not actions:
        return None
    key = processor.action_id(actions[0])
    saved = user_data.setdefault("undo_done", {})
    saved[key] = [(a["path"].name, a["action"]) for a in actions]
    while len(saved) > MAX_UNDO:                      # forget the oldest
        saved.pop(next(iter(saved)))
    processor.set_state("undo_done", saved)           # the button still works after a restart
    return InlineKeyboardMarkup([[InlineKeyboardButton("↩️ Undo", callback_data=f"undone:{key}")]])


async def undo_done_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """↩️ Undo under a Done reply: the action is open again."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    saved = (getattr(context, "user_data", None) or {}).get("undo_done", {})
    items = saved.pop(query.data.split(":", 1)[1], None)
    if items:
        await asyncio.to_thread(processor.set_state, "undo_done", saved)
    with contextlib.suppress(BadRequest):            # the button goes away
        await query.edit_message_reply_markup(None)
    if not items:
        await query.message.reply_text("I can't undo that any more (it is too old, or the bot "
                                       "restarted). Open the note and change [x] back to [ ].")
        return
    back = [text for name, text in items if await asyncio.to_thread(processor.undo_done, name, text)]
    await query.message.reply_text("\n".join(["↩️ Open again:", *[f"• {t}" for t in back]]) if back
                                   else "I could not find that action in the note any more.")


async def done(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/done 2  or  /done 1 3 4  ticks off actions by their /todo number."""
    await mark_actions(update, context, "x", "done", "✅ Done:")


def done_page(page: int, week: bool) -> tuple[str, InlineKeyboardMarkup | None]:
    since = datetime.date.today() - datetime.timedelta(days=6) if week else None
    items = processor.done_actions(since)
    more = (page + 1) * processor.DONE_PAGE < len(items)
    buttons = InlineKeyboardMarkup([[InlineKeyboardButton(
        "Next ▶", callback_data=f"donelist:{page + 1}:{int(week)}")]]) if more else None
    return processor.done_list_text(items, page, week), buttons


async def done_list_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    _, page, week = query.data.split(":")
    text, buttons = done_page(int(page), week == "1")
    await query.edit_message_text(text, reply_markup=buttons)


async def skip(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/skip 3 drops an action you've decided not to do (kept in the note as [-])."""
    await mark_actions(update, context, "-", "skip", "⏭ Skipped:")


async def focus(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/focus 25: a 25-minute timer for today's one action; /focus 25 3 for action 3. Then asks Done?"""
    if not is_allowed(update):
        return
    if not processor.notes_ready():
        await update.message.reply_text(processor.notes_missing_text())
        return
    numbers = [int(x) for x in re.findall(r"\d+", " ".join(context.args or []))]
    minutes = min(max(numbers[0], 1), 180) if numbers else 25
    if len(numbers) > 1:
        actions = await asyncio.to_thread(processor.open_actions)
        now = shown_numbers(context, numbers[1:2])
        action = actions[now[0] - 1] if now and 1 <= now[0] <= len(actions) else None
        if action is None:
            await update.message.reply_text("I can't find that action. Send /todo again.")
            return
    else:
        action = await asyncio.to_thread(processor.pick_nudge)
        if action is None:
            await update.message.reply_text("🎉 No open actions to focus on.")
            return
    # shortcut: the timer lives in memory, so a bot restart drops it; save it like reminders if that bites
    for job in context.job_queue.get_jobs_by_name("focus"):     # one timer at a time
        job.schedule_removal()
    aid = processor.action_id(action)
    context.job_queue.run_once(focus_done, when=minutes * 60, chat_id=update.effective_chat.id,
                               data=aid, name="focus")
    await update.message.reply_text(f"⏱ Focus for {minutes} min on:\n\n{action['action']}\n\n"
                                    "I'll ask when the time is up.")


async def focus_done(context: ContextTypes.DEFAULT_TYPE) -> None:
    """The /focus timer is up: Done?"""
    aid = context.job.data
    found = await asyncio.to_thread(processor.find_action, aid)
    if found is None:
        await context.bot.send_message(context.job.chat_id, "⏰ Time's up! That action is already done. 🎉")
        return
    buttons = InlineKeyboardMarkup([[InlineKeyboardButton("✅ Done", callback_data=f"nudge:done:{aid}"),
                                     InlineKeyboardButton("🔁 Another one", callback_data=f"nudge:next:{aid}")]])
    await context.bot.send_message(context.job.chat_id,
                                   f"⏰ Time's up! Did you finish it?\n\n{found[1]['action']}\n\n"
                                   "Not yet? That's fine: /focus 25 for another round.",
                                   reply_markup=buttons)


async def due(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/due 3 friday · /due 2 5 20/11 · /due 3 off · /due (list dated actions)."""
    if not is_allowed(update):
        return
    args = context.args or []
    numbers = []
    while args and args[0].isdigit():
        numbers.append(int(args.pop(0)))
    when = " ".join(args).strip()
    if not numbers:
        overdue, coming = processor.dated_actions()
        later = [(n, a) for n, a in enumerate(await asyncio.to_thread(processor.open_actions), start=1)
                 if a["due"] and (n, a) not in overdue and (n, a) not in coming]
        if not (overdue or coming or later):
            await update.message.reply_text(
                "No actions have a due date yet.\nAdd one: /due 3 friday  (see numbers in /todo)")
            return
        lines = ["📅 Actions with a due date:"]
        lines += [f"{n}. {a['action']}  {processor.due_label(a['due'])}"
                  for n, a in overdue + coming + later]
        await asyncio.to_thread(remember_todo, getattr(context, "user_data", None))          # these numbers are the newest ones shown
        await update.message.reply_text("\n".join(lines)[:4000])
        return
    if not when:
        await update.message.reply_text("When is it due? e.g. /due 3 friday, /due 3 20/11, "
                                        "/due 3 in 5 days. Remove it: /due 3 off")
        return
    now_numbers = shown_numbers(context, numbers)
    actions = await asyncio.to_thread(processor.open_actions)
    picked = [actions[n - 1] for n in sorted(set(now_numbers)) if 1 <= n <= len(actions)]

    async def drop_old_reminders():                   # a new date (or none) replaces the old reminder
        for a in picked:
            await asyncio.to_thread(processor.remove_reminder, processor.action_id(a))
            for job in context.job_queue.get_jobs_by_name(f"remind:{processor.action_id(a)}"):
                job.schedule_removal()
    if when.lower() in ("off", "none", "clear", "remove"):
        await drop_old_reminders()
        changed = await asyncio.to_thread(processor.set_due, now_numbers, None)
        msg = "🗑 Removed the due date from:" if changed else "No action with that number."
    else:
        day = processor.parse_due(when)
        if day is None:
            await update.message.reply_text(
                f"I don't understand “{when}” (or it's in the past). Try: friday, tomorrow 5pm, "
                "next week, in 3 days, in 2 hours, 20/11, 2026-11-20")
            return                                    # a typo keeps the old reminder
        await drop_old_reminders()
        changed =await asyncio.to_thread(processor.set_due, now_numbers, day)
        msg = f"📅 Due {processor.due_label(day)[2:]}:" if changed else "No action with that number."
        now = datetime.datetime.now(TIMEZONE)
        at = processor.parse_when(when, now)          # /due also reminds you (it was /remind)
        if changed and at and at > now:
            for a in picked:
                reminder = await asyncio.to_thread(processor.add_reminder, a, at)
                schedule_reminder(context.job_queue, reminder, update.effective_chat.id)
            msg += f"\n🔔 I'll remind you on {when_text(at)}."
    lines = [msg] + [f"• {t}" for t in changed]
    if changed:
        lines.append("\nYour numbers stay the same until you send /todo again.")
    await update.message.reply_text("\n".join(lines))


async def search(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/search strix   or   /search how to film a video  (meaning + exact words)."""
    if not is_allowed(update):
        return
    query = " ".join(context.args or []).strip()
    if not query:
        await update.message.reply_text("Usage: /search strix  (or several words: /search claude memory)")
        return
    await send_search(update, context, query)


SEARCH_PAGE = 5
OLLAMA_OFF_LINE = "⚠️ Ollama is off, so this is an exact-word search."


async def send_search(update: Update, context: ContextTypes.DEFAULT_TYPE, query: str) -> None:
    """The /search reply (also used by chat: "find my notes about strix"): meaning + exact words,
    top 5 with a reason, Open buttons, and More for 6 to 10."""
    results, meaning = await asyncio.to_thread(processor.ranked_search, query, 2 * SEARCH_PAGE)
    off = "" if meaning else OLLAMA_OFF_LINE + "\n"
    if not results:
        await update.message.reply_text(f"{off}🔍 No notes found for \"{query}\".")
        return
    # Remember results so /note 2, /delete 2 and the buttons use the same numbers
    context.user_data["last_results"] = [str(r["path"]) for r in results]
    for r in results:
        r["reason"] = processor.match_reason(r["path"], query)
    context.user_data["search_page2"] = results[SEARCH_PAGE:]
    text, buttons = search_page(results[:SEARCH_PAGE], 1, more=len(results) > SEARCH_PAGE)
    await update.message.reply_text(f"{off}🔍 Notes for \"{query}\":\n\n{text}"[:4000],
                                    reply_markup=buttons, disable_web_page_preview=True)


def search_page(results: list[dict], first: int, more: bool) -> tuple[str, InlineKeyboardMarkup]:
    """Numbered results (title, date, reason) with an Open button each, and More if asked."""
    lines, row = [], []
    for n, r in enumerate(results, start=first):
        lines.append(f"{n}. {r['title']}  ({r['date']})" + (f"\n    {r['reason']}" if r.get("reason") else ""))
        row.append(InlineKeyboardButton(f"Open {n}", callback_data=f"srch:open:{n}"))
    rows = [row] + ([[InlineKeyboardButton("More", callback_data="srch:more")]] if more else [])
    return "\n".join(lines) + "\n\nOr: /note 1 · /delete 1", InlineKeyboardMarkup(rows)


async def search_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Open N shows the note; More shows results 6 to 10."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    paths = context.user_data.get("last_results", [])
    if query.data == "srch:more":
        rest = context.user_data.get("search_page2", [])
        if not rest:
            await query.message.reply_text("No more results. Run /search again.")
            return
        text, buttons = search_page(rest, SEARCH_PAGE + 1, more=False)
        await query.message.reply_text(text[:4000], reply_markup=buttons, disable_web_page_preview=True)
        return
    n = int(query.data.rsplit(":", 1)[1])
    if not 1 <= n <= len(paths) or not Path(paths[n - 1]).exists():
        await query.message.reply_text("That note is not there any more. Run /search again.")
        return
    await query.message.reply_text(processor.note_summary_text(Path(paths[n - 1]))[:4000],
                                   disable_web_page_preview=True)


def listed_paths(context) -> list[str]:
    """The last /notes or /search list, or (e.g. after a restart) the newest notes, like /notes."""
    return context.user_data.get("last_results") or (
        [str(f) for f in processor.note_paths(processor.NOTES_DIR)[::-1]] if processor.notes_ready() else [])


async def note(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/note 2 shows the 2nd note from your last /search (or /notes, or the newest notes)."""
    if not is_allowed(update):
        return
    paths = listed_paths(context)
    numbers = re.findall(r"\d+", " ".join(context.args or []))
    if not numbers or not paths:
        await update.message.reply_text("Use /search or /notes first, then /note 1")
        return
    n = int(numbers[0])
    if not 1 <= n <= len(paths) or not Path(paths[n - 1]).exists():
        await update.message.reply_text("No note with that number. Run /search or /notes again.")
        return
    await send_note(update, Path(paths[n - 1]))


async def delete_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/delete 2 moves the 2nd note from your last /notes (or /search) to deleted/, after Yes."""
    if not is_allowed(update):
        return
    paths = listed_paths(context)
    numbers = re.findall(r"\d+", " ".join(context.args or []))
    if not numbers or not paths:
        await update.message.reply_text("Send /delete 1 (numbers as in /notes)")
        return
    n = int(numbers[0])
    if not 1 <= n <= len(paths) or not Path(paths[n - 1]).exists():
        await update.message.reply_text("No note with that number. Run /notes again.")
        return
    path = Path(paths[n - 1])
    context.user_data["delete_path"] = str(path)
    title = path.read_text(encoding="utf-8").split("\n", 1)[0].lstrip("# ").strip()
    await update.message.reply_text(
        f"Delete this note?\n📝 {title}\nIt moves to the deleted folder. /undelete brings it back.",
        reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("🗑 Yes, delete", callback_data="del:yes"),
                                            InlineKeyboardButton("Cancel", callback_data="del:no")]]))


async def relink_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/relink 2 looks for missing links again in the 2nd note from your last /notes (or /search)."""
    if not is_allowed(update):
        return
    paths = listed_paths(context)
    numbers = re.findall(r"\d+", " ".join(context.args or []))
    if not numbers or not paths:
        await update.message.reply_text("Send /relink 1 (numbers as in /notes)")
        return
    n = int(numbers[0])
    if not 1 <= n <= len(paths) or not Path(paths[n - 1]).exists():
        await update.message.reply_text("No note with that number. Run /notes again.")
        return
    try:
        title, added, replaced, dropped = await asyncio.to_thread(processor.relink_note, Path(paths[n - 1]))
    except OSError:
        await update.message.reply_text("That note is gone. Run /notes again.")
        return
    if not added and not replaced and not dropped:
        await update.message.reply_text(f"📝 {title}\nNo new links found.")
        return
    extra = f", removed {dropped} repeated line(s)" if dropped else ""
    await update.message.reply_text(f"📝 {title}\nAdded {added} link(s), replaced {replaced} wrong link(s)"
                                    f"{extra}. /note {n} shows it.")


_checklinks_running = False


async def checklinks_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/checklinks marks dead links in all saved notes, then sends the counts.
    It runs in the background, so the bot keeps answering."""
    global _checklinks_running
    if not is_allowed(update):
        return
    if _checklinks_running:
        await update.message.reply_text("A link check is already running. I'll send the counts when it's done.")
        return
    _checklinks_running = True
    await update.message.reply_text("🔗 Checking links in all notes. This can take a few minutes.")

    async def run() -> None:
        global _checklinks_running
        try:
            c = await asyncio.to_thread(processor.check_all_links)
            await update.message.reply_text(
                f"🔗 Link check done: {c['checked']} checked, {c['marked']} marked "
                f"{processor.BAD_LINK_MARK}, {c['skipped']} skipped (login-only sites).")
        except Exception as err:
            print(f"checklinks failed: {err!r}")
            await update.message.reply_text("The link check stopped with an error. See bot.log.")
        finally:
            _checklinks_running = False
    context.application.create_task(run())


async def fixname_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/fixname cloud code -> Claude Code: remember the pair for new notes and fix the newest note."""
    if not is_allowed(update):
        return
    wrong, sep, right = " ".join(context.args or []).replace("\u2192", "->").partition("->")
    wrong, right = wrong.strip(), right.strip()
    if not sep or not processor.squash(wrong) or not right or len(wrong) > 40 or len(right) > 40:
        await update.message.reply_text("Send /fixname wrong -> right, e.g. /fixname cloud code -> Claude Code")
        return
    if wrong == right:
        await update.message.reply_text("Those two names are the same.")
        return
    await asyncio.to_thread(processor.add_name_fix, wrong, right)
    path = await asyncio.to_thread(processor.find_note_for_redo, "")
    count = await asyncio.to_thread(processor.apply_name_fix, path, wrong, right) if path else 0
    where = f" Fixed {count} in your newest note." if count else " Your newest note did not have it."
    await update.message.reply_text(f"OK: \"{wrong}\" -> \"{right}\" in new notes.{where}")


async def delete_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    path = context.user_data.pop("delete_path", "")
    if query.data != "del:yes":
        await query.edit_message_text("OK, nothing deleted.")
    elif not path:                               # e.g. the bot restarted since you sent /delete
        await query.edit_message_text("Please send /delete again.")
    elif not Path(path).exists():
        await query.edit_message_text("That note is gone already. Run /notes again.")
    else:
        title = Path(path).read_text(encoding="utf-8").split("\n", 1)[0].lstrip("# ").strip()
        await asyncio.to_thread(processor.delete_note, Path(path))
        await query.edit_message_text(f"🗑️ Deleted: {title}. /undelete brings it back.")


async def undelete_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/undelete: one deleted note is put back; with more, pick one from a short list."""
    if not is_allowed(update):
        return
    gone = await asyncio.to_thread(processor.deleted_notes)
    if len(gone) > 1:
        rows = [[InlineKeyboardButton(f"↩️ {d['title'][:50]}", callback_data=f"undel:{d['key']}")]
                for d in gone]
        await update.message.reply_text("🗑️ Recently deleted, newest first. Tap one to put it back:",
                                        reply_markup=InlineKeyboardMarkup(rows))
        return
    back = await asyncio.to_thread(processor.undelete_note)
    await update.message.reply_text(f"↩️ Put back: {back.name}" if back else
                                    f"Nothing to undelete. I remember the last "
                                    f"{processor.UNDELETE_KEEP} deletes.")


async def undelete_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A note button under /undelete: put that one back."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    back = await asyncio.to_thread(processor.undelete_note, query.data.split(":", 1)[1])
    with contextlib.suppress(BadRequest):
        await query.edit_message_text(f"↩️ Put back: {back.name}" if back else
                                      "That note is already back (or gone). Send /undelete again.")


async def send_note(update: Update, path: Path) -> None:
    """The /note reply: the note without its transcript. Each Other idea gets a button
    that moves it to the to-do list."""
    note_key = processor.short_key(path.name)
    rows = [[InlineKeyboardButton(f"➕ To-do: {idea[:40]}",
                                  callback_data=f"idea:{note_key}:{processor.short_key(idea)}")]
            for idea in processor.other_ideas(path)[:8]]
    await update.message.reply_text(processor.note_summary_text(path)[:4000],
                                    reply_markup=InlineKeyboardMarkup(rows) if rows else None)


async def idea_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """➕ To-do button under a note: move that Other idea into Action items."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    _, note_key, idea_key = query.data.split(":", 2)
    moved = await asyncio.to_thread(processor.idea_to_action, note_key, idea_key)
    await query.message.reply_text(f"✅ Added to your to-dos: {moved[1]}\n📌 From: {moved[0]}"
                                   if moved else "That idea is already on your to-do list.")


ADD_USAGE = "Usage: /add task <text>  or  /add note <title> | <text>"


async def add(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/add task Call Sam   or   /add note Title | text  (for links that won't download)."""
    if not is_allowed(update):
        return
    kind, _, rest = (update.message.text or "").partition(" ")[2].strip().partition(" ")
    title, bar, body = rest.partition("|")
    rest, title = " ".join(rest.split()), " ".join(title.split())   # one line: a to-do can't wrap
    if kind.lower() == "task" and rest:
        await asyncio.to_thread(processor.add_task, rest)
        await update.message.reply_text(f"✅ To-do added: {rest}\nSee it with /todo")
    elif kind.lower() == "note" and bar and title.strip() and body.strip():
        path = await asyncio.to_thread(processor.manual_note, title.strip(), body.strip())
        context.user_data["last_results"] = [str(path)]
        await update.message.reply_text(f"📝 Note saved: {title.strip()}\nOpen it with /note 1")
    else:
        await update.message.reply_text(ADD_USAGE)


ASK_MESSAGES = {
    "no_notes": "🔍 No matching notes found.\nTry /search with a single word, e.g. /search strix",
    "not_found": "🔍 Your notes don't answer that.\nTry /search to see the closest notes.",
    "ai_off": "⚠️ The local AI is off or too slow right now, so I can't write an answer.\n"
              "Check that Ollama is running, then try again. /search still works.",
}


async def ask(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/ask which tools help Claude remember things?  → answer from your notes."""
    if not is_allowed(update):
        return
    question = " ".join(context.args or []).strip()
    if not question:
        await update.message.reply_text(
            "Usage: /ask your question\n"
            "e.g. /ask which tools help Claude remember things?")
        return
    status = await update.message.reply_text("🤔 Looking through your notes...")
    try:
        result, groups = await asyncio.to_thread(processor.answer_question, question)
    except Exception as exc:
        await status.edit_text(f"❌ Something went wrong: {exc}")
        return
    if result != "ok":
        await status.edit_text(ASK_MESSAGES[result])
        return
    # Open N reuses the /search button, so it needs the same list
    context.user_data["last_results"] = [str(g["path"]) for g in groups]
    lines = ["💡 What your notes say (check them, AI can be wrong):"]
    for n, g in enumerate(groups, start=1):
        lines += ["", f"{n}. {g['title']}  ({g['date']})", g["says"]]
        lines += ["   To do:"] + [f"   • {a}" for a in g["actions"]] if g["actions"] else []
    buttons = InlineKeyboardMarkup([[InlineKeyboardButton(f"Open {n}", callback_data=f"srch:open:{n}")
                                     for n in range(1, len(groups) + 1)]])
    parts = processor.split_messages(lines)
    await status.edit_text(parts[0], disable_web_page_preview=True,
                           reply_markup=buttons if len(parts) == 1 else None)
    for i, part in enumerate(parts[1:], start=2):
        await update.message.reply_text(part, disable_web_page_preview=True,
                                        reply_markup=buttons if i == len(parts) else None)


# ---- chat mode ----------------------------------------------------------------

async def chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Any normal message (not a /command, not a link): talk about your notes."""
    if not is_allowed(update):
        return
    text = (update.message.text or "").strip()
    if not text:
        return
    replied = update.message.reply_to_message           # a reply to "What did you learn?"
    if replied is not None and replied.message_id in context.user_data.get("learn_q", {}):
        await save_learning(update, context, replied.message_id)
        return
    if processor.COMPLETION_RE.search(text) and not processor.TASK_HINT_RE.search(text):
        found = processor.match_actions(text)          # "I have downloaded X": ask, never tick
        if found and found[0]["score"] >= processor.COMPLETION_MIN_SCORE and processor.clear_winner(found):
            await offer_chat_action(update.message, context, "x", "", text)
            return
    if processor.find_note_words(text):                 # "find the video about X": no AI needed
        await send_search(update, context, processor.find_note_words(text))
        return
    await context.bot.send_chat_action(update.effective_chat.id, ChatAction.TYPING)
    try:
        intent = await asyncio.to_thread(processor.detect_intent, text)
    except Exception:                                    # AI down or odd answer: just chat
        intent = {"intent": "chat", "words": ""}
    if await run_chat_intent(update, context, intent):
        return
    history = context.chat_data.setdefault("chat_history", [])
    try:
        reply, sources = await asyncio.to_thread(processor.chat_reply, text, list(history))
    except requests.exceptions.ConnectionError:
        await update.message.reply_text(
            "😴 I can't reach the AI on your PC. Is Ollama running? "
            "(Look for the llama icon near the clock.)")
        return
    except Exception as exc:
        await update.message.reply_text(f"❌ Something went wrong: {exc}")
        return
    history += [{"role": "user", "content": text}, {"role": "assistant", "content": reply}]
    del history[:-processor.CHAT_HISTORY_TURNS * 2]          # keep only recent turns
    if sources:
        context.user_data["last_results"] = [str(p) for p in sources]
        titles = []
        for n, path in enumerate(sources, start=1):
            title = path.read_text(encoding="utf-8").splitlines()[0].lstrip("# ").strip()
            titles.append(f"{n}. {title}")
        reply += "\n\n📚 From your notes (open with /note 1):\n" + "\n".join(titles)
    await update.message.reply_text(reply[:4000])


async def run_chat_intent(update: Update, context: ContextTypes.DEFAULT_TYPE, intent: dict) -> bool:
    """Do what a chat message asked, with the same code as the commands. False = just chat."""
    kind, words = intent.get("intent"), (intent.get("words") or "").strip()
    if kind in ("done", "skip"):
        await offer_chat_action(update.message, context, "x" if kind == "done" else "-", words,
                                update.message.text or "")
    elif kind in CHAT_COMMANDS:
        await CHAT_COMMANDS[kind](update, context)
    elif kind == "find_note" and words:
        await send_search(update, context, words)
    elif kind == "show_note" and words:
        found = processor.search_notes(words, limit=1) or processor.search_notes(words, 1, match_all=False)
        if not found:
            await update.message.reply_text(f"🔍 No note found for \"{words}\". Try /notes")
        else:
            await send_note(update, found[0]["path"])
    else:
        return False
    return True


def chat_action_text(mark: str, action: dict) -> str:
    verb = "Tick this action?" if mark == "x" else "Skip this action?"
    return f"{verb}\n\n• {action['action']}\n📝 from: {action['title']}"


def chat_action_buttons(mark: str) -> InlineKeyboardMarkup:
    yes = "✅ Yes, tick it" if mark == "x" else "⏭ Yes, skip it"
    return InlineKeyboardMarkup([[InlineKeyboardButton(yes, callback_data="chatact:yes"),
                                  InlineKeyboardButton("Not this one", callback_data="chatact:next"),
                                  InlineKeyboardButton("Cancel", callback_data="chatact:no")]])


def pick_buttons(actions: list[dict]) -> InlineKeyboardMarkup:
    """One button per action (pressing it asks Yes/Cancel next), and Cancel."""
    def label(a):
        text = a["action"] if len(a["action"]) <= 40 else a["action"][:39] + "…"
        return f"{text} ({a['title'][:20]})"
    rows = [[InlineKeyboardButton(label(a), callback_data=f"chatact:pick:{k}")] for k, a in enumerate(actions)]
    return InlineKeyboardMarkup(rows + [[InlineKeyboardButton("Cancel", callback_data="chatact:no")]])


async def offer_chat_action(message, context, mark: str, words: str, said: str = "") -> None:
    """"I finished the Hallmark task": one match -> Yes / Not this one / Cancel. Several matches,
    or none (then the 5 closest actions) -> a button per action. Nothing changes until "Yes"."""
    # the AI's words may be one keyword ("Claude"), so score against the whole message too
    found = processor.match_actions(f"{words} {said}") if words or said else []
    shown = found or processor.closest_actions(words)
    if not shown:
        await message.reply_text("You have no open actions. 🎉")
        return
    context.user_data["chat_action"] = {"mark": mark, "ids": [processor.action_id(a) for a in shown], "i": 0}
    if processor.clear_winner(found):                  # "Not this one" moves on to the next match
        await message.reply_text(chat_action_text(mark, found[0]), reply_markup=chat_action_buttons(mark))
        return
    verb = "tick off" if mark == "x" else "skip"
    head = (f"{len(found)} open actions match \"{words}\". Which one do you want to {verb}?" if found else
            (f"I couldn't find an open action that matches \"{words}\". Is it one of these?" if words
             else f"Which action do you want to {verb}?"))
    await message.reply_text(head, reply_markup=pick_buttons(shown))


async def chat_action_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Yes / Not this one / Cancel under a chat action. Only "Yes" changes a note."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    offer = context.user_data.get("chat_action")
    if not offer:
        await query.edit_message_text("That question is old. Say it again, or use /todo.")
        return
    if query.data == "chatact:no":
        context.user_data.pop("chat_action", None)
        await query.edit_message_text("OK, nothing changed.")
        return
    if query.data.startswith("chatact:pick:"):          # a button from the list: confirm it first
        k = int(query.data.rsplit(":", 1)[1])
        found = await asyncio.to_thread(processor.find_action, offer["ids"][k]) if 0 <= k < len(offer["ids"]) else None
        if not found:
            await query.edit_message_text("That action is already done or gone. Nothing changed.")
            return
        offer["i"] = k
        await query.edit_message_text(chat_action_text(offer["mark"], found[1]),
                                      reply_markup=chat_action_buttons(offer["mark"]))
        return
    if query.data == "chatact:next":
        offer["i"] += 1
        while offer["i"] < len(offer["ids"]):
            found = await asyncio.to_thread(processor.find_action, offer["ids"][offer["i"]])
            if found:
                await query.edit_message_text(chat_action_text(offer["mark"], found[1]),
                                              reply_markup=chat_action_buttons(offer["mark"]))
                return
            offer["i"] += 1
        context.user_data.pop("chat_action", None)
        await query.edit_message_text("No other match. Nothing changed. Send /todo to see the list.")
        return
    context.user_data.pop("chat_action", None)
    found = await asyncio.to_thread(processor.find_action, offer["ids"][offer["i"]])
    if not found:
        await query.edit_message_text("That action is already done or gone. Nothing changed.")
        return
    number, action = found
    changed = await asyncio.to_thread(processor.complete_actions, [number], offer["mark"])  # as /done
    if not changed:
        await query.edit_message_text("I couldn't change it. Send /todo and try /done there.")
        return
    word = "Ticked" if offer["mark"] == "x" else "Skipped"
    await query.edit_message_text(f"{'✅' if offer['mark'] == 'x' else '⏭'} {word}: {changed[0]} "
                                  f"(from {action['title']})")
    if offer["mark"] == "x":
        await ask_learning(query.message, context, action)


async def newchat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/newchat makes the bot forget the current conversation."""
    if is_allowed(update):
        context.chat_data["chat_history"] = []
        await update.message.reply_text("🧹 Fresh start! What would you like to talk about?")


def plan_notes(context, args) -> tuple[list[Path], str, str]:
    """Which notes /plan uses. Returns (paths, my goal, problem message or '').
    /plan 2 · /plan 1 3 5 · /plan #python · each can end with your own goal."""
    words = list(args or [])
    if words and words[0].startswith("#"):
        tag = words.pop(0)[1:]
        found = processor.notes_with_tag(tag)[:processor.MAX_PLAN_NOTES]
        if not found:
            return [], "", f"No notes tagged #{tag}. See your tags with /tags"
        return found, " ".join(words), ""
    paths = context.user_data.get("last_results")
    if not paths:
        files = processor.note_paths(processor.NOTES_DIR)[::-1][:10] \
            if processor.NOTES_DIR.exists() else []
        paths = [str(f) for f in files]
    numbers = []
    while words and words[0].isdigit():
        numbers.append(int(words.pop(0)))
    numbers = list(dict.fromkeys(numbers or [1]))
    if len(numbers) > processor.MAX_PLAN_NOTES:
        return [], "", f"That's a lot! Pick up to {processor.MAX_PLAN_NOTES} notes for one plan."
    bad = [n for n in numbers if not 1 <= n <= len(paths) or not Path(paths[n - 1]).exists()]
    if bad or not paths:
        return [], "", ("Usage: /plan 2  ·  several notes: /plan 1 3 5  ·  by tag: /plan #python\n"
                        "(numbers from /notes, /search, /tag or a chat reply)\n"
                        "Add your own goal at the end: /plan 1 3 I want to use it in my bot")
    return [Path(paths[n - 1]) for n in numbers], " ".join(words), ""


async def plan(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/plan 2 · /plan 1 3 5 · /plan #python (+ your goal) → a prompt to paste into Claude."""
    if not is_allowed(update):
        return
    paths, goal, problem = plan_notes(context, context.args)
    if problem:
        await update.message.reply_text(problem)
        return
    prompt = processor.make_plan(paths if len(paths) > 1 else paths[0], goal)
    what = f"combined plan from {len(paths)} notes" if len(paths) > 1 else "action plan"
    titles = "\n".join(f"V{i}. {p.stem[16:] or p.stem}" for i, p in enumerate(paths, 1)) \
        if len(paths) > 1 else ""
    await update.message.reply_text(
        f"📋 Here's your {what}. Long-press it → Copy, then paste it into Claude 👇"
        + (f"\n\n{titles}" if titles else ""))
    if len(prompt) <= 4000:
        await update.message.reply_text(prompt)
    else:                                         # very long: send as a file instead
        name = "combined" if len(paths) > 1 else (paths[0].stem[16:] or paths[0].stem)
        await update.message.reply_document(
            document=prompt.encode("utf-8"), filename=f"plan_{name}.txt",
            caption="Too long for one message, so here it is as a file. "
                    "In Claude, tap 📎 and attach this file (or open it and copy all).")


async def send_file(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/file 2 sends note 2 (from your last /search, /notes or /tag) as a .md file,
    so you can open, save or share it on your phone."""
    if not is_allowed(update):
        return
    paths = context.user_data.get("last_results")
    if not paths:  # nothing searched yet: use the newest notes
        files = processor.note_paths(processor.NOTES_DIR)[::-1][:10] \
            if processor.NOTES_DIR.exists() else []
        paths = [str(f) for f in files]
    numbers = re.findall(r"\d+", " ".join(context.args or []))
    n = int(numbers[0]) if numbers else 1
    if not paths or not 1 <= n <= len(paths) or not Path(paths[n - 1]).exists():
        await update.message.reply_text("No note with that number. Run /notes or /search first.")
        return
    path = Path(paths[n - 1])
    with path.open("rb") as f:
        await update.message.reply_document(document=f, filename=path.name,
                                            caption=f"📄 {path.stem[16:] or path.stem}")


async def notes_list(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/notes shows your 10 newest notes."""
    if not is_allowed(update):
        return
    if not processor.notes_ready():
        await update.message.reply_text(processor.notes_missing_text())
        return
    files = processor.note_paths(processor.NOTES_DIR)[::-1][:10]
    if not files:
        await update.message.reply_text("No notes yet. Send me a reel!")
        return
    context.user_data["last_results"] = [str(f) for f in files]
    lines = ["🗂 Your latest notes:", ""]
    for n, f in enumerate(files, start=1):
        title = f.read_text(encoding="utf-8").splitlines()[0].lstrip("# ").strip()
        lines.append(f"{n}. {title}  ({f.name[:10]})")
    lines += ["", "Open one with /note 1"]
    await update.message.reply_text("\n".join(lines))


def tag_results_text(name: str, context: ContextTypes.DEFAULT_TYPE) -> str:
    """Text listing the notes with this tag (and remember them for /note N)."""
    name = name.lstrip("#").lower()
    paths = processor.notes_with_tag(name)
    if not paths:
        return f"🏷 No notes tagged #{name}. See all tags with /tags"
    context.user_data["last_results"] = [str(p) for p in paths]
    lines = [f"🏷 {len(paths)} note(s) tagged #{name}:", ""]
    for n, p in enumerate(paths, start=1):
        title = p.read_text(encoding="utf-8").splitlines()[0].lstrip("# ").strip()
        lines.append(f"{n}. {title}  ({p.name[:10]})")
    lines += ["", "Open one with /note 1"]
    return "\n".join(lines)[:4000]


def tag_buttons(limit: int = 12, per_row: int = 3, prefix: str = "tag") -> InlineKeyboardMarkup | None:
    """Buttons for your most-used tags, e.g. [#github (7)] [#claude (2)] ..."""
    top = processor.all_tags()[:limit]
    if not top:
        return None
    buttons = [InlineKeyboardButton(f"#{t} ({n})", callback_data=f"{prefix}:{t}"[:64])
               for t, n in top]
    rows = [buttons[i:i + per_row] for i in range(0, len(buttons), per_row)]
    return InlineKeyboardMarkup(rows)


async def tag(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/tag python shows notes tagged #python; /tag on its own shows tag buttons."""
    if not is_allowed(update):
        return
    name = " ".join(context.args or []).strip()
    if name:
        await update.message.reply_text(tag_results_text(name, context))
        return
    keyboard = tag_buttons()
    if keyboard is None:
        await update.message.reply_text(
            "No tags yet. New reels get tags automatically.")
        return
    await update.message.reply_text(
        "🏷 Pick a tag (or type /tag python for any tag):", reply_markup=keyboard)


async def tag_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs when you tap one of the tag buttons."""
    query = update.callback_query
    await query.answer()  # stops the loading spinner on the button
    if not is_allowed(update):
        return
    name = query.data.split(":", 1)[1]
    await query.message.reply_text(tag_results_text(name, context))


async def send_topic(message, name: str, context: ContextTypes.DEFAULT_TYPE) -> None:
    """The /topic cheat sheet for one tag, with its source notes and Open buttons."""
    name = name.lstrip("#").lower()
    status = await message.reply_text(f"📚 Merging your #{name} notes...")
    try:
        result, sheet, sources = await asyncio.to_thread(processor.topic_sheet, name)
    except Exception as exc:
        await status.edit_text(f"❌ Something went wrong: {exc}")
        return
    if result == "no_notes":
        await status.edit_text(f"🏷 No notes tagged #{name}.\n"
                               "Type /topic on its own to pick a tag, or see all tags with /tags")
        return
    if result != "ok":
        await status.edit_text(ASK_MESSAGES.get(result, ASK_MESSAGES["not_found"]))
        return
    # Open N reuses the /search button, so it needs the same list
    context.user_data["last_results"] = [str(s["path"]) for s in sources]
    # Kept per tag, so "More claims" on an older /topic message shows that tag's claims
    context.user_data.setdefault("topic_more_claims", {})[name] = sheet.get("more_claims", [])
    lines = [f"📚 #{name} cheat sheet (check it, AI can be wrong):", "", "Main ideas:"]
    lines += [f"• {t}" for t in sheet["main_ideas"]]
    if sheet["tools"]:
        lines += ["", "Tools: " + ", ".join(sheet["tools"])]
    if sheet["next_step"]:
        lines += ["", f"👉 Next step: {sheet['next_step']}"]
    if sheet.get("claims") or sheet.get("bait"):
        lines += ["", "⚠️ Claims to check (not verified):"] + [f"• {c}" for c in sheet.get("claims", [])]
    if sheet.get("bait"):
        lines += [f"• Engagement bait: {sheet['bait']} 'comment for a link' line(s). "
                  "Get tools from their real source."]
    lines += ["", f"From {len(sources)} note(s):"]
    lines += [f"{n}. {s['title']}  ({s['date']})" for n, s in enumerate(sources, start=1)]
    opens = [InlineKeyboardButton(f"Open {n}", callback_data=f"srch:open:{n}")
             for n in range(1, len(sources) + 1)]
    rows = [opens[i:i + 4] for i in range(0, len(opens), 4)]
    if sheet.get("more_claims"):
        rows.append([InlineKeyboardButton(f"More claims ({len(sheet['more_claims'])})",
                                          callback_data=f"topicmore:{name}"[:64])])
    buttons = InlineKeyboardMarkup(rows)
    parts = processor.split_messages(lines)
    await status.edit_text(parts[0], disable_web_page_preview=True,
                           reply_markup=buttons if len(parts) == 1 else None)
    for i, part in enumerate(parts[1:], start=2):
        await message.reply_text(part, disable_web_page_preview=True,
                                 reply_markup=buttons if i == len(parts) else None)


async def topic_more_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs when you tap "More claims": sends the claims past the top 5."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    tag = query.data.partition(":")[2]           # old buttons without a tag find nothing
    saved = context.user_data.get("topic_more_claims")
    claims = saved.get(tag, []) if isinstance(saved, dict) else []
    if not claims:
        await query.message.reply_text("No more claims. Run /topic again.")
        return
    lines = ["⚠️ More claims to check (not verified):"] + [f"• {c}" for c in claims]
    for part in processor.split_messages(lines):
        await query.message.reply_text(part, disable_web_page_preview=True)


async def topic(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/topic claude merges your #claude notes into one page; /topic alone shows tag buttons."""
    if not is_allowed(update):
        return
    name = " ".join(context.args or []).strip()
    if name:
        await send_topic(update.message, name, context)
        return
    keyboard = tag_buttons(prefix="topic")
    if keyboard is None:
        await update.message.reply_text(
            "No tags yet. New reels get tags automatically.")
        return
    await update.message.reply_text(
        "📚 Pick a tag for a cheat sheet (or type /topic claude):", reply_markup=keyboard)


async def topic_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs when you tap a /topic tag button."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    await send_topic(query.message, query.data.split(":", 1)[1], context)


async def renametag(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/renametag claudie claude  renames (or merges) a tag in every note."""
    if not is_allowed(update):
        return
    args = context.args or []
    if len(args) != 2:
        await update.message.reply_text(
            "Usage: /renametag old new   e.g. /renametag claudie claude\n"
            "If notes already use the new tag, the two are merged.")
        return
    count = await asyncio.to_thread(processor.rename_tag, args[0], args[1])
    old, new = args[0].lstrip("#").lower(), args[1].lstrip("#").lower()
    if count == 0:
        await update.message.reply_text(f"🏷 No notes tagged #{old}. See all tags with /tags")
    else:
        await update.message.reply_text(f"🏷 Renamed #{old} → #{new} in {count} note(s).\n"
                                        "Old copies are in the backup folder in your notes.")


async def tags(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/tags lists all tags with how many notes use each."""
    if not is_allowed(update):
        return
    counts = processor.all_tags()
    if not counts:
        await update.message.reply_text(
            "No tags yet. New reels get tags automatically.")
        return
    lines = ["🏷 Your tags:", ""] + [f"#{t}  ({n})" for t, n in counts]
    lines += ["", "Filter with /tag python"]
    await update.message.reply_text("\n".join(lines)[:4000])


async def dupes(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/dupes lists videos that have more than one note. Nothing is deleted."""
    if not is_allowed(update):
        return
    found = processor.duplicate_notes()
    if not found:
        await update.message.reply_text("👍 No duplicates: every video has one note.")
        return
    lines = [f"🔁 Videos with more than one note: {len(found)}"]
    for _, entries in found:
        lines.append("")
        lines += [f"• {e['file']} ({e['saved']}{', pending' if e.get('folder') == 'pending' else ''})"
                  for e in entries]
    lines += ["", "Nothing was deleted. Delete the extra files yourself if you want."]
    for text in processor.split_messages(lines):
        await update.message.reply_text(text)


async def tools(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/tools lists the tools, models and repos in your notes. /tools all lists everything."""
    if not is_allowed(update):
        return
    show_all = bool(context and context.args and context.args[0].lower() == "all")
    found = [t for t in processor.all_tools() if show_all or t[3] in processor.TOOL_TYPES_SHOWN]
    if not found:
        await update.message.reply_text("🧰 No tools found in your notes yet.")
        return
    if show_all:
        kinds = [t[3] for t in found]
        lines = [f"🧰 Everything in your notes: {len(found)}",
                 ", ".join(f"{k} {kinds.count(k)}" for k in processor.TOOL_TYPES), ""]
        lines += [f"{name} ({count}) [{kind}] {link}" for name, link, count, kind in found]
    else:
        lines = [f"🧰 Tools in your notes: {len(found)}", ""]
        lines += [f"{name} ({count}) {link}" for name, link, count, _ in found]
        lines += ["", "Courses, companies and more: /tools all"]
    for text in processor.split_messages(lines):
        await update.message.reply_text(text, disable_web_page_preview=True)


NUDGE_TIME = os.getenv("NUDGE_TIME", "08:00").strip().lower()   # "off" to disable


def nudge_message(action: dict, intro: str) -> tuple[str, InlineKeyboardMarkup]:
    due = f"\n{processor.due_label(action['due'])}" if action.get("due") else ""
    text = (f"{intro}\n\n{processor.kind_icon(action['kind'])}{action['action']}{due}"
            f"\n\n📌 From: {action['title']}")
    try:
        details = processor.action_details(action)
    except OSError:                                  # note moved while we were looking
        details = {"link": "", "is_reel": False, "points": []}
    if details["link"]:
        text += f"\n{'🎬 Reel' if details['is_reel'] else '🔗 Link'}: {details['link']}"
    if details["points"]:
        text += "\n\n💡 Remember:\n" + "\n".join(f"• {x}" for x in details["points"])
    aid = processor.action_id(action)
    extra = [InlineKeyboardButton("📖 Open note", callback_data=f"nudge:note:{aid}")]
    if action["kind"] == "ai":
        extra.append(InlineKeyboardButton("🤖 Get prompt", callback_data=f"nudge:prompt:{aid}"))
    buttons = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Done", callback_data=f"nudge:done:{aid}"),
        InlineKeyboardButton("⏭ Skip", callback_data=f"nudge:skip:{aid}"),
        InlineKeyboardButton("🔁 Another one", callback_data=f"nudge:next:{aid}"),
    ], extra])
    return text, buttons


async def send_action_prompt(message, action: dict) -> None:
    """The ready prompt for ONE action, to copy into Claude (a file if it is too long)."""
    prompt = processor.make_action_prompt(action)
    await message.reply_text("🤖 Long-press the next message → Copy, then paste it into Claude 👇")
    if len(prompt) <= 4000:
        await message.reply_text(prompt)
    else:
        await message.reply_document(
            document=prompt.encode("utf-8"), filename="prompt.txt",
            caption="Too long for one message, so here it is as a file. "
                    "In Claude, tap 📎 and attach this file.")


async def prompt_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/prompt 3 = a ready prompt for action 3 of your last /todo."""
    if not is_allowed(update):
        return
    if not processor.notes_ready():
        await update.message.reply_text(processor.notes_missing_text())
        return
    numbers = [int(x) for x in re.findall(r"\d+", " ".join(context.args or []))]
    if not numbers:
        await update.message.reply_text("Use /todo, then /prompt 3 (the action's number).")
        return
    actions = await asyncio.to_thread(processor.open_actions)
    now = shown_numbers(context, numbers[:1])
    if not now or not 1 <= now[0] <= len(actions):
        await update.message.reply_text("I can't find that action. Send /todo again.")
        return
    await send_action_prompt(update.message, actions[now[0] - 1])


async def send_nudge(bot, chat_id: int, intro: str) -> dict | None:
    """Send the one action; returns it (None if nothing was sent)."""
    if not processor.notes_ready():
        await bot.send_message(chat_id, processor.notes_missing_text())
        return None
    action = await asyncio.to_thread(processor.pick_nudge)
    if action is None:
        await bot.send_message(chat_id, "🎉 No open actions. Send me a reel to get new ideas!")
        return None
    text, buttons = await asyncio.to_thread(nudge_message, action, intro)
    await bot.send_message(chat_id, text, reply_markup=buttons)
    await count_shown(functools.partial(bot.send_message, chat_id), action)
    await send_lookup(functools.partial(bot.send_message, chat_id), action)
    return action


async def send_lookup(send, action: dict) -> None:
    """A 🔗 "look up / set up" action with a page link: read the page, the local AI sums it up
    in about 5 lines, then ask Try it / Drop it. Nothing is ticked without your tap.
    Only 🔗 actions. A page that can't be read is skipped quietly (logged): no error under a nudge."""
    if action.get("kind") != "lookup":
        return
    try:
        found = await asyncio.to_thread(processor.lookup_summary, action)
    except Exception as exc:                        # a side message must never break the nudge
        print(f"lookup skipped for an action: {exc!r}", flush=True)
        return
    if found is None:                               # no page link, only the reel: nothing to read
        return
    aid = processor.action_id(action)
    await send("\n".join([f"🔎 I looked it up: {found['title'] or found['link']}",
                          f"For: {action['action'][:100]}",
                          *[f"• {line}" for line in found["lines"]],
                          f"🔗 {found['link']}", "", "Try it, or drop it?"]),
               reply_markup=InlineKeyboardMarkup([[
                   InlineKeyboardButton("✅ Try it", callback_data=f"lookup:try:{aid}"),
                   InlineKeyboardButton("🗑 Drop it", callback_data=f"lookup:drop:{aid}")]]),
               disable_web_page_preview=True)


async def lookup_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Try it = add it to ⭐ Pick 3, with a Done button for when you did it. Drop it = skip
    (/undo puts it back). Neither ticks the action done."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    _, what, aid = query.data.split(":", 2)
    found = await asyncio.to_thread(processor.find_action, aid)
    with contextlib.suppress(BadRequest):
        await query.edit_message_reply_markup(None)
    if found is None:
        await query.message.reply_text("This action is already done or skipped.")
    elif what == "try":
        picked = await asyncio.to_thread(processor.add_pick, aid)
        await query.message.reply_text(
            f"{'⭐ Good. Added to your 3 for this week' if picked else '👍 Good (Pick 3 is full, so not added)'}"
            f": {found[1]['action']}\nTap Done when you have tried it.",
            reply_markup=InlineKeyboardMarkup([[InlineKeyboardButton("✅ Done", callback_data=f"nudge:done:{aid}")]]))
    else:
        await asyncio.to_thread(processor.skip_with_undo, [aid], True)
        await query.message.reply_text(f"🗑 Dropped: {found[1]['action']}\nWrong? Send /undo to put it back.")


async def count_shown(send, action: dict) -> None:
    """After a nudge was really shown: count it. Shown 3 times and still open: ask once,
    Keep or drop? Keep counts from zero, so it can ask again after 3 more."""
    aid = processor.action_id(action)
    shown = await asyncio.to_thread(processor.count_nudge, aid)
    if shown == processor.NUDGE_ASK_AFTER:
        await send(f"👀 I have shown you this {shown} times and it is still open:\n"
                   f"{action['action']}\n\nKeep it or drop it?",
                   reply_markup=InlineKeyboardMarkup([[
                       InlineKeyboardButton("👍 Keep", callback_data=f"keep:{aid}"),
                       InlineKeyboardButton("🗑 Drop", callback_data=f"drop:{aid}")]]))


# ---- /triage: 10 old actions at a time, Do / Later / Drop each ---------------------------

TRIAGE_DONE = {"do": "⭐ Picked for this week", "later": "⏳ Later", "drop": "🗑 Dropped", "gone": "(already done or skipped)"}


def triage_view(page: list[dict], results: dict) -> tuple[str, InlineKeyboardMarkup]:
    """The page: one line per action (with what you chose), buttons for the ones left."""
    today = datetime.date.today()
    lines = [f"🧹 Triage: oldest first. Do now = add to ⭐ Pick 3, Later = not shown here for "
             f"{processor.TRIAGE_AGAIN_DAYS} days, Drop = skip (/undo puts it back).", ""]
    rows = []
    for n, a in enumerate(page, start=1):
        aid = processor.action_id(a)
        age = (f" · {(today - datetime.date.fromisoformat(a['path'].name[:10])).days}d"
               if processor.NOTE_NAME_RE.match(a["path"].name) else "")
        done = f"  → {TRIAGE_DONE[results[aid]]}" if aid in results else ""
        lines.append(f"{n}. {processor.kind_icon(a['kind'])}{a['action'][:120]}{age}{done}")
        if aid not in results:
            rows.append([InlineKeyboardButton(f"{n} ✅ Do now", callback_data=f"tri:do:{aid}"),
                         InlineKeyboardButton(f"{n} ⏳ Later", callback_data=f"tri:later:{aid}"),
                         InlineKeyboardButton(f"{n} 🗑 Drop", callback_data=f"tri:drop:{aid}")])
    rows.append([InlineKeyboardButton("➡️ Next 10", callback_data="tri:next:0")])
    return "\n".join(lines), InlineKeyboardMarkup(rows)


async def show_triage(send, user_data: dict) -> None:
    """Send the next page; the ids already shown this round are left out."""
    page = await asyncio.to_thread(processor.triage_actions, set(user_data.get("triage_seen", [])))
    if not page:
        await send("🎉 Nothing left to triage. /todo shows your list.")
        return
    user_data["triage_seen"] = user_data.get("triage_seen", []) + [processor.action_id(a) for a in page]
    user_data["triage_page"], user_data["triage_results"] = page, {}
    text, keyboard = triage_view(page, {})
    await send(text, reply_markup=keyboard)


async def triage(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/triage = sort your open actions, 10 at a time, oldest first."""
    if not is_allowed(update):
        return
    if not processor.notes_ready():
        await update.message.reply_text(processor.notes_missing_text())
        return
    context.user_data["triage_seen"] = []                    # a new round starts from the oldest
    await show_triage(update.message.reply_text, context.user_data)


async def triage_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    _, what, aid = query.data.split(":", 2)
    data = context.user_data
    if what == "next":
        with contextlib.suppress(BadRequest):
            await query.edit_message_reply_markup(None)
        await show_triage(query.message.reply_text, data)
        return
    page = data.get("triage_page", [])
    if aid not in {processor.action_id(a) for a in page}:
        await query.message.reply_text("This list is old. Send /triage again.")
        return
    found = await asyncio.to_thread(processor.find_action, aid)
    if found is None:
        what = "gone"
    elif what == "do" and not await asyncio.to_thread(processor.add_pick, aid):
        await query.message.reply_text(
            f"⭐ Pick 3 is full: you already picked {processor.PICKS_MAX} for this week. "
            "Nothing changed. Finish or unpick one with /week first.")
        return
    elif what == "drop":
        await asyncio.to_thread(processor.skip_with_undo, [aid], True)
    if what in ("do", "later"):
        await asyncio.to_thread(processor.mark_triaged, aid)
    data["triage_results"][aid] = what
    text, keyboard = triage_view(page, data["triage_results"])
    with contextlib.suppress(BadRequest):
        await query.edit_message_text(text, reply_markup=keyboard)


def old_actions_part(old: list[dict]) -> tuple[list[str], list[list]]:
    """Text lines and one Skip button per old action (for the brief and the weekly review)."""
    if not old:
        return [], []
    lines = ["", f"🕸 Old actions to skip? (open {processor.OLD_DAYS}+ days)"]
    rows = []
    for i, a in enumerate(old, start=1):
        lines.append(f"{i}. {a['action'][:90]} ({processor.action_age(a)} days)")
        rows.append([InlineKeyboardButton(f"⏭ Skip {i}",
                                          callback_data=f"oldskip:{processor.action_id(a)}")])
    return lines, rows


def brief_extra(exclude: str) -> tuple[str, InlineKeyboardMarkup | None]:
    """The rest of the daily brief: one quick win and up to 3 old actions to skip."""
    lines, rows = [], []
    old = processor.old_actions(3)
    win = processor.quick_win(exclude={exclude, *map(processor.action_id, old)})
    if win:
        lines += ["⚡ Quick win (a few minutes):", f"{processor.kind_icon(win['kind'])}{win['action']}"]
        if win["kind"] == "ai":
            rows.append([InlineKeyboardButton("🤖 Get prompt",
                                              callback_data=f"nudge:prompt:{processor.action_id(win)}")])
    old_lines, old_rows = old_actions_part(old)
    return "\n".join(lines + old_lines).strip(), InlineKeyboardMarkup(rows + old_rows) if rows + old_rows else None


async def daily_nudge(context: ContextTypes.DEFAULT_TYPE) -> None:
    late = datetime.datetime.now(TIMEZONE).hour >= 12      # sent late: the PC was off
    action = await send_nudge(context.bot, context.job.chat_id,
                              "🎯 Today's one action:" if late else "☀️ Good morning! Today's one action:")
    if action:
        text, buttons = await asyncio.to_thread(brief_extra, processor.action_id(action))
        if processor.week_picks() and not await asyncio.to_thread(processor.picked_actions):
            text = (text + "\n\n🎉 Your picks for this week are all done. Pick 3 more: /week").strip()
        if text:
            await context.bot.send_message(context.job.chat_id, text, reply_markup=buttons)


async def list_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Keep / Drop after ignored nudges, and Skip under old actions. Only a press skips;
    a skip can be put back with /undo."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    what, aid = query.data.split(":", 1)
    if what == "keep":
        await asyncio.to_thread(processor.keep_nudge, aid)
        await query.edit_message_text("👍 Kept. I'll count from zero again.")
        return
    found = await asyncio.to_thread(processor.find_action, aid)
    if found is None:
        reply = "This action is already done or skipped."
    else:
        await asyncio.to_thread(processor.skip_with_undo, [aid], True)   # keep earlier undo
        reply = f"⏭ Skipped: {found[1]['action']}\nWrong? Send /undo to put it back."
    keyboard = query.message.reply_markup
    rows = [] if what == "drop" or keyboard is None else [
        [b for b in row if b.callback_data != query.data] for row in keyboard.inline_keyboard]
    with contextlib.suppress(Exception):           # the pressed button goes away
        await query.edit_message_reply_markup(InlineKeyboardMarkup([r for r in rows if r]))
    await query.message.reply_text(reply)


# ---- /quiz: one question from an older note ----------------------------------------------

QUIZ_LETTERS = "ABC"


async def send_quiz(send, user_data: dict) -> None:
    """Ask one multiple-choice question about an older note (made by the local AI)."""
    status = await send("🧩 Making a question from one of your older notes...")
    quiz = await asyncio.to_thread(processor.make_quiz)
    if quiz is None:
        await status.edit_text("I could not make a question right now (no older note with key points, "
                               "or the AI gave no usable answer). Try /quiz again.")
        return
    user_data["quiz"] = quiz
    lines = [f"🧩 {quiz['question']}", ""] + [f"{QUIZ_LETTERS[i]}. {o}" for i, o in enumerate(quiz["options"])]
    buttons = [InlineKeyboardButton(QUIZ_LETTERS[i], callback_data=f"quiz:{i}") for i in range(3)]
    await status.edit_text("\n".join(lines), reply_markup=InlineKeyboardMarkup([buttons]))


async def quiz(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/quiz = one question to check you remember what you saved."""
    if not is_allowed(update):
        return
    if not processor.notes_ready():
        await update.message.reply_text(processor.notes_missing_text())
        return
    await send_quiz(update.message.reply_text, context.user_data)


async def quiz_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A / B / C: right or wrong, the answer, and which note it came from. Or Next question."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    if query.data == "quiz:next":
        with contextlib.suppress(BadRequest):
            await query.edit_message_reply_markup(None)
        await send_quiz(query.message.reply_text, context.user_data)
        return
    q = context.user_data.pop("quiz", None)
    if q is None:
        with contextlib.suppress(BadRequest):
            await query.edit_message_reply_markup(None)
        await query.message.reply_text("This question is old. Send /quiz for a new one.")
        return
    picked, right = int(query.data.split(":")[1]), q["answer"]
    verdict = "✅ Right!" if picked == right else f"❌ Not quite. The answer is {QUIZ_LETTERS[right]}."
    lines = [query.message.text, "", verdict, f"{QUIZ_LETTERS[right]}. {q['options'][right]}"]
    if q["why"]:
        lines.append(q["why"])
    lines.append(f"📝 From: {q['title']}")
    context.user_data["last_results"] = [q["path"]]        # /note 1 opens that note
    await query.edit_message_text("\n".join(lines) + "\n/note 1 opens it.", reply_markup=InlineKeyboardMarkup(
        [[InlineKeyboardButton("🧩 Next question", callback_data="quiz:next")]]))


async def nudge(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/nudge gives you one action to do right now."""
    if is_allowed(update):
        await send_nudge(context.bot, update.effective_chat.id, "🎯 One action to do now:")


async def nudge_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Done / Skip / Another one / Open note / Get prompt buttons under a nudge."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    _, what, aid = query.data.split(":", 2)
    if what == "next":
        action = await asyncio.to_thread(processor.pick_nudge, after=aid)
        if action is None:
            await query.edit_message_text("🎉 No open actions left!")
            return
        text, buttons = await asyncio.to_thread(nudge_message, action, "🔁 How about this one?")
        await query.edit_message_text(text, reply_markup=buttons)
        await count_shown(query.message.reply_text, action)
        await send_lookup(query.message.reply_text, action)
        return
    found = await asyncio.to_thread(processor.find_action, aid)
    if found is None:
        await query.edit_message_text("This action is already done or skipped. Try /nudge")
        return
    number, action = found
    if what == "note":                       # keep the nudge as it is; show the note below it
        await query.message.reply_text(processor.note_summary_text(action["path"])[:4000])
        return
    if what == "prompt":
        await send_action_prompt(query.message, action)
        return
    await asyncio.to_thread(processor.complete_actions, [number], "x" if what == "done" else "-")
    await asyncio.to_thread(processor.remove_reminder, aid)   # no reminder needed for a finished action
    left = len(await asyncio.to_thread(processor.open_actions))
    verb = "✅ Done" if what == "done" else "⏭ Skipped"
    await query.edit_message_text(f"{verb}: {action['action']}\n\n{left} open items left. "
                                  "Want another? /nudge",
                                  reply_markup=undo_button(context, [action]) if what == "done" else None)
    if what == "done":
        await ask_learning(query.message, context, action)


# ---- one habit at a time: a 7-day check ----------------------------------------

HABIT_TIME = os.getenv("HABIT_TIME", "20:00").strip().lower()   # evening check; "off" to disable


def habit_picker() -> tuple[str, InlineKeyboardMarkup | None]:
    """Buttons for the open 🧠 habit actions: tap ONE to work on for 7 days."""
    choices = processor.habit_choices()
    if not choices:
        return "No open 🧠 habit actions to pick from. Habits come from motivation reels.", None
    rows = [[InlineKeyboardButton(a["action"][:60], callback_data=f"habit:pick:{processor.action_id(a)}")]
            for a in choices]
    when = f"Each evening at {HABIT_TIME}" if clock(HABIT_TIME, "HABIT_TIME") else "With /habit"
    return (f"🧠 Pick ONE habit for the next {processor.HABIT_DAYS} days. "
            f"{when} I ask if you did it.", InlineKeyboardMarkup(rows))


def habit_status(habit: dict) -> tuple[str, InlineKeyboardMarkup]:
    """Day N of 7 with Yes / Not today; after 7 days: habit now, one more week, or drop."""
    did, text = sum(habit["log"].values()), habit["action"]["action"]
    if habit["day"] > processor.HABIT_DAYS:
        return (f"🏁 {processor.HABIT_DAYS} days of: {text}\nYou did it {did} of "
                f"{processor.HABIT_DAYS} days. What now?",
                InlineKeyboardMarkup([[InlineKeyboardButton("✅ It's a habit now", callback_data="habit:done")],
                                      [InlineKeyboardButton("🔁 One more week", callback_data="habit:again")],
                                      [InlineKeyboardButton("🗑 Drop it", callback_data="habit:drop")]]))
    rows = []
    if datetime.date.today().isoformat() not in habit["log"]:
        rows.append([InlineKeyboardButton("✅ Did it today", callback_data="habit:yes"),
                     InlineKeyboardButton("❌ Not today", callback_data="habit:no")])
    rows.append([InlineKeyboardButton("🔁 Change habit", callback_data="habit:change")])
    return (f"🧠 Your habit, day {habit['day']}/{processor.HABIT_DAYS}: {text}\n"
            f"Done {did} of {len(habit['log'])} days so far.", InlineKeyboardMarkup(rows))


async def habit_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/habit = your one habit this week (or pick one)."""
    if not is_allowed(update):
        return
    if not processor.notes_ready():
        await update.message.reply_text(processor.notes_missing_text())
        return
    habit = await asyncio.to_thread(processor.active_habit)
    text, keyboard = await asyncio.to_thread(habit_status, habit) if habit else \
        await asyncio.to_thread(habit_picker)
    await update.message.reply_text(text, reply_markup=keyboard)


async def habit_check(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Each evening: did you do your habit today? Nothing when no habit is picked."""
    if not processor.notes_ready():
        return
    habit = await asyncio.to_thread(processor.active_habit)
    if habit is None or datetime.date.today().isoformat() in habit["log"]:
        return
    text, keyboard = habit_status(habit)
    await context.bot.send_message(context.job.chat_id, text, reply_markup=keyboard)


async def habit_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    parts = query.data.split(":")                           # habit:<what>[:<action id>]
    what, aid = parts[1], parts[2] if len(parts) > 2 else ""
    if what in ("pick", "change"):
        if what == "pick":
            await asyncio.to_thread(processor.start_habit, aid)
            habit = await asyncio.to_thread(processor.active_habit)
            text, keyboard = (habit_status(habit) if habit
                              else ("That action is already done or skipped. /habit", None))
        else:
            text, keyboard = await asyncio.to_thread(habit_picker)
        with contextlib.suppress(BadRequest):
            await query.edit_message_text(text, reply_markup=keyboard)
        return
    habit = await asyncio.to_thread(processor.active_habit)
    if habit is None:
        await query.edit_message_text("No habit picked right now. Send /habit to pick one.")
        return
    name = habit["action"]["action"]
    if what in ("yes", "no"):
        await asyncio.to_thread(processor.log_habit, what == "yes")
        habit = await asyncio.to_thread(processor.active_habit)
        word = "💪 Done" if what == "yes" else "👌 Not today. Tomorrow is a new try"
        await query.edit_message_text(f"{word}: {name}\nDay {habit['day']}/{processor.HABIT_DAYS}, "
                                      f"done {sum(habit['log'].values())} of {len(habit['log'])} days.")
        if habit["day"] >= processor.HABIT_DAYS:            # last day answered: what now?
            text, keyboard = habit_status(dict(habit, day=processor.HABIT_DAYS + 1))
            await query.message.reply_text(text, reply_markup=keyboard)
        return
    if what == "again":
        await asyncio.to_thread(processor.start_habit, habit["id"])
        await query.edit_message_text(f"🔁 One more week of: {name}")
        return
    if what == "done":
        await asyncio.to_thread(processor.complete_actions, [habit["number"]], "x")
        reply = f"🎉 {name} is a habit now. Ticked as done."
    else:                                                   # drop
        await asyncio.to_thread(processor.skip_with_undo, [habit["id"]], True)
        reply = f"🗑 Dropped: {name}\nWrong? Send /undo to put it back."
    await asyncio.to_thread(processor.end_habit)
    await query.edit_message_text(reply)
    text, keyboard = await asyncio.to_thread(habit_picker)
    if keyboard:
        await query.message.reply_text("Next one? " + text, reply_markup=keyboard)


# ---- reminders --------------------------------------------------------------


def when_text(when: datetime.datetime) -> str:
    """'Fri 20 Nov, 9:00 am'"""
    ampm = "am" if when.hour < 12 else "pm"
    return f"{when:%a} {when.day} {when:%b}, {when.hour % 12 or 12}:{when:%M} {ampm}"


def schedule_reminder(job_queue, reminder: dict, chat_id: int) -> None:
    when = datetime.datetime.fromisoformat(reminder["when"])
    now = datetime.datetime.now(TIMEZONE)
    # Missed while the PC was off? Send it shortly after start-up instead.
    run_at = when if when > now else now + datetime.timedelta(seconds=15)
    job_queue.run_once(send_reminder, when=run_at, chat_id=chat_id,
                       data=reminder["action_id"], name=f"remind:{reminder['action_id']}")


async def send_reminder(context: ContextTypes.DEFAULT_TYPE) -> None:
    aid = context.job.data
    reminder = next((r for r in processor.load_reminders() if r["action_id"] == aid), None)
    if reminder is None:
        return                                  # cancelled with /unremind
    await asyncio.to_thread(processor.remove_reminder, aid)
    found = await asyncio.to_thread(processor.find_action, aid)
    if found is None:
        if processor.action_finished(reminder["text"]):
            return                              # already done or skipped
        print(f"reminder for a to-do I can't find: id {aid}", flush=True)
        await context.bot.send_message(
            context.job.chat_id,
            f"⏰ Reminder for a to-do I can't find:\n\n{reminder['text']}\n\n"
            "Its note may be renamed or deleted. Send /todo to see your list.")
        return
    _, action = found
    buttons = InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Done", callback_data=f"nudge:done:{aid}"),
        InlineKeyboardButton("⏭ Skip", callback_data=f"nudge:skip:{aid}"),
        InlineKeyboardButton("⏰ Tomorrow", callback_data=f"rem:tomorrow:{aid}"),
    ]])
    await context.bot.send_message(
        context.job.chat_id,
        f"⏰ Reminder!\n\n{action['action']}\n\n📌 From: {action['title']}",
        reply_markup=buttons)


def reminders_list() -> list[dict]:
    """Saved reminders whose action is still open, soonest first."""
    return [r for r in processor.load_reminders() if processor.find_action(r["action_id"])]


async def reminders(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/reminders lists upcoming reminders."""
    if not is_allowed(update):
        return
    items = await asyncio.to_thread(reminders_list)
    if not items:
        await update.message.reply_text("🔔 No reminders set. Add one: /due 3 friday")
        return
    lines = ["🔔 Upcoming reminders:", ""]
    for n, r in enumerate(items, start=1):
        when = datetime.datetime.fromisoformat(r["when"])
        lines.append(f"{n}. {when_text(when)} — {r['text']}")
    lines += ["", "Cancel one with /unremind 1"]
    await update.message.reply_text("\n".join(lines)[:4000])


async def unremind(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/unremind 1 cancels reminder 1 from /reminders."""
    if not is_allowed(update):
        return
    items = await asyncio.to_thread(reminders_list)
    nums = re.findall(r"\d+", " ".join(context.args or []))
    if not nums or not 1 <= int(nums[0]) <= len(items):
        await update.message.reply_text("Usage: /unremind 1  (numbers come from /reminders)")
        return
    r = items[int(nums[0]) - 1]
    await asyncio.to_thread(processor.remove_reminder, r["action_id"])
    for job in context.job_queue.get_jobs_by_name(f"remind:{r['action_id']}"):
        job.schedule_removal()
    await update.message.reply_text(f"🔕 Reminder cancelled: {r['text']}")


async def reminder_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """⏰ Tomorrow button: remind again tomorrow at 9:00 am."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    aid = query.data.split(":", 2)[2]
    found = await asyncio.to_thread(processor.find_action, aid)
    if found is None:
        await query.edit_message_text("This action is already done or skipped.")
        return
    _, action = found
    when = processor.parse_when("tomorrow", datetime.datetime.now(TIMEZONE))
    reminder = await asyncio.to_thread(processor.add_reminder, action, when)
    schedule_reminder(context.job_queue, reminder, query.message.chat_id)
    await query.edit_message_text(f"⏰ OK, I'll remind you again on {when_text(when)}:\n"
                                  f"{action['action']}")


# ---- resurface old notes --------------------------------------------------------

RESURFACE = os.getenv("RESURFACE", "on").strip().lower()   # "off" to disable


def resurface_message(shift: int = 0) -> tuple[str, InlineKeyboardMarkup | None, Path | None]:
    item = processor.pick_resurface(shift=shift)
    if item is None:
        return ("🧠 No notes older than a week yet. I'll start resurfacing them soon!",
                None, None)
    icon = {"quote": "💬", "point": "💡", "lesson": "💡", "summary": "📝"}[item["kind"]]
    weeks = item["age_days"] // 7
    ago = f"{weeks} week{'s' * (weeks != 1)} ago" if weeks else f"{item['age_days']} days ago"
    text = (f"🧠 Remember this?\n\n{icon} {item['text']}\n\n"
            f"📌 From: {item['title']} (saved {ago})\nOpen the full note: /note 1")
    keyboard = InlineKeyboardMarkup([[InlineKeyboardButton(
        "🔁 Another one", callback_data=f"resurf:{shift + 1}")]])
    return text, keyboard, item["path"]


def remember_for_note_command(application, chat_id: int, path: Path | None) -> None:
    """So that '/note 1' opens the resurfaced note."""
    if path is not None:
        application.user_data[chat_id]["last_results"] = [str(path)]


async def weekly_resurface(context: ContextTypes.DEFAULT_TYPE) -> None:
    text, keyboard, path = resurface_message()
    if path is None:
        return                                  # nothing old enough yet: stay quiet
    remember_for_note_command(context.application, context.job.chat_id, path)
    await context.bot.send_message(context.job.chat_id, text, reply_markup=keyboard)


async def resurface_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    text, keyboard, path = resurface_message(int(query.data.split(":")[1]))
    if path is not None:
        context.user_data["last_results"] = [str(path)]
    await query.edit_message_text(text, reply_markup=keyboard)


def stats_text() -> str:
    s = processor.weekly_stats()
    lines = [f"📊 Last 7 days ({s['start']:%d %b} – {s['end']:%d %b})", "",
             f"🎬 Reels saved: {s['saved']}"]
    if s["categories"]:
        lines.append("    " + ", ".join(f"{n} {c}" for c, n in
                                        sorted(s["categories"].items(), key=lambda kv: -kv[1])))
    lines += [f"✅ Actions done: {s['done']}", f"⏭ Actions skipped: {s['skipped']}",
              f"📋 Still open: {s['open']}"]
    if s["top_tags"]:
        lines.append("🏷 Top topics: " + "  ".join(f"#{t} ({n})" for t, n in s["top_tags"]))
    if s["done"] == 0 and s["open"]:
        lines += ["", "💪 Nothing ticked off this week. Pick one item and do it today!"]
    elif s["done"] >= 5:
        lines += ["", "🎉 Great week, keep it going!"]
    return "\n".join(lines)


def month_text(previous: bool = False) -> str:
    start, end = processor.month_range(previous=previous)
    s = processor.stats_between(start, end)
    title = f"{start:%B %Y}" + ("" if previous else " so far")
    lines = [f"🗓 Your learning in {title}", ""]
    if s["saved"] == 0 and s["done"] == 0:
        return "\n".join(lines + ["No reels saved or actions done yet this month.",
                                   "Send me a reel to get started! 🎬"])
    if s["top_tags"]:
        lines += ["📚 You learned about:"]
        lines += [f"   • #{t} ({n} reel{'s' * (n != 1)})" for t, n in s["top_tags"]]
        lines.append("")
    cats = ", ".join(f"{n} {c}" for c, n in sorted(s["categories"].items(), key=lambda kv: -kv[1]))
    lines.append(f"🎬 Reels saved: {s['saved']}" + (f" ({cats})" if cats else ""))
    lines.append(f"✅ Actions done: {s['done']}   ⏭ Skipped: {s['skipped']}")
    finished = list(s["done_items"])
    for action, _ in s["learned"][:5]:        # shown under "What you learned": not twice
        if action in finished:
            finished.remove(action)
    if finished:
        lines += ["", "🏆 What you finished:"] + [f"   • {d}" for d in finished[:5]]
        if len(finished) > 5:
            lines.append(f"   ...and {len(finished) - 5} more")
    if s["learned"]:
        lines += ["", "💡 What you learned:"] + [f"   • {a}\n     💡 {t}" for a, t in s["learned"][:5]]
        if len(s["learned"]) > 5:
            lines.append(f"   ...and {len(s['learned']) - 5} more")
    lines += ["", f"📋 Still open: {s['open']}"]
    if s["done"] >= 10:
        lines.append("🎉 Amazing month, you're really acting on what you learn!")
    elif s["saved"] > 0 and s["done"] == 0:
        lines.append("💪 Lots saved, nothing done yet. Try /nudge for one easy action.")
    return "\n".join(lines)[:4000]


async def month(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/month = this month so far, /month last = the whole previous month."""
    if is_allowed(update):
        previous = bool(context.args) and context.args[0].lower() in ("last", "previous")
        await update.message.reply_text(month_text(previous))


async def monthly_summary(context: ContextTypes.DEFAULT_TYPE) -> None:
    await context.bot.send_message(context.job.chat_id, month_text(previous=True))


async def stats(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """The last 7 days: the chat's "how did I do?" (the /stats command is gone)."""
    if is_allowed(update):
        await update.message.reply_text(await asyncio.to_thread(stats_text))


CLEANUP_HINT_OVER = 30          # the Sunday review suggests /cleanup above this many open actions


# ---- /cleanup: fewer open actions ---------------------------------------------------

def cleanup_text(plan: dict) -> str:
    skip = len(plan["ids"])
    return ("🧹 Clean-up\n\n"
            f"You have {plan['open']} open actions from {plan['notes']} notes.\n"
            f"• {plan['junk']} are \"comment X / DM me\" offers. They are not real actions.\n"
            f"• {plan['extras']} are extra actions from notes that have more than one. "
            "I keep the best one per note, and anything with a due date.\n"
            + (f"• {plan['dups']} are the same idea twice (a habit and an action). "
               "I keep one of them.\n" if plan.get("dups") else "")
            + "\n"
            f"I would skip {skip} and keep {plan['left']}. "
            "Skipped actions stay in the notes, marked ❌.")


async def cleanup(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/cleanup = skip junk and extra actions, after you confirm."""
    if not is_allowed(update):
        return
    if not processor.notes_ready():
        await update.message.reply_text(processor.notes_missing_text())
        return
    plan = processor.cleanup_plan()
    if not plan["ids"]:
        await update.message.reply_text(
            f"🎉 Nothing to clean up. You have {plan['open']} open actions.")
        return
    buttons = InlineKeyboardMarkup([[
        InlineKeyboardButton(f"🧹 Yes, skip {len(plan['ids'])}", callback_data="cleanup:yes"),
        InlineKeyboardButton("Cancel", callback_data="cleanup:no")]])
    context.user_data["cleanup_ids"] = plan["ids"]     # "Yes" skips only what was shown
    await update.message.reply_text(cleanup_text(plan), reply_markup=buttons)


async def cleanup_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    if query.data == "cleanup:yes":
        # only the to-dos this list showed, and only those still open (skip ignores the rest)
        shown = context.user_data.pop("cleanup_ids", None) or []
        skipped = await asyncio.to_thread(processor.skip_with_undo, shown) if shown else []
        left = len(await asyncio.to_thread(processor.open_actions))
        reply = (f"🧹 Skipped {len(skipped)}. {left} open actions left. "
                 "Send /todo to see them.\nWrong? Send /undo to put them back."
                 ) if skipped else ("Nothing left to clean up." if shown
                                    else "This list is old. Send /cleanup again.")
    else:
        reply = "OK, nothing changed."
    try:
        await query.edit_message_reply_markup(reply_markup=None)
    except BadRequest as err:                   # buttons already gone
        log_bad_request(err)
    await query.message.reply_text(reply)


async def undo_cleanup_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/undo = put back what the last /cleanup skipped."""
    if not is_allowed(update):
        return
    if not processor.notes_ready():
        await update.message.reply_text(processor.notes_missing_text())
        return
    count = processor.can_undo_cleanup()
    if not count:
        await update.message.reply_text("Nothing to undo. I only remember the last /cleanup.")
        return
    back = await asyncio.to_thread(processor.undo_cleanup)
    await update.message.reply_text(
        f"↩️ Put back {back} of {count} actions. Send /todo to see them."
        + ("" if back == count else "\n(The others were already ticked or changed.)"))


def cleanup_hint() -> str:
    """One line for the weekly review when the list is long ('' otherwise)."""
    if not processor.notes_ready():
        return ""
    plan = processor.cleanup_plan()
    if plan["open"] > CLEANUP_HINT_OVER and plan["ids"]:
        return (f"\n\n🧹 {plan['open']} open actions is a lot. "
                f"Send /cleanup to skip {len(plan['ids'])} of them.")
    return ""


def done_week_text() -> str:
    """What you finished in the last 7 days (the same ✅ lines DONE.md lists)."""
    done = processor.weekly_stats()["done_items"]
    if not done:
        return ""
    more = [f"...and {len(done) - 5} more (see DONE.md)"] if len(done) > 5 else []
    return "\n".join(["", "", "🏆 Done this week:", *[f"• {d}" for d in done[:5]], *more])


async def weekly_digest(context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = context.job.chat_id
    await asyncio.to_thread(processor.reset_picks)          # Sunday: a new week, new picks
    await send_weekly_review(context.bot, chat_id, context.application.user_data[chat_id])


DAY_NAMES = ("Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday")
PICK_TIMES = ("07:00", "08:00", "10:00", "12:00", "14:00", "17:00", "19:00", "21:00")


def pick_time_rule() -> dict:
    when = processor.pick_time()
    return {"every": "week", "weekday": when["weekday"], "at": clock(when["at"], "pick time") or (10, 0)}


def week_picker() -> tuple[str, InlineKeyboardMarkup | None]:
    """'Pick 3 for this week': one button per top action, ✅ on the ones you picked."""
    if not processor.notes_ready():
        return processor.notes_missing_text(), None
    choices = processor.pick_choices()
    if not choices:
        return "🎉 No open actions to pick from.", None
    picks = set(processor.week_picks())
    rows = [[InlineKeyboardButton(
        f"{'✅' if processor.action_id(a) in picks else '☐'} {a['action'][:50]}",
        callback_data=f"week:{processor.action_id(a)}")] for a in choices]
    chosen = sum(processor.action_id(a) in picks for a in choices)
    when = processor.pick_time()
    day = DAY_NAMES[when["weekday"]]
    rows.append([InlineKeyboardButton(f"📅 {day[:3]} ▸", callback_data="picktime:day"),
                 InlineKeyboardButton(f"🕙 {when['at']} ▸", callback_data="picktime:time")])
    return (f"⭐ Pick {processor.PICKS_MAX} for this week ({chosen}/{processor.PICKS_MAX} picked).\n"
            "Tap to pick, tap again to remove. The daily nudge uses only your picks.\n"
            f"⏰ Time for your picks: {day} at {when['at']}. I send them to you then. "
            "Tap 📅 or 🕙 to change it.",
            InlineKeyboardMarkup(rows))


async def pick_time_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """📅 / 🕙 under the picks: move to the next day or time. The new time counts from now:
    a time already passed this week is not sent late."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    when = processor.pick_time()
    if query.data == "picktime:day":
        when["weekday"] = (when["weekday"] + 1) % 7
    else:
        at = when["at"]
        when["at"] = PICK_TIMES[(PICK_TIMES.index(at) + 1) % len(PICK_TIMES)] if at in PICK_TIMES else PICK_TIMES[0]
    await asyncio.to_thread(processor.set_pick_time, when["weekday"], when["at"])
    sent = processor.load_sent_jobs()
    slot = processor.last_slot(pick_time_rule(), datetime.datetime.now(TIMEZONE))
    if slot:
        sent["picks"] = slot.isoformat()
        processor.save_sent_jobs(sent)
    text, keyboard = await asyncio.to_thread(week_picker)
    with contextlib.suppress(BadRequest):
        await query.edit_message_text(text, reply_markup=keyboard)


async def picks_reminder(context: ContextTypes.DEFAULT_TYPE) -> None:
    """At the time you chose: your open picks, each with a Done button."""
    if not processor.notes_ready():
        return
    picks = await asyncio.to_thread(processor.picked_actions)
    if not picks:
        await context.bot.send_message(context.job.chat_id,
                                       "⏰ Time for your picks, but none are open. Pick 3: /week")
        return
    lines = ["⏰ Time for your picks this week:"] + [
        f"{n}. {processor.kind_icon(a['kind'])}{a['action']}" for n, a in enumerate(picks, start=1)]
    rows = [[InlineKeyboardButton(f"✅ {n} done", callback_data=f"nudge:done:{processor.action_id(a)}")]
            for n, a in enumerate(picks, start=1)]
    await context.bot.send_message(context.job.chat_id, "\n".join(lines),
                                   reply_markup=InlineKeyboardMarkup(rows))


async def week(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/week = pick (or change) your 3 actions for this week."""
    if is_allowed(update):
        text, keyboard = await asyncio.to_thread(week_picker)
        await update.message.reply_text(text, reply_markup=keyboard)


async def week_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """A tap on a pick button: tick it, or untick it."""
    query = update.callback_query
    if not is_allowed(update):
        await query.answer()
        return
    aid = query.data.split(":", 1)[1]
    if await asyncio.to_thread(processor.find_action, aid) is None:
        await query.answer("This action is already done or skipped.")
    elif await asyncio.to_thread(processor.toggle_pick, aid) is None:
        await query.answer(f"You already have {processor.PICKS_MAX}. Tap one to remove it first.",
                           show_alert=True)
        return
    else:
        await query.answer()
    text, keyboard = await asyncio.to_thread(week_picker)
    with contextlib.suppress(Exception):           # nothing changed: Telegram refuses the edit
        await query.edit_message_text(text, reply_markup=keyboard)


async def weekly(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/weekly sends the Sunday review now. The Sunday schedule is not changed."""
    if is_allowed(update):
        await send_weekly_review(context.bot, update.effective_chat.id, context.user_data)


async def send_weekly_review(bot, chat_id: int, user_data: dict) -> None:
    old = []
    if processor.notes_ready():       # the review shows /todo numbers: remember them
        await asyncio.to_thread(remember_todo, user_data)
        old = await asyncio.to_thread(processor.old_actions, 5)
    old_lines, rows = old_actions_part(old)
    buttons = InlineKeyboardMarkup(rows) if rows else None
    health_part = await asyncio.to_thread(health_line)
    roundup = await asyncio.to_thread(processor.news_roundup) if processor.notes_ready() else ""
    review = ("📅 Weekly review\n\n" + stats_text() + done_week_text() + due_text() + roundup
              + "\n".join(["", *old_lines]) + cleanup_hint() + health_part)
    processor.write_folder_file("WEEKLY.md", "# Weekly review\n\n" + review.split("\n\n", 1)[-1])
    await bot.send_message(chat_id=chat_id, text=review[:4000], reply_markup=buttons)
    text, keyboard = await asyncio.to_thread(week_picker)
    if keyboard:
        await bot.send_message(chat_id=chat_id, text=text, reply_markup=keyboard)


# ---- scheduled messages, with catch-up ------------------------------------------
# The PC is not always on (or awake) at 8:00. So every scheduled message goes through
# run_due_jobs: it checks what should have been sent by now and sends what is missing.
# It runs at the exact times, shortly after the bot starts, and every few minutes.

CATCH_UP_EVERY = 300          # seconds between checks
_jobs_lock = asyncio.Lock()


def clock(text: str, name: str) -> tuple[int, int] | None:
    """'08:00' → (8, 0). 'off' or a wrong value → None."""
    if text == "off":
        return None
    try:
        hour, minute = (int(x) for x in text.split(":"))
        datetime.time(hour, minute)
        return hour, minute
    except ValueError:
        print(f"{name}={text!r} isn't HH:MM, so it is turned off")
        return None


def job_rules() -> dict:
    """When each scheduled message goes out (weekday: Monday = 0 ... Sunday = 6)."""
    rules = {}
    if clock(NUDGE_TIME, "NUDGE_TIME"):
        rules["nudge"] = {"every": "day", "at": clock(NUDGE_TIME, "NUDGE_TIME")}
    rules["weekly"] = {"every": "week", "weekday": 6, "at": (9, 0)}          # Sunday 9:00 am
    if clock(HABIT_TIME, "HABIT_TIME"):
        rules["habit"] = {"every": "day", "at": clock(HABIT_TIME, "HABIT_TIME")}
    rules["picks"] = pick_time_rule()                                        # you choose it in /week
    if RESURFACE != "off":
        rules["resurface"] = {"every": "week", "weekday": 2, "at": (19, 0)}  # Wednesday 7:00 pm
    rules["monthly"] = {"every": "month", "day": 1, "at": (9, 30)}           # 1st, 9:30 am
    if clock(YTDLP_UPDATE_TIME, "YTDLP_UPDATE_TIME"):                         # last: it is slow
        rules["ytdlp"] = {"every": "day", "at": clock(YTDLP_UPDATE_TIME, "YTDLP_UPDATE_TIME")}
    return rules


JOB_SENDERS = {"nudge": daily_nudge, "weekly": weekly_digest, "resurface": weekly_resurface,
               "monthly": monthly_summary, "ytdlp": daily_ytdlp_update, "habit": habit_check,
               "picks": picks_reminder}


async def adopt_outside_notes(context: ContextTypes.DEFAULT_TYPE) -> None:
    """At start and every 5 minutes: notes added to the folder outside the bot (e.g. by Muse)
    get the bot's format and go into /notes, /search and INDEX.md. A renamed note's to-dos
    get new ids, so the saved /todo and /cleanup lists and the reminder jobs follow them."""
    _, moved = await asyncio.to_thread(processor.adopt_outside_notes)
    await asyncio.to_thread(processor.load_link_index)   # duplicate check ready (rebuilt only if stale)
    if not moved:
        return
    app = context.application
    for user_data in app.user_data.values():
        for key in ("todo_map", "cleanup_ids"):
            if user_data.get(key):
                user_data[key] = [moved.get(i, i) for i in user_data[key]]
        if user_data.get("todo_map"):
            await asyncio.to_thread(processor.set_state, "todo_map", user_data["todo_map"])
    reminders = {r["action_id"]: r for r in processor.load_reminders()}
    for old, new in moved.items():
        for job in app.job_queue.get_jobs_by_name(f"remind:{old}"):
            job.schedule_removal()
            if new in reminders:
                schedule_reminder(app.job_queue, reminders[new], job.chat_id)


async def run_due_jobs(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Send every scheduled message that is due and not sent yet (see above)."""
    async with _jobs_lock:                       # two checks at once must not send twice
        await adopt_outside_notes(context)     # notes added by Muse since the last check
        moved = await asyncio.to_thread(processor.sync_pending)   # Drive is back? move the notes
        if moved:
            try:
                await context.bot.send_message(
                    context.job.chat_id,
                    f"📁 Your notes folder is back. Moved {moved} note{'s' * (moved != 1)} "
                    "from this PC to it.")
            except (NetworkError, TimedOut):
                pass                             # the notes are moved; only the message is lost
        sent = processor.load_sent_jobs()
        before = dict(sent)
        due = processor.due_jobs(datetime.datetime.now(TIMEZONE), sent, job_rules())
        if sent != before:
            processor.save_sent_jobs(sent)       # first run: remember, send nothing
        if not processor.notes_ready():          # Google Drive not started yet: try again later
            due = [(kind, slot) for kind, slot in due if kind == "ytdlp"]
        for kind, slot in due:
            old = sent.get(kind)
            sent[kind] = slot                    # marked first: a bug must not resend it every 5 minutes
            processor.save_sent_jobs(sent)
            try:
                await JOB_SENDERS[kind](context)
            except (NetworkError, TimedOut):
                sent[kind] = old                 # no internet yet: the next check sends it
                processor.save_sent_jobs(sent)
                return
            except Exception as err:
                print(f"scheduled {kind} failed: {err!r}")
                traceback.print_exception(err)


def review_card(item: dict, i: int, total: int) -> tuple[str, InlineKeyboardMarkup]:
    """One old note for /review: what it is and its open actions, with Keep / Drop / Stop."""
    lines = [f"🗂 Review {i + 1}/{total}: {item['title']}"]
    if item["date"]:
        days = (datetime.date.today() - datetime.date.fromisoformat(item["date"])).days
        lines.append(f"📅 Saved {item['date']} ({days} days ago)")
    if item["summary"]:
        lines += ["", item["summary"]]
    lines += ["", "Open actions:", *[f"• {a['action']}"
                                     for a in item["actions"]],
              "", "Keep them on your to-do list, or drop them?"]
    n = len(item["actions"])
    return "\n".join(lines), InlineKeyboardMarkup([[
        InlineKeyboardButton("✅ Keep", callback_data=f"review:keep:{i}"),
        InlineKeyboardButton(f"🗑 Drop {n}" if n > 1 else "🗑 Drop", callback_data=f"review:drop:{i}"),
        InlineKeyboardButton("⏹ Stop", callback_data="review:stop:0")]])


async def send_review(send, names: list[str], i: int) -> None:
    """Show note i of this round; skip notes whose actions were done meanwhile."""
    while i < len(names):
        item = await asyncio.to_thread(processor.review_item, names[i])
        if item:
            text, keyboard = review_card(item, i, len(names))
            await send(text, reply_markup=keyboard)
            return
        i += 1
    await send(f"🏁 Round done. Send /review for {processor.REVIEW_ROUND} more old notes.")


async def review(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/review = old notes with open actions, one at a time, oldest first: Keep or Drop."""
    if not is_allowed(update):
        return
    if not processor.notes_ready():
        await update.message.reply_text(processor.notes_missing_text())
        return
    names = await asyncio.to_thread(processor.review_queue)
    if not names:
        await update.message.reply_text("🎉 Nothing to review: no old notes with open actions "
                                        f"(a kept note comes back after {processor.REVIEW_AGAIN_DAYS} days).")
        return
    context.user_data["review"] = names
    await send_review(update.message.reply_text, names, 0)


async def review_button_pressed(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Keep = the note stays and is not shown again for a while. Drop = skip its open actions
    (/undo puts them back). Then the next note of the round."""
    query = update.callback_query
    await query.answer()
    if not is_allowed(update):
        return
    _, what, i = query.data.split(":")
    i, names = int(i), context.user_data.get("review", [])
    if what == "stop":
        with contextlib.suppress(BadRequest):
            await query.edit_message_reply_markup(None)
        await query.message.reply_text("⏹ Review stopped. Send /review to go on.")
        return
    if i >= len(names):
        with contextlib.suppress(BadRequest):
            await query.edit_message_reply_markup(None)
        await query.message.reply_text("This review is old. Send /review again.")
        return
    item = await asyncio.to_thread(processor.review_item, names[i])
    if item is None:
        reply = "Its actions are already done or skipped."
    elif what == "drop":
        await asyncio.to_thread(processor.skip_with_undo,
                                [processor.action_id(a) for a in item["actions"]], True)
        reply = (f"🗑 Dropped {len(item['actions'])} action(s) from: {item['title']}\n"
                 "Wrong? Send /undo to put them back.")
    else:
        reply = f"✅ Kept: {item['title']}"
    await asyncio.to_thread(processor.mark_reviewed, names[i])
    with contextlib.suppress(BadRequest):           # the buttons go away
        await query.edit_message_reply_markup(None)
    await query.message.reply_text(reply)
    await send_review(query.message.reply_text, names, i + 1)


def usage_name(text: str) -> str:
    """'/todo high' -> 'todo', '/weekly.' -> 'weekly', a reel link -> '(link)',
    anything else typed -> '(chat)'."""
    command = re.match(r"\s*/(\w+)", text or "")
    if command:
        return command.group(1).lower()
    return "(link)" if re.search(LINK_PATTERN, text or "") else "(chat)"


def command_names(app) -> set[str]:
    """Every real command the bot has (typos and made-up commands are not in it)."""
    return {c for group in app.handlers.values() for h in group
            if isinstance(h, CommandHandler) for c in h.commands}


async def count_use(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Count what you use, so unused commands can be removed by fact. Only the NAME of
    a real command is counted; the text of your messages is never saved."""
    try:
        if is_allowed(update) and update.message and update.message.text:
            name = usage_name(update.message.text)
            if name.startswith("(") or name in command_names(context.application):
                await asyncio.to_thread(processor.count_usage, name)
    except Exception as err:                       # counting must never break a command
        print(f"usage count failed: {err!r}")


OLD_NAMES = {"remember", "remind", "undocleanup"}     # old names: still work, never shown


REPEAT_SECONDS = 60
_last_command: dict = {}        # chat id -> (command and its words, time.monotonic())


async def skip_repeat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """The same command again within a minute ('/weekly' then '/weekly.') runs only once.
    A different command, or other words after it ('/done 2', '/done 3'), always runs."""
    text = update.message.text or ""
    words = re.sub(r"^\s*/\w+(@\w+)?", "", text).strip(" .!?,").lower()
    key = (usage_name(text), words)
    now = time.monotonic()
    last = _last_command.get(update.effective_chat.id)
    _last_command[update.effective_chat.id] = (key, now)
    if last and last[0] == key and now - last[1] < REPEAT_SECONDS:
        print(f"skipped a repeated /{key[0]} (sent again within {REPEAT_SECONDS} s)", flush=True)
        if is_allowed(update):                              # say so, so it is not silent
            with contextlib.suppress(NetworkError, TimedOut):
                await update.message.reply_text("Already sent above ☝️")
        raise ApplicationHandlerStop


async def usage(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """/usage = how often you used each command."""
    if is_allowed(update):
        await update.message.reply_text(processor.usage_text(command_names(context.application) - OLD_NAMES))


async def ignore_edited(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Editing an old message in Telegram must not run its command again."""
    raise ApplicationHandlerStop


def log_bad_request(err: BadRequest) -> None:
    """'Message is not modified' is normal; any other bad request (too long, bad keyboard) is logged."""
    if "not modified" not in str(err).lower():
        print(f"Telegram refused an edit: {err}")


async def on_error(update: object, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Short one-line log for Telegram hiccups (Bad Gateway, timeouts);
    full details only for real bugs. The bot keeps running either way."""
    err = context.error
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(err, (NetworkError, TimedOut)):
        print(f"[{stamp}] Telegram network hiccup ({err}), retrying automatically")
    else:
        print(f"[{stamp}] Error: {err!r}")
        traceback.print_exception(err)


# chat intents that are just a command with no words
CHAT_COMMANDS = {"todo": todo, "stats": stats, "dupes": dupes, "tools": tools}


def build_app() -> Application:
    """Create the bot with all its commands and scheduled jobs (doesn't start it)."""
    # Telegram's default 5-second limit is too short for photos/videos on a slow
    # connection ("Timed out"), so give downloads and uploads more time.
    app = (Application.builder().token(TOKEN)
           .connect_timeout(20).read_timeout(60).write_timeout(60)
           .media_write_timeout(120).pool_timeout(20)
           .concurrent_updates(True)   # light commands answer while a video is processing
           .build())
    app.add_error_handler(on_error)
    app.add_handler(TypeHandler(Update, setup_lock), group=-3)
    app.add_handler(MessageHandler(filters.UpdateType.EDITED_MESSAGE, ignore_edited), group=-1)
    app.add_handler(MessageHandler(filters.COMMAND, skip_repeat), group=-1)   # after ignore_edited
    app.add_handler(MessageHandler(filters.TEXT & ~filters.UpdateType.EDITED_MESSAGE, count_use),
                    group=-2)                   # runs first; never stops the real handler
    app.add_handler(CommandHandler(["start", "help"], start))
    app.add_handler(CommandHandler("weekly", weekly))
    app.add_handler(CommandHandler("week", week))
    app.add_handler(CallbackQueryHandler(week_button_pressed, pattern=r"^week:"))
    app.add_handler(CallbackQueryHandler(undo_done_pressed, pattern=r"^undone:"))
    app.add_handler(CommandHandler("review", review))
    app.add_handler(CallbackQueryHandler(review_button_pressed, pattern=r"^review:"))
    app.add_handler(CommandHandler("habit", habit_cmd))
    app.add_handler(CallbackQueryHandler(habit_button_pressed, pattern=r"^habit:"))
    app.add_handler(CommandHandler(["quiz", "remember"], quiz))     # /remember: old name
    app.add_handler(CallbackQueryHandler(quiz_button_pressed, pattern=r"^quiz:"))
    app.add_handler(CommandHandler("triage", triage))
    app.add_handler(CallbackQueryHandler(triage_button_pressed, pattern=r"^tri:"))
    app.add_handler(CallbackQueryHandler(pick_time_pressed, pattern=r"^picktime:"))
    app.add_handler(CallbackQueryHandler(lookup_button_pressed, pattern=r"^lookup:"))
    app.add_handler(CommandHandler("todo", todo))
    app.add_handler(CommandHandler("usage", usage))
    app.add_handler(CommandHandler("cleanup", cleanup))
    app.add_handler(CommandHandler("prompt", prompt_cmd))
    app.add_handler(CommandHandler(["undo", "undocleanup"], undo_cleanup_cmd))   # old name
    app.add_handler(CallbackQueryHandler(cleanup_button_pressed, pattern=r"^cleanup:"))
    app.add_handler(CommandHandler("done", done))
    app.add_handler(CommandHandler("skip", skip))
    app.add_handler(CommandHandler("focus", focus))
    app.add_handler(CommandHandler("search", search))
    app.add_handler(CommandHandler("note", note))
    app.add_handler(CommandHandler("add", add))
    app.add_handler(CallbackQueryHandler(idea_button_pressed, pattern=r"^idea:"))
    app.add_handler(CallbackQueryHandler(search_button_pressed, pattern=r"^srch:(more|open:\d+)$"))
    app.add_handler(CommandHandler("delete", delete_cmd))
    app.add_handler(CommandHandler("relink", relink_cmd))
    app.add_handler(CommandHandler("checklinks", checklinks_cmd))
    app.add_handler(CommandHandler("fixname", fixname_cmd))
    app.add_handler(CommandHandler("undelete", undelete_cmd))
    app.add_handler(CallbackQueryHandler(undelete_pressed, pattern=r"^undel:"))
    app.add_handler(CallbackQueryHandler(delete_button_pressed, pattern=r"^del:(yes|no)$"))
    app.add_handler(CallbackQueryHandler(shot_button_pressed, pattern=r"^shot:(save|discard):"))
    app.add_handler(CommandHandler("notes", notes_list))
    app.add_handler(CommandHandler("tag", tag))
    app.add_handler(CallbackQueryHandler(tag_button_pressed, pattern=r"^tag:"))
    app.add_handler(CommandHandler("topic", topic))
    app.add_handler(CallbackQueryHandler(topic_button_pressed, pattern=r"^topic:"))
    app.add_handler(CallbackQueryHandler(topic_more_pressed, pattern=r"^topicmore(:|$)"))
    app.add_handler(CallbackQueryHandler(nudge_button_pressed, pattern=r"^nudge:"))
    app.add_handler(CallbackQueryHandler(list_button_pressed, pattern=r"^(keep|drop|oldskip):"))
    app.add_handler(CallbackQueryHandler(todo_button_pressed, pattern=r"^todo:"))
    app.add_handler(CallbackQueryHandler(done_list_pressed, pattern=r"^donelist:\d+:[01]$"))
    app.add_handler(CommandHandler("nudge", nudge))
    app.add_handler(CommandHandler("tags", tags))
    app.add_handler(CommandHandler("tools", tools))
    app.add_handler(CommandHandler("dupes", dupes))
    app.add_handler(CommandHandler("renametag", renametag))
    app.add_handler(CommandHandler("redo", redo))
    app.add_handler(CommandHandler(["due", "remind"], due))       # /remind: old name
    app.add_handler(CallbackQueryHandler(redo_button_pressed, pattern=r"^redo:"))
    app.add_handler(CallbackQueryHandler(type_button_pressed, pattern=r"^ntype:"))
    app.add_handler(CallbackQueryHandler(save_again_pressed, pattern=r"^again:"))
    app.add_handler(CallbackQueryHandler(chat_action_pressed, pattern=r"^chatact:"))
    app.add_handler(CommandHandler("health", health))
    app.add_handler(CommandHandler("update", update_cmd))
    app.add_handler(CommandHandler("file", send_file))
    app.add_handler(CommandHandler("ask", ask))
    app.add_handler(CommandHandler("reminders", reminders))
    app.add_handler(CommandHandler("unremind", unremind))
    app.add_handler(CallbackQueryHandler(reminder_button_pressed, pattern=r"^rem:"))
    app.add_handler(MessageHandler(filters.VIDEO | filters.Document.VIDEO, handle_video))
    app.add_handler(MessageHandler(filters.PHOTO | filters.Document.IMAGE, handle_photo))
    app.add_handler(MessageHandler(filters.TEXT & (filters.Regex(LINK_PATTERN) | filters.Regex(ARTICLE_PATTERN)),
                                   handle_link))
    # Everything else you type (not a /command) is a chat message about your notes.
    # Added after the link handler, so links still become notes.
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat))
    app.add_handler(CommandHandler("newchat", newchat))
    app.add_handler(CommandHandler("plan", plan))
    app.add_handler(CommandHandler("month", month))
    app.add_handler(CallbackQueryHandler(resurface_button_pressed, pattern=r"^resurf:"))
    app.add_handler(MessageHandler(filters.COMMAND, unknown_command))   # last: no command matched

    app.job_queue.run_once(adopt_outside_notes, when=5)
    app.job_queue.run_once(resume_pending_jobs, when=3)
    if ALLOWED_USER_ID:
        chat_id = int(ALLOWED_USER_ID)
        restore_user_data(app.user_data[chat_id])
        # Daily nudge, Sunday review, Wednesday "remember this?", monthly summary and the
        # yt-dlp update all run through run_due_jobs: at their exact time, 20 seconds after
        # the bot starts, and every 5 minutes. A message missed while the PC was off or
        # asleep is sent as soon as the PC is back.
        for rule in job_rules().values():
            app.job_queue.run_daily(run_due_jobs, chat_id=chat_id,
                                    time=datetime.time(*rule["at"], tzinfo=TIMEZONE))
        app.job_queue.run_repeating(run_due_jobs, interval=CATCH_UP_EVERY, first=20,
                                    chat_id=chat_id)
        # Reminders saved before a restart (or missed while the PC was off)
        for r in processor.load_reminders():
            schedule_reminder(app.job_queue, r, int(ALLOWED_USER_ID))

    return app


async def resume_pending_jobs(context: ContextTypes.DEFAULT_TYPE) -> None:
    """Runs once at startup: finish links the bot was working on when it stopped."""
    try:
        await asyncio.to_thread(processor.unhide_redo_notes)   # first: a stopped /redo's note is found
        resume, give_up = processor.pending_jobs_on_startup()
    except Exception as exc:         # a bad file must never stop the bot
        print(f"pending jobs not resumed: {exc!r}", flush=True)
        return
    for job in give_up:
        try:
            await context.bot.send_message(
                job["chat_id"], f"Could not finish this reel, please send the link again.\n{job['url']}",
                disable_web_page_preview=True)
        except Exception as exc:
            print(f"could not send the give-up message: {exc!r}", flush=True)
    for job in resume:
        # saved just before the stop, or sent again while the bot was off: don't make it twice
        if (processor.normalise_url(job["url"]) in _links_in_line
                or await asyncio.to_thread(processor.find_note_by_source, job["url"])):
            processor.drop_pending_job(job)
            continue
        try:
            status = await context.bot.send_message(
                job["chat_id"], f"Bot restarted. Resuming your reel...\n{job['url']}",
                disable_web_page_preview=True)
        except Exception as exc:     # kept in the file: the next start tries again
            print(f"could not resume a pending job: {exc!r}", flush=True)
            continue
        # a task each, so they wait in the video queue like pasted links (no "Already saved" card)
        context.application.create_task(note_from_link(status, job["url"], job=job))


def utf8_console() -> None:
    """Print as UTF-8. On Windows, output sent to the log file is cp1252, so a reel title with
    an emoji or non-English letters made print() fail with a 'charmap' error."""
    for stream in (sys.stdout, sys.stderr):
        with contextlib.suppress(AttributeError, ValueError):
            stream.reconfigure(encoding="utf-8", errors="replace")


def main() -> None:
    utf8_console()
    app = build_app()
    board.start()                        # the actions board on localhost (tray: Open board)
    print("Bot is running. Press Ctrl+C to stop.")
    app.run_polling()


if __name__ == "__main__":
    main()
