"""Turns a downloaded reel video into a markdown note with action items.

Pipeline (all free, all local):
  video -> faster-whisper (speech to text)
        -> ffmpeg frames + Tesseract OCR (on-screen text, e.g. repo names)
        -> Ollama local LLM (summary + action items as JSON)
        -> markdown file in NOTES_DIR
"""
import difflib
import functools
import hashlib
import ipaddress
import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import threading
import time
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit

import pytesseract
import requests
import threads_link
from faster_whisper import WhisperModel

NOTES_DIR = Path(os.getenv("NOTES_DIR", "notes"))
WHISPER_MODEL = os.getenv("WHISPER_MODEL", "small")
OLLAMA_URL = os.getenv("OLLAMA_URL", "http://localhost:11434")
OLLAMA_MODEL = os.getenv("OLLAMA_MODEL", "qwen3:8b")
# Optional: a GitHub token raises the API limit (10 -> 30 searches/minute).
# Not needed for normal use.
GITHUB_TOKEN = os.getenv("GITHUB_TOKEN", "").strip()
FRAME_EVERY_SECONDS = int(os.getenv("FRAME_EVERY_SECONDS", "2"))

# On Windows, point this at tesseract.exe if it is not on PATH
if os.getenv("TESSERACT_CMD"):
    pytesseract.pytesseract.tesseract_cmd = os.getenv("TESSERACT_CMD")

# auto: the graphics card when there is one, else the CPU. cuda or cpu force one.
WHISPER_DEVICE = os.getenv("WHISPER_DEVICE", "auto").strip().lower()
WHISPER_COMPUTE = os.getenv("WHISPER_COMPUTE", "").strip() or "float16"   # GPU only; the CPU always uses int8

_whisper = None
whisper_on = "cpu"     # where the loaded model runs; shown in the timing line
_gpu_failed = False    # after one GPU failure, stay on the CPU until the bot restarts


def _use_gpu() -> bool:
    if _gpu_failed or WHISPER_DEVICE == "cpu":
        return False
    if WHISPER_DEVICE == "cuda":
        return True
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def _add_cuda_dlls() -> None:
    """pip's CUDA wheels (nvidia-cublas-cu12) keep their DLLs in site-packages, off PATH."""
    import glob
    import sys
    for folder in glob.glob(os.path.join(sys.prefix, "Lib", "site-packages", "nvidia", "*", "bin")):
        if folder not in os.environ.get("PATH", ""):
            os.environ["PATH"] = folder + os.pathsep + os.environ.get("PATH", "")


def get_whisper() -> WhisperModel:
    """Load the Whisper model once and reuse it, on the GPU when it can."""
    global _whisper, whisper_on
    device = "cuda" if _use_gpu() else "cpu"
    if _whisper is None or whisper_on != device:
        _whisper = None   # let go of the old copy first
        if device == "cuda":
            _add_cuda_dlls()
        whisper_on = device
        _whisper = WhisperModel(WHISPER_MODEL, device=device,
                                compute_type=WHISPER_COMPUTE if device == "cuda" else "int8")
    return _whisper


def transcribe(video: Path) -> tuple[str, str]:
    """Speech to English text. Returns (transcript, detected language code).

    English reels are transcribed as-is. Other languages (Hindi, Spanish, ...)
    are translated to English by Whisper while transcribing.
    If the GPU fails (missing library, out of memory), the video is done again on the CPU.
    """
    global _whisper, _gpu_failed
    if not has_audio(video):
        return "", "en"   # silent clip (or a photo slide): nothing to transcribe
    gpu = _use_gpu()
    try:
        return _transcribe(video, get_whisper())
    except Exception as exc:
        if not gpu:
            raise
        _gpu_failed = True
        _whisper = None
        reason = (str(exc).strip().splitlines() or [type(exc).__name__])[0][:120]
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] whisper: gpu failed, using cpu: {reason}")
        try:
            return _transcribe(video, get_whisper())
        except Exception:
            _gpu_failed = False   # the CPU failed too: a bad video, not the card
            raise
    finally:
        if whisper_on == "cuda":
            _whisper = None   # free the graphics card memory for the AI step (qwen3 needs ~6 GB)


def _transcribe(video: Path, model) -> tuple[str, str]:
    # Language is detected up front; the segments are only computed if we read them
    segments, info = model.transcribe(str(video), vad_filter=True)
    language = info.language or "en"
    if language != "en":
        segments, _ = model.transcribe(str(video), vad_filter=True, task="translate")
    lines = [s for s in (seg.text.strip() for seg in segments) if s]
    flat = " ".join(lines)
    text = collapse_repeats(flat)
    # One line per speech segment (a pause), unless a Whisper loop had to be cut out
    return ("\n".join(lines) if text == flat else text), language


def has_audio(video: Path) -> bool:
    """True if the video file has a sound track. Silent clips would otherwise
    crash Whisper with 'tuple index out of range'."""
    import av
    try:
        with av.open(str(video)) as container:
            return len(container.streams.audio) > 0
    except Exception:
        return False


def screen_text(video: Path, workdir: Path) -> str:
    """Grab a frame every few seconds and OCR it to catch on-screen text."""
    frames = workdir / "frames"
    frames.mkdir(exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-i", str(video),
         "-vf", f"fps=1/{FRAME_EVERY_SECONDS}", str(frames / "f_%03d.png")],
        check=True,
    )
    return ocr_lines(sorted(frames.glob("*.png")))


PROMPT = """You turn short social media videos (tech, motivation, communication, finance, world news, funny)
into useful notes.
Below is the spoken transcript, the text that appeared on screen (from OCR, so it may have
typos), and the post's caption written by the creator (often has links and extra details).
A post can have several videos, marked [Video 1], [Video 2], ...: make ONE note that
covers ALL of them, with at least one key point per video.

Always write every field in English, even if the transcript or on-screen text
is in another language (e.g. Hindi or Hinglish); translate as needed.
Write simple English: short sentences and easy words. Keep tool names, commands and
links exactly as they are.

Return ONLY a JSON object with these keys:
- "title": short title (max 8 words)
- "category": the video type, exactly one of:
  "tech" = tools, software, apps, AI, coding, Claude skills;
  "motivation" = mindset, habits, discipline, self-improvement;
  "communication" = how to talk, write, persuade, negotiate, present or make small talk;
  "finance" = money, investing, stocks, ETFs, crypto, the economy, personal finance;
  "world-news" = news about countries, politics, wars, elections or world events;
  "fitness" = a workout, exercises, reps, sets, stretching, gym, running, or body health tips
  (a workout reel is "fitness" even when it also motivates);
  "funny" = comedy, a skit, a joke or a meme made to make people laugh;
  "other" = anything else.
  <<CATEGORY_HINT>>
- "tags": list of 3-6 short topic tags, lowercase, words joined with "-", no "#".
  Prefer common, reusable tags so notes group well, e.g. "python", "ai-tools",
  "github", "claude", "productivity", "communication", "career", "security".
  <<EXISTING_TAGS>>
- "summary": 2-3 sentences (ONE short sentence when category is "funny")
- "key_points": list of 3-7 specific, self-contained points. Someone who never watched
  the video must be able to USE them. Keep the actual details: exact questions,
  steps, commands, numbers, research findings, names, and WHY it works.
  If the video is a list, a roadmap or a step-by-step guide, keep EVERY step, in the
  same order, one point per step (up to 15). Do not merge steps and do not drop any.
  Bad: "Ask about favorite memories". Good: "Ask: 'What is your favourite memory?'"
  When category is "communication", these are the techniques: what to do and why it works.
  Only what the speaker SAYS (or the caption explains). Never add your own tips or extra
  details (a tool, a model, a setting) that the video does not say. Text that is only shown on
  screen and never talked about goes in "examples_shown", not here.
- "examples_shown": list of up to 8 short items (a few words each) that appear ONLY in the
  on-screen text and the speaker never talks about, e.g. sample prompts or tool names flashed
  on screen. Only real names or clear examples: never a file path or file name, and never
  broken or half-read on-screen text. Use [] if none.
- "phrases": ONLY when category is "communication" (use [] otherwise): 1-8 sentences I can
  say, copied WORD FOR WORD from the transcript or on-screen text (do not reword them).
- "resources": list of objects {"name": "...", "link": "..."}. List only named software, apps,
  AI models and repos. Do not list techniques, companies, courses, generic topics or programming
  languages. Use the product's own name (e.g. "Claude Code", not "Claude's coding tool").
  Fix obvious OCR typos. Only use a URL that was actually shown or said; never invent one.
  Use "" for link otherwise (never "N/A").
  A video the reel tells me to watch (a YouTube video, talk or podcast episode) is a resource
  too: "name" = its exact title, "creator" = the channel or person who made it ("" if not said).
- "action_items": list of 1-2 objects {"text": "...", "type": "ai" | "habit" | "lookup"}.
  Fewer is better: I have little time, so give only the one or two actions that are really
  worth doing (the best first). Give at least one: a real step, like trying the main tool.
  "Comment X to get the link", "DM me", "follow" or "link in bio" are NOT actions.
  "text" is a short, concrete thing I should do, starting with a verb,
  e.g. "Find the Strix GitHub repo and read its README". Only actions supported by the video.
  When the video names several tools, pick the one or two most useful ones.
  Type: "ai" = an AI tool (Claude, ChatGPT...) can do it or help with it, e.g. "Ask Claude to
  rewrite my CV"; "habit" = something I practise myself, e.g. "Every morning, write 3 goals";
  "lookup" = open a site, read a page, install or set up a tool.
  When category is "communication": give 1-2 practice actions, each starting with "Practice",
  type "habit", e.g. "Practice saying 'Tell me more about that' in your next chat".
  When category is "funny": use [] (no actions).
  When category is "finance" or "world-news": use [] unless there is a real thing to do,
  e.g. "Look up the fees of <the ETF named>" (type "lookup"). Never invent an action just to
  have one.
  When category is "fitness": use [] (the habit below is the only step).
- ONLY when category is "fitness" (use [] and "" otherwise):
  - "workout": every move in order, each with its reps or time, e.g. "Push-ups: 15 reps",
    "Plank: 30 seconds". Use [] if no workout is shown.
  - "rounds": how many rounds or sets of the whole workout, e.g. "3 rounds" ("" if not said).
  - "habit": ONE small daily step to try, e.g. "Every morning, do 10 push-ups."
  - "check_this": ONE short sentence: a health or study claim in THIS video to check before
    believing it, e.g. "burns fat in 7 days" or "a study says" with no source ("" if none).
  For "fitness": put the moves in "workout" (not in "key_points"); "resources" and "claims" = [],
  "quote" and "lesson" = "".
- ONLY when category is "finance" (use [] and "" otherwise):
  - "named": list of every stock, ETF, fund, coin and number named (prices, returns, rates),
    including coins, price targets and returns, each with what it is, in the format
    "XYZ (an example fund)" or "8% (yearly return claimed)". Use [] only if nothing is named.
  - "check_this": ONE short sentence: what to check before believing or acting on it
    (money reels often hype): about THIS video's claim, e.g. a missing source, a hidden fee,
    a "guaranteed" return or a paid course behind it.
- ONLY when category is "world-news" (use [] and "" otherwise):
  - "countries": list of the countries (or regions) involved.
  - "watch_next": ONE short sentence: what to watch for next.
- For "finance": "summary" = the main claim in ONE sentence. For "world-news": "summary" =
  what happened in 1-2 sentences. For both, "key_points", "resources" and "claims" = [].
- "claims": list of objects {"claim": "...", "why": "..."} for things I should NOT take
  at face value: big numbers or results ("7 billion free tokens", "10x faster"),
  "free"/"official"/"secret"/guaranteed claims, research or statistics with no source,
  and posts that mainly promote a paid product, course or "DM me" offer.
  ALWAYS include: anything called "official" (e.g. "an official Anthropic plugin"),
  and "comment X and I'll DM you" / "link in bio" / "check my channel" offers
  (why: engagement bait; get the tool from its real source instead).
  "claim" = what was said (short), "why" = why to check it (one short sentence).
  Never list a claim about whether a YouTube video is free, public or available.
  Use [] if nothing needs checking. Never more than 4.
- "quote", "lesson", "habit": ONLY when category is "motivation" (use "" otherwise,
  except the fitness "habit" above):
  - "quote": the single most powerful sentence from the video, copied WORD FOR WORD
    from the transcript or caption (do not reword it). "" if nothing stands out.
  - "lesson": the main lesson in ONE plain sentence.
  - "habit": ONE small, specific habit to try, saying when or how often,
    e.g. "Every Monday, pick one task slightly harder than last week's and finish it."

TRANSCRIPT:
<<TRANSCRIPT>>

ON-SCREEN TEXT:
<<SCREEN>>

POST CAPTION:
<<CAPTION>>
"""


def ollama_extra() -> dict:
    """Thinking models (qwen3, deepseek-r1) 'think' for minutes before answering.
    Notes don't need that, so turn it off. Other models don't get the option."""
    m = OLLAMA_MODEL.lower()
    return {"think": False} if m.startswith(("qwen3", "deepseek-r1")) else {}


def strip_thinking(text: str) -> str:
    return re.sub(r"<think>.*?</think>", "", text or "", flags=re.S).strip()


def ask_ollama_json(prompt: str, schema: dict | None = None, tries: int = 2,
                    timeout: int = 600) -> dict:
    """Send a prompt to the local Ollama model and get a JSON object back.
    `schema` (a JSON schema) makes Ollama force the right shape. An empty or broken
    answer is tried again; if it is still empty, {} is returned."""
    # ~3.5 characters per token. Long multi-video posts need a bigger context window
    # (uses more graphics-card memory, so only when needed).
    num_ctx = 8192 if len(prompt) < 20000 else 16384
    for _ in range(tries):
        resp = requests.post(
            f"{OLLAMA_URL}/api/generate",
            json={
                "model": OLLAMA_MODEL,
                "prompt": prompt,
                "stream": False,
                "format": schema or "json",
                **ollama_extra(),
                "options": {
                    "temperature": 0.2,  # low = consistent notes for the same reel
                    "num_ctx": num_ctx,  # room for long transcripts + on-screen text
                },
            },
            timeout=timeout,
        )
        resp.raise_for_status()
        try:
            data = json.loads(strip_thinking(resp.json()["response"]))
        except (json.JSONDecodeError, KeyError):
            data = {}
        if isinstance(data, dict) and data:
            return data
    return {}


# ---- Action kinds and claim check -------------------------------------------

# Priority was removed (Pick 3 replaced it). Old notes still have these marks: they are skipped.
OLD_PRIORITY_ICONS = ("🔥 ", "🔽 ")

# What kind of action it is. 🤖 = an AI can do (or help with) it, 🧠 = a habit or
# mindset thing for me, 🔗 = look something up, open a site, install or set up.
KIND_ICON = {"ai": "🤖", "habit": "🧠", "lookup": "🔗"}
KIND_LABEL = {"ai": "AI can do it", "habit": "Habit", "lookup": "Look up / set up"}
AI_RE = re.compile(
    r"\b(?:claude|chatgpt|gpt|gemini|copilot|cursor|llm|prompt|ai agents?|ai tools?|"
    r"ai assistants?|ask (?:an? )?ai|ask it|generate|automate|build (?:an? )?(?:app|bot|agent|tool|"
    r"workflow)|write (?:a )?(?:script|code|prompt))\b", re.I)
HABIT_RE = re.compile(
    r"\b(?:practi[sc]e|every (?:day|morning|night|week|monday|tuesday|wednesday|thursday|friday|"
    r"saturday|sunday)|daily|weekly|journal|meditate|exercise|workout|write down|"
    r"ask yourself|tell yourself|spend \d+|\d+ minutes?|stop |start (?:your|the) day)\b", re.I)


def guess_kind(text: str, category: str = "") -> str:
    """Best guess for an action with no saved type (older notes): no AI needed."""
    if AI_RE.search(text):
        return "ai"
    if HABIT_RE.search(text) or category == "motivation":
        return "habit"
    return "lookup"


def split_kind(text: str) -> tuple[str, str]:
    """'🤖 Do the thing' -> ('ai', 'Do the thing'); no icon -> ('', text)."""
    for kind, icon in KIND_ICON.items():
        if text.startswith(icon + " "):
            return kind, text[len(icon) + 1:].lstrip()
    return "", text


def kind_icon(kind: str) -> str:
    """'🤖 ' for a kind (with the space), '' for none."""
    return KIND_ICON[kind] + " " if kind in KIND_ICON else ""


def clean_actions(items) -> list[dict]:
    """Accept what the AI returns (objects or plain strings) → [{text, kind}]."""
    result = []
    for item in items or []:
        if isinstance(item, dict):
            text = str(item.get("text") or item.get("action") or "").strip()
            kind = str(item.get("type") or item.get("kind") or "").lower().strip()
        else:
            text, kind = str(item).strip(), ""
        if not text:
            continue
        if kind not in KIND_ICON:                 # the model skipped or misspelled it
            kind = guess_kind(text)
        result.append({"text": text, "kind": kind})
    return result


MAX_ACTIONS = 1          # one main action per reel: a short list gets done, a long one doesn't


def split_actions(actions: list[dict], keep: int = MAX_ACTIONS) -> tuple[list[dict], list[dict], list[str]]:
    """(the action(s) to keep, other ideas, creator offers).

    Creator offers ("comment X", "link in bio") are not actions: they go to the
    "From the creator" section. Of the real actions the first one is kept (the AI puts
    the best first); the rest become plain "other ideas" in the note."""
    offers = [a["text"] for a in actions if LOW_PRIORITY_RE.search(a["text"])]
    real = [a for a in actions if not LOW_PRIORITY_RE.search(a["text"])]
    return real[:keep], real[keep:], offers


# Actions/points that only send you to the creator: "comment 'MEMORY' to get the link",
# "DM me", "link in bio", "follow the creator", "check my broadcast channel"...
LOW_PRIORITY_RE = re.compile(
    # "comment 'MEMORY'" / "comment CLAUDE" / "comment below" (not "add a comment to your code")
    r"\bcomment\s+(?:[\"'“”‘’][\w-]+[\"'“”‘’]|(?-i:[A-Z][A-Z0-9]+)\b|below\b)"
    # "link in bio", "DM me", "follow the creator"... but NOT "update your LinkedIn bio",
    # "DM your manager" or "put the link in your notes app" (those are real actions)
    r"|\b(?:link in (?:the |my |his |her )?(?:bio|caption|description|comments?|profile)|"
    r"link (?:below|above)|(?:in|from|check|see) (?:the |my |his |her )bio|"
    r"dms? (?:me|us)\b|dm (?:for|to get)|send (?:me|us) a dm|dm you|"
    r"follow (?:the |this )?(?:creator|author|account|page)|follow (?:me|for more)|"
    r"broadcast channel|telegram channel|(?:creator|author)'?s? (?:channel|page|profile)|"
    r"in the caption|in my (?:profile|page))\b",
    re.I)


# "This YouTube video is free to watch": not worth checking, the link shows it
# ('a free tool in this video' is still a claim to check)
FREE_VIDEO_CLAIM_RE = re.compile(
    r".*(?:\b(?:youtube|videos?|talks?)\b(?: \w+){0,3} (?:is|are|was|were)\s+(?:free|public|publicly"
    r"|available|unlisted|private)\b|\bon youtube for free\b|\bfree (?:youtube )?(?:videos?|talks?) "
    r"(?:is|are|was|were) (?:on|available))", re.I)


def clean_claims(items) -> list[dict]:
    result = []
    for item in items or []:
        if FREE_VIDEO_CLAIM_RE.match(str(item.get("claim", "") if isinstance(item, dict) else item)):
            continue
        if isinstance(item, dict) and str(item.get("claim", "")).strip():
            result.append({"claim": str(item["claim"]).strip().strip("\"'“”"),
                           "why": str(item.get("why", "")).strip()})
        elif isinstance(item, str) and item.strip():
            result.append({"claim": item.strip(), "why": ""})
    return result[:4]


# A plain-text status after the checkbox, for readers that don't know Markdown tasks.
STATUS_WORD = {" ": "open", "x": "done", "-": "skipped"}
STATUS_LINE_RE = re.compile(r"^- \[( |x|-)\] (?:\[(?:open|done|skipped)\] )?")
STATUS_TEXT_RE = re.compile(r"^\[(?:open|done|skipped)\] +")


def set_status(line: str) -> str:
    """'- [x] Do it' -> '- [x] [done] Do it'. Any old status word is replaced."""
    m = STATUS_LINE_RE.match(line)
    return f"- [{m.group(1)}] [{STATUS_WORD[m.group(1)]}] " + line[m.end():].lstrip() if m else line


STATUS_SHOWN_RE = re.compile(r"^(- \[[ x-]\] )\[(?:open|done|skipped)\] ", re.M)


def hide_status(text: str) -> str:
    """Note text for Telegram: '- [ ] [open] Do it' -> '- [ ] Do it'. The file keeps the word."""
    return STATUS_SHOWN_RE.sub(r"\1", text)


def strip_status(text: str) -> str:
    """The text after the checkbox, without its '[open] ' status word."""
    return STATUS_TEXT_RE.sub("", text)


def action_line(action: dict) -> str:
    """'- [ ] [open] 🤖 Do the thing' — the icon after the status stores the kind."""
    return f"- [ ] [open] {kind_icon(action.get('kind', ''))}{action['text']}"


def strip_priority(text: str) -> str:
    """'🔥 Do the thing' (an old note) -> 'Do the thing'."""
    for icon in OLD_PRIORITY_ICONS:
        if text.startswith(icon):
            return text[len(icon):]
    return text


def creator_offers(texts: list[str]) -> list[str]:
    """The 'comment X / DM me / link in bio' parts: how the creator gives out links."""
    return [t for t in texts if LOW_PRIORITY_RE.search(t)]


def creator_offer_lines(data: dict) -> list[str]:
    """'## From the creator': who made it and how they offer the links, as a backup
    if a link in this note is wrong or missing."""
    offers = creator_offers(list(data.get("creator_offers", []))
                            + [a["text"] for a in data.get("action_items", [])]
                            + list(data.get("key_points", [])))
    if not offers:
        return []
    lines = ["## From the creator"]
    if data.get("creator"):
        lines.append(f"- Creator: {data['creator']}")
    lines += [f"- Offer: {o}" for o in dict.fromkeys(offers)]
    lines.append("- Use this if a link in this note is wrong or missing.")
    return lines + [""]


def other_ideas_lines(data: dict) -> list[str]:
    """'## Other ideas': the extra actions. Plain bullets, not on the to-do list."""
    ideas = [i for i in data.get("other_ideas", []) if i]
    if not ideas:
        return []
    return ["## Other ideas", *[f"- {i}" for i in ideas], ""]


MAX_EXAMPLES = 8
# A file path or file name: C:\x, ~/x, /x, a/b/c, notes.md
PATH_SCRAP_RE = re.compile(r"^[A-Za-z]:[\\/]|^~?/|\\|\S+/\S+/|\.(?:py|js|ts|tsx|jsx|md|json|txt|csv|xlsx?|"
                           r"docx?|pdf|png|jpe?g|gif|sh|ya?ml|html?|css|toml|env|log)\b", re.I)
DANGLING_WORDS = {"a", "an", "the", "and", "or", "but", "of", "for", "to", "in", "on", "at", "by",
                  "with", "from", "is", "are", "no", "not", "your", "my", "if", "so"}


def junk_example(item: str) -> bool:
    """A file path, or broken on-screen text: 'NO NEED FOR' (cut off), 'A $20, do bor
    computer' (a broken sentence), '|| ~ ==' (noise). Real names and examples pass."""
    text = item.strip()
    words = re.findall(r"[A-Za-z']+", text)
    if not words or PATH_SCRAP_RE.search(text):
        return True
    if words[-1].lower() in DANGLING_WORDS:              # stops in the middle of a sentence
        return True
    if "," in text and sum(w.islower() for w in words) >= 2:   # a piece of a sentence, not a name
        return True
    return sum(c.isalnum() or c.isspace() for c in text) / len(text) < 0.8   # mostly symbols


NAME_RE = re.compile(r"\b[A-Z][a-z0-9]+(?:[A-Z][a-z0-9]*)*\b")      # Opus, ChatGPT, Notion


def point_names(point: str) -> list[str]:
    """Capitalised names inside a key point (not a sentence's first word, not quoted words)."""
    bare = re.sub(r"(?<!\w)[\"“‘'][^\"”’]*?[\"”’'](?!\w)", " ", point)   # 'quoted words' are the speaker's own
    names = []
    for part in re.split(r"[.:;!?]\s+|\n", bare):
        part = part.strip()
        names += [m.group() for m in NAME_RE.finditer(part) if m.start() and len(m.group()) >= 3]
    return names


def drop_invented_points(data: dict, source: str) -> None:
    """A key point that names something (a tool, a model) the reel never says or shows was
    made up by the AI ('use a subagent with Opus to save tokens'): remove it. When every key
    point would go, keep them: a note with no points is worse. Changes `data`."""
    have = squash(fix_names(source))
    kept = [k for k in data["key_points"] if all(squash(n) in have for n in point_names(k))]
    if len(kept) < len(data["key_points"]):
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] key points: {len(data['key_points']) - len(kept)} "
              "named something the reel never says" + ("" if kept else " (all kept: none left)"), flush=True)
    data["key_points"] = kept or data["key_points"]


def split_examples(data: dict, transcript: str) -> None:
    """On-screen items the speaker never talks about go to one 'Examples shown' line, not
    key points. An item whose words are mostly in the transcript was spoken, so it is dropped
    from the examples. A key point that holds an example and is mostly not spoken is removed
    (the AI likes to add 'Example prompts include: ...' as a key point). Changes `data`."""
    spoken = idea_words(transcript)

    def said(text: str) -> bool:
        words = idea_words(text)
        return bool(spoken) and bool(words) and len(words & spoken) / len(words) > 0.5

    examples = []
    for e in text_list(data.get("examples_shown")):
        if not said(e) and not junk_example(e) and squash(e) and squash(e) not in (squash(x) for x in examples):
            examples.append(e)
    data["examples_shown"] = examples[:MAX_EXAMPLES]
    shown = idea_words(" ".join(data["examples_shown"]))

    def just_examples(text: str) -> bool:      # most of its words come from the examples
        words = idea_words(text)
        return bool(words) and len(words & shown) / len(words) > 0.5

    data["key_points"] = [k for k in data["key_points"] if said(k) or not just_examples(k)]


def examples_lines(data: dict) -> list[str]:
    """'## Examples shown': one line, items joined with '; '."""
    if not data.get("examples_shown"):
        return []
    return ["## Examples shown", "; ".join(data["examples_shown"]), ""]


def claims_lines(data: dict) -> list[str]:
    if not data.get("claims"):
        return []
    lines = ["## Claims to check"]
    for c in data["claims"]:
        lines.append(f"- ⚠️ \"{c['claim']}\"" + (f" — {c['why']}" if c["why"] else ""))
    return lines + [""]


def clean_motivation_fields(data: dict, source_text: str) -> None:
    """Keep quote/lesson/habit only for motivation reels, and check the quote
    really appears in the video (AI models like to 'improve' quotes)."""
    for key in ("quote", "lesson", "habit"):
        value = data.get(key, "")
        data[key] = value.strip() if isinstance(value, str) else ""
    if data.get("category") != "motivation":
        data["quote"] = data["lesson"] = data["habit"] = ""
        return
    data["quote"] = data["quote"].strip("\"'“”‘’ ")
    # Exact quote = its letters appear in the transcript/caption, ignoring punctuation
    data["quote_exact"] = bool(data["quote"]) and squash(data["quote"]) in squash(source_text)


def clean_tags(tags) -> list[str]:
    """'#AI Tools', 'Python ' -> ['ai-tools', 'python']; max 6, no duplicates."""
    if isinstance(tags, str):
        tags = re.split(r"[,\s]+(?=#)|,", tags)
    result = []
    for t in tags or []:
        t = re.sub(r"[^a-z0-9-]", "", str(t).strip().lstrip("#").lower().replace(" ", "-"))
        t = re.sub(r"-+", "-", t).strip("-")
        if t and t not in result:
            result.append(t)
    return result[:6]


# The video type. Saved as "- Type:" (older notes have "- Category:", read the same way).
NOTE_CATEGORIES = ("tech", "motivation", "communication", "finance", "world-news", "fitness",
                   "funny", "other")
# Short notes with their own shape: no default to-do, no tool lookups (fitness too).
NEWS_KINDS = ("finance", "world-news", "fitness")

# Exercise moves, to catch a workout reel the AI typed as motivation (or other).
WORKOUT_MOVE_RE = re.compile(
    r"\b(push[- ]?ups?|squats?|crunch(?:es)?|mountain climbers?|planks?|burpees?|lunges?|"
    r"jumping jacks?|sit[- ]?ups?|pull[- ]?ups?|deadlifts?|bench press|high knees|"
    r"glute bridges?|dips|leg raises?|wall sits?|russian twists?|kettlebell swings?)\b", re.I)


def looks_like_workout(text: str) -> bool:
    """True when the text names 3 or more different exercise moves (a workout list)."""
    moves = {re.sub(r"[- ]|(?<=ch)es$|s$", "", m.lower()) for m in WORKOUT_MOVE_RE.findall(text)}
    return len(moves) >= 3


def text_of(value) -> str:
    """Any AI value → clean one-line-ish text ('' for None, first text inside a dict)."""
    if isinstance(value, str):
        return value.strip()
    if isinstance(value, dict):
        return next((v.strip() for v in value.values() if isinstance(v, str) and v.strip()), "")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return str(value)
    return ""


def text_list(value) -> list[str]:
    """Any AI value → list of non-empty strings. A plain string is split by line
    (never one bullet per letter); None or a number gives []."""
    if isinstance(value, str):
        value = [re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", ln) for ln in value.splitlines()]
    if not isinstance(value, (list, tuple)):
        return []
    return [s for s in (text_of(v) for v in value) if s]


def clean_note_fields(data: dict) -> dict:
    """Make the shape of the AI answer safe, so one wrong type can't crash the note
    after the long wait. Changes `data` and returns it."""
    data["title"] = text_of(data.get("title")) or "Untitled reel"
    category = text_of(data.get("category")).lower()
    data["category"] = category if category in NOTE_CATEGORIES else "other"
    data["summary"] = text_of(data.get("summary"))
    data["key_points"] = text_list(data.get("key_points"))
    resources = data.get("resources")
    data["resources"] = ([r for r in resources if isinstance(r, (dict, str)) and r]
                         if isinstance(resources, list) else [])
    return data


def _obj(props: dict, required: list[str] | None = None) -> dict:
    return {"type": "object", "properties": props, "required": required or list(props)}


_STR = {"type": "string"}
NOTE_SCHEMA = _obj({
    "title": _STR,
    "category": {"type": "string", "enum": list(NOTE_CATEGORIES)},
    "tags": {"type": "array", "items": _STR},
    "summary": _STR,
    "named": {"type": "array", "items": _STR}, "check_this": _STR,     # finance
    "countries": {"type": "array", "items": _STR}, "watch_next": _STR,  # world-news
    "workout": {"type": "array", "items": _STR}, "rounds": _STR,        # fitness
    "key_points": {"type": "array", "items": _STR},
    "resources": {"type": "array", "items": _obj({"name": _STR, "link": _STR, "creator": _STR},
                                                 ["name", "link"])},
    "action_items": {"type": "array", "items": _obj({
        "text": _STR,
        "type": {"type": "string", "enum": list(KIND_ICON)}})},
    "claims": {"type": "array", "items": _obj({"claim": _STR, "why": _STR})},
    "quote": _STR, "lesson": _STR, "habit": _STR,
    "phrases": {"type": "array", "items": _STR},
    "examples_shown": {"type": "array", "items": _STR},
}, required=["title", "category", "tags", "summary", "key_points", "resources",
             "action_items", "claims", "named", "check_this", "countries", "watch_next",
             "workout", "rounds", "habit"])


# ---- one idea, one to-do (a habit and an action that say the same thing) -------------------

# Words that tell WHEN something is done. They do not tell WHAT it is, so they are ignored
# when two lines are compared ("Every morning, write..." and "Write..." are the same idea).
WHEN_WORDS = {"one", "every", "each", "day", "daily", "morning", "evening", "night", "week",
              "weekly", "month", "monthly", "time", "times", "today", "tomorrow", "monday",
              "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"}


def _idea_word(word: str) -> str:
    """'limiting', 'limits' -> 'limit' (very light stemming, good enough to compare)."""
    for suffix in ("ing", "ed", "s"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[:-len(suffix)]
    return word


def idea_words(text: str) -> set[str]:
    skip = STOPWORDS | WHEN_WORDS
    return {_idea_word(w) for w in re.findall(r"[a-z0-9]+", (text or "").lower())
            if len(w) >= 3 and w not in skip}


def similar_idea(a: str, b: str, min_shared: int = 3, ratio: float = 0.6) -> bool:
    """True when two to-do lines are the same idea: they share at least `min_shared` words
    and at least `ratio` of the words of the shorter one. No AI is used."""
    wa, wb = idea_words(a), idea_words(b)
    if not wa or not wb:
        return False
    shared = len(wa & wb)
    return shared >= min_shared and shared / min(len(wa), len(wb)) >= ratio


def merge_habit_and_actions(data: dict) -> None:
    """A motivation reel gives a "habit" AND an action that are often the same thing. That
    would be two entries in /todo for one idea. Keep ONE: the habit (it has the detail,
    like "Every morning"), marked 🧠 so /todo shows its type. Changes `data`."""
    habit = data.get("habit") or ""
    if not habit:
        return
    kept, merged = [], []
    for action in data.get("action_items", []):
        (merged if similar_idea(habit, action["text"]) else kept).append(action)
    if merged:
        data["action_items"] = kept
        data["habit_merged"] = True
    data["other_ideas"] = [i for i in data.get("other_ideas", []) if not similar_idea(habit, i)]


def habit_prefix(data: dict) -> str:
    """'🧠 ' when the habit replaced an action (so /todo shows its type), else ''."""
    return kind_icon("habit") if data.get("habit_merged") else ""


def drop_repeats(lines: list[str]) -> list[str]:
    """The same list without a line that repeats an earlier one (same idea)."""
    kept: list[str] = []
    for line in lines:
        if not any(similar_idea(line, other) for other in kept):
            kept.append(line)
    return kept


def summarise(transcript: str, screen: str, caption: str = "", category: str = "") -> dict:
    """Ask the local Ollama model for a structured note. `category` forces the video type
    (the type-fix button); otherwise the AI picks it."""
    existing = [t for t, _ in all_tags()][:30]
    tag_hint = ("Tags already used in my notes (reuse them when they fit): "
                + ", ".join(existing)) if existing else ""
    prompt = (PROMPT.replace("<<TRANSCRIPT>>", transcript or "(no speech)")
                    .replace("<<SCREEN>>", screen or "(no on-screen text)")
                    .replace("<<CAPTION>>", caption or "(no caption)")
                    .replace("<<EXISTING_TAGS>>", tag_hint)
                    .replace("<<CATEGORY_HINT>>", f'This video IS "{category}": use that category.'
                             if category else ""))
    said, raw_screen = transcript + "\n" + caption, screen
    screen = screen + "\n" + caption  # links in the caption count as "shown in the post"
    data = ask_ollama_json(prompt, schema=NOTE_SCHEMA)
    if not data:
        raise RuntimeError("The AI gave no usable answer. Send the link again or try /redo.")
    clean_note_fields(data)       # wrong types can't crash the note any more
    if category in NOTE_CATEGORIES:
        data["category"] = category
    elif data["category"] in ("motivation", "other") and looks_like_workout(said + "\n" + screen):
        return summarise(transcript, raw_screen, caption, "fitness")   # ask again for the workout shape
    kind = data["category"]       # the video type
    data["action_items"], extras, data["creator_offers"] = split_actions(
        clean_actions(data.get("action_items", [])))
    data["other_ideas"] = [a["text"] for a in extras]
    data["claims"] = clean_claims(data.get("claims", []))
    data["phrases"] = text_list(data.get("phrases")) if kind == "communication" else []
    split_examples(data, transcript)
    drop_invented_points(data, transcript + "\n" + screen)     # screen includes the caption
    if kind == "communication":
        for a in data["action_items"]:
            if not a["text"].lower().startswith("practi"):
                a["text"] = "Practice: " + a["text"]
    data["try_habit"] = text_of(data.get("habit")) if kind == "fitness" else ""   # note only, not a to-do
    clean_motivation_fields(data, transcript + "\n" + caption)
    merge_habit_and_actions(data)             # one idea = one to-do
    if kind == "funny":           # one-line summary and the transcript, nothing to do
        data["summary"] = " ".join(data["summary"].split())
        for key in ("action_items", "other_ideas", "claims", "creator_offers", "key_points",
                    "resources", "examples_shown"):
            data[key] = []
    data["named"] = text_list(data.get("named")) if kind == "finance" else []
    data["check_this"] = text_of(data.get("check_this")) if kind in ("finance", "fitness") else ""
    # no workout list (a tips reel, or the AI put the moves in key points): the points are kept there
    data["workout"] = (text_list(data.get("workout")) or data["key_points"]) if kind == "fitness" else []
    data["rounds"] = text_of(data.get("rounds")) if kind == "fitness" else ""
    if kind == "fitness":
        data["action_items"] = []
    data["countries"] = text_list(data.get("countries")) if kind == "world-news" else []
    data["watch_next"] = text_of(data.get("watch_next")) if kind == "world-news" else ""
    if kind in NEWS_KINDS:        # its own short shape; no tool lookups for these
        for key in ("other_ideas", "claims", "creator_offers", "key_points", "resources",
                    "examples_shown"):
            data[key] = []
    data["tags"] = clean_tags([kind, *clean_tags(data.get("tags", []))])
    data["resources"] = drop_invented_links(data["resources"], transcript + "\n" + screen)
    data["resources"] = drop_unfit_links(data["resources"], transcript + "\n" + screen)  # a shown link on the wrong line
    data["resources"] = drop_link_borrowers(data["resources"], said)
    data["resources"] = mark_unverified_names(data["resources"], transcript + "\n" + screen)
    data["resources"] = fuzzy_catalog_names(data["resources"])  # 'Sornet 5' -> 'Sonnet 5'
    data["resources"] = clean_resources(data["resources"])     # same catalog rules as /tools
    data["resources"] = fold_repo_links(data["resources"])
    data["resources"] = fill_known_links(data["resources"])     # links from past notes and the catalog
    data["resources"] = enrich_with_github(data["resources"], data["category"],
                                           transcript + "\n" + screen)
    data["resources"] = link_youtube_videos(data["resources"], transcript + "\n" + screen)
    for a in data["action_items"]:
        a["text"] = add_watch_link(a["text"], data["resources"])
    data["resources"] = drop_linkless_repeats(data["resources"])
    ensure_action(data)
    one_new_action(data)
    return data


def one_new_action(data: dict) -> None:
    """Stop the pile growing: a new reel adds at most ONE to-do. A habit is that one to-do.
    Other actions go to Other ideas (not on the to-do list). Changes `data`."""
    actions = data.get("action_items", [])
    keep = [] if data.get("habit") else actions[:1]
    data["action_items"] = keep
    data["other_ideas"] = drop_repeats([a["text"] for a in actions if a not in keep]
                                       + data.get("other_ideas", []))


ACTION_RETRY_PROMPT = """A note about a short video has no action yet. Give one or two concrete
things I can do, based on the summary and the main resource. Start each with a verb, e.g.
"Install the Hallmark skill and try it on one page". Never "comment X to get the link", "DM me",
"follow" or "link in bio": those are not actions.
Return ONLY JSON: {"action_items": [{"text": "...", "type": "ai" | "habit" | "lookup"}]}

TITLE: <<TITLE>>
SUMMARY: <<SUMMARY>>
MAIN RESOURCE: <<RESOURCE>>"""
DEFAULT_ACTION_NOTICE = "⚠️ No action found, added a default"


def ensure_action(data: dict) -> None:
    """Every new note gets a to-do. No action left (the AI gave none, or only "comment X")?
    Ask once more; still none: "Try <main resource>: <link>", or "Review this note"."""
    if (data.get("action_items") or data.get("habit")
            or data.get("category") in ("funny", *NEWS_KINDS)):
        return                    # a habit is the note's to-do; funny/news notes need none
    main = next((r for r in data.get("resources", []) if isinstance(r, dict) and r.get("name")
                 and not r.get("unverified")), None)
    prompt = (ACTION_RETRY_PROMPT.replace("<<TITLE>>", data.get("title", ""))
              .replace("<<SUMMARY>>", data.get("summary", ""))
              .replace("<<RESOURCE>>", f"{main['name']} {main.get('link', '')}".strip() if main else "(none)"))
    try:
        retry = ask_ollama_json(prompt)
    except requests.RequestException:
        retry = {}
    data["action_items"] = split_actions(clean_actions(retry.get("action_items", [])))[0]
    if data["action_items"]:
        return
    text = ("Review this note" if not main else
            f"Try {main['name']}: {main['link']}" if main.get("link") else f"Try {main['name']}")
    data["action_items"] = clean_actions([{"text": text, "type": "lookup"}])
    data["default_action"] = True
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] warning: no action found for "
          f"\"{data.get('title', '')}\", added a default: {text}", flush=True)


def drop_link_borrowers(resources: list, said_text: str) -> list:
    """Two resources with one link: keep the ones the video says, drop a name that was only on
    screen ("Relay Example" pointing at the Hallmark repo). With none said, keep them all."""
    said = squash(said_text)
    groups: dict[str, list] = {}
    for r in resources:
        if isinstance(r, dict) and str(r.get("link", "")).strip():
            groups.setdefault(str(r["link"]).strip().rstrip("/").lower(), []).append(r)
    drop = set()
    for group in groups.values():
        spoken = [r for r in group if squash(str(r.get("name", ""))) in said]
        if len(group) > 1 and spoken:
            drop |= {id(r) for r in group if r not in spoken}
    return [r for r in resources if id(r) not in drop]


def fold_repo_links(resources: list) -> list:
    """Links inside one GitHub repo ('SKILL.md -> github.com/a/b/blob/main/SKILL.md') join that
    repo's line as "also:" links instead of being a line of their own. The repo's own link wins."""
    out, repos = [], {}
    for r in resources:
        link = str(r.get("link", "")).strip() if isinstance(r, dict) else ""
        m = GITHUB_REPO_RE.search(link)
        if not m:
            out.append(r)
            continue
        key = f"{m.group(1)}/{m.group(2).removesuffix('.git')}".lower()
        is_root = not link[m.end():].strip("/")
        main = repos.get(key)
        if main is None:
            repos[key] = r
            out.append(r)
            continue
        if is_root and str(main["link"]).rstrip("/") != link.rstrip("/"):   # the repo itself: it leads
            main.setdefault("also", []).insert(0, main["link"])
            main.update(name=r["name"], link=link)
        elif link.rstrip("/") not in [main["link"].rstrip("/"), *main.get("also", [])]:
            main.setdefault("also", []).append(link)
    return out


# 'Playwright CLI', 'Taste Skill', 'Claude Code GitHub': the tool is the name without the suffix
LINK_SUFFIX_RE = re.compile(
    r"[\s-]+(?:cli|skills?|plugins?|mcp(?:[\s-]+server)?|extension|github(?:[\s-]+repo(?:sitory)?)?|repo)$",
    re.I)


def tool_key(name: str) -> str:
    """One key per tool: no case, spaces, hyphens or suffixes like CLI/Skill/Plugin/MCP."""
    base = str(name).strip()
    while LINK_SUFFIX_RE.search(base):
        base = LINK_SUFFIX_RE.sub("", base)
    return squash(base) or squash(name)


# words that say nothing about which tool is meant: 'Alpaca Trading API' is Alpaca
GENERIC_NAME_WORDS = {"the", "of", "and", "for", "an", "to", "by", "with", "on", "in", "ai", "app",
                      "apps", "official", "website", "site", "tool", "tools", "platform", "api",
                      "apis", "trading", "skill", "skills", "repo", "repository", "guide", "setup",
                      "cli", "plugin", "plugins", "mcp", "server", "sdk", "docs", "github",
                      "extension"}


def main_words(name: str) -> list[str]:
    """The words that name the tool: no generic words, numbers or 1-2 letter bits."""
    return [w for w in (squash(w) for w in re.findall(r"[^\W_]+", str(name)))
            if len(w) >= 3 and not w.isdigit() and w not in GENERIC_NAME_WORDS]


def link_fits(name: str, link: str, shown: bool = False) -> bool:
    """The name's main words are in the link's domain or path: 'Google Summer of Code' fits
    summerofcode.withgoogle.com, not aitools.example.in. A name of only generic words
    ('AI Tools', 'Trading API') never fits. A wrong link is worse than none.
    shown=True is for a link in this reel's own text: one main word is enough when it starts a
    part of the link ('Claude Trader Skill' fits .../trader-skill), as the AI adds words."""
    words = main_words(name)
    if not words:
        return False
    parts = urlsplit(link)
    where = (parts.hostname or "").removeprefix("www.") + parts.path
    hay = squash(where)
    key = tool_key(name)
    if (len(key) >= 3 and key in hay) or all(w in hay for w in words):
        return True
    # 'starts a part', not 'is inside': 'get' must not fit .../target
    return shown and any(p.startswith(w) for p in re.findall(r"[a-z0-9]+", where.lower()) for w in words)


def in_text(link: str, squashed_text: str) -> bool:
    """The whole link (not only its site) is in the reel's text, compared squashed: OCR splits
    'trader-skill' on a line break. A GitHub link counts as shown when its repo is (the AI adds
    '.git' or '/tree/main')."""
    m = GITHUB_REPO_RE.search(link)
    if m:
        link = f"github.com/{m.group(1)}/{m.group(2).removesuffix('.git')}"
    bare = squash(re.sub(r"^https?://(www\.)?", "", link.lower()))
    return bool(bare) and bare in squashed_text


def drop_unfit_links(resources: list, source_text: str = "") -> list:
    """A link the AI put on a line is kept only when it fits the name. A link shown in the reel
    can belong to another line, or to the creator ('all my tools at ...'). Videos are left
    to the YouTube finder, which checks each one; catalog names get their link back later.
    A link written in full in the reel's text (caption, screen, speech) needs one main word
    (shown=True); one the AI built on a shown site needs them all."""
    squashed = squash(source_text)                        # OCR often splits URLs
    for r in resources:
        if not isinstance(r, dict):
            continue
        link, name = str(r.get("link", "")).strip(), str(r.get("name", ""))
        if link and not YOUTUBE_ID_RE.search(link) and not link_fits(name, link, in_text(link, squashed)):
            print(f'[{datetime.now():%Y-%m-%d %H:%M:%S}] link dropped by fit rule: "{name}" '
                  f'({urlsplit(link).hostname or "?"})'[:300], flush=True)
            r["link"] = ""
    return resources


def known_links() -> dict[str, str]:
    """tool_key -> link, from the catalog and from links saved in past notes (catalog wins).
    A past note's link is reused only when it fits the name (link_fits): a past note may hold
    a wrong link. A video link from a past note is never reused: it was copied unchecked onto a
    new note's line, and then the YouTube finder skipped that line."""
    aliases, entries, _ = catalog_maps()
    # a video link is not reused by name: the YouTube finder checks each video (see find_youtube_links)
    links = {tool_key(name): link for name, link, _, kind in all_tools()
             if link.startswith("http") and kind != "video" and link_fits(name, link)}
    for name, info in entries.values():
        if info.get("link"):
            links[tool_key(name)] = info["link"]
    for alias, name in aliases.items():
        target = links.get(tool_key(name))
        if target:
            links.setdefault(tool_key(alias), target)
    return links


def fill_known_links(resources: list, known: dict | None = None) -> list:
    """A resource with no link gets the link that past notes or the catalog already have."""
    todo = [r for r in resources if isinstance(r, dict) and not str(r.get("link", "")).strip()]
    if not todo:
        return resources
    try:
        known = known if known is not None else known_links()
    except (OSError, ValueError):                # unreadable folder or note: no reuse, note still saved
        return resources
    for r in todo:
        r["link"] = known.get(tool_key(r.get("name", "")), "")
    return resources


def drop_linkless_repeats(resources: list) -> list:
    """'Claude Code GitHub — No link found' next to a linked 'Claude Code' line: drop the empty one.
    The same tool twice with the same link (one filled from the catalog) is one line too."""
    linked = set()
    for r in resources:
        link = str(r.get("link", "")).strip() if isinstance(r, dict) else ""
        if link:
            linked.add(tool_key(r.get("name", "")))
            m = GITHUB_REPO_RE.search(link)
            if m:
                linked.add(tool_key(m.group(2).removesuffix(".git")))
    out, seen = [], set()
    for r in resources:
        if isinstance(r, dict):
            if not str(r.get("name", "")).strip():
                continue
            key, link = tool_key(r.get("name", "")), str(r.get("link", "")).strip().rstrip("/").lower()
            if (not link and key in linked) or (link and (key, link) in seen):
                continue
            seen.add((key, link))
        out.append(r)
    return out


def collapse_repeats(text: str) -> str:
    """Whisper sometimes loops: the same sentence again and again, or the whole text twice.
    Keep one copy."""
    sentences = re.split(r"(?<=[.!?])\s+", text.strip())
    kept = [s for n, s in enumerate(sentences) if n == 0 or s != sentences[n - 1]]
    words = " ".join(kept).split()
    for size in range(4, len(words) // 2 + 1):       # 4+ words: "no no no" is real speech
        if len(words) % size == 0 and words == words[:size] * (len(words) // size):
            return " ".join(words[:size])
    return " ".join(kept)


# ---- GitHub repo detection ------------------------------------------------

GITHUB_REPO_RE = re.compile(r"github\.com/([A-Za-z0-9-]+)/([A-Za-z0-9_.-]+)", re.I)
INSTALL_CMD_RE = re.compile(
    r"npx\s+(?:-y\s+)?skills\s+add\s+([A-Za-z0-9-]+)/([A-Za-z0-9_.-]+)((?:\s+--skill\s+[\w-]+)*)",
    re.I)
# A repo found only by name search must be this popular, so a small personal
# repo with the same name (e.g. a 68-star "claude-code-setup") isn't linked by mistake.
# Repos shown in the video or caption, or in an install command, don't need this.
MIN_SEARCH_STARS = 300
WEAK_MATCH_STARS = 2000       # name only contains the tool name: linked, but marked (unverified)
# Repos from these orgs (or an org named like the tool) match on the name alone
OFFICIAL_ORGS = {"microsoft", "anthropics", "openai", "google", "google-gemini", "vercel", "facebook",
                 "meta-llama", "huggingface", "ollama", "remotion-dev", "n8n-io", "github", "aws",
                 "nvidia", "langchain-ai", "supabase", "cloudflare"}
GENERIC_WORDS = r"\b(github|repo|repository|plugin|skill|tool|library|framework|the|app)\b"
# AI brands the AI adds to a name: 'Claude Trader Skill' is the trader-skill repo
BRAND_WORDS = {"claude", "anthropic", "openai", "chatgpt", "gpt", "gemini", "codex", "copilot"}
REPO_WORD_RE = re.compile(r"[\s-]+(?:github(?:[\s-]+repo(?:sitory)?)?|repo(?:sitory)?)$", re.I)


def squash(text: str) -> str:
    """'Claude mem' -> 'claudemem', 'claude-mem' -> 'claudemem' (for comparing names)."""
    return re.sub(r"[^a-z0-9]", "", text.lower())


def github_request(path: str, params: dict | None = None) -> tuple[int, dict | None]:
    """Call the GitHub API: (HTTP status, JSON). Status 0 = network problem."""
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "reel-notes-bot"}
    if GITHUB_TOKEN:
        headers["Authorization"] = f"Bearer {GITHUB_TOKEN}"
    try:
        r = requests.get("https://api.github.com" + path, params=params,
                         headers=headers, timeout=10)
        return r.status_code, (r.json() if r.status_code == 200 else None)
    except (requests.RequestException, ValueError):
        return 0, None


def repo_fields(d: dict) -> dict:
    """What we keep about a repo: link, stars, description, last update, archived, licence."""
    licence = (d.get("license") or {}).get("spdx_id") or ""
    return {"link": d["html_url"], "stars": d.get("stargazers_count", 0),
            "description": (d.get("description") or "").strip(),
            "updated": (d.get("pushed_at") or "")[:10],
            "archived": bool(d.get("archived")),
            "license": "" if licence == "NOASSERTION" else licence}


def repo_info(owner: str, name: str) -> dict | None:
    """Repo details for owner/name. {'missing': True} if GitHub says it doesn't exist
    (wrong link), None if GitHub couldn't be asked (offline, rate limit)."""
    name = name.rstrip(".,;:)!?]").removesuffix(".git")   # 'repo.' at the end of a sentence
    status, d = github_request(f"/repos/{owner}/{name}")
    if status == 200 and d and "html_url" in d:
        return repo_fields(d)
    if status == 404:
        return {"missing": True}
    # Fallback: the same repo through the search API (422 = no such repo)
    status, found = github_request("/search/repositories", {"q": f"repo:{owner}/{name}"})
    if status == 422:
        return {"missing": True}
    items = (found or {}).get("items", [])
    return repo_fields(items[0]) if items else None


def find_repo(name: str, source_text: str) -> dict | None:
    """Find the GitHub repo for a tool name. Only accepts a confident match,
    otherwise returns None and the note keeps a GitHub search link."""
    key = squash(re.sub(GENERIC_WORDS, "", name.lower()))
    if len(key) < 3:
        log_repo_lookup(name, [], 0, "skipped: name too short")
        return None
    joined = re.sub(r"\s*([/.])\s*", r"\1", source_text)  # OCR splits URLs; join them
    # 1) An install command in the video/caption, e.g.
    #    "npx skills add benjitaylor/skills --skill stageshow"
    for owner, repo, skills in INSTALL_CMD_RE.findall(joined):
        names = [squash(repo)] + [squash(s) for s in re.findall(r"--skill\s+([\w-]+)", skills)]
        if any(len(n) >= 3 and (key == n or key in n or n in key) for n in names):
            info = repo_info(owner, repo)
            if info and not info.get("missing"):
                log_repo_lookup(name, [], 0, f"found {owner}/{repo} (install command in the reel)")
                return info
    # 2) A github.com/owner/repo link shown in the video or written in the caption
    #    A full match first; then one main word that starts a part of the repo's name
    #    ('Claude Trader Skill' -> trader-skill), as the AI adds words. The owner is not used.
    shown = GITHUB_REPO_RE.findall(joined)
    fits = (lambda repo, r: len(r) >= 3 and (key in r or r in key),
            lambda repo, r: link_fits(name, "/" + repo.removesuffix(".git"), shown=True))
    for fit in fits:
        for owner, repo in shown:
            if fit(repo, squash(repo.removesuffix(".git"))):
                info = repo_info(owner, repo)
                if info and not info.get("missing"):
                    log_repo_lookup(name, [], 0, f"found {owner}/{repo} (shown in the reel)")
                    return info
    # 3) GitHub search: the repo name must match the tool name exactly, AND have at
    #    least MIN_SEARCH_STARS stars, so a tiny unrelated repo with the same name
    #    (e.g. a 5-star "StageShow") isn't picked by mistake
    #    or come from an official org. Only the tool name is sent, never note text.
    #    Searches, in order: the full name ('Trader Skill'), the name without brand words
    #    ('Claude Trader Skill' -> 'Trader Skill'), the name without its suffix ('Image2Code').
    key = tool_key(re.sub(GENERIC_WORDS, "", name, flags=re.I)) or key
    full = REPO_WORD_RE.sub("", name.strip()) or name.strip()
    rest = [w for w in full.split() if squash(w) not in BRAND_WORDS]
    loose = LINK_SUFFIX_RE.sub("", full) or full
    # a skill is a repo named like the skill: 'Trader Skill' is not the 'trader' app
    by_stars = loose == full or not re.search(r"skills?$", full, re.I)
    # the full name is searched only when the suffix matters (a skill): GitHub allows 10 searches a minute
    queries = list(dict.fromkeys([*([full] if not by_stars or loose == full else []),
                                  *([" ".join(rest)] if 2 <= len(rest) < len(full.split()) else []), loose]))
    tried, count, rejected = [], 0, []
    for query in queries:
        tried.append(query)
        status, found = github_request("/search/repositories",
                                       {"q": f"{query} in:name", "sort": "stars", "per_page": 10})
        if status != 200:
            reason = "GitHub rate limit" if status in (403, 429) else "network problem" if status == 0 \
                else f"GitHub error {status}"
            log_repo_lookup(name, tried, count, f"stopped: {reason}")
            return None
        items = (found or {}).get("items", [])
        count += len(items)
        for item in items:
            stars, owner = item.get("stargazers_count", 0), (item.get("owner") or {}).get("login", "")
            repo, trusted = item.get("name", ""), owner.lower() in OFFICIAL_ORGS
            # the owner never counts; the suffix-less search ('Trader') is never an exact match
            exact = (query != loose or loose == full) and squash(repo) == squash(query)
            tool = query == loose and tool_key(repo) == key
            if not (exact or tool):
                continue
            if stars >= MIN_SEARCH_STARS and (exact or by_stars) or trusted or squash(owner) in (key, squash(query)):
                log_repo_lookup(name, tried, count, f"found {owner}/{repo} "
                                f"({'exact name' if exact else 'tool name'}, {stars} stars)")
                return repo_fields(item)
            rejected.append(f"{owner}/{repo} ({stars} stars"
                            + (", a skill name needs a skill repo)" if stars >= MIN_SEARCH_STARS else ")"))
        if query == loose and by_stars:
            for item in items:                       # weak: the name only contains the tool's name
                if key in squash(item.get("name", "")) and item.get("stargazers_count", 0) >= WEAK_MATCH_STARS:
                    log_repo_lookup(name, tried, count, f"found {item.get('name')} (weak: name contains it, "
                                    f"{item.get('stargazers_count')} stars, unverified)")
                    return {**repo_fields(item), "unverified": True}
    log_repo_lookup(name, tried, count, "no match" + (": rejected " + ", ".join(rejected[:3]) if rejected
                                                      else f": no repo named like it with {MIN_SEARCH_STARS}+ stars"))
    return None


def log_repo_lookup(name: str, queries: list, candidates: int, result: str) -> None:
    """One line per GitHub repo lookup: the name, the searches, how many repos came back, the result.
    Only tool and repo names, never note text."""
    tried = ", ".join(f'"{q}"' for q in queries) or "none"
    print(f'[{datetime.now():%Y-%m-%d %H:%M:%S}] repo lookup: "{name}" searched {tried}; '
          f'{candidates} candidates; {result}'[:500], flush=True)


# Words that show the video is really about code you can download. Plain "GitHub"
# isn't enough: roadmaps say "learn Git/GitHub" without pointing to a repo.
CODE_HINT_RE = re.compile(
    r"github\.com/|open[\s-]?source|\bon github\b|\b(?:the |this |my |our )repo(?:sitory)?\b|"
    r"\bnpx\b|npm (?:i|install)\b|pip install|git clone|brew install|uvx?\s|"
    r"\b(?:plugins?|mcp(?: servers?)?|cli)\b", re.I)

# Learning resources (courses, docs, tutorials) are websites, not repos
COURSE_RE = re.compile(
    r"\b(?:course|courses|tutorials?|guide|documentation|docs|learn|academy|"
    r"specialization|getting started|lessons?|skills|bootcamp|textbook|book|youtube)\b"
    r"|^(?:github|git)$", re.I)


def mentions_code(source_text: str) -> bool:
    return bool(CODE_HINT_RE.search(source_text or ""))


def enrich_with_github(resources: list, category: str, source_text: str) -> list:
    """Add real GitHub links, stars and descriptions to resources.
    A GitHub search only runs when the video/caption talks about code (GitHub,
    open source, install commands...). Otherwise common names like "Settings"
    or "Muse" would match a random popular repo."""
    code = mentions_code(source_text)
    for r in resources:
        if not isinstance(r, dict):
            continue
        link, name = str(r.get("link", "")).strip(), str(r.get("name", ""))
        if not link and category in ("tech", "programming"):    # say why a lookup did not run
            skip = ("the name is not in the reel (unverified)" if r.get("unverified") else
                    "the reel does not talk about code" if not code else
                    "a course or docs name" if COURSE_RE.search(name) else "")
            if skip:
                log_repo_lookup(name, [], 0, f"skipped: {skip}")
        if r.get("unverified"):
            continue                            # no GitHub lookup for a name the video never said
        m = GITHUB_REPO_RE.search(link)
        if m:                                   # already a repo link: check it's real
            info = repo_info(m.group(1), m.group(2))
        elif not link and category in ("tech", "programming") and code and not COURSE_RE.search(name):
            info = find_repo(name, source_text)
        else:
            info = None
        if info and info.get("missing"):
            r["missing"] = True                 # keep the link, but warn it may be wrong
        elif info:
            r.update(info)
    return resources


# ---- YouTube links for videos a reel mentions ------------------------------------------------
# A small local AI step lists the videos a reel names. Only their titles and creators go to
# YouTube search, never note text.

YOUTUBE_MAX_SEARCHES = 6      # per note
YOUTUBE_RESULTS = 5           # results looked at per search
YOUTUBE_MATCH = 0.85          # title (and channel) likeness needed; below it: "No link found"
NET_TIMEOUT = 10              # seconds, the same as the GitHub lookups
WATCH_RE = re.compile(r"\bwatch\b", re.I)


def youtube_search(query: str) -> list[dict]:
    """yt-dlp search, nothing downloaded: [{'id', 'title', 'channel', 'duration', ...}]."""
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "noprogress": True, "skip_download": True,
            "extract_flat": True, "socket_timeout": NET_TIMEOUT}
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(f"ytsearch{YOUTUBE_RESULTS}:{query}", download=False) or {}
    return [e for e in info.get("entries") or [] if e]


YOUTUBE_CACHE_SECONDS = 3600      # the same search within an hour is answered from memory
_youtube_cache: dict[str, tuple[float, list]] = {}


def cached_youtube_search(query: str) -> list[dict]:
    """youtube_search, but each query goes out once an hour: a redo, /relink or a note read
    again while links were looked up must not search the same line again and again."""
    key = " ".join(query.lower().split())
    hit = _youtube_cache.get(key)
    if hit and time.monotonic() - hit[0] < YOUTUBE_CACHE_SECONDS:
        return hit[1]
    results = youtube_search(query)              # a failed search raises: it is not remembered
    _youtube_cache[key] = (time.monotonic(), results)
    return results


YOUTUBE_OVERLAP = 0.5        # title likeness enough when the on-screen length matches too
YOUTUBE_SURE = 0.95          # near-exact title: on the right channel, a wrong length only marks it unverified
# words a card title can add to a Resources name and still be the same video
TITLE_FILLER = {"the", "a", "an", "this", "is", "that", "video", "talk", "full", "official", "ted", "tedx", "by"}
CHANNEL_FILLER_RE = re.compile(r"(?:official|vevo|tv|channel)+$")      # on a squashed name


def _norm_title(s: str) -> str:
    return " ".join(re.sub(r"[^a-z0-9]+", " ", s.lower()).split())


def _title_score(title: str, full: str, names: tuple = ()) -> float:
    """Likeness of `title` to a YouTube title, also tried without brackets, the channel or
    creator name, and per '|' part: 'Rick Astley - Song (Official Video) | Hits'."""
    bare = re.sub(r"[(\[].*?[)\]]", " ", full)
    for name in names:
        bare = re.sub(re.escape(name), " ", bare, flags=re.I) if name else bare
    return max(difflib.SequenceMatcher(None, _norm_title(title), _norm_title(t)).ratio()
               for t in (full, bare, *bare.split("|")))


def parse_length(value) -> int:
    """'17:51' -> 1071, '3:35:37' -> 12937, '754' -> 754; anything else -> 0."""
    text = str(value if value is not None else "").strip()
    if text.isdigit():
        return int(text)
    m = re.fullmatch(r"(?:(\d+):)?(\d{1,2}):(\d{2})", text)
    return int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3)) if m else 0


def youtube_video_info(video_id: str) -> dict:
    """A video's page info, looked up by its ID only, nothing downloaded. {} when it can't be read."""
    import yt_dlp
    opts = {"quiet": True, "no_warnings": True, "noprogress": True, "skip_download": True,
            "socket_timeout": NET_TIMEOUT}
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            return ydl.extract_info(f"https://www.youtube.com/watch?v={video_id}", download=False) or {}
    except Exception:                            # timeout, offline, yt-dlp error
        return {}


def youtube_duration(video_id: str) -> int:
    """A video's length read from its page. 0 when it can't be read."""
    try:
        return int(youtube_video_info(video_id).get("duration") or 0)
    except (TypeError, ValueError):
        return 0


def youtube_title(video_id: str) -> str:
    """A video's own title read from its page. "" when it can't be read."""
    return str(youtube_video_info(video_id).get("title") or "")


def _same_length(shown: int, length: int) -> bool:
    return bool(shown and length) and abs(shown - length) <= max(2, 0.02 * shown)


def _channel_key(name: str) -> str:
    """'RickAstleyVEVO' -> 'rickastley', 'Naval Official' -> 'naval'."""
    key = squash(name)
    return CHANNEL_FILLER_RE.sub("", key) or key


def _same_channel(creator: str, channel: str) -> bool:
    """'Naval Ravikant' ~ 'Naval', 'Rick Astley' ~ 'RickAstleyVEVO'. Only the same name, or the
    channel inside the creator's name: 'Steve Cutts Fans' and 'Mark Rober' (for 'Mark') fail."""
    a, b = _channel_key(creator), _channel_key(channel)
    return bool(a and b) and (a == b or (len(b) >= 4 and b in a))


def youtube_match(title: str, creator: str = "", channel: str = "", duration: int = 0) -> dict | None:
    """The YouTube video with this title, or None. Never a guess: a failed or slow search is None
    too, so the note keeps "No link found". `channel` and `duration` are what the reel shows on
    screen. A result is taken only when
    (a) its length is the on-screen length (2 s or 2%) and the title overlaps (0.5, or one inside
        the other), or
    (b) the title matches (0.85) and the channel is the on-screen channel, else the creator's.
    An on-screen channel that differs always rejects: a channel named after the speaker is no proof.
    An on-screen length that differs rejects too, unless the title is near-exact (0.95) and the
    channel is the on-screen one (else the creator's): then the link is kept with "verified": False.
    Several pass: verified first, then same length, then the on-screen channel, then the closest title."""
    stamp = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] youtube:"
    try:
        results = cached_youtube_search(f"{creator or channel} {title}".strip())
    except Exception as exc:                     # timeout, offline, yt-dlp error
        print(f"{stamp} search skipped: {exc!r}"[:300], flush=True)
        return None
    best, best_key, why = None, None, ""
    for e in results:
        if not e.get("id"):
            continue
        names = [str(e.get(k) or "").strip().lstrip("@") for k in ("channel", "uploader", "uploader_id")]
        got = next((n for n in names if n), "")
        full = str(e.get("title", ""))
        length = int(e.get("duration") or 0) or (youtube_duration(e["id"]) if duration else 0)
        score = _title_score(title, full, (got, creator, channel))
        a, b = _norm_title(title), _norm_title(full)
        same_len = _same_length(duration, length)
        on_screen = bool(channel) and any(_same_channel(channel, n) for n in names if n)
        verified = True
        if duration and length and not same_len:
            ok, reason = False, f"length {format_length(length)} is not {format_length(duration)}"
            # the AI can pair a card with the wrong on-screen length: a near-exact title on the
            # right channel is kept, marked unverified
            own = on_screen if channel else bool(creator) and any(_same_channel(creator, n) for n in names if n)
            if score >= YOUTUBE_SURE and own:
                ok, verified = True, False
        elif channel and not on_screen and same_len:  # a re-upload of the same length elsewhere
            ok, reason = False, f'channel "{got}" is not "{channel}"'
        elif same_len and (score >= YOUTUBE_OVERLAP or (a and b and (a in b or b in a))):
            ok, reason = True, ""
        elif score < YOUTUBE_MATCH:
            ok, reason = False, "title too different"
        elif channel:
            ok, reason = on_screen, f'channel "{got}" is not "{channel}"'
        elif creator:
            ok = any(_same_channel(creator, n) for n in names if n)
            reason = f'channel "{got}" is not "{creator}"'
        else:
            ok, reason = True, ""
        key = (ok, verified, same_len, on_screen, score)
        if best_key is None or key > best_key:
            best, best_key, why = {**e, "channel": got, "duration": length}, key, reason
    shown = f'on screen "{channel}" {format_length(duration) if duration else "?"}'
    found = (f'best "{best.get("title", "")}" ({best["channel"]}, '
             f'{format_length(best["duration"]) if best["duration"] else "?"}), score {best_key[-1]:.2f}: {why}'
             if best else "no results")
    if best and best_key[0]:
        if not best_key[1]:
            print(f'{stamp} unverified: "{title}" by "{creator}", {shown}; {found}'[:500], flush=True)
        return {"link": f"https://www.youtube.com/watch?v={best['id']}", "channel": best["channel"],
                "duration": best["duration"], "verified": best_key[1], "score": best_key[-1]}
    print(f'{stamp} not found: "{title}" by "{creator}", {shown}; {found}'[:500], flush=True)
    return None


def _same_video_title(a: str, b: str, names: tuple = ()) -> bool:
    """'Happiness' ~ 'This is happiness', 'Learning how to learn' ~ 'Learning how to learn |
    Barbara Oakley | TEDx'. 'Claude Code' is not 'Claude Code in 10 minutes': only filler words,
    the creator or the channel may be extra."""
    if max(_title_score(a, b, names), _title_score(b, a, names)) >= YOUTUBE_MATCH:
        return True
    short, long = sorted((_norm_title(a), _norm_title(b)), key=len)
    if len(short) < 4 or f" {short} " not in f" {long} ":
        return False
    extra = set(f" {long} ".replace(f" {short} ", " ", 1).split())
    return not extra - TITLE_FILLER - {w for n in names for w in _norm_title(n).split()}


def _youtube_level(r: dict) -> int:
    """How sure a line's link is: 0 none, 1 an unchecked YouTube link, 2 a finder link marked
    unverified, 3 a verified finder link. Any other link is not the finder's: -1."""
    link = str(r.get("link", "")).strip()
    if not link:
        return 0
    if not YOUTUBE_ID_RE.search(link):
        return -1
    return 1 if not r.get("channel") else 2 if r.get("unverified") else 3


def find_youtube_links(resources: list, videos: list[dict], recheck: bool = False) -> tuple[int, int]:
    """Each video {title, creator, channel, duration} is paired with a Resources line that has no
    link or a YouTube link not yet verified: by title (containment or likeness), else the first such
    line that names its creator. The search result replaces the old link only when it is surer.
    recheck (/relink): verified lines are searched too (see _clearly_better).
    Returns (searched, linked). At most YOUTUBE_MAX_SEARCHES searches per note."""
    searched = linked = 0
    stamp = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] youtube:"
    open_lines = [r for r in resources if isinstance(r, dict) and 0 <= _youtube_level(r) < (4 if recheck else 3)]
    cards = [(fix_names(str(v.get("title", ""))).strip(), fix_names(str(v.get("creator") or "")).strip(), v)
             for v in videos]
    pairs = {}                                   # every title first: a creator's other card can't take its line
    for n, (title, who, v) in enumerate(cards):
        r = next((r for r in open_lines if _same_video_title(
            title, fix_names(str(r.get("name", ""))), (who, str(v.get("channel") or "")))), None)
        if r is not None:
            pairs[n] = r
            open_lines.remove(r)
    for n, (title, who, v) in enumerate(cards):
        if n not in pairs and len(squash(who)) >= 4:   # the title was written another way: the line names the creator
            r = next((r for r in open_lines
                      if squash(who) in squash(f'{r.get("name", "")} {r.get("creator", "")}')), None)
            if r is not None:
                pairs[n] = r
                open_lines.remove(r)
    for n, (title, who, v) in enumerate(cards):
        r = pairs.get(n)
        if r is None:
            print(f'{stamp} not found: "{title}" by "{who}"; no resource line with that title'[:400], flush=True)
            continue
        if searched >= YOUTUBE_MAX_SEARCHES:
            break
        searched += 1
        creator = who or fix_names(str(r.get("creator") or "")).strip()
        hit = youtube_match(title, creator, str(v.get("channel") or "").strip(), parse_length(v.get("duration")))
        if not hit:
            continue
        verified, score = hit.pop("verified"), hit.pop("score")
        old = YOUTUBE_ID_RE.search(str(r.get("link", "")))
        if _youtube_level(r) == 3:               # a verified line: only a clearly better video replaces it
            if not (old and old.group(1) in hit["link"]) and verified and \
                    _clearly_better(title, (creator, r.get("channel", ""), v.get("channel") or ""),
                                    old.group(1), hit["link"][-11:], score, stamp):
                r.update(hit, unverified=False)
                linked += 1
        elif (old and old.group(1) in hit["link"]) or (3 if verified else 2) > _youtube_level(r):
            r.update(hit, unverified=not verified)
            linked += 1
    return searched, linked


YOUTUBE_BETTER = 0.2         # a verified link is replaced only when the new title fits this much better


def _clearly_better(title: str, names: tuple, old_id: str, new_id: str, new_score: float, stamp: str) -> bool:
    """A line's verified link vs a new search result for the same card title. The new video wins only
    when its title is near-exact (0.95) and fits clearly better than the old video's own title (read
    by its ID). An unreadable old title keeps the old link. Logs IDs and scores, never note text."""
    if new_score < YOUTUBE_SURE:
        return False
    old_title = youtube_title(old_id)
    if not old_title:
        return False
    old_score = _title_score(title, old_title, names)
    if new_score - old_score < YOUTUBE_BETTER:
        return False
    print(f"{stamp} replaced {old_id} -> {new_id}, title score {old_score:.2f} -> {new_score:.2f}", flush=True)
    return True


def mark_unchecked_youtube(resources: list, source_text: str) -> list:
    """A YouTube link the finder did not set or check (the note AI wrote it, or it came from an old
    note) is shown '(unverified)', unless the reel itself shows that video's link."""
    for r in resources:
        m = YOUTUBE_ID_RE.search(str(r.get("link", ""))) if isinstance(r, dict) else None
        if m and not r.get("channel") and m.group(1) not in (source_text or ""):
            r["unverified"] = True
    return resources


VIDEO_HINT_RE = re.compile(
    r"youtube|youtu\.be|\bvideos?\b|\bwatch(?:ed|ing)?\b|\bted\b|\btalks?\b|\bpodcasts?\b|\bdocumentar", re.I)
VIDEO_PROMPT = """List the YouTube videos or talks that the text below names by title, so I can find them.
"title" = the title, copied as it is written or said. "creator" = the person who made it or speaks
in it, or "" if the text does not say. "channel" = the YouTube channel name shown with the video,
copied as written, or "". "duration" = the video length shown with it, like "17:51" or "3:35:37",
or "". Only videos the text really names. If you are not sure, use [].
Return ONLY JSON: {"videos": [{"title": "...", "creator": "...", "channel": "...", "duration": "..."}]}

TEXT:
<<TEXT>>
"""
VIDEO_SCHEMA = _obj({"videos": {"type": "array", "items": _obj(
    {"title": _STR, "creator": _STR, "channel": _STR, "duration": _STR})}})


def link_youtube_videos(resources: list, text: str, recheck: bool = False) -> list:
    """A small local AI step lists the videos the text names, then find_youtube_links searches
    them. Writes one bot.log line: what was found, or why it was skipped."""
    stamp = f"[{datetime.now():%Y-%m-%d %H:%M:%S}] youtube:"
    if not any(isinstance(r, dict) and 0 <= _youtube_level(r) < (4 if recheck else 3) for r in resources):
        print(f"{stamp} skipped: no resource without a checked link", flush=True)
        return resources
    if not VIDEO_HINT_RE.search(text or ""):
        print(f"{stamp} skipped: the text names no video", flush=True)
        return mark_unchecked_youtube(resources, text)
    try:
        data = ask_ollama_json(VIDEO_PROMPT.replace("<<TEXT>>", text), VIDEO_SCHEMA, timeout=ASK_TIMEOUT)
    except requests.RequestException as exc:
        print(f"{stamp} skipped: the AI step failed ({exc.__class__.__name__})", flush=True)
        return mark_unchecked_youtube(resources, text)
    found = data.get("videos") if isinstance(data.get("videos"), list) else []
    videos = [v for v in found if isinstance(v, dict) and str(v.get("title", "")).strip()]
    lengths = card_lengths([str(v["title"]) for v in videos], text)
    for v, near in zip(videos, lengths):
        said = parse_length(v.get("duration"))
        v["duration"] = said if said in near else 0     # a length from another card is no proof
        print(f'{stamp} lengths near "{v["title"]}": {", ".join(map(format_length, near)) or "none"}; '
              f'AI said {format_length(said) if said else "none"}, used {format_length(v["duration"]) if v["duration"] else "none"}'[:400],
              flush=True)
    searched, linked = find_youtube_links(resources, videos, recheck)
    print(f"{stamp} extracted {len(videos)}, searched {searched}, linked {linked}", flush=True)
    return mark_unchecked_youtube(resources, text)


LENGTH_RE = re.compile(r"(?<![\d:])(?:\d{1,2}:)?\d{1,2}:\d{2}(?![\d:])")
CARD_LINES = 2               # a length belongs to a card when it is this many lines from the card's title
CARD_LINE_MAX = 120          # longer lines are speech, not an on-screen card


def card_lengths(titles: list[str], text: str) -> list[list[int]]:
    """For each card title, the on-screen lengths in its own text block: at most CARD_LINES lines
    from a line of the title, and not as near to another card's title. OCR loses the layout,
    so a length the AI paired with a card from further away is not trusted."""
    lines = [_norm_title(ln) for ln in (text or "").splitlines()]

    def title_rows(title: str) -> list[int]:
        t = _norm_title(title)
        return [i for i, ln in enumerate(lines)     # a wrapped title is on two lines: part of it
                if t and len(ln) <= CARD_LINE_MAX     # the transcript is one long line, not a card
                and (ln == t or (len(ln) >= 8 and ln in t) or (len(t) >= 4 and t in ln))]

    rows = [title_rows(t) for t in titles]
    out: list[list[int]] = [[] for _ in titles]
    for i, raw in enumerate((text or "").splitlines()):
        near = [n for n, r in enumerate(rows) if any(abs(i - j) <= CARD_LINES for j in r)]
        if len(near) != 1:
            continue                              # no card near, or between two cards: not trusted
        card = near[0]
        out[card] += [parse_length(m) for m in LENGTH_RE.findall(raw) if parse_length(m) not in out[card]]
    return out


def add_watch_link(text: str, resources: list) -> str:
    """'Watch X by Y' -> 'Watch X by Y: <YouTube link>' for a video found on YouTube."""
    if not WATCH_RE.search(text):
        return text
    for r in resources:
        if isinstance(r, dict) and "channel" in r and r.get("link") and not r.get("unverified") \
                and r["link"] not in text \
                and squash(str(r.get("name", ""))) in squash(text):
            return f"{text.rstrip()}: {r['link']}"
    return text


def format_length(seconds: int) -> str:
    h, m, s = seconds // 3600, seconds % 3600 // 60, seconds % 60
    return f"{h}:{m:02}:{s:02}" if h else f"{m}:{s:02}"


STALE_DAYS = 365


def repo_warnings(r: dict, today: date | None = None) -> list[str]:
    """Health warnings for a repo resource."""
    if r.get("missing"):
        return ["⚠️ repo not found: this link may be wrong"]
    warnings = []
    if r.get("archived"):
        warnings.append("⚠️ archived: no longer maintained")
    updated = r.get("updated", "")
    if updated:
        try:
            last = date.fromisoformat(updated)
            if ((today or date.today()) - last).days > STALE_DAYS:
                warnings.append(f"⚠️ no updates for over a year (last: {last:%b %Y})")
        except ValueError:
            pass
    return warnings


def format_stars(n: int) -> str:
    return f"{n / 1000:.1f}k".replace(".0k", "k") if n >= 1000 else str(n)


def drop_invented_links(resources: list, source_text: str) -> list:
    """Remove URLs whose website never appeared in the video (the AI made them up).

    The resource stays; resource_line() then adds a search link instead.
    """
    squashed = re.sub(r"\s+", "", source_text.lower())  # OCR often splits URLs
    for r in resources:
        if not isinstance(r, dict):
            continue
        link = str(r.get("link", "")).strip()
        domain = re.sub(r"^https?://(www\.)?", "", link.lower()).split("/")[0]
        if domain and domain not in squashed:
            r["link"] = ""
    return resources


def mark_unverified_names(resources: list, source_text: str) -> list:
    """Flag tool/plugin names that are not in the transcript, OCR or caption.

    The AI can invent names. resource_line() then shows them as '(unverified)'.
    A name whose main words the reel says is not invented: 'Alpaca Trading API' when the
    reel says 'Alpaca' only adds generic words.
    """
    squashed = squash(source_text)              # 'claude-mem' matches 'Claude mem'
    said = set(main_words(source_text))         # whole words: 'pro' is not in 'professional'
    for r in resources:
        if not isinstance(r, dict):
            continue
        name = str(r.get("name", ""))
        words = main_words(name)
        if squash(name) not in squashed and not (words and all(w in said for w in words)):
            r["unverified"] = True
    return resources


# 'strix.ai/docs', 'github.com/a/b', 'www.nas.com': no spaces, a dot, a real ending
BARE_DOMAIN_RE = re.compile(r"^(?:www\.)?[a-z0-9-]+(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?:[/?#]\S*)?$", re.I)


def resource_line(r, category: str = "") -> str:
    """Name + link. If there's no real URL, add a search link:
    GitHub when the video talks about code, Google for everything else."""
    if not isinstance(r, dict):
        return str(r)
    name = str(r.get("name", "")).strip()
    link = str(r.get("link", "")).strip()
    if link and not link.lower().startswith("http") and BARE_DOMAIN_RE.match(link):
        link = "https://" + link                  # 'strix.ai/docs' is a real link
    if not link.lower().startswith("http"):
        link = "— No link found"                 # no search link: it often led to the wrong thing
    if r.get("unverified"):
        name += " (unverified)"
    line = f"{name} {link}".strip()
    if r.get("channel"):                          # a YouTube video (see find_youtube_links)
        line += f" · {r['channel']}" + (f" · {format_length(int(r['duration']))}" if r.get("duration") else "")
    if r.get("also"):                             # links inside the same repo (see fold_repo_links)
        line += " · also: " + ", ".join(r["also"])
    if "stars" in r:
        line += f"  ⭐ {format_stars(int(r['stars']))}"
        extra = []
        if r.get("updated"):
            extra.append(f"updated {date.fromisoformat(r['updated']):%b %Y}")
        if "license" in r:
            extra.append(r["license"] or "no licence")
        if extra:
            line += " · " + " · ".join(extra)
    warnings = repo_warnings(r)
    if warnings:
        line += "  " + "  ".join(warnings)
    if r.get("description"):
        desc = r["description"]
        line += " — " + (desc if len(desc) <= 100 else desc[:97] + "...")
    return line


def slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "reel"


def save_note(data: dict, transcript: str, screen: str, source: str,
              language: str = "en", caption: str = "", saved_at: datetime | None = None,
              keep_existing: bool = True) -> Path:
    """Write the note. `saved_at` keeps an older date (used by /redo fast).
    A note with the same file name is never overwritten (the new one gets _2, _3...)."""
    now = saved_at or datetime.now()
    name = f"{now:%Y-%m-%d_%H%M}_{slugify(data['title'])}.md"

    lines = [
        f"# {data['title']}",
        "",
        f"- Date: {now:%Y-%m-%d %H:%M}",
        f"- Type: {data['category']}",
        tags_line(data.get("tags", [])),
        f"- Source: {source or '-'}",
        *(["- Download: used sign-in"] if data.get("used_sign_in") else []),
        *([f"- Creator: {data['creator']}"] if data.get("creator") else []),
        f"- Language: {language}" + (" (translated to English)" if language != "en" else ""),
        *([f"- Slides: {slide_summary(data)}"] if slide_total(data) > 1 else []),
        "",
        "## Summary",
        data["summary"],
        "",
        *motivation_lines(data),
    ]
    kind = data["category"]
    if kind == "communication":
        lines += ["## Phrases to use", *[f"- {p}" for p in data.get("phrases", [])], "",
                  "## Techniques", *[f"- {p}" for p in data["key_points"]], "",
                  *examples_lines(data), *claims_lines(data), *creator_offer_lines(data)]
    elif kind == "finance":
        lines += ["## Named", *[f"- {n}" for n in data.get("named", [])], "",
                  "## Check this", data.get("check_this") or "-", ""]
    elif kind == "world-news":
        lines += ["## Countries", *[f"- {c}" for c in data.get("countries", [])], "",
                  "## Watch next", data.get("watch_next") or "-", ""]
    elif kind == "fitness":        # the habit is plain text (no "- [ ]"): never a to-do
        lines += ["## Workout", *[f"- {m}" for m in data.get("workout", [])],
                  *([f"- Rounds: {data['rounds']}"] if data.get("rounds") else []), "",
                  "## Habit to try", data.get("try_habit") or "-", "",
                  "## Check this", data.get("check_this") or "-", ""]
    elif kind != "funny":          # a funny note is the summary and the transcript only
        lines += [*claims_lines(data), *creator_offer_lines(data),
                  "## Key points", *[f"- {p}" for p in data["key_points"]], "",
                  *examples_lines(data),
                  "## Resources", *[f"- {resource_line(r, kind)}" for r in data["resources"]], ""]
    if kind != "funny" and (kind not in NEWS_KINDS or data["action_items"]):
        lines += ["## Action items", *[action_line(a) for a in data["action_items"]], "",
                  *other_ideas_lines(data)]
    lines = mark_bad_links("\n".join(lines))[0].split("\n")   # before the transcript: the bot's links only
    lines += [
        "## Transcript",
        transcript or "(no speech)",
        "",
        "## On-screen text",
        *fenced(screen or "(none)"),
        "",
    ]
    if caption:
        lines += ["## Post caption", caption, ""]
    return write_note_file(name, "\n".join(lines), keep_existing)


MAX_VIDEOS = 10                       # most slides taken from one carousel post
MAX_MINUTES = int(os.getenv("MAX_MINUTES", "10"))  # longest video accepted (YouTube etc.)
VIDEO_EXTS = {".mp4", ".mkv", ".webm", ".mov", ".m4v"}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".heic"}


def slide_position(p: Path) -> int:
    """item_3.mp4 -> 3 (a single reel is 'item_NA' -> 0)."""
    n = p.stem.split("_")[-1]
    return int(n) if n.isdigit() else 0


# ---- X (x.com and twitter.com) ------------------------------------------------------------
# yt-dlp reads X videos. No login and no cookies are used for X, so a post that needs a login
# (age-limited, private) cannot be saved. Then the bot asks for the video file instead.

X_URL_RE = re.compile(r"^https?://(?:www\.|mobile\.|m\.)?(?:x|twitter)\.com/", re.I)
X_STATUS_RE = re.compile(
    r"^https?://(?:www\.|mobile\.|m\.)?(?:x|twitter)\.com/[^/?#]+/status(?:es)?/(\d+)", re.I)
MSG_X_NO_VIDEO = "I could not get this X video. Please save the video and send me the file."


class VideoNotSaved(RuntimeError):
    """The message is ready to show in Telegram. The real reason is in bot.log."""


def is_x_url(url: str) -> bool:
    return bool(X_URL_RE.match((url or "").strip()))


MSG_DOWNLOAD_FAILED = "❌ I could not download this video."
MSG_DOWNLOAD_TRY = "Try /update (a new yt-dlp often fixes it), or send me the video file."
YTDLP_ERROR_LIMIT = 300

_ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_URL_RE = re.compile(r"(?:https?://|www\.)\S+", re.I)
_PATH_RE = re.compile(r"(?:[A-Za-z]:[\\/]|\\\\|~/|(?<![\w.:-])/(?=[^\s/]+/))[^\s'\"]*")
_SECRET_RE = re.compile(r"cookie|password|passwd|netrc|credential|token", re.I)


def clean_ytdlp_error(text: str, limit: int = YTDLP_ERROR_LIMIT) -> str:
    """yt-dlp's error, safe and short for a chat message: no colour codes, no "ERROR:",
    no links, no file paths, no sentence about cookies, logins or tokens. About `limit` chars."""
    text = _ANSI_RE.sub("", str(text or ""))
    text = re.sub(r"^\s*(?:(?:ERROR|WARNING)\s*:\s*)+", "", text, flags=re.I)
    text = _URL_RE.sub("[link]", text)
    text = _PATH_RE.sub("[file]", text)
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(text.split()))
    text = " ".join(x for x in sentences if not _SECRET_RE.search(x)).strip()
    if len(text) > limit:
        text = text[:limit - 1].rstrip() + "…"
    return text or "unknown error"


# A video that only a logged-in user may watch (age-restricted, private, login wall).
AUTH_ERROR_RE = re.compile(
    r"age[- ]?restrict|login required|log ?in to|requires? authentication|sign in to confirm", re.I)
# yt-dlp could not read the browser's cookies (browser open, wrong profile, missing file).
COOKIE_READ_RE = re.compile(r"cookie|database is locked|profile.*not found|no profile", re.I)
MSG_LOGIN_ONLY = "🔒 I could not download this video: it needs a login (age-restricted or private)."
MSG_LOGIN_TRY = "Save the video and send me the file, or ask Muse to make the note."
MSG_LOGIN_COOKIES = ("Or set YTDLP_COOKIES_BROWSER=firefox (or YTDLP_COOKIES_FILE) in .env, "
                     "and I will try once more with your browser's cookies.")
MSG_COOKIES_UNREADABLE = (
    "🍪 This video needs a login, and I could not read your browser's cookies to try again. "
    "Close the browser (it locks its cookies while open) or check YTDLP_COOKIES_BROWSER / "
    "YTDLP_COOKIES_FILE in .env. Or send me the video file.")


def cookie_opts() -> dict:
    """yt-dlp cookie options from YTDLP_COOKIES_BROWSER / YTDLP_COOKIES_FILE ({} if unset).
    Only for the one retry after a login error. Cookies stay on this PC."""
    opts = {}
    browser = os.getenv("YTDLP_COOKIES_BROWSER", "").strip().lower()
    file = os.getenv("YTDLP_COOKIES_FILE", "").strip()
    if browser:
        opts["cookiesfrombrowser"] = (browser,)
    if file:
        opts["cookiefile"] = file
    return opts


# ---- Instagram sign-in fallback (IG_COOKIES_BROWSER) ----
# Only for Instagram, only after a restricted or login error, only one retry.
IG_URL_RE = re.compile(r"^https?://(?:[\w-]+\.)?instagram\.com/", re.I)
IG_RESTRICTED_RE = re.compile(r"isn.t available to everyone|certain audiences", re.I)
# yt-dlp could not open the browser's cookies (browser not installed, profile missing, locked)
IG_BROWSER_MISSING_RE = re.compile(
    r"could not find \w+ cookies database|unsupported browser|failed to (?:load|decrypt) cookies|"
    r"database is locked|profile.*not found|no profile", re.I)
MSG_IG_TAIL = "Or send me the video file."
MSG_IG_NO_BROWSER = ("🔒 This Instagram reel needs a sign-in, but I could not find {browser} "
                     "or its profile on this PC. Check IG_COOKIES_BROWSER (and IG_COOKIES_PROFILE) "
                     "in .env. " + MSG_IG_TAIL)
MSG_IG_NOT_SIGNED_IN = ("🔒 This Instagram reel needs a sign-in, and {browser} is not signed in "
                        "to Instagram. Sign in to Instagram in {browser}, then send the link again. "
                        + MSG_IG_TAIL)
MSG_IG_STILL_BLOCKED = ("🔒 I tried with the Instagram sign-in, but this reel is still blocked "
                        "for that account (age or region limit). " + MSG_IG_TAIL)
MSG_IG_RESTRICTED_OFF = ("🔒 Instagram hides this reel from some viewers, so I could not download "
                         "it without a sign-in. Optional: set IG_COOKIES_BROWSER=firefox in .env "
                         "(see README). " + MSG_IG_TAIL)


def is_instagram_url(url: str) -> bool:
    return bool(IG_URL_RE.match((url or "").strip()))


def ig_cookie_opts() -> dict:
    """yt-dlp options for the Instagram sign-in retry ({} if IG_COOKIES_BROWSER is unset).
    yt-dlp reads the cookies itself; this code never sees their values."""
    browser = os.getenv("IG_COOKIES_BROWSER", "").strip().lower()
    profile = os.getenv("IG_COOKIES_PROFILE", "").strip() or None
    return {"cookiesfrombrowser": (browser, profile)} if browser else {}


def ig_signed_in() -> bool:
    """True if the browser has an Instagram session cookie. Only the cookie NAME is checked;
    values stay inside yt-dlp's jar in memory and are never printed or saved."""
    from yt_dlp.cookies import extract_cookies_from_browser
    try:
        jar = extract_cookies_from_browser(*ig_cookie_opts()["cookiesfrombrowser"], YtdlpErrors())
    except Exception:
        return True                     # cannot tell: keep the "still blocked" message
    return any(c.name == "sessionid" and c.domain.endswith("instagram.com") for c in jar)


def ig_failed_text(reason: str) -> str:
    """The chat message when the Instagram sign-in retry also failed: which problem it was."""
    browser = os.getenv("IG_COOKIES_BROWSER", "").strip().title() or "the browser"
    if IG_BROWSER_MISSING_RE.search(reason or ""):
        return MSG_IG_NO_BROWSER.format(browser=browser)
    if IG_RESTRICTED_RE.search(reason or ""):
        return MSG_IG_STILL_BLOCKED if ig_signed_in() else MSG_IG_NOT_SIGNED_IN.format(browser=browser)
    if AUTH_ERROR_RE.search(reason or ""):
        return MSG_IG_NOT_SIGNED_IN.format(browser=browser)
    return download_failed_text(reason, cookies_tried=True)


def download_failed_text(reason: str, x_link: bool = False, cookies_tried: bool = False) -> str:
    """The chat message when yt-dlp could not get a video, with yt-dlp's own reason."""
    if not x_link and AUTH_ERROR_RE.search(reason or ""):
        tail = "" if cookies_tried or cookie_opts() else "\n" + MSG_LOGIN_COOKIES
        return f"{MSG_LOGIN_ONLY}\nReason: {clean_ytdlp_error(reason)}\n\n{MSG_LOGIN_TRY}{tail}"
    if cookies_tried and COOKIE_READ_RE.search(reason or ""):
        return MSG_COOKIES_UNREADABLE       # no reason line: it may name a profile path
    head = MSG_X_NO_VIDEO if x_link else MSG_DOWNLOAD_FAILED
    tail = "" if x_link else "\n\n" + MSG_DOWNLOAD_TRY
    return f"{head}\nReason: {clean_ytdlp_error(reason)}{tail}"


class YtdlpErrors:
    """A yt-dlp logger that only remembers the error lines, so they can go to bot.log."""
    def __init__(self) -> None:
        self.errors: list[str] = []

    def debug(self, msg) -> None: pass
    def info(self, msg) -> None: pass
    def warning(self, msg) -> None: pass

    def error(self, msg) -> None:
        self.errors.append(str(msg))


def download_media(url: str, workdir: Path) -> tuple[list[Path], str, dict]:
    """Download a reel, or every slide of a carousel post (videos AND photos).

    Returns (slide files in post order, the post caption, the creator). For a video
    slide you get the video; for a photo slide you get the image.
    """
    if threads_link.is_threads_url(url):        # yt-dlp has no Threads support
        return threads_link.download(url, workdir)
    x_link = is_x_url(url)
    try:
        return _ytdlp_download(url, workdir, x_link)
    except VideoNotSaved as first:
        if is_instagram_url(url) and ig_cookie_opts() and (
                IG_RESTRICTED_RE.search(first.reason) or AUTH_ERROR_RE.search(first.reason)):
            return _ig_sign_in_retry(url, workdir)
        if is_instagram_url(url) and IG_RESTRICTED_RE.search(first.reason):
            raise VideoNotSaved(MSG_IG_RESTRICTED_OFF) from first
        # Only a login error, with cookies set, gets ONE retry with them. X never gets cookies.
        retry = {} if x_link or not AUTH_ERROR_RE.search(first.reason) else cookie_opts()
        if not retry:
            raise VideoNotSaved(download_failed_text(first.reason, x_link)) from first
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] download: login needed, trying once with "
          f"cookies ({', '.join(sorted(retry))}) | {url.split('?')[0]}", flush=True)
    try:
        return _ytdlp_download(url, workdir, x_link, retry)
    except VideoNotSaved as second:
        raise VideoNotSaved(download_failed_text(second.reason, x_link, cookies_tried=True)) from second


def _ig_sign_in_retry(url: str, workdir: Path) -> tuple[list[Path], str, dict]:
    """ONE more try with the browser's Instagram sign-in. The creator dict says it was used."""
    opts = ig_cookie_opts()
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] download: Instagram restricted, trying once "
          f"with {opts['cookiesfrombrowser'][0]} sign-in | {url.split('?')[0]}", flush=True)
    try:
        files, caption, creator = _ytdlp_download(url, workdir, False, opts)
    except VideoNotSaved as second:
        raise VideoNotSaved(ig_failed_text(second.reason)) from second
    return files, caption, dict(creator, used_sign_in=True)


def _ytdlp_download(url: str, workdir: Path, x_link: bool,
                    cookies: dict | None = None) -> tuple[list[Path], str, dict]:
    """One yt-dlp run. On failure raises VideoNotSaved with .reason = yt-dlp's own words."""
    import yt_dlp

    opts = {
        # playlist_index = position in a carousel ("NA" for a single reel)
        "outtmpl": str(workdir / "item_%(playlist_index)s.%(ext)s"),
        "format": "bv*+ba/b",           # best video + audio, merged by ffmpeg
        "merge_output_format": "mp4",
        "noplaylist": False,            # carousels are "playlists": take every slide
        "playlistend": MAX_VIDEOS,
        "ignoreerrors": True,           # one broken slide shouldn't stop the rest
        # Photo slides have no video. These two options keep them and save the
        # slide's picture (its "thumbnail" is the full photo):
        "ignore_no_formats_error": True,
        "writethumbnail": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,             # no [download] lines filling bot.log
        "socket_timeout": 30,           # a stalled connection fails instead of hanging the note
        # Long YouTube videos would take ages: only take videos up to MAX_MINUTES
        "match_filter": yt_dlp.utils.match_filter_func(
            f"duration <=? {MAX_MINUTES * 60}"),
    }
    seen = YtdlpErrors()
    opts["logger"] = seen               # keep yt-dlp's real error for the chat and bot.log
    # Instagram often needs you logged in: export cookies to a cookies.txt file.
    # X links never get cookies (no login for X).
    if os.getenv("COOKIES_FILE") and not x_link:
        opts["cookiefile"] = os.getenv("COOKIES_FILE")
    opts.update(cookies or {})          # the login retry only
    try:
        with yt_dlp.YoutubeDL(opts) as ydl:
            info = ydl.extract_info(url, download=True) or {}

        caption = info.get("description") or ""
        if not caption:  # carousels keep the caption on each item
            for entry in info.get("entries") or []:
                if entry and entry.get("description"):
                    caption = entry["description"]
                    break
        # the video key rides along in the creator dict, so the return shape stays the same
        return pick_slides(workdir), caption.strip(), dict(creator_from_info(info), video_key=video_key(info))
    except Exception as exc:
        logged = " | ".join(seen.errors[-2:]) or repr(exc)       # yt-dlp's own words first
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {'x' if x_link else 'download'}: "
              f"yt-dlp failed: {logged[:400]} | {url.split('?')[0]}", flush=True)
        failed = VideoNotSaved(MSG_DOWNLOAD_FAILED)
        failed.reason = seen.errors[-1] if seen.errors else (str(exc) or repr(exc))
        raise failed from exc


def creator_from_info(info: dict) -> dict:
    """Who posted it: {'name', 'handle', 'url'} from yt-dlp's details (any may be '')."""
    entries = [e for e in (info.get("entries") or []) if e]
    src = info if (info.get("uploader") or info.get("channel")) else (entries[0] if entries else info)
    name = str(src.get("uploader") or src.get("channel") or "").strip()
    handle = str(src.get("uploader_id") or src.get("channel_id") or "").strip().lstrip("@")
    url = str(src.get("uploader_url") or src.get("channel_url") or "").strip()
    if handle.isdigit():                     # Instagram sometimes gives a number, not a name
        handle = ""
    return {"name": name, "handle": handle, "url": url}


def creator_line(creator: dict | None) -> str:
    """'Akita (@akitaonrails) https://...' or '' if unknown."""
    if not creator:
        return ""
    name, handle, url = creator.get("name", ""), creator.get("handle", ""), creator.get("url", "")
    parts = [name] if name else []
    if handle and handle.lower() != name.lower():
        parts.append(f"(@{handle})" if name else f"@{handle}")
    if url:
        parts.append(url)
    return " ".join(parts)


def pick_slides(workdir: Path) -> list[Path]:
    """One file per slide: the video if there is one, otherwise the photo.
    (Video slides also get a cover image saved; that one is ignored.)"""
    by_slide: dict[int, Path] = {}
    for p in workdir.glob("item_*"):
        ext = p.suffix.lower()
        pos = slide_position(p)
        if ext in VIDEO_EXTS:
            by_slide[pos] = p
        elif ext in IMAGE_EXTS and pos not in by_slide:
            by_slide[pos] = p
    # a photo may have been seen before its video: prefer videos
    for p in workdir.glob("item_*"):
        if p.suffix.lower() in VIDEO_EXTS:
            by_slide[slide_position(p)] = p
    slides = [by_slide[k] for k in sorted(by_slide)]
    if not slides:
        raise RuntimeError("Nothing could be downloaded from this post. "
                           f"(Videos longer than {MAX_MINUTES} minutes are skipped: see MAX_MINUTES in .env)")
    return slides


SCREEN_MAX = 15000          # on-screen text kept; the note prompt moves to a 16k context above 20000


def ocr_lines(images: list[Path]) -> str:
    """OCR several images; keep each distinct line once. Text over SCREEN_MAX is cut, and logged."""
    seen, lines = set(), []
    for img in images:
        for line in pytesseract.image_to_string(str(img)).splitlines():
            line = line.strip()
            if len(line) < 4:
                continue
            key = line.lower()
            if key not in seen:
                seen.add(key)
                lines.append(line)
    text = "\n".join(lines)
    if len(text) > SCREEN_MAX:
        print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] ocr: on-screen text cut at {SCREEN_MAX} "
              f"of {len(text)} characters", flush=True)
    return text[:SCREEN_MAX]


def image_text(image: Path, workdir: Path) -> str:
    """OCR a photo slide. Formats the OCR library can't open (e.g. HEIC)
    are converted to PNG with ffmpeg first."""
    try:
        return ocr_lines([image])
    except Exception:
        png = workdir / (image.stem + ".png")
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(image), str(png)],
                       check=True)
        return ocr_lines([png])


TIMING_LABELS = {"download": "download", "whisper": "listen", "ocr": "read screen", "ai": "AI"}


def timing_text(timings: dict) -> str:
    """'87s (download 4 · listen 21 gpu · read screen 48 · AI 14)' — where the time went."""
    seconds = {k: v for k, v in timings.items() if k != "device"}   # device: 'gpu' or 'cpu'
    parts = [f"{label} {seconds[key]:.0f}" + (f" {timings['device']}"
                                              if key == "whisper" and "device" in timings else "")
             for key, label in TIMING_LABELS.items() if key in seconds]
    return f"{sum(seconds.values()):.0f}s" + (f" ({' · '.join(parts)})" if parts else "")


def log_timing(what: str, timings: dict) -> None:
    """One line in bot.log per note, so slow steps are easy to see."""
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] timing: {timing_text(timings)} | {what}")


LEARNABLE_PROMPT = """Below is text read from a screenshot. Does it hold something to learn or do:
a tip, a tool, steps, or a quote? Return ONLY JSON: {"learnable": true} or {"learnable": false}.

Text:
<<TEXT>>"""
LEARNABLE_SCHEMA = {"type": "object", "properties": {"learnable": {"type": "boolean"}},
                    "required": ["learnable"]}


def is_learnable(text: str) -> bool:
    """False when the screenshot has no text, or the AI says there is nothing to learn.
    If the AI fails, the screenshot is kept (True)."""
    if not text.strip():
        return False
    try:
        answer = ask_ollama_json(LEARNABLE_PROMPT.replace("<<TEXT>>", text[:4000]), LEARNABLE_SCHEMA)
    except Exception:
        return True
    return answer.get("learnable") is not False


def process_videos(videos: list[Path], source: str = "", caption: str = "",
                   creator: dict | None = None, check_screenshots: bool = False) -> tuple[Path | None, dict]:
    """Full pipeline for one reel or a multi-slide post (videos and/or photos) → ONE note."""
    labels, transcripts, screens, languages = [], [], [], []
    photo_count = 0
    timings = {"whisper": 0.0, "ocr": 0.0, "ai": 0.0}     # seconds per step
    with tempfile.TemporaryDirectory() as tmp:
        for i, slide in enumerate(videos[:MAX_VIDEOS], start=1):
            workdir = Path(tmp) / f"s{i}"
            workdir.mkdir()
            is_photo = slide.suffix.lower() in IMAGE_EXTS
            try:
                started = time.perf_counter()
                if is_photo:
                    text, lang = "", "en"
                    screen = image_text(slide, workdir)
                else:
                    text, lang = transcribe(slide)
                    timings["whisper"] += time.perf_counter() - started
                    timings["device"] = "gpu" if whisper_on == "cuda" else "cpu"
                    started = time.perf_counter()
                    screen = screen_text(slide, workdir)
                timings["ocr"] += time.perf_counter() - started
            except Exception as exc:   # one broken slide shouldn't stop the whole post
                print(f"Skipping slide {i} ({slide.name}): {exc!r}")
                continue
            photo_count += is_photo
            labels.append(f"Slide {len(labels) + 1}" + (" · photo" if is_photo else ""))
            transcripts.append(text)
            screens.append(screen)
            languages.append(lang)
    if not transcripts:
        raise RuntimeError("None of the slides in this post could be processed.")

    if len(transcripts) == 1:
        transcript, screen = transcripts[0], screens[0]
    else:  # label each part so the AI (and you) can tell the slides apart
        per_slide = max(1500, 9000 // len(screens))   # keep the prompt a sensible size
        transcript = "\n\n".join(f"[{lab}] {t or '(no speech)'}"
                                 for lab, t in zip(labels, transcripts))
        screen = "\n\n".join(f"[{lab}]\n{s[:per_slide]}" for lab, s in zip(labels, screens))
    language = next((lang for lang in languages if lang != "en"), "en")

    transcript = fix_names(transcript)               # 'cloud code' -> 'Claude Code', before the AI
    started = time.perf_counter()
    data = summarise(transcript, screen, caption)
    timings["ai"] = time.perf_counter() - started
    data["timings"] = timings
    log_timing(f"{len(transcripts)} slide(s), {len(transcript)} chars spoken, "
               f"{len(screen)} chars on screen", timings)
    data["language"] = language
    data["video_count"] = len(transcripts) - photo_count
    data["photo_count"] = photo_count
    data["creator"] = creator_line(creator)
    data["used_sign_in"] = bool((creator or {}).get("used_sign_in"))
    if check_screenshots and not photo_count < len(transcripts) and not is_learnable(screen + "\n" + caption):
        # not saved yet: the bot asks first, then calls save_note(data, *data["held"])
        return None, dict(data, held=(transcript, screen, source, language, caption))
    return save_note(data, transcript, screen, source, language, caption), data


# ---- web articles: a page's text becomes a note -------------------------------------------

ARTICLE_MAX = 15000          # characters of page text given to the AI (like SCREEN_MAX)
ARTICLE_MIN = 300            # less text than this: a login wall, a video page or an empty shell
ARTICLE_SKIP_TAGS = {"script", "style", "noscript", "svg", "nav", "header", "footer", "aside",
                     "form", "button", "template"}


class _PageText(HTMLParser):
    """The <title> and the readable text of a page, without menus, scripts and footers."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title, self.parts, self._skip, self._in_title = "", [], 0, False

    def handle_starttag(self, tag, attrs):
        if tag in ARTICLE_SKIP_TAGS:
            self._skip += 1
        self._in_title = tag == "title"
        if tag in ("p", "br", "li", "h1", "h2", "h3", "h4", "tr", "div", "pre"):
            self.parts.append("\n")

    def handle_endtag(self, tag):
        if tag in ARTICLE_SKIP_TAGS and self._skip:
            self._skip -= 1
        self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data
        elif not self._skip:
            self.parts.append(data)


def page_text(html: str) -> tuple[str, str]:
    """(title, text) of an HTML page: blank lines and runs of spaces squeezed."""
    parser = _PageText()
    parser.feed(html)
    lines = (" ".join(line.split()) for line in "".join(parser.parts).splitlines())
    return " ".join(parser.title.split()), "\n".join(line for line in lines if line)


# A login or sign-in page (LinkedIn /feed/ sends you to /uas/login): there is nothing to read
LOGIN_PATH_RE = re.compile(r"/(?:[\w-]+/)*(?:log-?in|sign-?in|sign_in|sign-?up|authwall|auth|"
                           r"checkpoint|accounts/login|session/new)(?:[/?#.]|$)", re.I)
LOGIN_WORDS_RE = re.compile(r"\b(?:log ?in|sign ?in|sign ?up)\b", re.I)
LOGIN_TEXT_MAX = 3000      # a real article about logging in is longer than a login form


def is_login_page(url: str, title: str, text: str, asked: str = "") -> bool:
    """True for a login, sign-in or sign-up page: the site sent you (`asked` -> `url`) to a login
    address, or its title or a short page asks you to sign in. A docs page you linked yourself
    (/docs/auth) is not one."""
    if asked and url != asked and LOGIN_PATH_RE.search(urlsplit(url).path):
        return True
    if len(text) >= LOGIN_TEXT_MAX:
        return False
    return bool(LOGIN_WORDS_RE.search(title)) or (
        bool(re.search(r"\bpassword\b", text, re.I)) and bool(LOGIN_WORDS_RE.search(text)))


LOGIN_PAGE_TEXT = ("❌ That link opens a login or sign-in page, so I can't read it. "
                   "I made no note. Send the link of the post or article itself.")


def fetch_article(url: str) -> tuple[str, str]:
    """Download one web page (one request, no login) → (title, text). Raises VideoNotSaved
    with a short reason when the page can't be read."""
    try:
        resp = requests.get(url, headers=threads_link.HEADERS, timeout=20)
    except requests.RequestException as exc:
        raise VideoNotSaved(f"❌ I could not open that page ({type(exc).__name__}). "
                            "Check the link, or try again later.") from exc
    if resp.status_code != 200:
        raise VideoNotSaved(f"❌ The page answered with error {resp.status_code}, so I made no note. "
                            "It may need a login.")
    if "html" not in resp.headers.get("Content-Type", "html").lower():
        raise VideoNotSaved("❌ That link is not a web page (it may be a file), so I made no note.")
    title, text = page_text(resp.text)
    if is_login_page(str(getattr(resp, "url", "") or url), title, text, url):   # resp.url: after redirects
        raise VideoNotSaved(LOGIN_PAGE_TEXT)
    if len(text) < ARTICLE_MIN:
        raise VideoNotSaved("❌ That page has almost no text I can read (it may need a login or "
                            "show its text with JavaScript), so I made no note.")
    return title, text[:ARTICLE_MAX]


def article_note(url: str) -> tuple[Path, dict]:
    """A web article → one note. Its text goes where a reel's transcript goes."""
    title, text = fetch_article(url)
    caption = f"Web article: {title}" if title else "Web article"
    started = time.perf_counter()
    data = summarise(fix_names(text), "", caption)
    data["timings"] = {"ai": time.perf_counter() - started}
    data["language"] = "en"
    return save_note(data, text, "", url, "en", caption), data


YOUTUBE_ID_RE = re.compile(
    r"(?:youtube\.com/(?:shorts/|watch\?(?:.*&)?v=|embed/)|youtu\.be/)([A-Za-z0-9_-]{11})")


# /reel/, /reels/, /p/ and /tv/ (also after a user name) all point to one Instagram post
INSTAGRAM_ID_RE = re.compile(r"instagram\.com/(?:[^/?#]+/)?(?:reels?|p|tv)/([A-Za-z0-9_-]+)", re.I)
TIKTOK_ID_RE = re.compile(r"tiktok\.com/(?:@[^/?#]+/video|v|embed(?:/v2)?)/(\d+)", re.I)
FACEBOOK_ID_RE = re.compile(
    r"(?:facebook\.com/(?:reel/|watch/?\?(?:[^#]*&)?v=|(?:[^/?#]+/)?videos/(?:[^/?#]+/)?)|fb\.watch/)"
    r"([A-Za-z0-9_-]+)", re.I)


def normalise_url(url: str) -> str:
    """The video ID of a link, so one video = one key whatever the link looks like:
    'instagram:ID', 'tiktok:ID', 'youtube:ID', 'facebook:ID', 'x:ID', or the Threads key.
    Other links: the URL without ?tracking bits, #, trailing slash or capitals.
    Short links (vm.tiktok.com, share links) can't be opened without the internet, so they
    stay as URLs."""
    url = url.strip()
    threads_key = threads_link.dedupe_key(url)
    if threads_key:
        return threads_key
    x = X_STATUS_RE.match(url)
    if x:
        return "x:" + x.group(1)                 # x.com, twitter.com and mobile links: same post
    for platform, pattern in (("youtube", YOUTUBE_ID_RE), ("instagram", INSTAGRAM_ID_RE),
                              ("tiktok", TIKTOK_ID_RE), ("facebook", FACEBOOK_ID_RE)):
        m = pattern.search(url)
        if m:
            return f"{platform}:{m.group(1)}"   # IDs are case-sensitive: don't lower()
    # Everything after ? is dropped, tracking (utm_*, fbclid, igsh, mibextid, si...) included
    url = re.sub(r"^(https?://)(?:www\.|m\.)", r"\1", url, flags=re.I)
    return url.split("?")[0].split("#")[0].rstrip("/").lower()


def video_key(info: dict) -> str:
    """'facebook:123' from yt-dlp's own extractor name and video ID: the key normalise_url()
    gives a normal link to the same video, so a share link is known once it is downloaded."""
    site = str(info.get("extractor") or "").split(":")[0].lower()   # 'facebook:reel' -> 'facebook'
    vid = str(info.get("id") or "")
    return f"{'x' if site == 'twitter' else site}:{vid}" if site and vid else ""


# ---- link index: video ID -> notes, so a video is never downloaded twice -------------------
# link_index.json is private (it lists note files). It keeps the list of note files it was
# built from; when the files on disk differ (a note added, moved, deleted, or the notes folder
# is away), it is rebuilt from the Source lines of the notes.

LINK_INDEX_FILE = Path(os.getenv("LINK_INDEX_FILE", "link_index.json"))
LINK_INDEX_VERSION = 2           # raise it when normalise_url() changes, so old keys are rebuilt
# Private: {video key from yt-dlp: the note's Source key}, only for links (share links) whose
# own key is not the video's. Written after a note is saved, so a failed job adds nothing.
VIDEO_KEYS_FILE = Path(os.getenv("VIDEO_KEYS_FILE", "video_keys.json"))


FOLDER_FILES = ("INDEX.md", "DONE.md", "WEEKLY.md")   # made by the bot for outside readers, not notes


def note_paths(folder: Path) -> list[Path]:
    """The notes in a folder, sorted. INDEX.md, DONE.md and WEEKLY.md are never notes."""
    return sorted(p for p in folder.glob("*.md") if p.name not in FOLDER_FILES)


def _note_files() -> list[tuple[str, Path]]:
    return [(label, p) for label, folder in (("notes", NOTES_DIR), ("pending", PENDING_DIR))
            if folder.is_dir() for p in note_paths(folder)]


def _index_entry(label: str, path: Path) -> tuple[str, dict] | None:
    """(video key, {'file', 'saved', 'folder'}) from a note's Source line, or None."""
    lines = path.read_text(encoding="utf-8").splitlines()[:12]
    source = next((l[10:].strip() for l in lines[:8] if l.startswith("- Source: ")), "")
    if not re.match(r"https?://", source):
        return None                              # 'screenshot' or no source: nothing to match
    saved = _note_date(path, lines) or datetime.fromtimestamp(path.stat().st_mtime)
    return normalise_url(source), {"file": path.name, "saved": f"{saved:%Y-%m-%d %H:%M}", "folder": label}


# Tests and the chat simulator set this to the real notes folder, so nothing can write there.
PROTECTED_NOTES_DIR: Path | None = None
PROTECTED_PENDING_DIR: Path | None = None       # the same for the real pending folder


def guard_write(path: Path) -> None:
    """Stop (loudly) before writing into PROTECTED_NOTES_DIR or PROTECTED_PENDING_DIR."""
    target = Path(path).resolve()
    for folder in (PROTECTED_NOTES_DIR, PROTECTED_PENDING_DIR):
        if folder is not None:
            real = Path(folder).resolve()
            if target == real or real in target.parents:
                raise RuntimeError(f"refusing to write into the real notes folder: {target.name}")


def tidy_headings(text: str) -> str:
    """Exactly one blank line before each '## ' heading, up to '## Transcript'.
    The saved transcript, screen text and caption after it stay exactly as they were."""
    head, sep, tail = text.partition("\n## Transcript")
    out = []
    for line in (head + sep).split("\n"):
        if line.startswith("## ") and out:
            while out and not out[-1].strip():
                out.pop()
            out.append("")
        out.append(line)
    return "\n".join(out) + tail


# The bot answers several messages at the same time, so two threads can change the same
# note or state file at once. Each change below reads, edits and writes under one lock,
# so no change is lost. The search index has its own lock: a slow embed blocks only searches.
_write_lock = threading.RLock()
_index_lock = threading.Lock()


def _locked(lock):
    def wrap(fn):
        @functools.wraps(fn)
        def run(*args, **kwargs):
            with lock:
                return fn(*args, **kwargs)
        return run
    return wrap


def _when_free(fn, *args):
    """Windows: a file another thread is reading or swapping in is busy for a moment
    (PermissionError). Try again a few times before giving up."""
    for attempt in range(5):
        try:
            return fn(*args)
        except PermissionError:
            if attempt == 4:
                raise
            time.sleep(0.05)


def write_text_atomic(path: Path, text: str) -> None:
    """Write to a temp file in the same folder, then swap it in, so a crash never leaves half a file."""
    guard_write(path)
    if path.suffix == ".md":
        text = tidy_headings(text)
    tmp = path.with_name(f"{path.name}.{threading.get_ident()}.tmp")   # two threads never share one
    try:
        tmp.write_text(text, encoding="utf-8")
        _when_free(os.replace, tmp, path)
    except OSError:
        tmp.unlink(missing_ok=True)                 # no stray .tmp left in the (synced) notes folder
        raise


def write_json_atomic(path: Path, data) -> None:
    write_text_atomic(path, json.dumps(data, indent=1, ensure_ascii=False))


def _save_link_index(data: dict) -> None:
    try:
        write_json_atomic(LINK_INDEX_FILE, data)
    except OSError as exc:
        _log_notes(f"could not save {LINK_INDEX_FILE.name}: {exc!r}")


def rebuild_link_index() -> dict:
    files = _note_files()
    links: dict[str, list] = {}
    for label, path in files:
        found = _index_entry(label, path)
        if found:
            links.setdefault(found[0], []).append(found[1])
    data = {"version": LINK_INDEX_VERSION, "files": [f"{label}/{p.name}" for label, p in files],
            "links": links}
    _save_link_index(data)
    return data


def load_link_index() -> dict:
    """The index, rebuilt first if it is missing, broken or out of date."""
    try:
        data = json.loads(LINK_INDEX_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = None
    if (not isinstance(data, dict) or data.get("version") != LINK_INDEX_VERSION
            or data.get("files") != [f"{l}/{p.name}" for l, p in _note_files()]):
        data = rebuild_link_index()
    return data


def add_to_link_index(path: Path) -> None:
    """A note was just written: add it without reading every note again."""
    try:
        data = json.loads(LINK_INDEX_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return                                    # no index yet: the next check builds it
    label = "pending" if is_pending(path) else "notes"
    found = _index_entry(label, path)
    data.setdefault("files", []).append(f"{label}/{path.name}")
    data["files"] = sorted(set(data["files"]), key=lambda f: (f.split("/")[0] != "notes", f))
    links = data.setdefault("links", {})
    for key in links:                             # a replaced note (same name) is listed once
        links[key] = [e for e in links[key] if (e["file"], e.get("folder")) != (path.name, label)]
    if found:
        links.setdefault(found[0], []).append(found[1])
    data["links"] = {k: v for k, v in links.items() if v}
    _save_link_index(data)                       # if it was stale, the next load rebuilds it


def _entry_path(entry: dict) -> Path:
    return (PENDING_DIR if entry.get("folder") == "pending" else NOTES_DIR) / entry["file"]


def find_note_by_source(url: str) -> Path | None:
    """The newest existing note for this video, if we already made one."""
    return find_note_by_key(normalise_url(url)) if url else None


def find_note_by_key(key: str) -> Path | None:
    """The newest note for a video key ('instagram:ABC'), also through a share link's key."""
    if not key:
        return None
    links = load_link_index()["links"]
    alias = load_json_backed_up(VIDEO_KEYS_FILE, {}).get(key)
    entries = links.get(key, []) + (links.get(alias, []) if alias else [])
    paths = [_entry_path(e) for e in sorted(entries, key=lambda e: e["saved"], reverse=True)]
    return next((p for p in paths if p.is_file()), None)


@_locked(_write_lock)
def remember_video_key(key: str, source: str) -> None:
    """A note was saved from `source`: when its key is not the video's own (a share link),
    keep the pair, so a normal link to the same video is known before download next time."""
    src = normalise_url(source)
    if not key or key == src:
        return
    data = load_json_backed_up(VIDEO_KEYS_FILE, {})
    data[key] = src
    try:
        write_json_atomic(VIDEO_KEYS_FILE, data)
    except OSError as exc:                       # the note is saved; only the shortcut is lost
        _log_notes(f"could not save {VIDEO_KEYS_FILE.name}: {exc!r}")


SHORT_NOTE_SECTIONS = ("Summary", "Named", "Check this", "Countries", "Watch next", "Key points", "Examples shown", "Phrases to use", "Techniques", "Resources",
                       "Action items")


def short_note(text: str) -> str:
    """The title plus Summary, Key points, Resources and Action items (no transcript or screen text)."""
    lines = text.splitlines()
    keep, out = False, lines[:1]
    for line in lines[1:]:
        if line.startswith("## "):
            keep = line[3:].strip() in SHORT_NOTE_SECTIONS
        if keep:
            out.append(line)
    return hide_status("\n".join(out).strip())


def duplicate_notes() -> list[tuple[str, list[dict]]]:
    """Videos with more than one note: [(video key, [{'file', 'saved', 'folder'}...])]."""
    links = load_link_index()["links"]
    dupes = [(k, sorted(v, key=lambda e: e["saved"])) for k, v in links.items() if len(v) > 1]
    return sorted(dupes, key=lambda d: d[1][-1]["saved"], reverse=True)


def slide_total(data: dict) -> int:
    return data.get("video_count", 1) + data.get("photo_count", 0)


def slide_summary(data: dict) -> str:
    """'5 (3 videos, 2 photos)' or '4 videos'."""
    v, ph = data.get("video_count", 1), data.get("photo_count", 0)
    if ph and v:
        return f"{v + ph} ({v} video{'s' * (v != 1)}, {ph} photo{'s' * (ph != 1)})"
    return f"{ph} photos" if ph else f"{v} videos"


def motivation_lines(data: dict) -> list[str]:
    """Extra sections for motivation reels: quote, lesson, habit."""
    lines = []
    if data.get("quote"):
        note = "" if data.get("quote_exact") else "  *(paraphrased)*"
        lines += ["## Key quote", f"> {data['quote']}{note}", ""]
    if data.get("lesson"):
        lines += ["## Main lesson", data["lesson"], ""]
    if data.get("habit"):
        lines += ["## Habit to try", f"- [ ] [open] {habit_prefix(data)}{data['habit']}", ""]
    return lines


def fenced(text: str) -> list[str]:
    """Wrap raw OCR text in a code block so stray symbols ('* ', '| ', '---')
    aren't read as Markdown lists/tables/headings. The fence is longer than any
    run of backticks in the text, so the text can never close it early."""
    longest = max((len(m) for m in re.findall(r"`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return [fence + "text", text, fence]


def open_actions() -> list[dict]:
    """Every unticked '- [ ]' action across all notes, numbered in this order:
    your ⭐ picks for the week first, then oldest note first.
    /todo, /done, /skip and /due all use this same order, so numbers match.
    """
    results = []
    if not NOTES_DIR.exists():
        return results
    for note in note_paths(NOTES_DIR):
        try:
            lines = note.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:                # moved or deleted since the list (Drive, /delete)
            continue
        title = lines[0].lstrip("# ").strip() if lines else note.stem
        category = next((ln.split(": ", 1)[1].strip() for ln in lines[:8]
                         if ln.startswith(("- Type: ", "- Category: "))), "")
        section, seen = "", {}           # seen: how often each action text came before in this note
        for i, line in enumerate(lines):
            if line.startswith("## "):
                section = line[3:].strip()
            # Only real action items count, not "- [ ]" text inside a transcript/caption
            elif section in ("Action items", "Habit to try") and line.startswith("- [ ] "):
                text = strip_priority(strip_status(line[6:].strip()))
                stored_kind, text = split_kind(text)
                text, due = split_due(text)
                repeat = seen[text] = seen.get(text, 0) + 1
                results.append({"path": note, "line": i, "title": title, "section": section,
                                "action": text, "due": due,
                                "kind": stored_kind or guess_kind(text, category),
                                "kind_saved": bool(stored_kind),
                                "id": action_key(note, text, repeat)})
    picks = set(week_picks())
    results.sort(key=lambda a: action_id(a) not in picks)      # stable: notes keep their order
    return results


# ---- /triage: sort the pile, 10 old actions at a time ------------------------------------

TRIAGE_PAGE = 10           # actions per /triage page
TRIAGE_AGAIN_DAYS = 30     # an action you said "Later" to comes back to /triage after this


def triage_actions(skip=(), today: date | None = None) -> list[dict]:
    """The next TRIAGE_PAGE open actions, oldest note first, leaving out the ids in `skip`
    and the ones triaged in the last TRIAGE_AGAIN_DAYS days."""
    today = today or date.today()
    triaged = load_state().get("triaged", {})
    fresh = [a for a in open_actions() if action_id(a) not in skip and not (
        triaged.get(action_id(a))
        and (today - date.fromisoformat(triaged[action_id(a)])).days < TRIAGE_AGAIN_DAYS)]
    return sorted(fresh, key=lambda a: (a["path"].name, a["line"]))[:TRIAGE_PAGE]


@_locked(_write_lock)
def mark_triaged(aid: str, today: date | None = None) -> None:
    state = load_state()
    state.setdefault("triaged", {})[aid] = (today or date.today()).isoformat()
    save_state(state)


# ---- Due dates (Obsidian Tasks style: "📅 2026-11-20" at the end) -------------

DUE_RE = re.compile(r"\s*📅\s*(\d{4}-\d{2}-\d{2})\s*$")


def split_due(text: str) -> tuple[str, date | None]:
    m = DUE_RE.search(text)
    if not m:
        return text, None
    try:
        return text[:m.start()].rstrip(), date.fromisoformat(m.group(1))
    except ValueError:
        return text, None


def todo_line(action: dict, due: date | None | str = "keep") -> str:
    """Rebuild a '- [ ]' line, keeping (or changing) the due date. An old 🔥 mark is dropped."""
    due = action.get("due") if due == "keep" else due
    saved = action["kind"] if action.get("kind_saved") else ""      # older lines stay as they are
    line = "- [ ] [open] " + kind_icon(saved) + action["action"]
    return line + (f" 📅 {due:%Y-%m-%d}" if due else "")


def due_label(due: date | None, today: date | None = None) -> str:
    """'⚠️ overdue (Mon 17 Nov)', '📅 today', '📅 tomorrow', '📅 Fri 20 Nov'."""
    if not due:
        return ""
    today = today or date.today()
    if due < today:
        return f"⚠️ overdue ({due:%a %d %b})"
    if due == today:
        return "📅 today"
    if due == today + timedelta(days=1):
        return "📅 tomorrow"
    return f"📅 {due:%a %d %b}"


@_locked(_write_lock)
def set_due(numbers: list[int], due: date | None) -> list[str]:
    """Set (or clear, with due=None) the due date of actions by their /todo number."""
    actions = open_actions()
    chosen = [actions[n - 1] for n in sorted(set(numbers)) if 1 <= n <= len(actions)]
    for a in chosen:
        lines = a["path"].read_text(encoding="utf-8").splitlines()
        lines[a["line"]] = todo_line(a, due=due)
        write_text_atomic(a["path"], "\n".join(lines) + "\n")
    return [a["action"] for a in chosen]


def parse_due(text: str, today: date | None = None) -> date | None:
    """'friday', 'tomorrow', 'in 3 days', '20/11', 'next week' → a date (not in the past)."""
    today = today or date.today()
    now = datetime.combine(today, datetime.min.time())     # midnight: 'friday' = this Friday
    when = parse_when(text, now)
    if when is None or when.date() < today:
        return None
    return when.date()


def dated_actions(today: date | None = None) -> tuple[list, list]:
    """(overdue, due in the next 7 days) as (/todo number, action) pairs."""
    today = today or date.today()
    overdue, coming = [], []
    for n, a in enumerate(open_actions(), start=1):
        if a["due"] and a["due"] < today:
            overdue.append((n, a))
        elif a["due"] and a["due"] <= today + timedelta(days=7):
            coming.append((n, a))
    return overdue, coming


def tags_line(tags: list[str]) -> str:
    return "- Tags: " + " ".join(f"#{t}" for t in tags)


@_locked(_write_lock)
def rename_tag(old: str, new: str) -> int:
    """Rename a tag in every note (e.g. 'claudie' -> 'claude').
    If a note already has the new tag, the two are merged. Returns notes changed."""
    old_c, new_c = clean_tags([old]), clean_tags([new])
    if not old_c or not new_c or not NOTES_DIR.exists():
        return 0
    old, new = old_c[0], new_c[0]
    changed = 0
    backup = new_backup_folder("renametag")
    for path in note_paths(NOTES_DIR):
        tags = read_tags(path)
        if old not in tags:
            continue
        backup_note(path, backup)
        merged = clean_tags([new if t == old else t for t in tags])  # also removes duplicates
        lines = path.read_text(encoding="utf-8").splitlines()
        for i, line in enumerate(lines[:12]):
            if line.startswith("- Tags:"):
                lines[i] = tags_line(merged)
                break
        write_text_atomic(path, "\n".join(lines) + "\n")
        changed += 1
    return changed


BACKUP_SUBDIR = "backup"        # like deleted/: note_paths() never scans it


def new_backup_folder(why: str) -> Path:
    """backup/<time>_<why>/ in the notes folder. Made on the first backup_note()."""
    return NOTES_DIR / BACKUP_SUBDIR / f"{datetime.now():%Y-%m-%d_%H%M%S}_{why}"


def backup_note(path: Path, folder: Path) -> None:
    """Copy a note into the backup folder before a bulk change. A failed copy stops the change."""
    guard_write(folder / path.name)
    first = not folder.exists()
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copy2(path, folder / path.name)
    if first:
        prune_backups()


BACKUP_KEEP = 10                # newest backup copies to keep; older ones are removed


def prune_backups() -> None:
    """Keep the newest BACKUP_KEEP backup/<time>_<why>/ folders. Only touches folders with
    that name inside backup/, never a note. A failed removal is logged, not raised."""
    root = NOTES_DIR / BACKUP_SUBDIR
    old = sorted((d for d in root.iterdir()
                  if d.is_dir() and re.match(r"\d{4}-\d{2}-\d{2}_\d{6}_\w+$", d.name)),
                 key=lambda d: d.name, reverse=True)[BACKUP_KEEP:]
    for folder in old:
        try:
            guard_write(folder)
            shutil.rmtree(folder)
        except (OSError, RuntimeError) as exc:
            _log_notes(f"WARNING: old backup {folder.name} not removed: {exc!r}")


def read_tags(path: Path) -> list[str]:
    """Tags from a note's '- Tags: #a #b' line (empty list for old notes)."""
    for line in path.read_text(encoding="utf-8").splitlines()[:12]:
        if line.startswith("- Tags:"):
            return clean_tags(re.findall(r"#([\w-]+)", line))
    return []


def same_topic(note_path: Path, tags: list[str]) -> tuple[int, str]:
    """(number of other notes sharing 2+ of these tags, the shared tag seen most often)."""
    tags = clean_tags(tags)
    if len(tags) < 2 or not NOTES_DIR.is_dir():
        return 0, ""
    count, seen = 0, {}
    for path in note_paths(NOTES_DIR):
        shared = [t for t in read_tags(path) if t in tags]
        if path.name != note_path.name and len(shared) >= 2:
            count += 1
            for t in shared:
                seen[t] = seen.get(t, 0) + 1
    return count, (min(seen, key=lambda t: (-seen[t], tags.index(t))) if seen else "")


def notes_ready() -> bool:
    """False when the notes folder can't be seen (e.g. Google Drive not started yet)."""
    return NOTES_DIR.is_dir()


NOTES_MISSING = "📁 I can't see your notes folder. Is Google Drive running?"

# ---- when the notes folder is not there (for example Google Drive is not running) --------
# A note is never lost. It is saved on this PC in a "pending" folder, and it is moved to the
# real notes folder by itself as soon as that folder is back. (`notes/` is already private:
# it is in .gitignore, in the deny rules and in the commit check.)

PENDING_DIR = Path(os.getenv("NOTES_PENDING_DIR")
                   or Path(__file__).resolve().parent / "notes" / "pending")


def _log_notes(detail: str) -> None:
    print(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] notes: {detail}", flush=True)


def _free_name(folder: Path, name: str) -> Path:
    """`folder / name`, or `name_2.md`, `name_3.md`... if that file is already there."""
    path, n = folder / name, 2
    while path.exists():
        path = folder / f"{Path(name).stem}_{n}.md"
        n += 1
    return path


@_locked(_write_lock)
def write_note_file(name: str, text: str, keep_existing: bool = True) -> Path:
    """Write a note into the notes folder. If that folder can't be used, write it into
    the pending folder on this PC instead (and say so in bot.log). Returns the file.
    An older note with the same name is never overwritten (the new one gets _2, _3...).
    Only keep_existing=False replaces it."""
    try:
        NOTES_DIR.mkdir(parents=True, exist_ok=True)
        path = _free_name(NOTES_DIR, name) if keep_existing else NOTES_DIR / name
        write_text_atomic(path, text)
    except OSError as exc:
        PENDING_DIR.mkdir(parents=True, exist_ok=True)
        path = _free_name(PENDING_DIR, name) if keep_existing else PENDING_DIR / name
        write_text_atomic(path, text)
        _log_notes(f"notes folder not available ({exc!r}). Saved {path.name} in {PENDING_DIR} for now")
    add_to_link_index(path)
    after_notes_change()
    return path


def pending_notes() -> list[Path]:
    """Notes saved on this PC while the notes folder was missing."""
    return note_paths(PENDING_DIR) if PENDING_DIR.is_dir() else []


def is_pending(path: Path) -> bool:
    return Path(path).parent.resolve() == PENDING_DIR.resolve()


@_locked(_write_lock)
def sync_pending() -> int:
    """Move the pending notes into the notes folder, once that folder is back.
    Returns how many were moved. A note is copied, checked, and only then deleted from the
    PC. A note with the same name is never overwritten (the new one gets _2, _3...)."""
    waiting = pending_notes()
    if not waiting or not notes_ready() or PENDING_DIR.resolve() == NOTES_DIR.resolve():
        return 0
    moved = 0
    for source in waiting:
        target = _free_name(NOTES_DIR, source.name)
        try:
            guard_write(target)
            shutil.copy2(source, target)
            if target.stat().st_size != source.stat().st_size:
                target.unlink(missing_ok=True)
                raise OSError("the copy has a different size")
            source.unlink()
        except OSError as exc:
            _log_notes(f"could not move {source.name} to the notes folder: {exc!r}. Will try again")
            break
        moved += 1
    if moved:
        _log_notes(f"moved {moved} note(s) from {PENDING_DIR} to {NOTES_DIR}")
        rebuild_link_index()                      # their folder changed (and maybe their name)
        after_notes_change()
    return moved


def notes_missing_text() -> str:
    """What the bot says when the notes folder can't be seen."""
    waiting = len(pending_notes())
    text = NOTES_MISSING + "\nNew reels are still saved on this PC and move over when it is back."
    if waiting:
        text += f"\n💾 {waiting} note{'s' * (waiting != 1)} waiting on this PC."
    return text


def notes_with_tag(tag: str) -> list[Path]:
    """Notes tagged exactly `tag`, or with tags starting with it
    (so /tag ai finds #ai and #ai-tools). Newest first."""
    tag = clean_tags([tag])[0] if clean_tags([tag]) else ""
    if not tag or not NOTES_DIR.exists():
        return []
    hits = [p for p in note_paths(NOTES_DIR)
            if any(t == tag or t.startswith(tag + "-") for t in read_tags(p))]
    return sorted(hits, reverse=True)


TOOL_LINE_RE = re.compile(r"- (.+?)(?: (https?://\S+)| — No (?:repo|link) found|$)")


TOOL_CATALOG_FILE = Path(__file__).with_name("tool_catalog.json")
TOOL_TYPES_SHOWN = ("tool", "model", "repo")          # /tools; /tools all shows every type
# 'Artemis GitHub', 'OpenJarvis Documentation', 'Apinex Integrations': part of the parent tool
TOOL_SUFFIX_RE = re.compile(
    r"\s+(?:github(?:\s+repo(?:sitory)?)?|website|docs|documentation|integrations|example)$", re.I)
GENERIC_REPO_NAMES = {"githubrepository", "githubrepo"}
LINK_SHORTENERS = {"t.co", "tinyurl.com", "bit.ly", "goo.gl", "ow.ly", "buff.ly", "is.gd",
                   "rebrand.ly", "cutt.ly", "shorturl.at", "tiny.cc"}
CHANNEL_RE = re.compile(r"youtube channel|\bchannel$|\bon (?:instagram|tiktok|youtube|x)$", re.I)
COURSE_NAME_RE = re.compile(
    r"\b(?:course|courses|specialization|academy|bootcamp|intensive|tutorial|fundamentals|"
    r"elements of ai|essence of|kaggle|learn:|career essentials|skillsbuild|cs50\w*)\b", re.I)
TOOL_TYPES = ("tool", "model", "repo", "language", "course", "company", "channel", "other")
FILE_NAME_RE = re.compile(r"\.(?:xlsx?|csv|pdf|docx?|pptx?|txt|json|zip)$", re.I)   # 'jobs.xlsx' is a file
SHARED_LINK_LIMIT = 3         # a link used by this many different tools is a guess, not theirs


def load_tool_catalog() -> dict:
    try:
        data = json.loads(TOOL_CATALOG_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {"aliases": data.get("aliases", {}), "entries": data.get("entries", {}),
            "stoplist": data.get("stoplist", [])}


def tool_link_ok(link: str) -> bool:
    """A real web page: not an API endpoint, a file name, a shortener or text with spaces."""
    if re.search(r"\s|%20|\|", link) or not re.match(r"https?://[^/\s]+\.[a-z]{2,}(?:[/?#]|$)", link, re.I):
        return False
    parts = urlsplit(link)
    host, path = (parts.hostname or "").lower(), parts.path.lower()
    if host.removeprefix("www.") in LINK_SHORTENERS or host.endswith(".pdf") or path.endswith(".pdf"):
        return False
    return not (host.startswith(("api.", "mcp.")) or host.endswith("googleapis.com")
                or path.startswith("/api/") or re.search(r"/v\d+(?:alpha|beta)?\d*(?:/|$)", path))


def tool_type(name: str, link: str) -> str:
    if CHANNEL_RE.search(name):
        return "channel"
    if COURSE_NAME_RE.search(name):
        return "course"
    if YOUTUBE_ID_RE.search(link):               # a video the reel named, not a tool
        return "video"
    return "repo" if GITHUB_REPO_RE.search(link) else "tool"


def catalog_maps(catalog: dict | None = None) -> tuple[dict, dict, set]:
    """(aliases, entries, stoplist), keyed by squash(name). One place, so /tools and new notes
    always clean names the same way."""
    cat = catalog if catalog is not None else load_tool_catalog()
    return ({squash(k): v for k, v in cat.get("aliases", {}).items()},
            {squash(k): (k, v) for k, v in cat.get("entries", {}).items()},
            {squash(s) for s in cat.get("stoplist", [])})


def clean_tools(raw: list[tuple[str, str, str]], catalog: dict | None = None) -> list[tuple]:
    """(name, link, note file) rows -> (name, link or 'No repo found', notes count, type).
    Folds aliases and 'X GitHub'-style names into one tool, drops stoplist names and bad links."""
    aliases, entries, stop = catalog_maps(catalog)
    groups: dict[str, dict] = {}
    for name, link, note in raw:
        name, link = name.replace("�", "").strip(), link.strip()
        if "/search?" in link:                        # old notes: a search link is not a repo
            link = ""
        if squash(name) in GENERIC_REPO_NAMES:        # 'GitHub Repository' -> the repo's name
            m = GITHUB_REPO_RE.search(link)
            if not m:
                continue
            name = m.group(2).removesuffix(".git")
        folded = TOOL_SUFFIX_RE.search(name)
        if folded and name[:folded.start()].strip():
            name = name[:folded.start()].strip()
        name = aliases.get(squash(name), name)
        key = squash(name)
        if not key or key in stop or FILE_NAME_RE.search(name):
            continue
        g = groups.setdefault(key, {"names": {}, "notes": set(), "own": [], "folded": []})
        g["names"][name] = g["names"].get(name, 0) + 1
        g["notes"].add(note)
        if link:
            g["folded" if folded else "own"].append(link)
    users: dict[str, set] = {}
    for key, g in groups.items():
        for link in g["own"] + g["folded"]:
            users.setdefault(link.rstrip("/").lower(), set()).add(key)
    shared = {link for link, keys in users.items() if len(keys) >= SHARED_LINK_LIMIT}
    tools = []
    for key, g in groups.items():
        name, info = entries.get(key) or (max(g["names"], key=g["names"].get), {})
        good = [l for l in g["folded"] + g["own"]       # a 'Website'/'GitHub' link is the best guess
                if tool_link_ok(l) and l.rstrip("/").lower() not in shared]
        link = info.get("link") or (good[0] if good else "")
        tools.append((name, link or "No repo found", len(g["notes"]), info.get("type") or tool_type(name, link)))
    return sorted(tools, key=lambda t: (-t[2], t[0].lower()))


def catalog_by_tool_key(entries: dict) -> dict:
    """The catalog entries keyed by tool_key, so 'Awesome Design Skill' finds 'Awesome Design'."""
    return {tool_key(name): (name, info) for name, info in entries.values()}


def catalog_links() -> dict[str, str]:
    """tool_key -> link, from the catalog only. It beats links in older notes and GitHub search."""
    return {k: info["link"] for k, (_, info) in catalog_by_tool_key(catalog_maps()[1]).items()
            if info.get("link")}


def clean_resources(resources: list, catalog: dict | None = None) -> list:
    """A new note's resources, cleaned with the /tools catalog rules: alias -> one name, stoplist,
    file names and non-tool types (company, course, language...) dropped, the catalog link used.
    Any other link must already be one the video showed (drop_invented_links runs first)."""
    aliases, entries, stop = catalog_maps(catalog)
    kept: dict[str, dict] = {}
    for r in resources:
        if not isinstance(r, dict):
            continue
        name = str(r.get("name", "")).replace("�", "").strip()
        name = aliases.get(squash(name), name)
        key = squash(name)
        if not key or key in stop or FILE_NAME_RE.search(name):
            continue
        name, info = entries.get(key) or catalog_by_tool_key(entries).get(tool_key(name), (name, {}))
        if info.get("type", "tool") not in TOOL_TYPES_SHOWN:
            continue
        link = str(r.get("link", "")).strip()
        if link and not link.lower().startswith("http") and BARE_DOMAIN_RE.match(link):
            link = "https://" + link                  # 'strix.ai/docs' shown on screen
        link = info.get("link") or (link if tool_link_ok(link) else "")
        if key in kept:                               # 'Claw Code' and 'Claude Code': one line
            kept[key]["link"] = kept[key]["link"] or link
            kept[key]["unverified"] = kept[key].get("unverified") and r.get("unverified")
            continue
        kept[key] = {**r, "name": name, "link": link}
    return [{k: v for k, v in r.items() if k != "unverified" or v} for r in kept.values()]


NAME_FIXES_FILE = Path(__file__).with_name("name_fixes.json")
NAME_FIXES_LOCAL_FILE = Path(os.getenv("NAME_FIXES_LOCAL_FILE", "name_fixes.local.json"))  # /fixname adds here
NEAR_WORDS = 4                # a 'near' word must be this many words away or closer
FUZZY_MIN_KEY = 5             # shorter names ('Grok', 'Groq') are too close to guess between


def load_name_fixes() -> list[dict]:
    """The shipped mishearing list plus your /fixname pairs (yours last, so they win)."""
    fixes = []
    for file in (NAME_FIXES_FILE, NAME_FIXES_LOCAL_FILE):
        try:
            fixes += json.loads(file.read_text(encoding="utf-8")).get("fixes", [])
        except (OSError, ValueError, AttributeError):
            pass
    return [f for f in fixes if isinstance(f, dict)
            and squash(str(f.get("wrong", ""))) and str(f.get("right", "")).strip()]   # '-' alone would match everywhere


def name_fix_re(wrong: str) -> re.Pattern:
    """'cloud code' matches 'Cloud Code', 'cloud-code' and 'cloudcode', only as whole words."""
    words = [re.escape(w) for w in re.split(r"[\s-]+", wrong.strip())]
    return re.compile(r"(?<![\w-])" + r"[\s-]*".join(words) + r"(?![\w-])", re.I)


def fix_names(text: str, fixes: list[dict] | None = None) -> str:
    """Fix known speech-to-text mishearings ('cloud code' -> 'Claude Code') in a transcript."""
    for fix in load_name_fixes() if fixes is None else fixes:
        near = {str(w).lower() for w in fix.get("near", [])}

        def swap(m, fix=fix, near=near):
            if near:
                # same sentence only; one newline is a Whisper pause, a blank line a new slide
                before = re.split(r"[.!?]|\n\n", m.string[:m.start()])[-1]
                after = re.split(r"[.!?]|\n\n", m.string[m.end():])[0]
                around = re.findall(r"\w+", before)[-NEAR_WORDS:] + re.findall(r"\w+", after)[:NEAR_WORDS]
                if not near & {w.lower() for w in around}:
                    return m.group(0)            # 'IQ test' stays 'IQ test'
            return str(fix["right"]).strip()
        text = name_fix_re(str(fix["wrong"])).sub(swap, text)
    return text


@_locked(_write_lock)
def add_name_fix(wrong: str, right: str) -> None:
    """/fixname: keep the pair in name_fixes.local.json (a newer pair for the same word wins)."""
    try:
        fixes = json.loads(NAME_FIXES_LOCAL_FILE.read_text(encoding="utf-8")).get("fixes", [])
    except (OSError, ValueError, AttributeError):
        fixes = []
    fixes = [f for f in fixes if isinstance(f, dict) and squash(str(f.get("wrong", ""))) != squash(wrong)]
    write_json_atomic(NAME_FIXES_LOCAL_FILE, {"fixes": fixes + [{"wrong": wrong, "right": right}]})


@_locked(_write_lock)
def apply_name_fix(path: Path, wrong: str, right: str) -> int:
    """Swap a wrong name for the right one everywhere in one note. Returns how many were swapped."""
    text = path.read_text(encoding="utf-8")
    new, count = name_fix_re(wrong).subn(right, text)
    if count and new != text:
        write_text_atomic(path, new)
        after_notes_change()
    return count


def edit_distance(a: str, b: str) -> int:
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, cb in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (ca != cb))
    return row[-1]


def fuzzy_catalog_names(resources: list, catalog: dict | None = None) -> list:
    """'Sornet 5' -> 'Sonnet 5' when exactly one catalog name is a small typo away.
    A name with no close catalog name, or two equally close ones, is not changed."""
    aliases, entries, _ = catalog_maps(catalog)
    names = {k: name for k, (name, _) in entries.items()} | aliases
    names |= {tool_key(n): n for n in list(names.values())}
    for r in resources:
        if not isinstance(r, dict):
            continue
        key = tool_key(str(r.get("name", "")))
        if len(key) < FUZZY_MIN_KEY or key in names or squash(str(r.get("name", ""))) in names:
            continue
        limit = 1 if len(key) < 9 else 2
        close = {tool_key(name): name for k, name in names.items()   # 'Playwright CLI' = 'Playwright'
                 if abs(len(k) - len(key)) <= limit and edit_distance(key, k) <= limit}
        if len(close) == 1:
            r["name"] = close.popitem()[1]
    return resources


def raw_tools() -> list[tuple[str, str, str]]:
    """(name, link, note file name) for each line under '## Resources' in every note."""
    rows = []
    folders = [f for f in (NOTES_DIR, PENDING_DIR) if f.is_dir()]
    for path in (p for f in folders for p in note_paths(f)):
        for line in note_sections(path).get("Resources", []):
            m = TOOL_LINE_RE.match(line)
            name = m.group(1).strip() if m else ""
            if name and not name.endswith("(unverified)"):
                rows.append((name, m.group(2) or "", path.name))
    return rows


def all_tools() -> list[tuple[str, str, int, str]]:
    """(name, link or 'No repo found', notes count, type), cleaned. Most mentioned first."""
    return clean_tools(raw_tools())


def split_messages(lines: list[str], limit: int = 4000) -> list[str]:
    """Join lines into messages under Telegram's 4096-character limit."""
    messages, current = [], ""
    pieces = (line[i:i + limit] for line in lines for i in range(0, max(len(line), 1), limit))
    for line in pieces:                               # a long line (a transcript) is cut, not lost
        if current and len(current) + 1 + len(line) > limit:
            messages.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    return messages + [current] if current else messages


def all_tags() -> list[tuple[str, int]]:
    """Every tag with how many notes use it, most used first."""
    counts: dict[str, int] = {}
    if NOTES_DIR.exists():
        for p in note_paths(NOTES_DIR):
            for t in read_tags(p):
                counts[t] = counts.get(t, 0) + 1
    return sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))


SECTION_WEIGHT = {"title": 5, "Key points": 3, "Named": 3, "Countries": 3, "Resources": 3, "Summary": 2, "Phrases to use": 3, "Techniques": 3,
                  "Key quote": 3, "Main lesson": 3, "Habit to try": 2, "Claims to check": 2,
                  "Action items": 2, "Post caption": 1, "Transcript": 1, "On-screen text": 1}


def word_in(word: str, text: str) -> bool:
    """Is `word` in `text` (both lower case)? One or two letters ("ai", "uv") must be a
    whole word, or "ai" would match "said" and "again"."""
    if len(word) <= 2:
        return re.search(rf"(?<![a-z0-9]){re.escape(word)}(?![a-z0-9])", text) is not None
    return word in text


def search_notes(query: str, limit: int = 15, match_all: bool = True) -> list[dict]:
    """Find notes containing ALL words in the query (case-insensitive),
    or ANY of them with match_all=False (used by /ask).

    Matches in the title/key points rank higher than matches in the transcript.
    Returns newest first among equal scores.
    """
    words = [w for w in query.lower().split() if w]
    if not words or not NOTES_DIR.exists():
        return []
    results = []
    for note in note_paths(NOTES_DIR):
        lines = note.read_text(encoding="utf-8").splitlines()
        check = all if match_all else any
        whole = "\n".join(lines).lower()
        if not words or not check(word_in(w, whole) for w in words):
            continue
        title = lines[0].lstrip("# ").strip() if lines else note.stem
        score, snippet, section = 0, "", "title"
        for line in lines:
            if line.startswith("## "):
                section = line[3:].strip()
                continue
            low = line.lower()
            hits = sum(word_in(w, low) for w in words)
            if hits:
                score += hits * SECTION_WEIGHT.get(section, 1)
                if not snippet and section != "title":
                    snippet = make_snippet(line, words[0])
        results.append({"path": note, "title": title, "date": note.name[:10],
                        "snippet": snippet, "score": score})
    results.sort(key=lambda r: (r["score"], r["path"].name), reverse=True)
    return results[:limit]


# ---- Search by meaning: search_index.json ---------------------------------------------------
# search_index.json is private (it holds a vector per note file). Each entry keeps a hash of the
# embedded text, so only new or changed notes are embedded again. A new model rebuilds it all.

SEARCH_INDEX_FILE = Path(os.getenv("SEARCH_INDEX_FILE", "search_index.json"))
EMBED_MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")
EMBED_SECTIONS = ("Summary", "Named", "Countries", "Key points", "Phrases to use", "Techniques", "Resources")
MEANING_WEIGHT = 0.7                     # the rest (0.3) is the exact-word score
# A note with no exact or near-exact title match needs at least this raw meaning score (cosine 0-1).
# 0.6 from real notes: unrelated queries top out near 0.55, real matches start near 0.62.
# Tune it with tools/search_scores.py.
SEARCH_MIN_SCORE = float(os.getenv("SEARCH_MIN_SCORE", "0.6"))


def note_embed_text(path: Path) -> str:
    """Title, summary, key points and resources. Not the long transcript."""
    s = note_sections(path)
    return "\n".join([s["title"], *(l for sec in EMBED_SECTIONS for l in s.get(sec, []))])


def embed(texts: list[str], prefix: str) -> list[list[float]]:
    """nomic-embed-text wants 'search_document: ' or 'search_query: ' in front. Raises if Ollama is down."""
    r = requests.post(f"{OLLAMA_URL}/api/embed", timeout=120,
                      json={"model": EMBED_MODEL, "input": [prefix + t for t in texts],
                            "keep_alive": "30m"})      # stay loaded: a cold load adds ~3 s per search
    r.raise_for_status()
    return r.json()["embeddings"]


@_locked(_index_lock)
def sync_search_index() -> dict:
    """Load the index, embed new or changed notes, drop deleted ones. Saves only if it changed.
    A note is read again only when its modified time or size changed."""
    try:
        data = json.loads(SEARCH_INDEX_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if not isinstance(data, dict) or data.get("model") != EMBED_MODEL:
        data = {"model": EMBED_MODEL, "notes": {}}
    old = data["notes"]
    notes, todo, touched = {}, [], False
    for path in note_paths(NOTES_DIR) if NOTES_DIR.exists() else []:
        st = path.stat()
        stamp = [st.st_mtime_ns, st.st_size]
        entry = old.get(path.name)
        if entry and entry.get("stamp") == stamp:
            notes[path.name] = entry
            continue
        text = note_embed_text(path)
        digest = hashlib.sha1(text.encode("utf-8")).hexdigest()
        if entry and entry.get("hash") == digest:   # touched, but the embedded part is the same
            notes[path.name] = dict(entry, stamp=stamp, title=text.split("\n", 1)[0])
            touched = True
        else:
            todo.append((path.name, digest, text, stamp))
    # batches, each saved, so a slow first build keeps its progress if a request times out
    batches = [todo[i:i + 32] for i in range(0, len(todo), 32)]
    if not batches and (touched or notes.keys() != old.keys()):
        batches = [[]]                           # nothing to embed, but save once
    for batch in batches:
        if batch:
            vectors = embed([t for _, _, t, _ in batch], "search_document: ")
            for (name, digest, text, stamp), vec in zip(batch, vectors):
                notes[name] = {"hash": digest, "stamp": stamp, "title": text.split("\n", 1)[0],
                               "vector": vec}
        data["notes"] = notes
        try:
            write_json_atomic(SEARCH_INDEX_FILE, data)
        except OSError as exc:
            _log_notes(f"could not save {SEARCH_INDEX_FILE.name}: {exc!r}")
    return data


def _cosine(a: list[float], b: list[float]) -> float:
    dot = sum(x * y for x, y in zip(a, b))
    norm = (sum(x * x for x in a) * sum(y * y for y in b)) ** 0.5
    return dot / norm if norm else 0.0


# "free" and "ai" are in most notes here, so they say nothing in the exact-word score
SEARCH_STOPWORDS = {"free", "ai"}   # added to STOPWORDS, which is defined further down


TITLE_MATCH_MIN = 0.85            # how close the words must be to the title to count as "the title"


def title_match(query: str, title: str) -> float:
    """1.0 for the exact title (case, emoji and punctuation ignored), a bit less for a near-exact one,
    0 otherwise. '5 Claude Code Plugins for Better UI' is not near '25 Claude Code Plugins to Boost...'."""
    import difflib
    a, b = (" ".join(re.findall(r"\w+", t.lower())) for t in (query, title))
    ratio = difflib.SequenceMatcher(None, a, b).ratio() if a and b else 0.0
    return ratio if ratio >= TITLE_MATCH_MIN else 0.0


def ranked_search(query: str, limit: int = 10) -> tuple[list[dict], bool]:
    """(results, meaning_used). meaning_used is False when Ollama is down (exact words only).
    An exact or near-exact title match always comes first."""
    results, used = _meaning_ranked(query)
    for r in results:
        r["title_boost"] = title_match(query, r["title"])
        r["score"] += 1 + r["title_boost"] if r["title_boost"] else 0   # always above the 0-1 scores
    if used:   # raw cosine only: one shared word ("recipe") must not let an unrelated note through
        results = [r for r in results if r["title_boost"] or r["meaning_raw"] >= SEARCH_MIN_SCORE]
    results.sort(key=lambda r: (r["score"], r["path"].name), reverse=True)
    return results[:limit], used


def _meaning_ranked(query: str) -> tuple[list[dict], bool]:
    keywords = " ".join(w for w in query.split() if w.lower() not in STOPWORDS | SEARCH_STOPWORDS)
    exact = {r["path"].name: r for r in search_notes(keywords, limit=10_000, match_all=False)}
    top = max((r["score"] for r in exact.values()), default=0) or 1
    try:
        notes = sync_search_index()["notes"]
        qvec = embed([query], "search_query: ")[0]
    except (requests.RequestException, KeyError, ValueError, IndexError) as exc:
        _log_notes(f"meaning search off, using exact words: {exc!r}")
        return [dict(r, score=r["score"] / top, word_raw=r["score"]) for r in exact.values()], False
    meaning = {name: _cosine(qvec, e["vector"]) for name, e in notes.items()}
    # cosines bunch up (0.6-0.75), so spread them to 0-1 or the exact-word part decides alone
    low, high = min(meaning.values(), default=0), max(meaning.values(), default=0)
    spread = (high - low) or 1
    results = []
    for name, entry in notes.items():
        word = exact[name]["score"] / top if name in exact else 0.0
        results.append({"path": NOTES_DIR / name, "title": entry.get("title", name),
                        "date": name[:10], "snippet": exact[name]["snippet"] if name in exact else "",
                        "meaning_raw": meaning[name], "word_raw": exact[name]["score"] if name in exact else 0,
                        "score": MEANING_WEIGHT * (meaning[name] - low) / spread
                                 + (1 - MEANING_WEIGHT) * word})
    return results, True


def match_reason(path: Path, query: str) -> str:
    """The key point or summary line that matches the words best (first key point if none match)."""
    s = note_sections(path)
    lines = [ln.lstrip("- ").strip() for ln in s.get("Key points", []) + s.get("Summary", [])]
    words = [w for w in query.lower().split() if w not in STOPWORDS | SEARCH_STOPWORDS]
    best = max(lines, key=lambda ln: sum(word_in(w, ln.lower()) for w in words), default="")
    return best if len(best) <= 120 else best[:119].rstrip() + "…"


def make_snippet(line: str, word: str, width: int = 110) -> str:
    """A short piece of the line around the matched word."""
    line = strip_status(line.lstrip("- ").replace("[ ] ", "").replace("[x] ", ""))
    i = max(line.lower().find(word) - width // 3, 0)
    piece = line[i:i + width].strip()
    return ("…" if i > 0 else "") + piece + ("…" if i + width < len(line) else "")


def note_summary_text(path: Path) -> str:
    """The note without the long Transcript / On-screen text sections."""
    text = path.read_text(encoding="utf-8")
    return hide_status(text.split("\n## Transcript")[0].strip())


@_locked(_write_lock)
def complete_actions(numbers: list[int], mark: str = "x") -> list[str]:
    """Tick off actions by their /todo number. Returns the texts that were ticked.

    mark="x" -> done:    '- [x] ...'
    mark="-" -> skipped: '- [-] ...' (no longer shown in /todo, but kept in the note)
    """
    actions = open_actions()
    chosen = [actions[n - 1] for n in sorted(set(numbers)) if 1 <= n <= len(actions)]
    by_file: dict[Path, list[int]] = {}
    for a in chosen:
        by_file.setdefault(a["path"], []).append(a["line"])
    for path, line_nos in by_file.items():
        lines = path.read_text(encoding="utf-8").splitlines()
        for i in line_nos:
            # Record the date too (Obsidian Tasks style): ✅ = done, ❌ = skipped
            stamp = f" {'✅' if mark == 'x' else '❌'} {datetime.now():%Y-%m-%d}"
            lines[i] = set_status(lines[i].replace("- [ ] ", f"- [{mark}] ", 1)) + stamp
        write_text_atomic(path, "\n".join(lines) + "\n")
    if chosen:
        after_notes_change()
    return [a["action"] for a in chosen]


# ---- /add and the Other idea button: to-dos and notes added by hand ------------------------

TASKS_NOTE_SLUG = "my-to-dos"      # /add task puts every to-do into this one note


def insert_action(lines: list[str], text: str) -> list[str]:
    """Add '- [ ] [open] text' at the end of '## Action items' (made before the transcript if missing)."""
    line = action_line(clean_actions([text])[0])
    if "## Action items" not in lines:
        at = lines.index("## Transcript") if "## Transcript" in lines else len(lines)
        return lines[:at] + ["## Action items", line, ""] + lines[at:]
    i = lines.index("## Action items") + 1
    while i < len(lines) and lines[i].startswith(("- ", "  ")):
        i += 1                                   # past the to-dos and their 'Learned' lines
    return lines[:i] + [line] + lines[i:]


def manual_note(title: str, text: str = "", actions: list[str] = ()) -> Path:
    """A note made by hand, in the same format as a reel note (no transcript to save)."""
    data = {"title": title, "category": "other", "summary": text or title, "key_points": [],
            "resources": [], "tags": [], "action_items": clean_actions(list(actions))}
    return save_note(data, "", "", "")


@_locked(_write_lock)
def add_task(text: str) -> Path:
    """/add task: one more open to-do in the 'My to-dos' note (made the first time)."""
    found = [p for p in note_paths(NOTES_DIR) if p.stem.endswith("_" + TASKS_NOTE_SLUG)] \
        if NOTES_DIR.is_dir() else []
    if not found:
        return manual_note("My to-dos", "To-dos added with /add task.", [text])
    path = found[-1]
    lines = insert_action(path.read_text(encoding="utf-8").split("\n"), text)
    write_text_atomic(path, "\n".join(lines))
    after_notes_change()
    return path


def short_key(text: str) -> str:
    """8 characters that fit in a Telegram button (callback data is at most 64 bytes)."""
    import hashlib
    return hashlib.md5(text.encode("utf-8")).hexdigest()[:8]


def other_ideas(path: Path) -> list[str]:
    """The lines under '## Other ideas', without their '- '."""
    ideas, section = [], ""
    for line in path.read_text(encoding="utf-8").split("\n"):
        if line.startswith("## "):
            section = line[3:].strip()
        elif section == "Other ideas" and line.startswith("- "):
            ideas.append(line[2:].strip())
    return ideas


@_locked(_write_lock)
def idea_to_action(note_key: str, idea_key: str) -> tuple[str, str] | None:
    """Move one '## Other ideas' line into '## Action items' as an open to-do.
    Returns (note title, idea), or None if the note or the idea is not there (already moved)."""
    path = next((p for p in note_paths(NOTES_DIR) if short_key(p.name) == note_key), None) \
        if NOTES_DIR.is_dir() else None
    if path is None:
        return None
    lines, section = path.read_text(encoding="utf-8").split("\n"), ""
    for i, line in enumerate(lines):
        if line.startswith("## "):
            section = line[3:].strip()
        elif section == "Other ideas" and line.startswith("- ") and short_key(line[2:].strip()) == idea_key:
            idea = line[2:].strip()
            del lines[i]
            start = lines.index("## Other ideas")
            if start + 1 == len(lines) or not lines[start + 1].startswith("- "):   # last idea: drop the heading
                del lines[start]
            write_text_atomic(path, "\n".join(insert_action(lines, idea)))
            after_notes_change()
            return lines[0].lstrip("# ").strip(), idea
    return None


# ---- "What did you learn?": one line saved under a done action --------------------------------
# After you tick an action, the bot asks for one line. It is saved in the note, right under
# the done action, like this (two spaces in front, so it is NOT a to-do and not an action line):
#   - [x] Read the docs ✅ 2026-11-20
#     - 💡 Learned: the docs have a quick start page
# The to-do code ignores it. /month shows it, and /ask and chat can find it.

LEARNED_PREFIX = "  - 💡 Learned: "
MAX_LEARNING = 300
SKIP_ANSWERS = {"skip", "no", "none", "nothing", "n/a", "na", "later", "pass", "-"}


def clean_learning(text) -> str:
    """One short plain line from what you typed. '' means nothing to save (empty, or "skip")."""
    one = " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", str(text or "")).split())
    one = re.sub(r"^(?:[-*•]|\d+[.)])\s+", "", one)               # a leading bullet or number
    if one.lower().strip(" .!") in SKIP_ANSWERS:
        return ""
    return one if len(one) <= MAX_LEARNING else one[:MAX_LEARNING - 1].rstrip() + "…"


def done_line_text(line: str) -> str | None:
    """'- [x] 🔥 🧠 Do it 📅 2026-11-20 ✅ 2026-11-19' -> 'Do it'. None if it is not a done line."""
    if not line.startswith("- [x] "):
        return None
    rest = re.sub(r"\s*✅ \d{4}-\d{2}-\d{2}\s*$", "", strip_status(line[6:]))
    rest = split_kind(strip_priority(rest))[1]
    return split_due(rest)[0].strip()


DONE_STAMP_RE = re.compile(r"\s*✅ \d{4}-\d{2}-\d{2}\s*$")


@_locked(_write_lock)
def undo_done(name: str, text: str) -> bool:
    """A mistaken Done: put the action back to open ('- [ ] [open] ...', no ✅ date).
    The last ticked line with this text in the note is used. False when it is not there."""
    path = find_note_file(name)
    if path is None:
        return False
    lines = path.read_text(encoding="utf-8").splitlines()
    for i in range(len(lines) - 1, -1, -1):
        if done_line_text(lines[i]) == text:
            lines[i] = set_status("- [ ] " + DONE_STAMP_RE.sub("", lines[i])[6:])
            write_text_atomic(path, "\n".join(lines) + "\n")
            after_notes_change()
            return True
    return False


def find_note_file(name: str) -> Path | None:
    """The note by file name: in the notes folder, or waiting on this PC."""
    for folder in (NOTES_DIR, PENDING_DIR):
        if (folder / name).is_file():
            return folder / name
    return None


@_locked(_write_lock)
def add_learning(note_name: str, action_text: str, learning: str) -> bool:
    """Save one line under the done action. A second answer replaces the first.
    Returns False if there is nothing to save or the done action is not in the note."""
    learning = clean_learning(learning)
    path = find_note_file(note_name)
    if not learning or path is None:
        return False
    lines = path.read_text(encoding="utf-8").splitlines()
    matches = [i for i, ln in enumerate(lines) if done_line_text(ln) == action_text.strip()]
    if not matches:
        return False
    today = f"✅ {datetime.now():%Y-%m-%d}"
    i = ([m for m in matches if lines[m].rstrip().endswith(today)] or matches)[-1]
    line = LEARNED_PREFIX + learning
    if i + 1 < len(lines) and lines[i + 1].startswith(LEARNED_PREFIX):
        lines[i + 1] = line
    else:
        lines.insert(i + 1, line)
    write_text_atomic(path, "\n".join(lines) + "\n")
    after_notes_change()
    return True


# ---- weekly stats ---------------------------------------------------------

DONE_DATE_RE = re.compile(r"^- \[(x|-)\] .*(✅|❌) (\d{4}-\d{2}-\d{2})\s*$")


def done_actions(since: date | None = None) -> list[dict]:
    """Ticked (not skipped) actions, newest first: {'date', 'action', 'title', 'learned'}."""
    found = []
    for _, path in _note_files():
        lines = path.read_text(encoding="utf-8").splitlines()
        title = lines[0].lstrip("# ").strip() if lines else path.stem
        for n, line in enumerate(lines):
            m = DONE_DATE_RE.match(line)
            if not m or m.group(1) != "x" or (since and date.fromisoformat(m.group(3)) < since):
                continue
            after = lines[n + 1] if n + 1 < len(lines) else ""
            found.append({"date": m.group(3), "action": done_line_text(line) or line, "title": title,
                          "learned": after[len(LEARNED_PREFIX):].strip()
                                     if after.startswith(LEARNED_PREFIX) else "", "file": path.name})
    found.sort(key=lambda d: (d["date"], d["file"]), reverse=True)
    return found


DONE_PAGE = 10


def creator_scores() -> list[dict]:
    """Per creator: notes saved, actions done and actions still open, most done first.
    The creator is the note's '- Creator:' line without its link; notes without one are left out."""
    by: dict[str, dict] = {}
    for _, path in _note_files():
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
        except FileNotFoundError:
            continue
        name = re.sub(r"\s+https?://\S+.*$", "", _header_value(lines, "Creator")).strip()
        if not name:
            continue
        row = by.setdefault(name.lower(), {"creator": name, "notes": 0, "done": 0, "open": 0})
        row["notes"] += 1
        section = ""
        for line in lines:
            if line.startswith("## "):
                section = line[3:].strip()
            elif section in ("Action items", "Habit to try"):
                m = DONE_DATE_RE.match(line)
                row["done"] += bool(m and m.group(1) == "x")
                row["open"] += line.startswith("- [ ] ")
    return sorted(by.values(), key=lambda r: (-r["done"], -r["notes"], r["creator"].lower()))


def creators_text(rows: list[dict], top: int = 15) -> str:
    """/creators: whose reels turn into things you actually do."""
    if not rows:
        return "No creator names in your notes yet."
    lines = [f"🎬 Creators whose reels you acted on ({len(rows)} creators):", ""]
    for r in rows[:top]:
        lines.append(f"{r['creator']}: {r['done']} done, {r['open']} open, {r['notes']} "
                     f"note{'s' if r['notes'] != 1 else ''}")
    if len(rows) > top:
        lines.append(f"\n…and {len(rows) - top} more.")
    return "\n".join(lines)


def done_list_text(items: list[dict], page: int, week: bool) -> str:
    """One page of /done: date, action, note title, and the learning if there is one."""
    if not items:
        return "Nothing ticked in the last 7 days yet." if week else "Nothing ticked yet. Use /done 2 after /todo."
    pages = (len(items) + DONE_PAGE - 1) // DONE_PAGE
    head = f"✅ {len(items)} done" + (" in the last 7 days" if week else "") + f" (page {page + 1} of {pages}):"
    lines = [head]
    for d in items[page * DONE_PAGE:(page + 1) * DONE_PAGE]:
        lines.append(f"\n{d['date']} · {d['action']}\n📝 {d['title']}")
        if d["learned"]:
            lines.append(f"💡 {d['learned']}")
    return "\n".join(lines)


# ---- INDEX.md, DONE.md, WEEKLY.md: plain lists for an outside AI reader (never notes) ------

def folder_files_dir() -> Path:
    """The notes folder, or the pending folder on this PC when the notes folder is missing."""
    return NOTES_DIR if notes_ready() else PENDING_DIR


def write_folder_file(name: str, text: str) -> None:
    """Write one of FOLDER_FILES. A failure is only logged: it never stops a save or a tick."""
    try:
        folder = folder_files_dir()
        folder.mkdir(parents=True, exist_ok=True)
        write_text_atomic(folder / name, text.rstrip() + "\n")
    except OSError as exc:
        _log_notes(f"could not write {name}: {exc!r}")


def action_counts(lines: list[str]) -> dict:
    """{'open', 'done', 'skipped'} for the to-dos under Action items and Habit to try."""
    counts, section = {"open": 0, "done": 0, "skipped": 0}, ""
    for line in lines:
        if line.startswith("## "):
            section = line[3:].strip()
        elif section in ("Action items", "Habit to try") and STATUS_LINE_RE.match(line):
            counts[STATUS_WORD[line[3]]] += 1
    return counts


def index_text() -> str:
    """INDEX.md: one line per note, newest first (date, title, category, action counts)."""
    rows = []
    for _, path in _note_files():
        lines = path.read_text(encoding="utf-8").splitlines()
        saved = _note_date(path, lines)
        c = action_counts(lines)
        rows.append((f"{saved:%Y-%m-%d %H:%M}" if saved else "-", path.name,
                     f"- {saved:%Y-%m-%d}" if saved else "- -",
                     lines[0].lstrip("# ").strip() if lines else path.stem,
                     _header_value(lines, "Type") or _header_value(lines, "Category") or "other", c))
    rows.sort(key=lambda r: (r[0], r[1]), reverse=True)
    return "\n".join(["# Notes index", "", "Newest first. Date | title | category | actions.", ""]
                     + [f"{d} | {t} | {cat} | open {c['open']}, done {c['done']}"
                        for _, _, d, t, cat, c in rows])


def done_file_text() -> str:
    """DONE.md: the same list as /done (date, action, note title, learning), newest first."""
    return "\n".join(["# Done actions", "", "Newest first. Date | action | note | learned.", ""]
                     + [f"- {d['date']} | {d['action']} | {d['title']}"
                        + (f" | Learned: {d['learned']}" if d["learned"] else "")
                        for d in done_actions()])


def rebuild_folder_files() -> None:
    """Rebuild INDEX.md and DONE.md (WEEKLY.md is written by the weekly review)."""
    try:
        write_folder_file("INDEX.md", index_text())
        write_folder_file("DONE.md", done_file_text())
    except OSError as exc:
        _log_notes(f"could not rebuild INDEX.md / DONE.md: {exc!r}")


# ---- /delete and /undelete: a deleted note is moved to deleted/, never removed --------------

DELETED_SUBDIR = "deleted"      # note_paths() lists only the top folder, so deleted/ is never scanned


def after_notes_change() -> None:
    """After any note change: rebuild INDEX.md and DONE.md, and sync the search index.
    The sync only embeds notes whose searched text changed (a tick changes no searched text)."""
    rebuild_folder_files()
    try:
        sync_search_index()
    except Exception as exc:                     # Ollama off: the next search syncs it
        _log_notes(f"search index not updated: {exc!r}")


# ---- notes added to the folder by someone else (e.g. Muse) --------------------------------

NOTE_NAME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}_\d{4}_")
OUTSIDE_TODO_RE = re.compile(r"^[-*] (?:\[([ xX-])\] )?")


def tidy_outside_note(text: str, path: Path) -> str:
    """Give a note written outside the bot the bot's format: '# Title', the Date, Category and
    Source header lines, and '- [ ] [open]' to-dos. A bot note comes back unchanged."""
    lines = text.lstrip("﻿").strip("\n").split("\n")
    if not lines[0].startswith("# "):
        lines.insert(0, f"# {path.stem.replace('_', ' ').replace('-', ' ').strip() or 'Note'}")
    saved = _note_date(path, lines) or datetime.fromtimestamp(path.stat().st_mtime)
    missing = [f"- {k}: {v}" for k, v in (("Date", f"{saved:%Y-%m-%d %H:%M}"),
                                          ("Category", "other"), ("Source", "-"))
               if not _header_value(lines, k) and not (k == "Category" and _header_value(lines, "Type"))]
    if missing:
        i = 1
        while i < len(lines) and not lines[i].strip():
            i += 1
        if i < len(lines) and re.match(r"- [A-Z][A-Za-z ]*: ", lines[i]):
            while i < len(lines) and lines[i].startswith("- "):
                i += 1                           # after the header lines it already has
            lines[i:i] = missing
        else:
            lines[1:i] = ["", *missing, ""]
    section = ""
    for n, line in enumerate(lines):
        if line.startswith("## "):
            section = line[3:].strip()
        elif section in ("Action items", "Habit to try") and (m := OUTSIDE_TODO_RE.match(line)):
            box = (m.group(1) or " ").lower()
            lines[n] = set_status(f"- [{box}] " + line[m.end():])
    return "\n".join(lines) + "\n"


@_locked(_write_lock)
def adopt_outside_notes() -> tuple[list[Path], dict[str, str]]:
    """Notes put in the notes folder by someone else: fix their format, give them the bot's
    file name (date first, so /notes sorts them), then rebuild INDEX.md and the search index.
    A to-do id is made from the file name, so a renamed note's reminders and /cleanup undo
    move to the new name. Returns (the notes that changed, {old to-do id: new id}).
    Runs when the bot starts and every 5 minutes."""
    changed, moved, renamed = [], {}, {}
    if not notes_ready():
        return changed, moved
    paths = note_paths(NOTES_DIR)
    try:
        before = open_actions() if any(not NOTE_NAME_RE.match(p.name) for p in paths) else []
    except (OSError, UnicodeDecodeError) as exc:   # a broken note: no ids to move, still adopt
        _log_notes(f"could not read the to-dos before adopting: {exc!r}")
        before = []
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
            new = tidy_outside_note(text, path)
            target = path
            if not NOTE_NAME_RE.match(path.name):
                lines = new.split("\n")
                saved = _note_date(path, lines) or datetime.fromtimestamp(path.stat().st_mtime)
                target = _free_name(NOTES_DIR, f"{saved:%Y-%m-%d_%H%M}_"
                                               f"{slugify(lines[0].lstrip('# '))}.md")
            if target == path and tidy_headings(new) == text:
                continue
            write_text_atomic(target, new)
            if target != path:
                path.unlink()                    # only after the new file is written
                renamed[path.name] = target.name
                for a in before:
                    if a["path"] == path:        # same text, so only the file name part changes
                        repeat = int(a["id"].rsplit("-", 1)[1]) if "-" in a["id"] else 1
                        moved[a["id"]] = action_key(target, a["action"], repeat)
            changed.append(target)
        except (OSError, UnicodeDecodeError) as exc:
            _log_notes(f"could not adopt {path.name}: {exc!r}")
    if renamed:
        move_saved_ids(moved, renamed)
    if changed:
        _log_notes(f"adopted {len(changed)} outside note(s): {[p.name for p in changed]}")
        after_notes_change()
    return changed, moved


@_locked(_write_lock)
def move_saved_ids(moved: dict[str, str], renamed: dict[str, str]) -> None:
    """After notes were renamed: reminders follow the new to-do ids, and the last /cleanup
    undo follows the new file names. Done/skipped and priority are in the note itself."""
    reminders = load_reminders()
    if any(r["action_id"] in moved for r in reminders):
        save_reminders([dict(r, action_id=moved.get(r["action_id"], r["action_id"]))
                        for r in reminders])
    try:
        undo = json.loads(CLEANUP_UNDO_FILE.read_text(encoding="utf-8"))
        if any(i["path"] in renamed for i in undo["items"]):
            for i in undo["items"]:
                i["path"] = renamed.get(i["path"], i["path"])
            write_json_atomic(CLEANUP_UNDO_FILE, undo)
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        pass                                     # no /cleanup to undo


@_locked(_write_lock)
def delete_note(path: Path) -> Path:
    """Move the note into deleted/ next to it and remember it for /undelete."""
    folder = path.parent / DELETED_SUBDIR
    folder.mkdir(exist_ok=True)
    target = _free_name(folder, path.name)
    guard_write(target)
    os.replace(path, target)
    state = load_state()
    state["deleted"] = (_deleted_list(state) + [{"from": str(path), "to": str(target)}])[-UNDELETE_KEEP:]
    state.pop("last_deleted", None)
    save_state(state)
    after_notes_change()
    return target


UNDELETE_KEEP = 10        # how many deletes /undelete remembers


def _deleted_list(state: dict) -> list[dict]:
    """The remembered deletes, oldest first (an older bot kept only 'last_deleted')."""
    return list(state.get("deleted", [])) + ([state["last_deleted"]] if state.get("last_deleted") else [])


def deleted_notes() -> list[dict]:
    """Deleted notes that can still be put back, newest first: {'key', 'title', 'from', 'to'}."""
    found = []
    for item in reversed(_deleted_list(load_state())):
        to = Path(item["to"])
        if to.is_file():
            first = to.read_text(encoding="utf-8").split("\n", 1)[0]
            found.append(dict(item, key=short_key(item["to"]),
                              title=first.lstrip("# ").strip() if first.startswith("# ") else to.stem))
    return found


@_locked(_write_lock)
def undelete_note(key: str | None = None) -> Path | None:
    """Put a deleted note back: the one with this key (from deleted_notes), or the newest.
    None if there is nothing to put back."""
    item = next((d for d in deleted_notes() if key in (None, d["key"])), None)
    if item is None:
        return None
    old = Path(item["from"])
    back = _free_name(old.parent, old.name)
    guard_write(back)
    os.replace(item["to"], back)
    state = load_state()
    state["deleted"] = [d for d in _deleted_list(state) if d["to"] != item["to"]]
    state.pop("last_deleted", None)
    save_state(state)
    after_notes_change()
    return back


# ---- backfill: give older notes the header order and the [open]/[done] status words --------

HEADER_ORDER = ("Date", "Category", "Tags", "Source")


def backfill_text(path: Path, text: str) -> str:
    """The note with its header as title, Date, Category, Tags, Source (then the other header
    lines, unchanged), and a status word on every to-do. The rest is not touched."""
    lines = text.splitlines()
    if not lines or not lines[0].startswith("# "):
        return text
    end = next((i for i, ln in enumerate(lines) if ln.startswith("## ")), len(lines))
    head = lines[1:end]
    found = {k: next((ln for ln in head if ln.startswith(f"- {k}:")
                      or (k == "Category" and ln.startswith("- Type:"))), None)   # Type = new Category
             for k in HEADER_ORDER}
    rest = [ln for ln in head if ln not in found.values()]
    saved = _note_date(path, lines)
    found["Date"] = found["Date"] or (f"- Date: {saved:%Y-%m-%d %H:%M}" if saved else None)
    found["Category"] = found["Category"] or "- Category: other"
    found["Tags"] = found["Tags"] or tags_line([])
    found["Source"] = found["Source"] or "- Source: -"
    if rest and not rest[0].strip():
        rest.pop(0)                              # the blank line under the title; added back below
    new_head = [lines[0], "", *[v for v in found.values() if v], *rest]
    if new_head[-1].strip():
        new_head.append("")
    section, body = "", []
    for line in lines[end:]:
        if line.startswith("## "):
            section = line[3:].strip()
        elif section in ("Action items", "Habit to try"):
            line = set_status(line)
        body.append(line)
    return "\n".join(new_head + body) + ("\n" if text.endswith("\n") else "")


def backfill_notes(apply: bool = False, limit: int | None = None) -> list[tuple[Path, str, str]]:
    """(path, old, new) for each note the backfill would change. apply=True writes them.
    It runs in its own process beside the bot, so each note is read again just before it is
    written: a tick made in the meantime is kept. shortcut: a tick in the last few milliseconds
    before the write can still be lost; a file lock would close that if it ever matters."""
    changes = []
    for _, path in _note_files():
        old = path.read_text(encoding="utf-8")
        new = backfill_text(path, old)
        if new != old:
            changes.append((path, old, new))
            if limit and len(changes) >= limit:
                break
    if apply:
        for path, old, new in changes:
            with _write_lock:
                try:
                    now = path.read_text(encoding="utf-8")
                except FileNotFoundError:            # deleted meanwhile: never write it back
                    continue
                if now != old:                       # the bot changed it meanwhile (a tick): build on that
                    new = backfill_text(path, now)
                if new != now:
                    write_text_atomic(path, new)
        after_notes_change()
    return changes


def news_roundup(today: date | None = None, days: int = 7) -> str:
    """The weekly review's short roundup of the week's finance and world-news notes
    ('' when there are none): one line each, the main claim or what happened."""
    since = (today or date.today()) - timedelta(days=days - 1)
    found = {"finance": [], "world-news": []}
    for path in note_paths(NOTES_DIR) if NOTES_DIR.is_dir() else []:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()
            s = note_sections(path)
        except FileNotFoundError:                # moved or deleted since the list
            continue
        saved = _note_date(path, lines)
        if s.get("category") in found and saved and saved.date() >= since:
            found[s["category"]].append(" ".join(s.get("Summary", [])) or s["title"])
    parts = []
    for kind, label in (("finance", "💰 Finance claims this week:"),
                        ("world-news", "🌍 World news this week:")):
        if found[kind]:
            parts += ["", label, *[f"• {full_sentences(t)}" for t in found[kind][-5:]]]
    return "\n".join(parts)          # no trailing newline: the next part brings its own gap


def full_sentences(text: str, limit: int = 150) -> str:
    """As many whole sentences as fit in `limit` (always the whole first one),
    so a claim is never cut mid-sentence."""
    sentences = re.split(r"(?<=[.!?])\s+", " ".join(text.split()))
    out = sentences[0]
    for s in sentences[1:]:
        if len(out) + 1 + len(s) > limit:
            break
        out += " " + s
    return out


def weekly_stats(today: date | None = None, days: int = 7) -> dict:
    """What happened in the last `days` days (see stats_between)."""
    today = today or date.today()
    return stats_between(today - timedelta(days=days - 1), today)


def stats_between(start: date, end: date) -> dict:
    """Reels saved, actions done/skipped (with their texts), categories and tags
    between two dates (inclusive), plus what's still open now. 'learned' holds (action, learning)."""
    stats = {"start": start, "end": end, "saved": 0, "done": 0, "skipped": 0,
             "categories": {}, "tags": {}, "done_items": [], "learned": []}
    if NOTES_DIR.exists():
        for path in note_paths(NOTES_DIR):
            try:
                created = date.fromisoformat(path.name[:10])
            except ValueError:
                created = None
            text = path.read_text(encoding="utf-8")
            if created and start <= created <= end:
                stats["saved"] += 1
                m = re.search(r"^- (?:Type|Category): (\w+)", text, re.M)
                cat = m.group(1) if m else "other"
                stats["categories"][cat] = stats["categories"].get(cat, 0) + 1
                for t in read_tags(path):
                    stats["tags"][t] = stats["tags"].get(t, 0) + 1
            note_lines = text.splitlines()
            for n, line in enumerate(note_lines):
                m = DONE_DATE_RE.match(line)
                if m and start <= date.fromisoformat(m.group(3)) <= end:
                    if m.group(1) == "x":
                        stats["done"] += 1
                        stats["done_items"].append(done_line_text(line))
                        after = note_lines[n + 1] if n + 1 < len(note_lines) else ""
                        if after.startswith(LEARNED_PREFIX):
                            stats["learned"].append((done_line_text(line),
                                                     after[len(LEARNED_PREFIX):].strip()))
                    else:
                        stats["skipped"] += 1
    actions = open_actions()
    stats["open"] = len(actions)
    stats["top_tags"] = sorted(stats["tags"].items(), key=lambda kv: (-kv[1], kv[0]))[:5]
    return stats


def month_range(today: date | None = None, previous: bool = False) -> tuple[date, date]:
    """(first day, last day) of this month so far, or of the whole previous month."""
    today = today or date.today()
    first = today.replace(day=1)
    if previous:
        last = first - timedelta(days=1)
        return last.replace(day=1), last
    return first, today


# ---- daily nudge ----------------------------------------------------------

def action_key(path: Path, text: str, repeat: int = 1) -> str:
    """Id made from the note's file name + the action's text (not its line number),
    so it stays the same when lines move, or the priority or due date changes.
    `repeat` tells apart the same text written twice in one note."""
    import hashlib
    key = hashlib.md5(f"{path.name}\n{text}".encode()).hexdigest()[:10]
    return key if repeat <= 1 else f"{key}-{repeat}"


def action_id(action: dict) -> str:
    """Short, stable id for an action (fits in a Telegram button)."""
    return action.get("id") or action_key(action["path"], action["action"])


def legacy_action_id(action: dict) -> str:
    """The old id (file-name hash + line number). Reminders saved before the
    change still use it."""
    import hashlib
    return hashlib.md5(action["path"].name.encode()).hexdigest()[:8] + ":" + str(action["line"])


def action_finished(text: str) -> bool:
    """Is there a done or skipped to-do with this text in any note?"""
    for _, path in _note_files():
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("- [-] "):        # read a skipped line like a done one
                line = "- [x] " + re.sub(r" ❌ (\d{4}-\d{2}-\d{2})\s*$", r" ✅ \1", line[6:])
            if done_line_text(line) == text:
                return True
    return False


def find_action(aid: str) -> tuple[int, dict] | None:
    """(position in /todo order starting at 1, action) for an id, or None if
    it's already done/skipped/deleted. Old 'hash:line' ids still work."""
    old_style = ":" in aid
    for n, a in enumerate(open_actions(), start=1):
        if action_id(a) == aid or (old_style and legacy_action_id(a) == aid):
            return n, a
    return None


def cleanup_plan() -> dict:
    """What /cleanup would skip. Nothing is changed here.

    * junk: "comment X / DM me / link in bio" actions (they are not real actions);
    * extras: in a note with several actions, all but the first one. Actions with a due date are always kept;
    * dups: a "Habit to try" and an action in the same note that are the same idea. One of
      the two is skipped: the habit, unless only the habit has a due date.
      Other "Habit to try" lines are always kept.
    `ids` = the action ids to skip; `left` = how many open actions remain after."""
    actions = open_actions()
    junk = [a for a in actions if LOW_PRIORITY_RE.search(a["action"])]
    junk_ids = {action_id(a) for a in junk}
    by_note: dict[Path, list[dict]] = {}
    for a in actions:
        if action_id(a) not in junk_ids and a["section"] == "Action items":
            by_note.setdefault(a["path"], []).append(a)
    extras = []
    for items in by_note.values():
        best = min(items, key=lambda a: a["line"])
        extras += [a for a in items if a is not best and not a["due"]]
    gone = junk_ids | {action_id(a) for a in extras}
    kept = [a for a in actions if a["section"] == "Action items" and action_id(a) not in gone]
    dup_ids: set[str] = set()
    for habit in actions:
        if habit["section"] != "Habit to try" or action_id(habit) in gone:
            continue
        twin = next((a for a in kept if a["path"] == habit["path"]
                     and similar_idea(habit["action"], a["action"])), None)
        if twin:
            dup_ids.add(action_id(twin) if habit["due"] and not twin["due"] else action_id(habit))
    ids = [action_id(a) for a in junk + extras] + sorted(dup_ids)
    return {"open": len(actions), "junk": len(junk), "extras": len(extras), "dups": len(dup_ids),
            "ids": ids, "left": len(actions) - len(ids),
            "notes": len({a["path"] for a in actions})}


def skip_actions_by_id(ids: list[str]) -> list[str]:
    """Skip ('- [-]') the open actions with these ids. Already done ones are ignored."""
    wanted = set(ids)
    numbers = [n for n, a in enumerate(open_actions(), start=1) if action_id(a) in wanted]
    return complete_actions(numbers, "-") if numbers else []


# ---- one habit at a time, checked for 7 days ---------------------------------------------
# A 🧠 habit is not a one-time tick. You pick ONE habit action; for 7 days the bot asks each
# evening "did you do it?". Then: it's a habit now (ticked done), one more week, or drop it.
# Saved in the state file as {"id", "start", "log": {date: true/false}}.

HABIT_DAYS = 7
HABIT_CHOICES = 6


def habit_choices() -> list[dict]:
    """The open 🧠 habit actions to pick from, in /todo order."""
    return [a for a in open_actions() if a["kind"] == "habit"][:HABIT_CHOICES]


def active_habit(today: date | None = None) -> dict | None:
    """The habit you picked, with its action, day number (1-7, more when the week is over)
    and log. None when there is none, or its action was done or skipped meanwhile."""
    habit = load_state().get("habit")
    if not habit:
        return None
    found = find_action(habit["id"])
    if found is None:
        return None
    day = ((today or date.today()) - date.fromisoformat(habit["start"])).days + 1
    return dict(habit, action=found[1], number=found[0], day=day)


@_locked(_write_lock)
def start_habit(aid: str, today: date | None = None) -> None:
    """Pick this habit for the next 7 days. It replaces any other: one habit at a time."""
    state = load_state()
    state["habit"] = {"id": aid, "start": (today or date.today()).isoformat(), "log": {}}
    save_state(state)


@_locked(_write_lock)
def log_habit(did: bool, today: date | None = None) -> None:
    state = load_state()
    if state.get("habit"):
        state["habit"]["log"][(today or date.today()).isoformat()] = did
        save_state(state)


@_locked(_write_lock)
def end_habit() -> None:
    state = load_state()
    state.pop("habit", None)
    save_state(state)


# ---- small private state (what was shown when, counters) ---------------------------------

STATE_FILE = Path(os.getenv("BOT_STATE_FILE", "bot_state.json"))


@_locked(_write_lock)
def count_usage(name: str) -> None:
    """Count one use of a command ('todo', '(chat)', '(link)') in the private state file."""
    state = load_state()
    usage = state.setdefault("usage", {})
    usage[name] = usage.get(name, 0) + 1
    state.setdefault("usage_since", date.today().isoformat())
    save_state(state)


def usage_text(commands=()) -> str:
    """The counts for /usage, most used first. Then the `commands` never used: candidates
    to hide from the help text and the BotFather list. With `commands`, an old count of a
    typo or a made-up command is not shown."""
    state = load_state()
    usage = {k: n for k, n in state.get("usage", {}).items()
             if not commands or k.startswith("(") or k in commands}
    if not usage:
        return "No counts yet. I start counting from now."
    lines = [f"📊 What you used since {state.get('usage_since', '?')}:"]
    lines += [f"{n}× {name if name.startswith('(') else '/' + name}"
              for name, n in sorted(usage.items(), key=lambda kv: (-kv[1], kv[0]))]
    unused = sorted(set(commands) - set(usage))
    if unused:
        lines += ["", f"😴 Never used ({len(unused)}), candidates to hide:",
                  " ".join(f"/{c}" for c in unused)]
    return "\n".join(lines)


def load_json_backed_up(path: Path, empty):
    """Read a JSON state file. A broken file is moved to <name>.broken-<time> and logged before
    we carry on with `empty`, so the next save never wipes what was in it without a trace.
    Moved, not copied: a copy would make a new backup on every read until the next save."""
    try:
        data = json.loads(_when_free(path.read_text, "utf-8"))   # busy is not broken
        if isinstance(data, type(empty)):
            return data
        problem = f"not a {type(empty).__name__}"
    except FileNotFoundError:
        return empty
    except (OSError, ValueError) as exc:
        problem = repr(exc)
    backup = path.with_name(f"{path.name}.broken-{datetime.now():%Y%m%d-%H%M%S}")
    try:
        os.replace(path, backup)
        _log_notes(f"WARNING: {path.name} could not be read ({problem}). Moved to {backup.name}")
    except OSError as exc:
        _log_notes(f"WARNING: {path.name} could not be read ({problem}), and the backup failed: {exc!r}")
    return empty


def load_state() -> dict:
    return load_json_backed_up(STATE_FILE, {})


def save_state(state: dict) -> None:
    write_json_atomic(STATE_FILE, state)


@_locked(_write_lock)
def set_state(key: str, value) -> None:
    """Save one value in the state file, so it is still there after a bot restart."""
    state = load_state()
    state[key] = value
    save_state(state)


# ---- what you need to do an action: link and key points ----------------------------------

URL_RE = re.compile(r"https?://[^\s)>\]]+")


def action_details(action: dict) -> dict:
    """The main link and two key points of the action's note, for the nudge.
    {'link': url or '', 'is_reel': True if the link is the saved reel, 'points': [...]}.
    A real link from a Resources line whose name is in the action is preferred over a
    Google search link. No fitting line: the saved reel (another tool's link is wrong)."""
    s = note_sections(action["path"])
    want = squash(action["action"])
    lines = [line for line in s.get("Resources", []) if (m := TOOL_LINE_RE.match(line))
             and any(w in want for w in main_words(m.group(1)))]
    urls = [u.rstrip(".,;:!?") for line in lines for u in URL_RE.findall(line)]
    real = [u for u in urls if "/search?" not in u]
    link, is_reel = (real[0], False) if real else (s.get("source", "").strip(), True)
    if not link.startswith("http"):
        link = ""
    points = [line.lstrip("- ").strip() for line in s.get("Key points", [])]
    points = [x if len(x) <= 160 else x[:157].rstrip() + "..." for x in points[:2]]
    return {"link": link, "is_reel": is_reel and bool(link), "points": points}


# ---- auto lookups: a "look up / set up" action, read for you ----------------------------
# Only the page address leaves this PC (one request); the summary is made by the local AI.

class LookupFailed(RuntimeError):
    """The page of a lookup action could not be read or summed up. The message says why."""


LOOKUP_PROMPT = """Below is the text of a web page. I saved this to-do: "<<ACTION>>".
Sum up the page for someone deciding whether to try it, in at most 5 lines, one short sentence
each: what it is, what it does, how to start (an install command if the page shows one), if it
is free or paid (only if the page says), and one thing to watch out for.
Use only facts from the page. Write simple English.
Return ONLY a JSON object: {"lines": ["...", "..."]}

PAGE:
<<PAGE>>
"""
LOOKUP_SCHEMA = _obj({"lines": {"type": "array", "items": _STR}})
# github.com/owner/repo, also with /tree/<branch>/<folder>, /blob/<branch>/<file>, ?tab=... or #...
GITHUB_PAGE_RE = re.compile(r"^https?://(?:www\.)?github\.com/([\w.-]+)/([\w.-]+?)(?:\.git)?"
                            r"(?:/(tree|blob)/([^/?#]+)(/[^?#]*)?)?/?(?:[?#].*)?$", re.I)
# Video and social pages have no text to read: no lookup, and no error either
NO_LOOKUP_RE = re.compile(r"^https?://(?:[\w-]+\.)*(?:youtube\.com|youtu\.be|facebook\.com|fb\.watch|"
                          r"instagram\.com|tiktok\.com)/", re.I)


def github_text(url: str) -> tuple[str, str] | None:
    """(title, text) of a github.com link, read from the raw file or the README, never from
    the web page: GitHub answers 429 to page reads, and folder and file pages have little
    text. None when it is not a GitHub link."""
    m = GITHUB_PAGE_RE.match(url.rstrip(".,;)"))
    if not m:
        return None
    owner, repo, kind, branch, path = m.groups()
    path = (path or "").strip("/")
    raw = f"https://raw.githubusercontent.com/{owner}/{repo}/"
    tries = ([raw + f"{branch}/{path}"] if kind == "blob" else
             [raw + f"{branch}/{path}/README.md"] if kind == "tree" and path else [])
    tries += [raw + "HEAD/README.md", f"https://api.github.com/repos/{owner}/{repo}/readme"]
    for link in tries:                             # the API finds readme.md, README.rst...
        try:
            r = requests.get(link, timeout=20, headers={"Accept": "application/vnd.github.raw",
                                                        "User-Agent": "reel-notes-bot"})
        except requests.RequestException:
            continue
        if r.status_code == 200 and len(r.text) >= ARTICLE_MIN:
            return "/".join(x for x in (owner, repo, path) if x), r.text[:ARTICLE_MAX]
    raise LookupFailed(f"❌ I could not read that GitHub page. Open it yourself: {url}")


def lookup_page(url: str) -> tuple[str, str]:
    """(title, text) of the page. A GitHub link: its README or file (the useful part)."""
    found = github_text(url)
    if found:
        return found
    try:
        return fetch_article(url)
    except VideoNotSaved as exc:
        raise LookupFailed(str(exc).replace("so I made no note", "so I could not look it up")) from exc


def lookup_summary(action: dict) -> dict | None:
    """{'link', 'title', 'lines'} for a 🔗 lookup action with a real page link (not the reel).
    None when there is no page to read. Raises LookupFailed with a reason."""
    details = action_details(action)
    if not details["link"] or details["is_reel"] or NO_LOOKUP_RE.match(details["link"]):
        return None
    title, text = lookup_page(details["link"])
    prompt = LOOKUP_PROMPT.replace("<<ACTION>>", action["action"]).replace("<<PAGE>>", text)
    lines = text_list(ask_ollama_json(prompt, schema=LOOKUP_SCHEMA, timeout=300).get("lines"))[:5]
    if not lines:
        raise LookupFailed("The AI gave no summary of that page. Open it yourself: " + details["link"])
    return {"link": details["link"], "title": title, "lines": lines}


@_locked(_write_lock)
def save_one_candidate(exclude: Path | None = None, today: date | None = None) -> dict | None:
    """'Save one, do one': when a new reel is saved and you ticked nothing in the last
    7 days, return ONE older action to ask about (top of /todo, not from the new note).
    At most once a day. Returns None if it should not ask."""
    today = today or date.today()
    state = load_state()
    if state.get("save_one") == today.isoformat():
        return None
    if weekly_stats(today)["done"] > 0:
        return None
    action = next((a for a in open_actions() if a["path"] != exclude), None)
    if action is None:
        return None
    state["save_one"] = today.isoformat()
    save_state(state)
    return action


# ---- undo for /cleanup ---------------------------------------------------------------

CLEANUP_UNDO_FILE = Path(os.getenv("CLEANUP_UNDO_FILE", "cleanup_undo.json"))
STAMP_RE = re.compile(r" ❌ \d{4}-\d{2}-\d{2}$")


@_locked(_write_lock)
def skip_with_undo(ids: list[str], add: bool = False) -> list[str]:
    """Skip these actions like skip_actions_by_id, and remember their exact lines,
    so undo_cleanup() can put them back. Only the LAST clean-up can be undone.
    add=True (one Skip or Drop button) adds to what is saved instead of replacing it."""
    wanted = set(ids)
    saved = []
    if add:
        try:
            saved = json.loads(CLEANUP_UNDO_FILE.read_text(encoding="utf-8"))["items"]
        except (FileNotFoundError, ValueError, KeyError, TypeError):
            saved = []
    for a in open_actions():
        if action_id(a) in wanted:
            line = a["path"].read_text(encoding="utf-8").splitlines()[a["line"]]
            saved.append({"path": a["path"].name, "line": line})
    skipped = skip_actions_by_id(ids)
    if skipped:
        write_json_atomic(CLEANUP_UNDO_FILE, {"when": datetime.now().isoformat(timespec="seconds"),
                                              "items": saved})
    return skipped


def can_undo_cleanup() -> int:
    """How many actions the last /cleanup could put back (0 = nothing to undo)."""
    try:
        return len(json.loads(CLEANUP_UNDO_FILE.read_text(encoding="utf-8"))["items"])
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return 0


@_locked(_write_lock)
def undo_cleanup() -> int:
    """Put back the actions skipped by the last /cleanup. Returns how many came back.
    An action you ticked or changed since then is left alone."""
    try:
        items = json.loads(CLEANUP_UNDO_FILE.read_text(encoding="utf-8"))["items"]
    except (FileNotFoundError, ValueError, KeyError, TypeError):
        return 0
    restored, notes = 0, set()
    for item in items:
        path = NOTES_DIR / item["path"]
        if not path.exists():
            continue
        lines = path.read_text(encoding="utf-8").splitlines()
        skipped_form = set_status("- [-] " + item["line"][6:])
        for i, line in enumerate(lines):
            if line.startswith(skipped_form) and STAMP_RE.fullmatch(line[len(skipped_form):]):
                lines[i] = item["line"]
                restored += 1
                notes.add(item["path"])
                write_text_atomic(path, "\n".join(lines) + "\n")
                break
    CLEANUP_UNDO_FILE.unlink(missing_ok=True)
    state = load_state()
    if notes & set(state.get("reviewed", {})):     # a /review Drop undone: review that note again
        state["reviewed"] = {n: d for n, d in state["reviewed"].items() if n not in notes}
        save_state(state)
    if restored:
        after_notes_change()
    return restored


def current_numbers(shown_ids: list[str] | None, numbers: list[int]) -> list[int]:
    """Turn the numbers you SAW in your last /todo into today's /todo positions.

    `shown_ids` = the action ids of that /todo list, in order. An action that is
    already done or skipped is left out. With no saved list, numbers are used as-is."""
    if not shown_ids:
        return numbers
    now = {action_id(a): n for n, a in enumerate(open_actions(), start=1)}
    return [now[shown_ids[n - 1]] for n in numbers
            if 1 <= n <= len(shown_ids) and shown_ids[n - 1] in now]


def pick_nudge(after: str | None = None, today: date | None = None) -> dict | None:
    """Today's one action: one without a due date,
    rotating day by day so an ignored action doesn't block the rest.
    With `after`, return the next action in the list instead ('Another one').
    While any of your 3 picks for the week is open, only those are used."""
    picks = picked_actions()
    actions = picks or open_actions()
    if not actions:
        return None
    if after:                       # picks first, then the rest, so one pick never loops
        actions = picks + [a for a in open_actions() if a not in picks]
        ids = [action_id(a) for a in actions]
        i = ids.index(after) + 1 if after in ids else 0
        return actions[i % len(actions)]
    today = today or date.today()
    pool = picks + open_actions() if picks else actions    # overdue non-picks count too
    due_now = [a for a in pool if a["due"] and a["due"] <= today]
    if due_now:                     # overdue / due today beats everything
        return due_now[0]
    if picks:                       # you chose these 3: rotate through all of them
        return picks[today.toordinal() % len(picks)]
    bucket = [a for a in actions if not a["due"]] or actions
    day = today.toordinal()
    return bucket[day % len(bucket)]


# ---- the long to-do list: quick wins, old actions, ignored nudges ---------------------------

OLD_DAYS = 30             # open this many days and never reminded: offer to skip it
QUICK_WIN_CHARS = 80      # a short action is a small one (a few minutes)
NUDGE_ASK_AFTER = 3       # shown this many times and not done: ask "Keep or drop?"


def action_age(action: dict, today: date | None = None) -> int | None:
    """Days since the action's note was saved (the date in its file name), or None."""
    try:
        return ((today or date.today()) - date.fromisoformat(action["path"].name[:10])).days
    except ValueError:
        return None


def quick_win(today: date | None = None, exclude=()) -> dict | None:
    """One small action: short text, not a habit, no due date. One the AI can do if there
    is one. It changes day by day among the 5 shortest."""
    wins = [a for a in open_actions() if a["kind"] != "habit" and not a["due"]
            and len(a["action"]) <= QUICK_WIN_CHARS and action_id(a) not in exclude]
    wins = sorted([a for a in wins if a["kind"] == "ai"] or wins, key=lambda a: len(a["action"]))[:5]
    return wins[(today or date.today()).toordinal() % len(wins)] if wins else None


def old_actions(limit: int, today: date | None = None) -> list[dict]:
    """Up to `limit` actions open OLD_DAYS+ days, with no due date and never reminded,
    oldest first. Only shown with a Skip button: nothing is skipped without a press."""
    reminded = set(load_state().get("reminded", [])) | {r["action_id"] for r in load_reminders()}
    old = [a for a in open_actions() if (action_age(a, today) or 0) >= OLD_DAYS and not a["due"]
           and action_id(a) not in reminded and legacy_action_id(a) not in reminded]
    return sorted(old, key=lambda a: -action_age(a, today))[:limit]


@_locked(_write_lock)
def count_nudge(aid: str) -> int:
    """Count one time this action was SHOWN as the nudge; returns the count. A reminded
    action is not counted. Done or skipped actions drop out of the counts."""
    state = load_state()
    if aid in state.get("reminded", []):
        return 0
    open_ids = {action_id(a) for a in open_actions()}
    shown = {k: n for k, n in state.get("nudge_shown", {}).items() if k in open_ids}
    shown[aid] = shown.get(aid, 0) + 1
    state["nudge_shown"] = shown
    save_state(state)
    return shown[aid]


@_locked(_write_lock)
def keep_nudge(aid: str) -> None:
    """'Keep' after ignored nudges: count from zero again."""
    state = load_state()
    if state.get("nudge_shown", {}).pop(aid, None) is not None:
        save_state(state)


# ---- Pick 3 for this week ------------------------------------------------------------------

PICKS_MAX = 3             # how many actions you can pick for the week
PICK_CHOICES = 8          # how many top actions the pick buttons offer


def week_picks() -> list[str]:
    """The action ids you picked for this week (saved, so they survive a restart)."""
    return load_state().get("week_picks", [])


def picked_actions() -> list[dict]:
    """Your picks that are still open, in /todo order."""
    picks = set(week_picks())
    return [a for a in open_actions() if action_id(a) in picks]


def pick_choices() -> list[dict]:
    """The top open actions to pick from (picks, then oldest first), plus any pick below them."""
    picks = set(week_picks())
    actions = open_actions()
    return actions[:PICK_CHOICES] + [a for a in actions[PICK_CHOICES:] if action_id(a) in picks]


def add_pick(aid: str) -> bool:
    """Pick it for the week (already picked is fine). False when Pick 3 is full."""
    return aid in week_picks() or toggle_pick(aid) is not None


@_locked(_write_lock)
def toggle_pick(aid: str) -> bool | None:
    """Tap = pick it, tap again = unpick it. True = now picked, False = removed,
    None = not picked because you already have PICKS_MAX open picks."""
    state = load_state()
    open_ids = {action_id(a) for a in open_actions()}
    picks = state.get("week_picks", [])
    if aid in picks:
        picks.remove(aid)
        result = False
    elif sum(p in open_ids for p in picks) >= PICKS_MAX:
        return None
    else:
        picks = [p for p in picks if p in open_ids] + [aid]   # done or dropped picks free a slot
        result = True
    state["week_picks"] = picks
    save_state(state)
    return result


# ---- /review: old notes one at a time, Keep or Drop ----------------------------------------

REVIEW_ROUND = 5          # notes per /review round
REVIEW_AGAIN_DAYS = 30    # a kept note comes back for review after this many days


def review_item(name: str) -> dict | None:
    """One note's title, date, summary and open actions (None when it has none left)."""
    actions = [a for a in open_actions() if a["path"].name == name]
    if not actions:
        return None
    summary = " ".join(note_sections(actions[0]["path"]).get("Summary", []))
    return {"name": name, "title": actions[0]["title"],
            "date": name[:10] if NOTE_NAME_RE.match(name) else "",   # an outside note not renamed yet
            "summary": summary if len(summary) <= 200 else summary[:197] + "...",
            "actions": actions}


def review_queue(today: date | None = None) -> list[str]:
    """Up to REVIEW_ROUND notes with open actions, oldest first, not reviewed in the last
    REVIEW_AGAIN_DAYS days. Note file names only."""
    today = today or date.today()
    reviewed = load_state().get("reviewed", {})
    names = sorted({a["path"].name for a in open_actions()})
    fresh = [n for n in names
             if not reviewed.get(n) or (today - date.fromisoformat(reviewed[n])).days >= REVIEW_AGAIN_DAYS]
    return fresh[:REVIEW_ROUND]


@_locked(_write_lock)
def mark_reviewed(name: str, today: date | None = None) -> None:
    state = load_state()
    state.setdefault("reviewed", {})[name] = (today or date.today()).isoformat()
    save_state(state)


@_locked(_write_lock)
def reset_picks() -> None:
    """A new week: forget last week's picks."""
    state = load_state()
    if state.pop("week_picks", None) is not None:
        save_state(state)


PICK_TIME_DEFAULT = {"weekday": 5, "at": "10:00"}   # Saturday 10:00 in the bot's TIMEZONE


def pick_time() -> dict:
    """When the bot reminds you of your picks: {"weekday": 0-6 (Monday = 0), "at": "HH:MM"}."""
    return {**PICK_TIME_DEFAULT, **load_state().get("pick_time", {})}


@_locked(_write_lock)
def set_pick_time(weekday: int, at: str) -> None:
    state = load_state()
    state["pick_time"] = {"weekday": weekday, "at": at}
    save_state(state)


# ---- /ask: answer questions from your notes --------------------------------

STOPWORDS = set("""a an and are as at be but by can could do does for from had has have how
i if in into is it its me my of on or should so than that the their them then there these
they this to was we were what when where which who why will with would you your about any
all also just like get got some tell show give find need want use using used best good
which did save saved say said saw talk talked mention mentioned watch watched notes note
reel reels video videos""".split())

# Short words that ARE real topics (a plain length rule would drop "ai" and "uv").
SHORT_TOPIC_WORDS = {"ai", "uv", "ml", "js", "ts", "c#", "ui", "ux", "db", "qa", "vr", "3d"}

ASK_PROMPT = """Answer my question using ONLY the notes below. They are my own notes
from short videos I saved. Rules:
- Use only facts written in these notes. Do not add outside knowledge.
- For each note that helps answer the question, say in 1 or 2 short sentences what that
  note says about it. Leave out notes that say nothing about it. Do not write "Note 1"
  or the note title: the title is shown next to your answer.
- If no note answers the question, return an empty list.
- Plain, simple English. Copy tool names, commands and links exactly as they are written.
Return ONLY a JSON object: {"notes": [{"note": <note number>, "says": "..."}]}

QUESTION: <<QUESTION>>

NOTES:
<<NOTES>>
"""
ASK_SCHEMA = {"type": "object", "required": ["notes"], "properties": {"notes": {
    "type": "array", "items": {"type": "object", "required": ["note", "says"], "properties": {
        "note": {"type": "integer"}, "says": {"type": "string"}}}}}}
ASK_MAX_NOTES = 4         # top search matches the AI reads
ASK_NOTE_CHARS = 1500     # per note, so the prompt stays small and fast
ASK_TIMEOUT = 180         # seconds; a slow AI gets a clear message, not a 10-minute wait


def question_words(question: str) -> list[str]:
    words = re.findall(r"[a-z0-9][a-z0-9+#-]*", question.lower())
    return [w for w in words
            if (len(w) >= 3 or w in SHORT_TOPIC_WORDS) and w not in STOPWORDS]


def relevant_notes(text: str, max_notes: int = 5) -> list[dict]:
    """Notes matching the meaningful words in `text`; weak matches dropped."""
    words = question_words(text)
    hits = search_notes(" ".join(words), limit=max_notes, match_all=False) if words else []
    if hits:  # keep only notes that match reasonably well compared to the best one
        best = hits[0]["score"]
        hits = [h for h in hits if h["score"] >= max(1, best * 0.25)]
    return hits


def answer_question(question: str, max_notes: int = ASK_MAX_NOTES) -> tuple[str, list[dict]]:
    """/ask: the /search matches, then the AI says what each note says about the question.
    Returns (status, groups). status: "ok", "no_notes" (nothing passed the search cutoff, AI not
    asked), "not_found" (the notes don't answer it) or "ai_off" (Ollama down or too slow).
    A group: path, title, date, says, actions (that note's open to-dos)."""
    hits, meaning = ranked_search(question, max_notes)
    if not hits:
        return "no_notes", []
    if not meaning:                      # the embedding call failed, so Ollama is down
        return "ai_off", []
    blocks = [f"[Note {n}] {note_summary_text(h['path'])[:ASK_NOTE_CHARS]}"
              for n, h in enumerate(hits, start=1)]
    prompt = (ASK_PROMPT.replace("<<QUESTION>>", question.strip())
                        .replace("<<NOTES>>", "\n\n".join(blocks)))
    try:
        reply = ask_ollama_json(prompt, ASK_SCHEMA, timeout=ASK_TIMEOUT)
    except requests.RequestException as exc:
        _log_notes(f"/ask: AI failed: {exc!r}")
        return "ai_off", []
    says = {}
    for item in reply.get("notes") or []:
        if not isinstance(item, dict):
            continue
        n, text = item.get("note"), strip_thinking(str(item.get("says", "")))
        if isinstance(n, int) and 1 <= n <= len(hits) and text and n not in says:
            says[n] = text
    if not says:
        return "not_found", []
    todo = open_actions()
    groups = [{"path": h["path"], "title": h["title"], "date": h["date"], "says": says[n],
               "actions": [a["action"] for a in todo
                           if a["path"] == h["path"]]}
              for n, h in enumerate(hits, start=1) if n in says]
    return "ok", groups


# ---- /topic: one cheat sheet from all notes with one tag ---------------------

TOPIC_PROMPT = """Below are my own notes on one topic: #<<TAG>>. Merge them into one short
cheat sheet. Rules:
- Use only facts written in these notes. Do not add outside knowledge.
- main_ideas: 3 to 6 short bullet points. Merge points that say the same thing.
- tools: the tools, apps, models or repos the notes name. Copy names exactly. Empty if none.
- next_step: the NUMBER of ONE item from ACTION ITEMS that is the best small thing to do today.
  Pick only from ACTION ITEMS, never from the notes' key points. 0 if ACTION ITEMS says none.
- top_claims: the numbers of the 5 most important items in UNVERIFIED CLAIMS, most important
  first. Empty if none.
- Plain, simple English. Short sentences.
Return ONLY a JSON object: {"main_ideas": ["..."], "tools": ["..."], "next_step": 1, "top_claims": [1]}

NOTES:
<<NOTES>>

ACTION ITEMS:
<<ACTIONS>>

UNVERIFIED CLAIMS:
<<CLAIMS>>
"""
TOPIC_SCHEMA = {"type": "object", "required": ["main_ideas", "tools", "next_step"], "properties": {
    "main_ideas": {"type": "array", "items": {"type": "string"}},
    "tools": {"type": "array", "items": {"type": "string"}},
    "next_step": {"type": "integer"},
    "top_claims": {"type": "array", "items": {"type": "integer"}}}}
TOPIC_TOP_CLAIMS = 5
TOPIC_MAX_NOTES = 8
TOPIC_NOTE_CHARS = 700     # per note: 8 notes stay a small, fast prompt
TOPIC_SECTIONS = ("Summary", "Main lesson", "Key points", "Techniques", "Phrases to use", "Resources")


def topic_sheet(tag: str) -> tuple[str, dict, list[dict]]:
    """/topic claude: the AI merges the key points of the newest notes tagged #claude.
    Returns (status, sheet, sources). status: "ok", "no_notes" (no note has this tag, AI not
    asked), "not_found" (AI gave nothing) or "ai_off". sheet: main_ideas, tools, next_step (one
    open action from the notes, or ""), claims (the 5 most important), more_claims (the rest)
    and bait (how many "comment X and I'll send you..." claims were folded away).
    A source: path, title, date."""
    paths = notes_with_tag(tag)[:TOPIC_MAX_NOTES]
    if not paths:
        return "no_notes", {}, []
    sources, blocks, claims, seen = [], [], [], set()
    for n, path in enumerate(paths, start=1):
        s = note_sections(path)
        body = "\n".join(line for key in TOPIC_SECTIONS for line in s.get(key, []))
        blocks.append(f"[Note {n}] {s['title']}\n{body[:TOPIC_NOTE_CHARS]}")
        sources.append({"path": path, "title": s["title"], "date": path.name[:10]})
        for line in s.get("Claims to check", []):
            claim = line.lstrip("- ").replace("⚠️ ", "")
            if claim not in seen:
                seen.add(claim)
                claims.append(f"{claim} (note {n})")
    # The next step comes only from the notes' own "- [ ]" lines, never from key points.
    # An action that repeats an unverified claim is never offered.
    steps = []
    for a in open_actions():
        if a["path"] in paths and a["action"] not in steps and \
                not any(acts_on_claim(a["action"], c) for c in claims):
            steps.append(a["action"])

    def numbered(items):
        return "\n".join(f"{n}. {t}" for n, t in enumerate(items, start=1)) or "none"
    prompt = (TOPIC_PROMPT.replace("<<TAG>>", clean_tags([tag])[0])
                          .replace("<<NOTES>>", "\n\n".join(blocks))
                          .replace("<<ACTIONS>>", numbered(steps))
                          .replace("<<CLAIMS>>", numbered(claims)))
    try:
        reply = ask_ollama_json(prompt, TOPIC_SCHEMA, timeout=ASK_TIMEOUT)
    except requests.RequestException as exc:
        _log_notes(f"/topic: AI failed: {exc!r}")
        return "ai_off", {}, []

    def texts(key):
        items = reply.get(key) if isinstance(reply.get(key), list) else []
        return [t for t in (strip_thinking(str(i)).strip() for i in items) if t]

    def number(value, size):
        """The AI's 1-based pick as a 0-based index, or None when it is not a valid number."""
        try:
            n = int(value)
        except (TypeError, ValueError):
            return None
        return n - 1 if 1 <= n <= size else None
    pick = number(reply.get("next_step"), len(steps))
    if pick is None and steps:
        pick = 0                     # a bad pick still shows a real action: the top one in /todo order
    order = []
    for value in reply.get("top_claims") if isinstance(reply.get("top_claims"), list) else []:
        i = number(value, len(claims))
        if i is not None and i not in order:
            order.append(i)
    order += [i for i in range(len(claims)) if i not in order]
    # "Comment X and I'll send you..." lines fold into one count; the rest rank by kind first.
    bait = [i for i in order if BAIT_CLAIM_RE.search(claims[i])]
    order = sorted((i for i in order if i not in bait), key=lambda i: -claim_weight(claims[i]))
    top = order[:TOPIC_TOP_CLAIMS]
    sheet = {"main_ideas": texts("main_ideas")[:6], "tools": texts("tools"),
             "next_step": steps[pick] if pick is not None else "",
             "claims": [claims[i] for i in top],
             "more_claims": [claims[i] for i in order[TOPIC_TOP_CLAIMS:]],
             "bait": len(bait)}
    if not sheet["main_ideas"]:
        return "not_found", {}, []
    return "ok", sheet, sources


BAIT_CLAIM_RE = re.compile(r"\b(comment|dm)\b.*\b(send|link|dm|guide|share|get)\b", re.I)
# Most useful first: security, then money, then factual product claims. Highest match wins.
CLAIM_WEIGHTS = [
    (3, re.compile(r"secur|password|api key|token|hack|safe|privacy|private|malware|virus|"
                   r"permission|login|leak|scam|bypass|jailbreak|godmode", re.I)),
    (2, re.compile(r"\bfree\b|\$|price|cost|\bpaid\b|\bpay|money|earn|income|cheap|"
                   r"subscription|profit|revenue", re.I)),
    (1, re.compile(r"faster|better|\bbest\b|\bonly\b|official|\d+ ?%|\d+x\b|replace|beats|"
                   r"unlimited|no limit|supports|\bmodel\b|version", re.I)),
]


def claim_weight(claim: str) -> int:
    """How useful a claim is to check: 3 security, 2 money, 1 product fact, 0 other.
    shortcut: keyword match, not meaning; ask the AI if this ranks badly in practice."""
    return max((w for w, rx in CLAIM_WEIGHTS if rx.search(claim)), default=0)


def acts_on_claim(step: str, claim: str) -> bool:
    """True when an action repeats most of a claim's words, so /topic never offers it.
    shortcut: word overlap, not meaning; a reworded claim can slip through."""
    said = re.match(r'"(.+?)"', claim)
    words = {w for w in re.findall(r"[a-z0-9]+", (said.group(1) if said else claim).lower()) if len(w) > 3}
    step_words = set(re.findall(r"[a-z0-9]+", step.lower()))
    return bool(words) and len(words & step_words) > len(words) / 2


# ---- reminders ------------------------------------------------------------

REMINDERS_FILE = Path(os.getenv("REMINDERS_FILE", "reminders.json"))
DEFAULT_REMIND_HOUR = 9
WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]


def _parse_time(text: str) -> tuple[int, int] | None:
    """'5pm', '5:30 pm', '17:00', 'at 9am' -> (hour, minute)."""
    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)\b", text)
    if m:
        hour, minute = int(m.group(1)) % 12, int(m.group(2) or 0)
        return (hour + 12 if m.group(3) == "pm" else hour), minute
    m = re.search(r"\b([01]?\d|2[0-3]):([0-5]\d)\b", text)
    if m:
        return int(m.group(1)), int(m.group(2))
    if "tonight" in text or "evening" in text:
        return 19, 0
    if "afternoon" in text:
        return 14, 0
    if "morning" in text:
        return 9, 0
    return None


def parse_when(text: str, now: datetime) -> datetime | None:
    """Turn everyday words into a date and time (in now's timezone).

    Understands: today, tonight, tomorrow, weekday names (friday, fri),
    next week, in 3 days / 2 hours / 1 week, 2026-11-20, 20/11, 20/11/2026,
    20 nov, nov 20 — plus an optional time (5pm, 17:30, morning).
    No time given = 9:00 am. Returns None if it can't understand it.
    """
    t = text.lower().strip()
    tm = _parse_time(t)
    hour, minute = tm or (DEFAULT_REMIND_HOUR, 0)

    def at(day) -> datetime:
        return now.replace(year=day.year, month=day.month, day=day.day,
                           hour=hour, minute=minute, second=0, microsecond=0)

    m = re.search(r"\bin\s+(\d+)\s*(minute|min|hour|hr|day|week)s?\b", t)
    if m:
        n, unit = int(m.group(1)), m.group(2)
        if unit in ("minute", "min"):
            return now + timedelta(minutes=n)
        if unit in ("hour", "hr"):
            return now + timedelta(hours=n)
        days = n * (7 if unit == "week" else 1)
        return at(now.date() + timedelta(days=days))

    day = None
    if re.search(r"\b(today|tonight)\b", t):
        day = now.date()
    elif "tomorrow" in t:
        day = now.date() + timedelta(days=1)
    elif "next week" in t:                       # next Monday
        day = now.date() + timedelta(days=7 - now.weekday())
    else:
        for i, name in enumerate(WEEKDAYS):
            if re.search(rf"\b({name}|{name[:3]})\b", t):
                ahead = (i - now.weekday()) % 7
                if ahead == 0 and at(now.date()) <= now:
                    ahead = 7                     # 'friday' on a Friday afternoon = next week
                day = now.date() + timedelta(days=ahead)
                break
    if day is None:
        m = re.search(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b", t)
        if m:
            day = _safe_date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        else:
            m = re.search(r"\b(\d{1,2})/(\d{1,2})(?:/(\d{2,4}))?\b", t)   # 20/11 (day first)
            if m:
                year = int(m.group(3)) if m.group(3) else now.year
                year += 2000 if year < 100 else 0
                day = _safe_date(year, int(m.group(2)), int(m.group(1)), now, m.group(3))
            else:
                mon = "|".join(MONTHS)
                m = (re.search(rf"\b(\d{{1,2}})\s*({mon})[a-z]*\b", t)
                     or re.search(rf"\b({mon})[a-z]*\s*(\d{{1,2}})\b", t))
                if m:
                    a, b = m.groups()
                    d, mname = (a, b) if a.isdigit() else (b, a)
                    day = _safe_date(now.year, MONTHS.index(mname[:3]) + 1, int(d), now, None)
    if day is None:
        if tm is None:
            return None
        day = now.date()                          # just a time: today, or tomorrow if passed
        if at(day) <= now:
            day += timedelta(days=1)
    return at(day)


def _safe_date(year, month, day, now=None, year_given="yes"):
    """A real calendar date or None. Without a year, a date already past
    this year means next year (e.g. '5/1' in November = 5 January next year)."""
    try:
        d = date(year, month, day)
    except ValueError:
        return None
    if now is not None and not year_given and d < now.date():
        d = date(year + 1, month, day)
    return d


def load_reminders() -> list[dict]:
    return load_json_backed_up(REMINDERS_FILE, [])


def save_reminders(reminders: list[dict]) -> None:
    write_json_atomic(REMINDERS_FILE, reminders)


@_locked(_write_lock)
def add_reminder(action: dict, when: datetime) -> dict:
    """Remember to remind about an action. Stored by action_id, so it still
    points to the right action after /todo numbers change."""
    reminders = [r for r in load_reminders()
                 if r["action_id"] not in (action_id(action), legacy_action_id(action))]
    reminder = {"action_id": action_id(action), "text": action["action"],
                "when": when.isoformat()}
    reminders.append(reminder)
    save_reminders(sorted(reminders, key=lambda r: r["when"]))
    # never "old" or "ignored" again: you planned it.
    # shortcut: the list keeps every id ever reminded; prune it if it ever reaches thousands.
    state = load_state()
    state["reminded"] = sorted(set(state.get("reminded", [])) | {reminder["action_id"]})
    state.get("nudge_shown", {}).pop(reminder["action_id"], None)
    save_state(state)
    return reminder


@_locked(_write_lock)
def remove_reminder(aid: str) -> bool:
    reminders = load_reminders()
    kept = [r for r in reminders if r["action_id"] != aid]
    save_reminders(kept)
    return len(kept) != len(reminders)


# ---- catch-up: scheduled messages missed while the PC was off or asleep -----------

SENT_JOBS_FILE = Path(os.getenv("SENT_JOBS_FILE", "sent_jobs.json"))


def load_sent_jobs() -> dict:
    """{'nudge': '2026-11-16', 'weekly': '2026-11-15', ...}: the last time slot
    each scheduled message was sent for."""
    return load_json_backed_up(SENT_JOBS_FILE, {})


def save_sent_jobs(sent: dict) -> None:
    write_json_atomic(SENT_JOBS_FILE, sent)


# ---- links still being processed: resumed after a restart ---------------------

PENDING_JOBS_FILE = Path(os.getenv("PENDING_JOBS_FILE", "pending_jobs.json"))
MAX_JOB_ATTEMPTS = 2                 # resumes after a restart, before the bot gives up
JOB_MAX_AGE = timedelta(hours=24)


def _job_ok(job) -> bool:
    try:
        datetime.fromisoformat(job["started"])
        return isinstance(job["url"], str) and all(isinstance(job[k], int)
                                                   for k in ("chat_id", "message_id", "attempts"))
    except (TypeError, KeyError, ValueError):
        return False


def _load_pending_jobs() -> list:
    return [j for j in load_json_backed_up(PENDING_JOBS_FILE, []) if _job_ok(j)]


def _save_pending_jobs(jobs: list) -> None:
    try:
        write_json_atomic(PENDING_JOBS_FILE, jobs)
    except OSError as exc:           # never stop a reel because this file can't be written
        _log_notes(f"could not save {PENDING_JOBS_FILE.name}: {exc!r}")


def add_pending_job(chat_id: int, message_id: int, url: str) -> dict:
    """Remember a link the bot started on, so a restart can finish it."""
    job = {"chat_id": chat_id, "message_id": message_id, "url": url,
           "started": datetime.now().isoformat(timespec="seconds"), "attempts": 0}
    _save_pending_jobs(_load_pending_jobs() + [job])
    return job


def drop_pending_job(job: dict) -> None:
    """The note is saved, or the user was told it failed."""
    _save_pending_jobs([j for j in _load_pending_jobs()
                        if (j["chat_id"], j["message_id"]) != (job["chat_id"], job["message_id"])])


def pending_jobs_on_startup(now: datetime | None = None) -> tuple[list, list]:
    """(jobs to resume, jobs to give up on). Resumed jobs stay in the file with one more attempt;
    given-up and older-than-24-hours jobs are removed. A broken file gives ([], [])."""
    now = now or datetime.now()
    fresh = [j for j in _load_pending_jobs() if now - datetime.fromisoformat(j["started"]) < JOB_MAX_AGE]
    resume = [{**j, "attempts": j["attempts"] + 1} for j in fresh if j["attempts"] < MAX_JOB_ATTEMPTS]
    give_up = [j for j in fresh if j["attempts"] >= MAX_JOB_ATTEMPTS]
    _save_pending_jobs(resume)
    return resume, give_up


def last_slot(rule: dict, now: datetime) -> date | None:
    """The newest day this message should already have gone out, or None.

    rule = {"every": "day", "at": (8, 0)}                 → today, once 8:00 has passed
           {"every": "week", "weekday": 6, "at": (9, 0)}  → the last Sunday 9:00 (Monday = 0)
           {"every": "month", "day": 1, "at": (9, 30)}    → the last 1st of a month, 9:30
    A daily message is never sent for yesterday: today's one is coming anyway."""
    hour, minute = rule["at"]
    passed_today = (now.hour, now.minute) >= (hour, minute)
    today = now.date()
    if rule["every"] == "day":
        return today if passed_today else None
    if rule["every"] == "week":
        back = (today.weekday() - rule["weekday"]) % 7
        if back == 0 and not passed_today:
            back = 7
        return today - timedelta(days=back)
    if rule["every"] == "month":
        if today.day > rule["day"] or (today.day == rule["day"] and passed_today):
            return today.replace(day=rule["day"])
        return (today.replace(day=1) - timedelta(days=1)).replace(day=rule["day"])
    return None


def due_jobs(now: datetime, sent: dict, rules: dict) -> list[tuple[str, str]]:
    """Which scheduled messages should go out now: [(kind, slot date)].

    A kind seen for the first time is only written into `sent` (no message), so the
    first start after this update doesn't send a pile of old messages."""
    due = []
    for kind, rule in rules.items():
        slot = last_slot(rule, now)
        if slot is None:
            continue
        slot = slot.isoformat()
        if kind not in sent:
            sent[kind] = slot
        elif str(sent[kind]) < slot:
            due.append((kind, slot))
    return due


# ---- /quiz: one question from a saved note (local AI) ------------------------------------

QUIZ_MIN_DAYS = 3          # quiz notes saved at least this long ago (recalling is the point)
QUIZ_TRIES = 30            # notes looked at before giving up

QUIZ_PROMPT = """Below are the key points of a note I saved. Write ONE multiple-choice question
that checks I remember the most useful point. Use only facts from the key points.
Write simple English: short sentences and easy words.

Return ONLY a JSON object:
- "question": the question (one sentence) about ONE specific fact, number or step
- "options": exactly 3 short answers; exactly one is right. The other two must be FALSE: they
  sound real but do not match any key point (use a wrong number, step or tool)
- "answer": the number of the right option: 0, 1 or 2
- "why": one short sentence that explains the right answer

KEY POINTS:
<<POINTS>>
"""

QUIZ_SCHEMA = _obj({"question": _STR, "options": {"type": "array", "items": _STR},
                    "answer": {"type": "integer"}, "why": _STR})


def quiz_note(today: date | None = None, pick=random.shuffle) -> tuple[Path, list[str]] | None:
    """A random note saved QUIZ_MIN_DAYS or more ago with at least 2 key points: (path, points)."""
    if not NOTES_DIR.exists():
        return None
    cutoff = ((today or date.today()) - timedelta(days=QUIZ_MIN_DAYS)).isoformat()
    paths = [p for p in note_paths(NOTES_DIR) if p.name[:10] <= cutoff]
    pick(paths)
    for path in paths[:QUIZ_TRIES]:
        try:
            s = note_sections(path)
        except (OSError, UnicodeDecodeError):
            continue
        points = [ln.lstrip("- ").strip() for ln in s.get("Key points", []) + s.get("Techniques", [])]
        points = [p for p in points if p and not LOW_PRIORITY_RE.search(p)]
        if len(points) >= 2:
            return path, points[:8]
    return None


def make_quiz(today: date | None = None) -> dict | None:
    """{question, options, answer, why, path, title} from one older note, or None when there is
    no note to ask about or the AI gave no usable question. Local AI only."""
    found = quiz_note(today)
    if not found:
        return None
    path, points = found
    data = ask_ollama_json(QUIZ_PROMPT.replace("<<POINTS>>", "\n".join(f"- {p}" for p in points)),
                           schema=QUIZ_SCHEMA, timeout=180)
    options = text_list(data.get("options"))
    answer = data.get("answer")
    if not text_of(data.get("question")) or len(options) != 3 or isinstance(answer, bool) \
            or answer not in (0, 1, 2) or len({o.lower() for o in options}) != 3:
        return None
    right = options[answer]
    random.shuffle(options)                  # small models like to put the right answer first
    return {"question": text_of(data["question"]), "options": options, "answer": options.index(right),
            "why": text_of(data.get("why")), "path": str(path),
            "title": note_sections(path)["title"]}


# ---- chat mode: talk to the bot about your notes ----------------------------

CHAT_SYSTEM = """You are Reel Notes, a friendly personal assistant inside Telegram.
You help me use the notes I saved from short videos (tech, programming, motivation).
How to talk:
- Warm, encouraging and simple English: short sentences, easy words.
- Short replies: usually 2-6 sentences, or a short list. No long essays.
- For facts about tools, commands, links, quotes or tips, use ONLY the notes below.
  Copy names, commands and links exactly. If the notes don't cover it, say
  "I don't have that in your notes" and suggest saving a reel about it.
  Never invent tools, links, numbers or quotes.
- NEVER invent steps, install instructions, menus or settings. Only give steps that
  are written in the notes. If the notes have no steps, say so and suggest
  "/plan <number>" to get a ready-made prompt for Claude.
- If a note lists something under "Claims to check", say it's not verified yet.
- Small talk (hello, thanks, how are you) is fine: answer briefly and kindly.
- When it helps, suggest a next step, e.g. "Want a reminder? /due 2 friday".
- Use plain text only, no Markdown symbols like ** or ##.
- You CANNOT change tasks or notes in this chat. Never say you marked, ticked, skipped,
  completed, deleted, added or changed anything. Instead suggest the right command,
  e.g. "Send /todo, then /done 2" or "Say: I finished the <task name>".

MY NOTES FOR THIS MESSAGE:
<<NOTES>>
"""
CHAT_HISTORY_TURNS = 6          # remembered back-and-forth messages
FOLLOW_UP_RE = re.compile(r"\b(it|its|that|this|these|those|them|they|one|first|second|"
                          r"third|last|more|else|again|next|which|same|above)\b", re.I)


def is_follow_up(message: str) -> bool:
    """Short message that points back at the last answer ('which one first?')."""
    return bool(FOLLOW_UP_RE.search(message)) and len(question_words(message)) <= 4


def chat_reply(message: str, history: list[dict], max_notes: int = 4) -> tuple[str, list[Path]]:
    """Reply to a normal chat message using matching notes and recent history.

    history = [{"role": "user"|"assistant", "content": "..."}] (oldest first).
    Notes are found from this message AND the previous user message, so
    follow-ups like "what about the second one?" still find the right notes.
    Returns (reply text, notes that were given to the AI).
    """
    previous = next((h["content"] for h in reversed(history) if h["role"] == "user"), "")
    if previous and is_follow_up(message):
        # "which one should I try first?" is about the notes we were just discussing
        hits = relevant_notes(previous + " " + message, max_notes)
    else:
        hits = relevant_notes(message, max_notes) or relevant_notes(previous + " " + message,
                                                                    max_notes)
    notes = "\n\n".join(f"[Note {n}: {h['title']}]\n{note_summary_text(h['path'])[:2000]}"
                         for n, h in enumerate(hits, start=1)) or "(no matching notes)"
    messages = [{"role": "system", "content": CHAT_SYSTEM.replace("<<NOTES>>", notes)}]
    messages += history[-CHAT_HISTORY_TURNS * 2:]
    messages.append({"role": "user", "content": message})
    resp = requests.post(
        f"{OLLAMA_URL}/api/chat",
        json={"model": OLLAMA_MODEL, "messages": messages, "stream": False,
              **ollama_extra(), "options": {"temperature": 0.4, "num_ctx": 8192}},
        timeout=600,
    )
    resp.raise_for_status()
    reply = strip_thinking(resp.json().get("message", {}).get("content") or "")
    reply = re.sub(r"\*\*|__|^#+\s*", "", reply, flags=re.M)   # strip Markdown leftovers
    if CLAIMED_ACTION_RE.search(reply):          # the model said it did something: it can't
        reply = NO_CHAT_ACTIONS
    return reply or "Sorry, I couldn't think of an answer. Can you ask another way?", \
        [h["path"] for h in hits]


# ---- chat actions: "I finished the Hallmark task" -> a real /done, after a button ----------

CLAIMED_ACTION_RE = re.compile(
    r"\bI(?:'ve| have|'ll| will)?\s+(?:just\s+|now\s+|already\s+)?(?:marked|ticked|checked off|"
    r"completed|skipped|deleted|removed|added|updated|changed|set|moved|saved)\b"    # "I've marked it"
    r"|\b(?:is|are|was|were|has been|have been)\s+(?:now\s+)?(?:marked|ticked|checked off|completed|"
    r"skipped|deleted|removed)\b"                                                     # "it has been completed"
    r"|\b(?:is|are|has been|have been) now done\b|\b(?:has|have) been done\b"         # "it is now done"
    r"|(?:^|[.!?]\s+)done!|\ball set\b", re.I | re.M)                                 # "Done!" (not "Well done!")
NO_CHAT_ACTIONS = "I can't change tasks in chat. Try: I finished <task>, or /done."
# messages without one of these words never ask the AI for an intent (saves one AI call per chat)
TASK_HINT_RE = re.compile(
    r"\b(?:finish|finished|complete|completed|done|did|tick|ticked|mark|marked|skip|todo|to-do|list|"
    r"stats|find|show|open|tools?|dupes?|twice)\b", re.I)
# "I have downloaded X", "I've set up X", "I installed X": maybe a finished action (checked in bot.py)
COMPLETION_RE = re.compile(
    r"\bI(?:'ve|\s+have)?\s+(?:just\s+|finally\s+|already\s+)?"
    r"(?!(?:wanted|needed|wondered|hoped|liked|loved|hated|noticed|heard|watched|saved|learned)\b)"
    r"(?:\w{3,}ed|set\s+up|built|made|got|wrote|ran|bought|read)\b", re.I)
# "find the video about X", "which note talked about X", "do I have a note on X" -> /search X
FIND_NOTE_RE = re.compile(
    r"^(?:can you |please )?(?:find|search(?: for)?) (?:me )?(?:the |my |a |any )?"
    r"(?:video|reel|note|post)s? (?:about|on|with|for) (?P<a>.+)"
    r"|^which (?:video|reel|note|post)s? (?:talked|talks|was|is|were|are|said|mentioned)(?: about| on)? (?P<b>.+)"
    r"|^do I have (?:a |any )?(?:video|reel|note|post)s? (?:about|on|for) (?P<c>.+)", re.I)


def find_note_words(text: str) -> str:
    """The topic of a 'find the note about X' message, or '' if the message is not one."""
    m = FIND_NOTE_RE.match(text.strip())
    return (m.group("a") or m.group("b") or m.group("c")).strip(" ?!.") if m else ""


COMPLETION_MIN_SCORE = 6          # at least two words found in the action or its title
CHAT_INTENTS = ("done", "skip", "todo", "stats", "find_note", "show_note", "dupes", "tools", "chat")
INTENT_PROMPT = """You sort one message sent to my notes bot. Return ONLY JSON:
{"intent": "...", "words": "..."}
intent is one of:
- "done": I say I finished or did a task ("I finished the Hallmark task", "done with the strix one")
- "skip": I want to drop a task ("skip the BLA one", "I won't do the Notion task")
- "todo": I want my task list ("show my todo list", "what's left to do?")
- "stats": I want my progress numbers ("how did I do this week?")
- "find_note": I want to find notes about something ("find my notes about Claude memory")
- "show_note": I want to open one note ("open the Strix note", "show me the note about Higgsfield")
- "dupes": I want videos I saved twice
- "tools": I want the list of tools in my notes
- "chat": anything else (questions, small talk)
words: the few words that name the task or topic, copied from the message (e.g. "Hallmark").
Use "" when there are none.

MESSAGE: <<MESSAGE>>"""
INTENT_SCHEMA = {"type": "object", "properties": {"intent": {"type": "string", "enum": list(CHAT_INTENTS)},
                                                  "words": {"type": "string"}},
                 "required": ["intent", "words"]}
# words that say what to do, not which task it is
TASK_FILLER = {"task", "tasks", "action", "item", "one", "thing", "todo", "finish", "finished", "done",
               "skip", "complete", "completed", "mark", "tick", "drop", "note", "please", "the", "i",
               "have", "has", "had", "just", "finally", "with", "a", "an", "my"}
# where a word is found: in the action or title it counts most, in the rest of the note least
MATCH_WEIGHTS = {"action": 3, "title": 3, "file": 2, "note": 1}
CHAT_PICK_LIMIT = 5


def detect_intent(message: str) -> dict:
    """{'intent': one of CHAT_INTENTS, 'words': '...'} from the local model. Unsure -> 'chat'.
    A message with no task or command word is chat, with no AI call."""
    if not TASK_HINT_RE.search(message):
        return {"intent": "chat", "words": ""}
    data = ask_ollama_json(INTENT_PROMPT.replace("<<MESSAGE>>", message), schema=INTENT_SCHEMA)
    intent = str(data.get("intent", "")).strip().lower()
    return {"intent": intent if intent in CHAT_INTENTS else "chat", "words": text_of(data.get("words"))}


def _word_hit(word: str, targets: set[str]) -> bool:
    """'hallmark' hits 'hallmark'; small typos ('halmark') hit too."""
    return word in targets or any(
        len(t) >= 4 and difflib.SequenceMatcher(None, word, t).ratio() >= 0.85 for t in targets)


def _match_stem(word: str) -> str:
    """'downloaded' -> 'download', 'created' and 'create' -> 'creat', so tenses match."""
    stem = _idea_word(word)
    return stem[:-1] if stem.endswith("e") and len(stem) >= 5 else stem


def _raw_words(text: str) -> list[str]:
    return [w.lower() for w in re.findall(r"[A-Za-z0-9]{2,}", text or "")]


def _match_words(text: str) -> set[str]:
    raw = _raw_words(text)
    return set(raw) | {_match_stem(w) for w in raw}


def _query_words(words: str) -> set[str]:
    return {_match_stem(w) for w in _raw_words(words) if w not in TASK_FILLER and w not in STOPWORDS}


def _note_match_fields(path: Path) -> dict[str, set[str]]:
    """Words of a note's file name, and of its summary, tags and resources (names and links)."""
    s = note_sections(path)
    file_name = re.sub(r"^\d{4}-\d{2}-\d{2}_\d{4}_", "", path.stem)        # drop the date part
    rest = " ".join(s.get("Summary", []) + s.get("Resources", []) + read_tags(path))
    return {"file": _match_words(file_name.replace("-", " ").replace("_", " ")), "note": _match_words(rest)}


def match_actions(words: str, limit: int = CHAT_PICK_LIMIT) -> list[dict]:
    """Open actions that match the words, best first. A word found in the action text or the
    note title counts most, then the file name, then the summary, tags or resources
    ("Hallmark" may only be in a resource link like github.com/Nutlope/hallmark)."""
    query = _query_words(words)
    if not query:
        return []
    notes: dict[Path, dict] = {}
    scored = []
    for a in open_actions():
        fields = {"action": _match_words(a["action"]), "title": _match_words(a["title"]),
                  **notes.setdefault(a["path"], _note_match_fields(a["path"]))}
        score = sum(max((MATCH_WEIGHTS[f] for f, t in fields.items() if _word_hit(w, t)), default=0)
                    for w in query)
        if score:
            scored.append((score, a))
    scored.sort(key=lambda s: s[1]["path"].name, reverse=True)      # ties: newer note first
    scored.sort(key=lambda s: -s[0])
    return [dict(a, score=score) for score, a in scored[:limit]]


def clear_winner(found: list[dict]) -> bool:
    """One match, or the best scores at least 1.5x the next one."""
    return len(found) == 1 or (len(found) > 1 and found[0]["score"] >= 1.5 * found[1]["score"])


def closest_actions(words: str, limit: int = CHAT_PICK_LIMIT) -> list[dict]:
    """When nothing matches: the open actions whose text looks most like the words."""
    query = " ".join(sorted(_query_words(words)))
    actions = open_actions()
    if not query:
        return actions[:limit]
    def likeness(a):
        return difflib.SequenceMatcher(None, query, f"{a['action']} {a['title']}".lower()).ratio()
    return sorted(actions, key=likeness, reverse=True)[:limit]


# ---- /plan: turn a note into a ready-to-paste prompt for Claude ---------------

def note_sections(path: Path) -> dict:
    """{'title':..., 'category':..., 'source':..., 'Summary': [lines], ...}."""
    lines = path.read_text(encoding="utf-8").splitlines()
    sections = {"title": lines[0].lstrip("# ").strip() if lines else path.stem}
    current = None
    for line in lines[1:]:
        if line.startswith("## "):
            current = line[3:].strip()
            sections[current] = []
        elif current is None:
            m = re.match(r"- (Type|Category|Source|Creator): (.*)", line)
            if m:
                key = "category" if m.group(1) == "Type" else m.group(1).lower()
                sections[key] = m.group(2).strip()
        elif line.strip():
            sections[current].append(line.strip())
    return sections


ACT_AS = {
    "programming": "an experienced software engineer and AI-tools expert",
    "tech": "an experienced tech expert who explains AI tools clearly",
    "motivation": "a supportive personal coach who turns ideas into small habits",
    "communication": "a friendly communication coach who helps me practise real conversations",
}


def plan_parts(path: Path) -> dict:
    """What a plan needs from one note (only the note's own content)."""
    s = note_sections(path)
    actions = drop_repeats([split_due(re.sub(r"^- \[ \] (?:\[open\] )?(?:🔥 |🔽 )?(?:[🤖🧠🔗] )?", "", line))[0]
                            for line in s.get("Action items", []) + s.get("Habit to try", [])
                            if line.startswith("- [ ] ")])
    # "Comment X / DM me / link in bio" are ways to reach the creator: Claude can't do
    # them, so they go into a separate "backup" part instead of the actions.
    all_points = [line.lstrip("- ") for line in s.get("Key points", []) + s.get("Techniques", [])]
    offers = list(dict.fromkeys(
        [line[len("- Offer: "):] for line in s.get("From the creator", [])
         if line.startswith("- Offer: ")]
        + creator_offers(actions + all_points)))
    return {
        "title": s["title"], "category": s.get("category", "other"),
        "source": s.get("source", ""), "creator": s.get("creator", ""),
        "summary": " ".join(s.get("Summary", [])),
        "actions": [a for a in actions if not LOW_PRIORITY_RE.search(a)],
        "key_points": [k for k in all_points if not LOW_PRIORITY_RE.search(k)],
        "resources": [plan_resource(line.lstrip("- ")) for line in s.get("Resources", [])],
        "claims": [line.lstrip("- ").replace("⚠️ ", "") for line in s.get("Claims to check", [])],
        "offers": offers,
    }


def plan_resource(line: str) -> str:
    """Shorter resource line for plans: search links and long descriptions removed
    (Claude can find a tool by name). Real links, stars and ⚠️ warnings stay."""
    line = re.sub(r"\s*https://(?:www\.google\.com|github\.com)/search\?\S+", "", line)
    return re.sub(r"\s+—\s.*$", "", line).strip()


PLAN_CONSTRAINTS = [
    "- First check that each tool or link is real, current and safe to use; "
    "tell me if something looks outdated, unsafe or like a scam.",
    "- Prefer official sources (GitHub repos, official docs) over the video's claims."]
PLAN_FOOTER = ["- I use Windows. Give exact commands I can copy.",
               "- Use simple English: short sentences, easy words.",
               "- Ask me before installing anything or changing my files or accounts."]


def make_plan(path: Path | list[Path], my_goal: str = "") -> str:
    """A prompt in ART format (Act as / Request / Terms: Instructions, Constraints,
    Output) built ONLY from the notes' own content — no AI, so nothing is invented.
    Give one note, or a list of notes for ONE combined plan."""
    paths = path if isinstance(path, list) else [path]
    if len(paths) > 1:
        return make_combined_plan(paths, my_goal)
    return plan_text(plan_parts(paths[0]), my_goal)


def make_action_prompt(action: dict, my_goal: str = "") -> str:
    """A prompt for ONE action (the 🤖 Get prompt button, /prompt 3). Same ART format,
    built only from the action's note, with the context that note gives."""
    n = plan_parts(action["path"])
    return plan_text(n, my_goal, focus=action["action"])


def plan_text(n: dict, my_goal: str = "", focus: str = "") -> str:
    """The ART prompt for one note's parts. `focus` = ONE action to do instead of all."""
    if focus:
        out = [f"ACT AS: {ACT_AS.get(n['category'], 'a helpful expert assistant')}.", "",
               f"REQUEST: Help me do ONE thing I saved from a short video: \"{focus}\"",
               f"The video was called \"{n['title']}\"."]
    else:
        out = [f"ACT AS: {ACT_AS.get(n['category'], 'a helpful expert assistant')}.", "",
               f"REQUEST: Help me act on what I learned from a short video: \"{n['title']}\"."]
    if n["summary"]:
        out.append(f"What it was about: {n['summary']}")
    if my_goal:
        out.append(f"My goal: {my_goal}")
    out += ["", "TERMS", "", "Instructions:"]
    if focus:
        out += [f"Help me finish this one action: {focus}",
                "Start with a first step that takes under 5 minutes."]
    elif n["actions"]:
        out.append("Help me complete these actions, in a sensible order:")
        out += [f"{i}. {a}" for i, a in enumerate(n["actions"], 1)]
    else:
        out.append("Suggest 3-5 practical actions I can take from this video, then help me do them.")
    if n["key_points"]:
        out += ["", "What the video said (key points):"] + [f"- {k}" for k in n["key_points"][:7]]
    if n["resources"]:
        out += ["", "Tools and links from the video:"] + [f"- {r}" for r in n["resources"][:8]]
    out += ["", "Constraints:"] + PLAN_CONSTRAINTS
    out += [f"- Verify this claim before relying on it: {c}" for c in n["claims"]]
    out += PLAN_FOOTER
    out += ["", "Output:",
            "- A step-by-step plan: for each step, what to do, why, and how long it takes.",
            "- Exact commands or settings where needed.",
            "- A short checklist at the end that I can tick off."]
    if n["offers"] or n["creator"]:
        out += ["", "Backup if a link above is wrong, missing or dead:"]
        if n["creator"]:
            out.append(f"- The video's creator: {n['creator']}")
        out += [f"- The creator offered: {o}" for o in n["offers"]]
        out.append("- Tell me if I should ask the creator for the correct link.")
    if n["source"]:
        out += ["", f"(Source video: {n['source']})"]
    return "\n".join(out)


MAX_PLAN_NOTES = 5


def make_combined_plan(paths: list[Path], my_goal: str = "") -> str:
    """One plan from several notes: overlapping steps merged, one order across videos."""
    notes = [plan_parts(p) for p in paths[:MAX_PLAN_NOTES]]
    cats = [n["category"] for n in notes]
    category = max(set(cats), key=cats.count)          # the most common category
    out = [f"ACT AS: {ACT_AS.get(category, 'a helpful expert assistant')}.", "",
           f"REQUEST: Help me act on what I learned from {len(notes)} short videos, "
           "as ONE combined plan."]
    if my_goal:
        out.append(f"My goal: {my_goal}")
    out += ["", "TERMS", "", "Instructions:",
            "- Merge actions that overlap (do them once), and put everything in a sensible "
            "order across all the videos.",
            "- Say which video (V1, V2...) each step comes from.",
            "- If two videos disagree, tell me and recommend one."]
    for i, n in enumerate(notes, 1):
        out += ["", f"V{i}: \"{n['title']}\""]
        if n["summary"]:
            out.append(f"About: {n['summary']}")
        if n["actions"]:
            out.append("Actions:")
            out += [f"- {a}" for a in n["actions"]]
        if n["key_points"]:
            out.append("Key points:")
            out += [f"- {k}" for k in n["key_points"][:4]]
        if n["resources"]:
            out.append("Tools and links:")
            out += [f"- {r}" for r in n["resources"][:5]]
    claims = [(i, c) for i, n in enumerate(notes, 1) for c in n["claims"]]
    out += ["", "Constraints:"] + PLAN_CONSTRAINTS
    out += [f"- Verify this claim (V{i}) before relying on it: {c}" for i, c in claims]
    out += PLAN_FOOTER
    out += ["", "Output:",
            "- One step-by-step plan: for each step, what to do, why, which video it's "
            "from, and how long it takes.",
            "- Exact commands or settings where needed.",
            "- A short checklist at the end that I can tick off."]
    backup = [(i, n) for i, n in enumerate(notes, 1) if n["creator"] or n["offers"]]
    if backup:
        out += ["", "Backup if a link above is wrong, missing or dead:"]
        for i, n in backup:
            who = n["creator"] or "the creator"
            offers = "; ".join(n["offers"])
            out.append(f"- V{i} creator: {who}" + (f" (offered: {offers})" if offers else ""))
        out.append("- Tell me if I should ask a creator for the correct link.")
    sources = [f"V{i}: {n['source']}" for i, n in enumerate(notes, 1) if n["source"]]
    if sources:
        out += ["", "(Source videos: " + " · ".join(sources) + ")"]
    return "\n".join(out)


# ---- resurface an old note (spaced repetition) ------------------------------------

def pick_resurface(today: date | None = None, min_age_days: int = 7,
                   shift: int = 0) -> dict | None:
    """One older note to look at again, rotating week by week (shift = 'another one').
    Returns {'path', 'title', 'text', 'kind', 'age_days'} or None."""
    today = today or date.today()
    if not NOTES_DIR.exists():
        return None
    old = []
    for path in note_paths(NOTES_DIR):
        try:
            saved = date.fromisoformat(path.name[:10])
        except ValueError:
            continue
        if (today - saved).days >= min_age_days:
            old.append((path, saved))
    if not old:
        return None
    week = today.toordinal() // 7 + shift
    path, saved = old[week % len(old)]
    s = note_sections(path)
    quote = [line.lstrip("> ").replace("*(paraphrased)*", "").strip()
             for line in s.get("Key quote", [])]
    points = [line.lstrip("- ") for line in s.get("Key points", [])]
    lesson = s.get("Main lesson", [])
    if quote and quote[0]:
        text, kind = quote[0], "quote"
    elif points:
        text, kind = points[week % len(points)], "point"
    elif lesson:
        text, kind = lesson[0], "lesson"
    else:
        text, kind = " ".join(s.get("Summary", [])), "summary"
    return {"path": path, "title": s["title"], "text": text, "kind": kind,
            "age_days": (today - saved).days}


# ---- /redo: make a note again ---------------------------------------------

def note_source(path: Path) -> str:
    for line in path.read_text(encoding="utf-8").splitlines()[:10]:
        if line.startswith("- Source: "):
            return line[10:].strip()
    return ""


def find_note_for_redo(query: str = "") -> Path | None:
    """Newest note, or the newest whose title/file name contains the words."""
    if not NOTES_DIR.exists():
        return None
    notes = note_paths(NOTES_DIR)[::-1]
    words = [w for w in query.lower().split() if w]
    for path in notes:
        title = path.read_text(encoding="utf-8").split("\n", 1)[0].lower()
        if all(w in title or w in path.name.lower() for w in words):
            return path
    return None


@_locked(_write_lock)
def unhide_redo_notes() -> list[Path]:
    """At start: a /redo hides its note as .redo while it downloads. If the bot was stopped
    then, put the note back (a new note with that name is never overwritten)."""
    back = []
    for hidden in NOTES_DIR.glob("*.redo") if NOTES_DIR.is_dir() else []:
        note = hidden.with_suffix(".md")
        if not note.exists():
            guard_write(note)
            hidden.replace(note)
            back.append(note)
    return back


def replace_note(old: Path, old_text: str, new: Path) -> Path:
    """/redo: put the new note's text into the old note's file (same name, same place, so
    there is never a second copy) and keep the old done/skipped to-dos. The just-saved new
    file is removed. If anything fails, the old text is put back."""
    new_text = new.read_text(encoding="utf-8")
    try:
        write_text_atomic(old, new_text)
        carry_over(old, finished_items(old_text.splitlines()))
    except Exception:
        write_text_atomic(old, old_text)
        raise
    if new.resolve() != old.resolve():
        new.unlink(missing_ok=True)     # the link index sees the file list change and rebuilds
    after_notes_change()                # INDEX.md, DONE.md and the search index
    return old


# ---- /redo fast: make a note again from the text saved in it (no download) ---------------
# A note keeps what it was made from: "## Transcript", "## On-screen text" (in a code fence)
# and "## Post caption". /redo fast gives that text to the AI again, so an older note gets
# the new format in seconds: no download, no Whisper, no OCR. It works for screenshot and
# video-file notes too. Your history is kept: done and skipped actions (with their
# "Learned" line) are copied into the new note, and an action you already did or skipped
# is not opened again. The note keeps its date and your tags.

class RedoNotPossible(RuntimeError):
    """The message is ready to show in Telegram."""


MSG_NO_SAVED_TEXT = ("This note has no saved transcript or screen text, so I can't make it "
                     "again from the note. Use /redo to download it again.")
FINISHED_RE = re.compile(r"^- \[(x|-)\] ")


def _header_value(lines: list[str], key: str) -> str:
    """'- Key: value' from the top of a note (before the first '## ' heading)."""
    for line in lines:
        if line.startswith("## "):
            break
        if line.startswith(f"- {key}: "):
            return line[len(key) + 4:].strip()
    return ""


def _slide_counts(text: str) -> tuple[int, int]:
    """'5 (3 videos, 2 photos)' -> (3, 2); '4 videos' -> (4, 0); '2 photos' -> (0, 2); '' -> (1, 0)."""
    videos = re.search(r"(\d+) videos?", text)
    photos = re.search(r"(\d+) photos?", text)
    return (int(videos.group(1)) if videos else (0 if photos else 1),
            int(photos.group(1)) if photos else 0)


def _note_date(path: Path, lines: list[str]) -> datetime | None:
    for value, form in ((_header_value(lines, "Date"), "%Y-%m-%d %H:%M"), (_header_value(lines, "Date"), "%Y-%m-%d"),
                        (path.name[:15], "%Y-%m-%d_%H%M")):
        try:
            return datetime.strptime(value, form)
        except ValueError:
            continue
    return None


def saved_inputs(path: Path) -> dict | None:
    """What a note was made from, read back from the note itself:
    {'transcript', 'screen', 'caption', 'source', 'language', 'creator', 'video_count',
     'photo_count', 'date', 'tags'}. None when the note has no saved text to work from."""
    lines = path.read_text(encoding="utf-8").split("\n")
    if "## Transcript" not in lines:
        return None
    t = lines.index("## Transcript")
    s = next((i for i in range(t + 1, len(lines)) if lines[i] == "## On-screen text"), len(lines))
    transcript = "\n".join(lines[t + 1:s]).strip()
    screen, after = "", s + 1
    if s < len(lines):
        j = s + 1
        while j < len(lines) and not lines[j].strip():
            j += 1
        fence = re.fullmatch(r"(`{3,})text", lines[j]) if j < len(lines) else None
        end = next((k for k in range(j + 1, len(lines)) if lines[k] == fence.group(1)), None) \
            if fence else None
        if end is not None:                          # the normal case: text in a code fence
            screen, after = "\n".join(lines[j + 1:end]), end + 1
        else:                                        # older notes: plain text until the caption
            end = next((k for k in range(s + 1, len(lines)) if lines[k] == "## Post caption"), len(lines))
            screen, after = "\n".join(lines[s + 1:end]), end
    c = next((k for k in range(min(after, len(lines)), len(lines)) if lines[k] == "## Post caption"), None)
    caption = "\n".join(lines[c + 1:]).strip() if c is not None else ""
    transcript = "" if transcript == "(no speech)" else transcript
    screen = "" if screen.strip() == "(none)" else screen.strip()
    if not (transcript or screen or caption):
        return None
    source = _header_value(lines, "Source")
    videos, photos = _slide_counts(_header_value(lines, "Slides"))
    return {"transcript": transcript, "screen": screen, "caption": caption,
            "source": "" if source == "-" else source,
            "language": (_header_value(lines, "Language").split() or ["en"])[0],
            "creator": _header_value(lines, "Creator"), "video_count": videos,
            "photo_count": photos, "date": _note_date(path, lines), "tags": read_tags(path)}


def _todo_text(line: str) -> str:
    """'- [x] 🔥 🧠 Do it 📅 2026-11-20 ✅ 2026-11-19' -> 'Do it' (any checkbox)."""
    rest = re.sub(r"\s*(?:✅|❌) \d{4}-\d{2}-\d{2}\s*$", "", strip_status(line[6:]))
    rest = split_kind(strip_priority(rest))[1]
    return split_due(rest)[0].strip()


def finished_items(lines: list[str]) -> list[list[str]]:
    """Done and skipped to-dos of a note, each with its 'Learned' line if it has one."""
    items, section = [], ""
    for i, line in enumerate(lines):
        if line.startswith("## "):
            section = line[3:].strip()
        elif section in ("Action items", "Habit to try") and FINISHED_RE.match(line):
            block = [line]
            if i + 1 < len(lines) and lines[i + 1].startswith(LEARNED_PREFIX):
                block.append(lines[i + 1])
            items.append(block)
    return items


def carry_over(path: Path, finished: list[list[str]]) -> None:
    """Put the old done/skipped to-dos into the new note. A new open to-do that is the same
    idea as one of them is replaced by it (so it is not opened again). The rest goes to the
    end of '## Action items'."""
    if not finished:
        return
    left, out, section = list(finished), [], ""
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
        elif section in ("Action items", "Habit to try") and line.startswith("- [ ] "):
            new = _todo_text(line)
            twin = next((b for b in left if new == _todo_text(b[0])
                         or similar_idea(new, _todo_text(b[0]))), None)
            if twin:
                out += twin
                left.remove(twin)
                continue
        out.append(line)
    if left:
        start = out.index("## Action items") if "## Action items" in out else len(out)
        end = next((k for k in range(start + 1, len(out)) if out[k].startswith("## ")), len(out))
        while end > start + 1 and not out[end - 1].strip():
            end -= 1
        out[end:end] = [line for block in left for line in block]
    write_text_atomic(path, "\n".join(out) + "\n")


def redo_from_saved(path: Path, category: str = "") -> tuple[Path, dict]:
    """/redo fast: make the note again from its saved text, in the same file. Returns (note, data).
    `category` forces the type (the type-fix button). If anything fails, the old note stays."""
    saved = saved_inputs(path)
    if saved is None:
        raise RedoNotPossible(MSG_NO_SAVED_TEXT)
    saved["transcript"] = fix_names(saved["transcript"])
    started = time.perf_counter()
    old_kind = note_sections(path).get("category", "")
    data = summarise(saved["transcript"], saved["screen"], saved["caption"], category)  # the only slow step
    timings = {"ai": time.perf_counter() - started}
    data.update(language=saved["language"], video_count=saved["video_count"],
                photo_count=saved["photo_count"], creator=saved["creator"], timings=timings)
    if saved["tags"]:                                # keep your tags (you may have renamed them)
        data["tags"] = saved["tags"] if data["category"] == old_kind else clean_tags(
            [data["category"], *[t for t in saved["tags"] if t != old_kind]])   # new type, new type tag
    new_path = save_note(data, saved["transcript"], saved["screen"], saved["source"],
                         saved["language"], saved["caption"], saved_at=saved["date"],
                         keep_existing=True)        # a _2 name next to the old note, for a moment
    try:
        with _write_lock:          # read again: a Done tapped while the AI ran is kept
            replace_note(path, path.read_text(encoding="utf-8"), new_path)
    except Exception:
        new_path.unlink(missing_ok=True)            # save_note never overwrites, so this is never `path`
        raise
    log_timing(f"fast redo, {path.name}", timings)
    return path, data


# ---- /relink: find links again for an existing note -----------------------------------------

NO_LINK_LINE_RE = re.compile(r"- (.+?)( \(unverified\))? — No (?:link|repo) found\s*$")
NO_NAME_LINE_RE = re.compile(r"-\s*— No (?:link|repo) found\s*$")
# '- Happiness (unverified) https://www.youtube.com/watch?v=… · Steve Cutts · 4:17' (see resource_line)
YOUTUBE_LINE_RE = re.compile(r"- (.+?)( \(unverified\))? (https?://(?:www\.|m\.)?(?:youtube\.com|youtu\.be)/\S+)"
                             r"(?: · (.+?))?(?: · (\d+(?::\d\d){1,2}))?\s*$")


def relink_note(path: Path) -> tuple[str, int, int, int]:
    """Fill '— No link found' lines in Resources (past notes, catalog, then GitHub by name).
    Every YouTube line is searched again: a line the finder did not verify gets a surer match or
    is shown '(unverified)'; a verified one is replaced only by a clearly better video (see
    _clearly_better), since a channel and a length next to a link are no proof.
    A line left empty for a tool that another line already links is dropped.
    Returns (title, links added, links replaced, lines dropped). Other lines are not touched."""
    text = path.read_text(encoding="utf-8")
    lines = text.splitlines()
    title = lines[0].lstrip("# ").strip() if lines else path.stem
    if "## Resources" not in lines:
        return title, 0, 0, 0
    start = lines.index("## Resources") + 1
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines))
    rows, catalog, fixed = [], catalog_links(), 0
    for line in lines[start:end]:
        if NO_NAME_LINE_RE.match(line):          # no tool name: nothing to link
            continue
        tm = TOOL_LINE_RE.match(line)
        good = catalog.get(tool_key(tm.group(1).removesuffix(" (unverified)"))) if tm and tm.group(2) else None
        if good and tm.group(2).rstrip("/") != good.rstrip("/"):
            line, fixed = line.replace(tm.group(2), good, 1), fixed + 1   # the catalog link wins
        m, y = NO_LINK_LINE_RE.match(line), YOUTUBE_LINE_RE.match(line)
        if m:
            rows.append({"name": m.group(1), "link": "", "unverified": bool(m.group(2))})
        elif y:                                   # every video link is checked again
            rows.append({"name": y.group(1), "link": y.group(3), "unverified": bool(y.group(2)),
                         "channel": y.group(4) or "", "duration": parse_length(y.group(5)), "old": line, "was": y.group(3)})
        else:
            rows.append({"line": line})
    linked = set()                               # tools another line already links
    for r in rows:
        tm = TOOL_LINE_RE.match(r.get("line", ""))
        if tm and tm.group(2):
            linked.add(tool_key(tm.group(1).removesuffix(" (unverified)")))
            gm = GITHUB_REPO_RE.search(tm.group(2))
            if gm:
                linked.add(tool_key(gm.group(2).removesuffix(".git")))
        elif "old" in r:                         # a YouTube line links its name too
            linked.add(tool_key(r["name"]))
    missing = [r for r in rows if "name" in r and ("old" in r or tool_key(r["name"]) not in linked)]
    fill_known_links(missing)
    for r in missing:
        if not r["link"] and not r["unverified"]:
            r.update(find_repo(r["name"], text) or {})
    # without Resources: a link only in the note's own lines is not one the reel showed
    link_youtube_videos(missing, "\n".join(lines[:start] + lines[end:]), recheck=True)
    missing = drop_linkless_repeats(missing)     # two empty lines for one tool, now both linked
    new_lines = {id(r): f"- {resource_line(r)}" for r in missing}
    added = sum(1 for r in missing if r["link"] and not r.get("was"))
    replaced = fixed + sum(1 for r in missing if r.get("was") and r["link"] != r["was"])
    kept = [r for r in rows if "line" in r or any(r is m for m in missing)]
    dropped = end - start - len(kept)
    marked = any("old" in r and new_lines[id(r)] != r["old"] for r in missing)   # (unverified) or now verified
    if added or replaced or dropped or marked:
        new = [r["line"] if "line" in r else new_lines[id(r)] for r in kept]   # a blank line stays blank
        # to-do lines stay as they are: a reminder finds its to-do by a hash of the text
        out = lines[:start] + new + lines[end:]
        with _write_lock:
            if path.read_text(encoding="utf-8") != text:   # ticked while we looked up links: again
                return relink_note(path)
            write_text_atomic(path, "\n".join(out) + "\n")
            after_notes_change()                 # INDEX.md, DONE.md and the search index
    return title, added, replaced, dropped


# ---- link check: mark dead links in a note -------------------------------------------------
# The local AI can make links up (a repo that does not exist). Each link the bot wrote is
# checked once; a dead one is kept and marked. Only the link itself is sent, never note text.

BAD_LINK_MARK = "⚠️ not checked"
# these sites need a login and block checks: their links get no mark
LOGIN_SITES = ("instagram.com", "facebook.com", "fb.com", "fb.watch", "linkedin.com", "lnkd.in",
               "tiktok.com", "threads.net", "threads.com", "x.com", "twitter.com")
NOTE_URL_RE = re.compile(r"(https?://[^\s<>()\[\]`\"']+)(\)?)", re.I)
# github.com/<these>/... is a GitHub page, not a user or a repo
GITHUB_PAGES = {"topics", "search", "features", "orgs", "marketplace", "trending", "collections",
                "explore", "settings", "sponsors", "apps", "login", "about", "pricing", "enterprise"}
LINK_TIMEOUT = 6


def is_local_host(host: str) -> bool:
    """localhost, *.local, or a private / loopback IP address (the home network)."""
    if not host or "." not in host or host == "localhost" or host.endswith((".local", ".localhost")):
        return True
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return not ip.is_global


def link_status(url: str) -> str:
    """'ok', 'bad' (clearly dead), 'skip' (login-only site) or 'unknown' (offline, timeout,
    rate limit, blocked). Only 'bad' gets a mark, so a network problem never marks a link."""
    host = (urlsplit(url).hostname or "").lower().removeprefix("www.")
    if any(host == s or host.endswith("." + s) for s in LOGIN_SITES):
        return "skip"
    if is_local_host(host):                              # never call the router or this PC from a note
        return "unknown"
    if host == "github.com":
        parts = [s for s in urlsplit(url).path.split("/") if s]
        if not parts or parts[0].lower() in GITHUB_PAGES:
            return "ok"
        if len(parts) == 1:                              # github.com/<user or org>
            status, _ = github_request(f"/users/{parts[0]}")
            return "ok" if status == 200 else "bad" if status == 404 else "unknown"
        info = repo_info(parts[0], parts[1])
        return "unknown" if info is None else "bad" if info.get("missing") else "ok"
    headers = {"User-Agent": "Mozilla/5.0 (reel-notes link check)"}
    try:
        r = requests.head(url, timeout=LINK_TIMEOUT, allow_redirects=True, headers=headers)
        if r.status_code >= 400:                         # many sites refuse HEAD: ask once with GET
            r = requests.get(url, timeout=LINK_TIMEOUT, allow_redirects=True, headers=headers, stream=True)
            r.close()
    except requests.RequestException:
        return "unknown"
    return "ok" if r.status_code < 400 else "bad" if r.status_code in (404, 410) else "unknown"


def mark_bad_links(text: str, seen: dict | None = None, pause: float = 0) -> tuple[str, dict]:
    """Mark each dead link in text with BAD_LINK_MARK. `seen` (url -> status) checks a link
    once per run; `pause` waits after each check (gentle on rate limits).
    Returns (new text, counts {'checked', 'marked', 'skipped'})."""
    seen = {} if seen is None else seen
    counts = {"checked": 0, "marked": 0, "skipped": 0}

    def one(m: re.Match) -> str:
        url = m.group(1).rstrip(".,;:!?*")
        tail = m.group(1)[len(url):] + m.group(2)         # '[name](url)': the mark goes after ')'
        if m.string[m.end():].startswith(" " + BAD_LINK_MARK):   # marked on an earlier run
            return m.group(0)
        if url not in seen:
            seen[url] = link_status(url)
            if pause and seen[url] != "skip":
                time.sleep(pause)
        status = seen[url]
        counts["skipped" if status == "skip" else "checked"] += 1
        if status != "bad":
            return m.group(0)
        counts["marked"] += 1
        return f"{url}{tail} {BAD_LINK_MARK}"
    # '- Source:' is the reel's own link, not one the bot wrote
    out = [line if line.startswith("- Source:") else NOTE_URL_RE.sub(one, line) for line in text.split("\n")]
    return "\n".join(out), counts


def note_head(text: str) -> tuple[str, str]:
    """(the part the bot wrote, the transcript and the rest). Links in a transcript,
    on-screen text or caption are the reel's own words, so they are not checked."""
    at = text.find("\n## Transcript")
    return (text, "") if at < 0 else (text[:at], text[at:])


LINK_CHECK_PAUSE = 1.0           # seconds between checks in /checklinks


def check_all_links() -> dict:
    """/checklinks: mark dead links in every saved note, once. Returns the counts."""
    total, seen, changed = {"checked": 0, "marked": 0, "skipped": 0}, {}, False
    for _, path in _note_files():
        try:
            text = path.read_text(encoding="utf-8")
        except OSError:
            continue
        head, rest = note_head(text)
        new_head, counts = mark_bad_links(head, seen, LINK_CHECK_PAUSE)   # network: no lock held
        for k in total:
            total[k] += counts[k]
        if new_head == head:
            continue
        with _write_lock:
            try:
                now = path.read_text(encoding="utf-8")
            except OSError:
                continue
            if now != text:                               # changed meanwhile: mark the new text (cached)
                head, rest = note_head(now)
                new_head, _ = mark_bad_links(head, seen)
            write_text_atomic(path, new_head + rest)
            changed = True
    if changed:
        with _write_lock:
            after_notes_change()
    return total


# ---- yt-dlp auto-update -----------------------------------------------------

def ytdlp_version() -> str:
    from importlib import metadata
    try:
        return metadata.version("yt-dlp")
    except metadata.PackageNotFoundError:
        return "not installed"


def update_ytdlp() -> tuple[str, str, str]:
    """pip install -U yt-dlp. Returns (old version, new version, error or '')."""
    import sys
    old = ytdlp_version()
    try:
        r = subprocess.run([sys.executable, "-m", "pip", "install", "-U", "--quiet",
                            "--disable-pip-version-check", "yt-dlp"],
                           capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=300)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return old, old, str(exc)
    err = "" if r.returncode == 0 else (r.stderr or r.stdout).strip()[-300:]
    return old, ytdlp_version(), err


# ---- /health ----------------------------------------------------------------

def health_checks() -> list[tuple[bool, str, str]]:
    """(ok, name, detail) for everything the bot needs."""
    import shutil
    checks = []
    # Ollama + model
    try:
        tags = requests.get(f"{OLLAMA_URL}/api/tags", timeout=5).json()
        names = [m.get("name", "") for m in tags.get("models", [])]
        have = OLLAMA_MODEL in names or f"{OLLAMA_MODEL}:latest" in names
        checks.append((True, "Ollama", "running"))
        checks.append((have, "AI model", OLLAMA_MODEL + ("" if have else
                       f" not downloaded. Run: ollama pull {OLLAMA_MODEL}")))
    except (requests.RequestException, ValueError):
        checks.append((False, "Ollama", "not running. Start the Ollama app"))
    # Tools
    checks.append((bool(shutil.which("ffmpeg")), "ffmpeg",
                   "found" if shutil.which("ffmpeg") else "not found. Install it and add to PATH"))
    try:
        checks.append((True, "Tesseract OCR", f"v{pytesseract.get_tesseract_version()}"))
    except Exception:
        checks.append((False, "Tesseract OCR", "not found. Check TESSERACT_CMD in .env"))
    checks.append((ytdlp_version() != "not installed", "yt-dlp", ytdlp_version()))
    checks.append((True, "Whisper model", WHISPER_MODEL))
    cookies = os.getenv("COOKIES_FILE")
    if cookies:
        checks.append((Path(cookies).exists(), "Cookies file",
                       "found" if Path(cookies).exists() else "missing: " + cookies))
    # Notes folder + disk space
    if NOTES_DIR.exists():
        count = len(list(note_paths(NOTES_DIR)))
        try:
            probe = NOTES_DIR / ".health_check"
            probe.write_text("ok", encoding="utf-8")
            probe.unlink()
            checks.append((True, "Notes folder", f"{count} notes"))
        except OSError:
            checks.append((False, "Notes folder", "can't write. Is Google Drive running?"))
        free_gb = shutil.disk_usage(NOTES_DIR).free / 1e9
        checks.append((free_gb > 2, "Free disk space", f"{free_gb:.0f} GB"))
    else:
        checks.append((False, "Notes folder", f"{NOTES_DIR} not found. Is Google Drive running?"))
    waiting = len(pending_notes())
    if waiting:
        checks.append((False, "Notes waiting on this PC",
                       f"{waiting}. They move to the notes folder when it is back"))
    return checks
