# Reel Notes 📝

A personal Telegram bot that turns Instagram, Facebook, YouTube Shorts, TikTok, Threads and X videos (tech, motivation, communication, finance, world news, fitness, funny) into notes with action items, so the useful stuff from reels doesn't get lost.

Send the bot a **reel link** or a **reel video**, and about a minute later you get back:

- a title, video type and short summary. The local AI picks one type: `tech` (tools, software, Claude skills), `motivation`, `communication`, `finance`, `world-news`, `fitness`, `funny` or `other` (when it is not sure). The type is in the note header (`Type`) and is also a tag (`#funny`, `#communication`...). Tech, motivation and other notes look as before. A communication note has Phrases to use (exact wording), Techniques, Claims to check and up to 2 "Practice" actions. A finance note has the main claim, the stocks/ETFs/numbers named (Named) and a Check this line. A world-news note has what happened, the Countries and what to Watch next. These two get an action only when there is a real thing to do (e.g. look up an ETF), so most of them stay out of /todo and Pick 3; /weekly lists the week's finance claims and world news. A fitness note has the Workout (each move with its reps or time, and the rounds), one Habit to try and a Check this line for health claims. A workout reel the AI calls motivation is made again as fitness. The fitness habit stays in the note only: it is not in /todo, Pick 3 or the board. Each new note has buttons to change its type (Tech, Finance, World news, Fitness) if the AI guessed wrong: the note is made again in the new shape from its saved text (no download). A funny note has a one-line summary and the full transcript (one line per pause), and no actions
- key points
- resources: only named software, apps, AI models and repos, cleaned with `tool_catalog.json` (one name per tool, official links, no generic terms). A link is kept only if the video showed it; otherwise "No link found". Misheard names are fixed first with `name_fixes.json` (e.g. "cloud code" -> "Claude Code"; "IQ" -> "Haiku" only next to "Claude", "Opus", "Sonnet" or "model"), and a resource name one or two letters off a `tool_catalog.json` name gets the catalog name (only when exactly one name is that close)
- action items you can tick off

Everything runs **free and locally** on your own computer. No paid APIs.

## How it works

```
Reel link ──► yt-dlp downloads the video ─┐
Reel video ───────────────────────────────┤
                                          ▼
              faster-whisper  ──► transcript of what is said
              ffmpeg + Tesseract ──► text shown on screen (repo names, URLs)
                                          ▼
              Ollama (local AI) ──► summary, key points, resources, action items
                                          ▼
              Markdown note saved in notes/  +  reply in Telegram
```

| Part | What it does |
|---|---|
| `bot.py` | Telegram bot: receives links/videos, commands, weekly reminder |
| `processor.py` | Download, transcribe, OCR, summarise, save notes, track actions |
| `notes/` | One `.md` file per reel (not committed to Git) |

## Bot commands

| Command | What it does |
|---|---|
| *(send a reel link)* | Downloads the reel and makes a note. Works with Instagram, Facebook, YouTube Shorts, YouTube (videos up to 10 minutes), TikTok, Threads and X (video posts only, see below). If the video already has a note, nothing is downloaded: the bot says "Already saved" with the note's title, file name, when it was saved and its folder, and shows Save again, Show old note (summary, key points, resources and actions, with a Full note button) and Cancel buttons. Duplicates are found by video ID, so `/reel/`, `/reels/`, `/p/` and `/tv/` links to one Instagram post match, and tracking bits like `?igsh=` are ignored. Short links (`vm.tiktok.com`, share links) can't be opened offline, so they only match the same short link. The IDs are kept in `link_index.json` (private, not committed), which rebuilds itself from the notes' Source lines when notes are added, moved or deleted |
| *(send a reel video)* | Makes a note from the video (add the link as caption to enable the duplicate check) |
| *(send a carousel post link)* | Instagram posts with several slides (`instagram.com/p/...`): every slide (up to 10) is processed into **one** combined note: videos are transcribed and read, photos are read with OCR. Photo-only posts work too |
| `/start`, `/help` | Shows the command list and your Telegram user ID. A command the bot does not know gets: *I don't know that command, try /help* |
| `/todo` | Open actions in pages of 10 (⬅️ ➡️ buttons): your ⭐ picks for the week first, then oldest first. `/todo ai` shows only 🤖 ones, `/todo 2` opens page 2 |
| `/done 2` | Ticks off item 2 (or several: `/done 1 3 4`). Tapped by mistake? The ↩️ Undo button under the reply (and under a nudge Done) puts it back to open |
| `/done` | Lists what you finished, newest first, 10 per page (with what you learned) |
| `/done week` | The same, for the last 7 days |
| `/due 3 friday` | Gives `/todo` item 3 a due date **and** reminds you then. Understands `tomorrow 5pm`, `monday`, `in 2 hours`, `in 3 days`, `next week`, `20/11 9am`, `25 dec`. No time means 9:00 am. The reminder has ✅ Done / ⏭ Skip / ⏰ Tomorrow buttons, and a reminder missed while the PC was off is sent when the bot starts again. `/due 3 off` removes both. (`/remind` still works: it is the old name) |
| `/reminders`, `/unremind 1` | List upcoming reminders, or cancel one. Actions with a reminder show 🔔 in `/todo` |
| `/skip 3` | Drops an action you've decided not to do. It's kept in the note as `- [-]` but hidden from `/todo` |
| *(type a normal message)* | **Chat mode**: talk to the bot about your notes, e.g. *"what did I save about Claude?"*, then follow-ups like *"how do I install it?"*. It uses only facts from your notes (with the notes listed under the reply) and remembers the last 6 back-and-forth messages. Runs on your local Ollama model, free and private. You can also **ask it to do things**: *"I finished the Hallmark task"* or *"skip the BLA one"* finds the matching open action and asks first (✅ Yes, tick it / Not this one / Cancel); nothing changes until you press Yes. *"show my todo list"*, *"how did I do this week?"*, *"find my notes about strix"*, *"open the strix note"*, *"which videos did I save twice?"* and *"list my tools"* run `/todo`, the 7-day summary, `/search`, `/note`, `/dupes` and `/tools`. A normal chat reply never claims it changed anything |
| `/plan 2` | Turns note 2 (from `/notes`, `/search`, `/tag` or a chat reply) into a **ready-to-paste prompt for Claude** in ART format (Act as / Request / Terms: Instructions, Constraints, Output). Built only from the note: open actions, key points, links and claims to verify. Add your own goal: `/plan 2 I want to use it in my bot` |
| `/month`, `/month last` | Your learning this month so far, or last month: topics, reels saved, actions finished. An action shown under *What you learned* with its lesson is not listed again under *What you finished* |
| `/newchat` | Forget the current conversation and start fresh |
| `/ask your question` | Answers from **your saved notes only**, e.g. `/ask which tools help Claude remember things?`. Finds notes like `/search` (by meaning), then the local AI says what each note says, grouped by note, with its date, open to-dos and an Open button. If no note matches, it says so and does not ask the AI |
| `/search strix` | Finds notes by meaning and by exact words (`/search how to film a video` finds video notes without those words). The exact title always comes first. Shows the top 5 with date and the matching key point, an **Open** button for each, and **More** for 6 to 10. The numbers also work with `/note 2` and `/delete 2`. If Ollama is off, it searches exact words only and says so. A note needs a raw meaning score of at least `SEARCH_MIN_SCORE` (default 0.6) unless its title matches, so *banana bread recipe* says "No notes found". To tune it, run `python tools/search_scores.py`: it prints only numbers. In chat, *"find the video about X"*, *"which note talked about X"* and *"do I have a note on X"* run the same search |
| `/notes` | Lists your 10 newest notes |
| `/note 1` | Opens note 1 from your last `/search`, `/notes` or `/tag` (without the transcript). Each line under *Other ideas* gets a **➕ To-do** button that moves it into Action items as an open to-do |
| `/add task Call Sam` | Adds a to-do by hand (for links that won't download). All of them go into one note, *My to-dos* |
| `/add note Title \| text` | Saves a note by hand, in the same format as a reel note. It shows in `/notes`, `/search` and INDEX.md |
| `/tags` | Lists all your tags with how many notes use each |
| `/tools` | Lists the tools, models and repos in your notes: name, link (or "No repo found") and how many notes mention it. `/tools all` also shows courses, companies, languages and channels, with their type. The list is cleaned with `tool_catalog.json` (aliases, official links, a stoplist); saved notes are not changed |
| `/dupes` | Lists videos that already have more than one note, with file names and dates. Nothing is deleted |
| `/tag python` | Shows notes tagged `#python`. `/tag ai` also matches `#ai-tools` |
| `/topic claude` | A cheat sheet for one tag: the local AI merges the key points of your 8 newest `#claude` notes into one short page (main ideas, tools, one next step picked only from the open action items of those notes, and the 5 most useful "Claims to check" (security first, then money, then product facts), with a *More claims* button for the rest; "comment X and I'll send you..." lines fold into one *Engagement bait* line; a claim is never the next step), with the source notes and Open buttons under it. `/topic` alone shows tag buttons |
| `/tag` | On its own: shows buttons for your 12 most-used tags; tap one to see its notes |
| `/renametag claudie claude` | Renames a tag in every note (merges it if the new tag is already used). A copy of each changed note goes to `backup/` in the notes folder first (the newest 10 backups are kept) |
| `/nudge` | One action to do right now, with the link, two key points and buttons: ✅ Done, ⏭ Skip, 🔁 Another one, 📖 Open note, 🤖 Get prompt (🤖 actions only) |
| `/prompt 3` | A ready prompt for action 3 of your last `/todo`, to paste into Claude |
| `/cleanup` | Skip junk and extra old actions (asks first). `/undo` puts the last clean-up back |
| `/usage` | How often you used each command (only the names are counted), and the ones never used |
| `/weekly` | Sends the Sunday weekly review now. The Sunday review still comes as usual |
| `/review` | **Old notes, Keep or Drop.** Shows your oldest notes that still have open actions, one at a time (5 per round). ✅ Keep leaves them (the note comes back after 30 days); 🗑 Drop skips all its open actions (`/undo` puts them back) |
| `/habit` | **One habit at a time.** Pick ONE 🧠 habit action. For 7 days the bot asks each evening (`HABIT_TIME`, default 20:00) "Did you do it today?". After 7 days: ✅ It's a habit now (ticked done), 🔁 One more week, or 🗑 Drop it. Picking another habit replaces the current one |
| `/quiz` | **Quiz from your notes.** The local AI makes one multiple-choice question (A / B / C) from the key points of a random note saved 3 or more days ago. Tap an answer to see if you were right, the reason, and which note it came from (`/note 1` opens it). 🧩 Next question asks another |
| `/triage` | **Sort the pile, 10 at a time.** Shows your 10 oldest open actions, each with ✅ Do now, ⏳ Later and 🗑 Drop. Do now adds it to ⭐ Pick 3 for the week (if 3 are already picked, it says Pick 3 is full and changes nothing). Later keeps it and hides it from `/triage` for 30 days. Drop skips it (`/undo` puts it back). ➡️ Next 10 shows the next ones |
| `/week` | **Pick 3 for this week.** Shows your top 8 open actions as buttons (picks, then oldest first). Tap up to 3; tap again to remove. The daily nudge then uses only your picks, and `/todo` shows them at the top under ⭐ This week. The last row sets **when to do them**: 📅 day and 🕙 time (default Saturday 10:00, in your `TIMEZONE`). Each tap moves to the next day or time. At that time the bot sends your open picks, each with a ✅ Done button |
| `/file 1` | Sends note 1 (from your last `/notes`, `/search` or `/tag`) as a `.md` file |
| `/delete 1` | Moves note 1 (from your last `/notes`) to the `deleted` folder, after Yes. `/undelete` puts it back; with several deleted, it shows the last 10 to pick from |
| `/relink 1` | Looks again for links in note 1 (from your last `/notes`): every "No link found" line gets a link from past notes or `tool_catalog.json` if one is known, else a clear GitHub match by name (only the tool name is sent). A video the note's text names gets a close YouTube match (a local AI step lists the videos; only their titles and creators are sent). A weak match keeps "(unverified)". An empty line for a tool that is already linked is removed. INDEX.md and the search index are updated |
| `/checklinks` | Checks every link in all saved notes once, in the background, and marks a dead one with ⚠️ not checked (the link is kept). GitHub links: the repo or user must exist (GitHub API). Other links: the page must load (HEAD, then GET, 6 s timeout). Only a clear 404 or 410 marks a link; a timeout, network error, rate limit or blocked check does not. Instagram, Facebook, LinkedIn, TikTok, Threads and X links are skipped (they need a login). Links in the transcript, on-screen text, caption and Source line are not checked. Only the link is sent. Replies with the counts: checked, marked, skipped. New notes get the same check when they are saved |
| `/fixname cloud code -> Claude Code` | Fixes a name that speech-to-text mishears. The pair is saved in `name_fixes.local.json` (not in git) and fixed in the transcript of every new note before the AI reads it. The newest note is fixed now too |

**Automatic messages:** every morning at 8:00 a **daily nudge** sends one action, from your picks first (change the time with `NUDGE_TIME` in `.env`, or set it to `off`). Below it come one **⚡ quick win** (a short action, one the AI can do first) and up to 3 **old actions to skip?** (open 30+ days, no due date, never reminded), each with a ⏭ Skip button. Every Sunday at 9:00 a **weekly review** sends your stats, what you finished this week and up to 5 old actions to skip. Then it asks you to **pick 3 for this week** (same buttons as `/week`); last week's picks are cleared first. While any pick is open, the morning nudge uses only your picks. When all are done or dropped, the nudge goes back to normal and suggests `/week`. Nothing is skipped without a button press, and `/undo` puts the last skip back. When the nudge has shown you the same action 3 times and it is still open, the bot asks **Keep or drop?** once (Keep counts from zero again; Drop skips it, and `/undo` puts it back). Every Wednesday at 7:00 pm one **older note resurfaces** (`RESURFACE=off` to stop it). On the 1st of each month at 9:30 am you get a **monthly learning summary**. Ticked actions get a date (`✅ 2026-11-13`, or `❌` for skipped), the same format as the Obsidian Tasks plugin.

**No priorities.** Pick 3 (`/week`) replaced priorities. Old notes may still have a 🔥 or 🔽 mark; the bot ignores it.

**Claim check.** A `⚠️ Claims to check` section flags things not to take at face value: big numbers ("7 billion free tokens"), "free/official/secret" claims, statistics with no source, and posts that mainly sell a product, course or "DM me" offer. The bot can't check facts by itself; it tells you what to verify.

**Motivation reels get their own style.** On top of the summary and key points, the note has:

- 💬 **Key quote**: the strongest sentence, word for word. If the AI reworded it, it's marked *(paraphrased)*, because the bot checks the quote against the transcript.
- 💡 **Main lesson**: one plain sentence.
- 🔁 **Habit to try**: one small, specific habit. It appears in `/todo`, so you can tick it off with `/done`. If the AI also gave an action that says the same thing, you get **one** to-do, not two: the habit (shown as `🧠`).

**The post caption is read too**, because creators often put links and details there. It's given to the AI, saved in the note under `## Post caption`, and links in it count as real (not invented).

**GitHub repos are looked up automatically** for tech and programming reels. A tool named in the reel (e.g. "Claude mem") is matched to its real repo, using a repo shown on screen first and then GitHub search. Only an exact name match is accepted, so the bot doesn't link the wrong repo. The note gets the real link, ⭐ stars and the repo's description:

```
- Claude mem https://github.com/thedotmack/claude-mem  ⭐ 115.6k — Persistent Context Across Sessions...
```

If there is no confident match, the note says "No link found" (no search link).

**YouTube links for videos a reel mentions.** When a reel names a video, a small local AI step lists the videos (title and creator) from the spoken and on-screen text. It runs only when the text mentions YouTube, a video, watch, a talk or similar. The bot then searches YouTube with yt-dlp (no download, at most 6 searches per note) and only accepts a sure match. The AI step also reads the channel and length a reel shows on screen for each video. A result is taken when its length is the on-screen length (within 2 seconds or 2%) and the title is similar, or when the title matches closely (0.85) and the channel is the on-screen channel (or the creator's). A different on-screen channel always rejects it, so a short clip of a talk is not linked. A different on-screen length rejects it too, unless the title is near-exact (0.95) and the channel is right: then the link is kept and shown "(unverified)", since the AI can pair a card with the wrong length. A length counts only when it is within 2 lines of that card's title on screen, and not as near to another card; bot.log gets one `youtube: lengths near` line per card. Channel names match when they are the same (case, spaces and an ending like "VEVO" or "Official" ignored), or the channel is part of the creator's name ("Naval" for "Naval Ravikant"). A video that is not found gets one `youtube: not found` line in bot.log with what the screen showed, the best candidate, and why it was rejected:

```
- How I Learn Anything Fast https://www.youtube.com/watch?v=... · Ali Abdaal · 12:34
```

The link goes on the video's resource line; no to-do is added. A weak match, no result or a slow search keeps "No link found". A card is paired with its resource line by title ("Happiness" fits "This is happiness"), else with the first line that names its creator. Every YouTube link in Resources is checked: a link the finder did not set is replaced by a sure match, or shown "(unverified)" unless the reel itself shows that link. Video links from past notes are never copied onto a new note. `/relink` checks every YouTube line again, even one that shows a channel and a length (that is no proof). It replaces a verified link only when the new video is a strong verified match (title 0.95 or more, right channel, right length when known) and its title fits clearly better (by 0.2) than the old video's own title, read from YouTube by the video ID only. Otherwise the link stays. The reply says how many links were added and how many were replaced, and bot.log gets one `youtube: replaced <old ID> -> <new ID>` line with both title scores. Each run writes one `youtube:` line in bot.log (how many videos were extracted, searched and linked, or why it was skipped). Claims about whether a YouTube video is free, public or available are never listed.

**Privacy:** only tool names, video titles and creator names go to outside lookups (GitHub and YouTube search), never note text. This uses the free GitHub API without a login. Optionally set `GITHUB_TOKEN` in `.env` for higher rate limits.

Every new note gets 3–6 topic tags (e.g. `#python #ai-tools #github`). The AI is shown your existing tags so it reuses them, which keeps topics grouped together.

The bot also sends a **weekly review** of open action items every Sunday at 9:00 am, and it skips reels that already have a note.

## X (Twitter) links

Send a link to a post on `x.com` or `twitter.com` (also `mobile.twitter.com`).

- The bot uses **yt-dlp**, like for the other sites. A post with a video makes a note. A post with several videos makes one combined note.
- **No login and no cookies.** The bot never sends your cookies file to X. So posts that need a login (age-limited or private posts) cannot be saved.
- **Video posts only.** A post with only text or pictures cannot be saved from a link.
- If the video cannot be saved, the bot replies: *I could not get this X video. Please save the video and send me the file.* and a short *Reason:* line with yt-dlp's own error. Then send the video file to the bot as normal. The full error is written to `bot.log`: search for `x: yt-dlp failed`.

**When any link fails to download**, the bot shows yt-dlp's real error, for example *Reason: [youtube] abc: Private video*. The error is cleaned first: no colour codes, no `ERROR:`, no links, no file paths, no sentence about cookies, passwords or tokens, and at most about 300 characters. The full error is in `bot.log` (search for `yt-dlp failed`). A new yt-dlp often fixes it: send `/update`.

**Videos that need a login** (age-restricted or private, for example some Facebook reels): the bot says so in plain words and suggests sending the video file or asking Muse to make the note. Optional: set `YTDLP_COOKIES_BROWSER` (for example `firefox`) or `YTDLP_COOKIES_FILE` in `.env`. Then, only after a login error, the bot tries **once** more with those cookies. Normal downloads never use them, X links never get them, and cookie values are never logged or sent anywhere but the video site. If the browser's cookies cannot be read (Firefox open and locked, or no profile found), the bot says that instead. `bot.log` shows `login needed, trying once with cookies`.

**Instagram reels that "aren't available to everyone"** ("It can't be seen by certain audiences"): optional sign-in fallback, Instagram only.
1. Install Firefox on this PC. Sign in to Instagram there with a **spare** account (not your main one). You can close Firefox after.
2. Add `IG_COOKIES_BROWSER=firefox` to `.env`. If Firefox has more than one profile, also add `IG_COOKIES_PROFILE=<profile name>`.
3. Restart the bot from the tray.

The first download is always without a sign-in. Only when Instagram says the reel is restricted (or needs a login) does the bot try **once** more with Firefox's Instagram sign-in. yt-dlp reads the cookies on this PC; the bot never logs, saves or sends them. Other sites never get this sign-in. When it works, the note gets `- Download: used sign-in` and `bot.log` shows `Instagram restricted, trying once with firefox sign-in`. When it fails, the bot says which: Firefox or its profile not found, Firefox not signed in to Instagram, or still blocked for that account. It always adds "send me the video file".
- The same post on `x.com` and `twitter.com` counts as one note (the duplicate check).
- Links that other sites make for X (for example `fixupx.com` or `vxtwitter.com`) are not accepted. Use the normal `x.com` link.
- X changes often. If it stops working, update yt-dlp with `/update` and restart the bot.

## Threads links

**Threads video may not work.** The public page often has no video unless you log in, and the bot never logs in. If it fails, save the video and send the file instead.

Send a link to a Threads post (`threads.com` or `threads.net`). These work: a normal post link, a link from the app's **Share** button (`threads.com/share/...`), and a link that ends in `/media`.

- yt-dlp does not support Threads, so the bot reads the **public page** once, finds the video address in it, downloads the video and makes the note as usual.
- No login and no cookies. The bot sends **one request** to the Threads page, then downloads the video file.
- **Video posts only.** A post with only text or only pictures cannot be saved from a link. The bot says so and suggests a screenshot. Screenshots work: it reads the text with OCR.
- A link to a profile (not one post) is not accepted.
- If the video cannot be found, the bot replies: *I could not get this Threads video. Please save the video and send me the file.* Then send the video file to the bot as normal. The real reason is written to `bot.log` (search for `threads:`). For a page with no video, the log line says what the page looked like (a login page, an empty page, or a new format), without copying the post.
- Threads can change its page at any time, so this may stop working one day. Private posts and posts that need a login will not work.
- The same post on `threads.com` and `threads.net` counts as one note (the duplicate check). A Share-button link is not matched to the post, so the same post can be saved twice if you send it by two different links.

## Web articles → notes

Send a message that is **only a link** to any other web page (a blog post, a docs page, a news article). The bot reads the page once (no login, no cookies), keeps the article text without menus and scripts, and the local AI makes a normal note: summary, key points, resources and actions. The page text is kept in the note, so `/redo fast` works.
- A link inside a sentence ("what does https://... say?") stays a chat message.
- If the page can't be read (an error, a login wall, a file, or text that only appears with JavaScript), the bot says so and saves nothing.
- At most 15,000 characters of the page are used.

## Auto lookups for 🔗 actions

When the nudge (`/nudge`, the morning nudge, or 🔁 Another one) shows a 🔗 "look up / set up" action whose note has a page link for that tool, the bot reads the page for you. For a GitHub link it reads the README (or the file, for a file link), never the GitHub web page. Only 🔗 actions get a lookup, never 🤖 or 🧠. The local AI sums it up in about 5 lines, then asks **✅ Try it** or **🗑 Drop it**.
- Try it adds the action to ⭐ Pick 3 (if there is room) and gives a ✅ Done button for when you have tried it. Drop it skips it (`/undo` puts it back). Nothing is ticked done without your tap.
- Only the page address leaves this PC (one request). The summary is made by the local AI.
- No page link (only the reel), or a YouTube, Facebook, Instagram or TikTok link: no lookup. A page that can't be read is skipped quietly (no error under the nudge).

## Screenshots → notes

Send a screenshot (or several as one album) to the bot. It reads the text (OCR) and saves a normal note: summary, key points, resources and actions.

If the screenshot has nothing to learn (no tip, tool, steps or quote), the bot asks first: "This looks like a plain screenshot. Save it as a note?" with Save / Discard. Nothing is saved until you press Save.
- An album of up to 10 screenshots becomes **one** note.
- Add a caption to give context. If the caption has the reel link, it becomes the note's Source (and duplicates are caught).
- For the sharpest text, send the image **as a file** (📎 → File). Telegram makes normal photos smaller.

## Creator info and link checks

- Every note has a **Creator** line (name, @handle and profile link) when the site gives it.
- A **From the creator** section keeps the creator's own offers ("comment X", "link in bio", "DM me"). Use it if a link in the note is wrong or missing. They are not actions, and `/plan` lists them as a backup.
- For every GitHub link the bot shows stars, last update and licence, e.g. `⭐ 1.2k · updated Mar 2025 · MIT`. It warns you when:
  - ⚠️ the repo is **archived** (no longer maintained)
  - ⚠️ there were **no updates for over a year**
  - ⚠️ the repo was **not found** (the link may be wrong)

## Action plans for Claude

- `/plan 2` turns note 2 (from `/notes`, `/search` or `/tag`) into a ready-made prompt (ART format) to paste into Claude.
- `/plan 1 3 5` makes **one combined plan** from up to 5 notes. Claude merges overlapping steps and says which video (V1, V2...) each step comes from.
- `/plan #python` uses your newest notes with that tag (up to 5).
- Add your own goal at the end: `/plan 1 3 get a data job`.
- Long plans come as a `.txt` file. Attach it in Claude with 📎.

## One action per reel, with a type

- A new note adds **at most one to-do** (the best action), so the list does not keep growing. A motivation reel's habit counts as that one; communication reels also keep one Practice item.
- Extra ideas go into a plain **Other ideas (not on your to-do list)** list in the note. `/note` gives each a ➕ To-do button.
- If older notes share 2 or more tags with the new note, the reply adds one line: *📚 You already saved this topic: 3 older notes share its tags. Time to act on it? See /tag claude*. Saving the same idea again is a hint to act on it.
- "Comment X to get the link", "DM me" and "link in bio" are **not** actions. They are saved under **From the creator** in case a link is missing.
- Every action has a type:
  - 🤖 an AI (Claude, ChatGPT...) can do it or help with it
  - 🧠 a habit or mindset thing you do yourself
  - 🔗 look something up, open a site, install or set up a tool
- `/todo` shows the icon and the counts. Filter with `/todo ai`, `/todo habit` or `/todo lookup`.
- Older notes have no saved type, so the bot guesses it from the words (no AI needed).

## Clean up old actions

- `/cleanup` shows what it would skip and asks first. Tap **Yes** to do it.
- It skips: (1) old "comment X / DM me" actions, (2) the extra actions in a note that has more than one, and (3) a "Habit to try" that says the same thing as an action in the same note (older notes have both, so the same idea is in `/todo` twice). It keeps the best action per note, anything with a due date, and every other "Habit to try". For (3) it keeps the action and skips the habit, unless only the habit has a due date.
- "The same thing" is decided by shared words, without AI. Words about *when* ("every morning") are ignored.
- `/undo` puts the last clean-up back.
- Skipped actions stay in the note, marked ❌. Nothing is deleted.
- The Sunday review suggests `/cleanup` when you have more than 30 open actions.

## Help to actually do an action

- **The nudge has what you need:** the action, its main link (a real link first, otherwise the saved reel), two key points, and an **📖 Open note** button.
- **🤖 Get prompt:** for an action the AI can help with, one tap gives a ready prompt (ART format, built only from the note, no AI call). `/prompt 3` does the same for action 3 of your last `/todo`.
- **Save one, do one:** when you save a new reel and you have ticked **nothing in the last 7 days**, the bot also shows ONE older action with ✅ Done / ❌ Drop it. It never blocks the new note, and it asks at most once a day.
- **Undo:** `/undo` puts back the actions the last `/cleanup` skipped (only the last one is remembered).
- **Usage:** `/usage` shows how many times you used each command, and lists the commands never used (candidates to hide), so unused ones can be removed by fact. Only the command name is counted, never your message text. The counts are in `bot_state.json` (not in git).
- **Search:** "what did I save about AI and uv?" now finds short topic words like AI and uv, and ignores words like "did" and "save".

## Done, with one line of what you learned

- When you tick **one** action (the **✅ Done** button on a nudge or reminder, or `/done 3`), the bot asks: *What did you learn? Reply to this message with one line.*
- Your reply is saved in the note, right under the action, like this: `  - 💡 Learned: the docs have a quick start page`. It is not a to-do. Reply a second time to change it.
- Reply **skip** if there is nothing to say, or just ignore the question. Nothing is lost.
- Only a **reply** to the question counts. If you type a normal message instead, it is a normal chat message. The bot remembers the last 20 questions (until it restarts).
- `/done 1 3 4` and `/skip` do not ask.
- You can also just say it: *I have downloaded Claude Code*, *I've set up the repo*, *I installed X*. If one open action clearly matches, the bot asks **Tick this action?** and only ticks it after **Yes**.
- `/month` shows what you learned (the last 5). Chat and `/ask` can find it, and `/search` too, because it is saved in the note.
- To turn the question off, set `ASK_LEARNING=off` in `.env`.
- After a new note the bot also asks **Why did you save it?** Reply to that message with one line (ignore it if you like). The line is kept in the bot state (not in the note) and shows as "🤔 Why you saved it" when one of that note's actions is the nudge. `ASK_WHY=off` stops the question.

## Numbers in /todo

- `/done 3`, `/skip 3`, and `/due 3 friday` use the numbers from the **last `/todo` you saw**.
- The numbers stay the same until you send `/todo` again, even if a new note arrives.

## When the PC was off

- The daily nudge, Sunday review, Wednesday "remember this?" and monthly summary are sent **when the PC is back** if their time was missed.
- A missed daily nudge is sent only on the same day. yt-dlp is also checked once a day after start.
- The bot remembers what it sent in `sent_jobs.json` (not committed to Git).

## How long a note takes

- Each new note ends with a line like `⏱ 88s (download 4 · listen 21 · read screen 48 · AI 14)`.
- The same numbers are in `bot.log` (search for `timing:`). "listen" is Whisper, "read screen" is OCR.

## Due dates

- `/due 3 friday` gives action 3 a due date and a reminder (9:00 am, or the time you give). Also: `tomorrow`, `next week`, `in 5 days`, `20/11`, `2026-11-20`. Several at once: `/due 2 5 friday`.
- `/due 3 off` removes the date and the reminder. `/due` on its own lists every action with a date.
- Actions that are overdue or due in the next 2 days go to the top of `/todo` under **⏰ DUE SOON**.
- The morning nudge picks an overdue or due-today action first. The Sunday review lists overdue actions and what's due this week.
- In the note it looks like `- [ ] Learn Pandas 📅 2026-11-20` (the Obsidian Tasks format).

## Fixing and checking the bot

- `/redo` makes your newest note again (e.g. after changing the AI model). `/redo llm wiki` picks a note by its title; `/notes` then `/redo 2` works too. The bot asks first. The old note moves to an `old` folder inside your notes folder, so nothing is lost.
- `/redo fast` (or `/redo fast 2`, `/redo fast llm wiki`) makes the note again from the text **saved in the note**: no download, no listening, no screen reading. Only the AI runs, so it takes seconds. Use it to bring an older note to the new format, or to try another AI model. It also works for notes made from screenshots or a video file.
  - The note keeps its **date** and your **tags**.
  - Your **done and skipped** actions and your 💡 learnings are kept. An action you already did or skipped is not opened again.
  - Open actions are made new by the AI. Their due dates and reminders are not kept.
  - A very old note without saved text cannot be redone fast. Then use `/redo` (download again).
- `/health` checks everything the bot needs: Ollama and the model, ffmpeg, Tesseract, yt-dlp, the notes folder (Google Drive) and free disk space.
- yt-dlp updates itself every night at 03:30 (`YTDLP_UPDATE_TIME` in `.env`, or `off`). You only get a message if it updated or failed. `/update` does it now. After an update, restart the bot from the tray icon.

## If Google Drive is missing

Your notes folder can be on Google Drive (for example `G:\My Drive\Reel Notes`). If Google Drive is not running, that drive does not exist, and Windows shows only C:, D: and so on in **This PC**. Then the bot cannot save into it.

**What the bot does now.** A note is **never lost**:

- The note is saved on the PC, in `notes\pending` inside the project folder (change it with `NOTES_PENDING_DIR` in `.env`).
- The reply says so: *Your notes folder is not ready... This note is saved on this PC and moves there when it is back.*
- When the notes folder is back, the bot moves the notes by itself (it checks about every 5 minutes) and sends you: *Your notes folder is back. Moved N notes from this PC to it.* A note is copied, checked, and only then deleted from the PC. An old note is never overwritten.
- Until then, `/todo`, `/notes` and similar commands say the folder is missing and how many notes are waiting. `/health` shows the waiting notes too.
- The real error is written to `bot.log` (search for `notes:`).

**How to bring Google Drive back** (the menu words can differ a little in your version):

1. Look for the Google Drive icon near the clock. It may be hidden under the **^** arrow. If it is not there, open **Google Drive** from the Start menu.
2. If it asks you to sign in, sign in with the same Google account.
3. Wait a minute, then open **This PC**. You should see a Google Drive drive (for example `G:`). If it has a different letter, put the new path in `NOTES_DIR` in `.env` and restart the bot.
4. To start Google Drive when Windows starts: open the Google Drive icon, then the settings (gear) and **Preferences**, and look for the option to launch Google Drive at startup.
5. Still missing? Restart the PC. If it is still missing, reinstall **Google Drive for desktop**. Your notes are safe: they are also in your Google Drive online.

## Notes on your phone

**Easiest:** use the bot itself. `/notes` then `/note 3` shows a note nicely in Telegram.

**As a file:** send `/file 1` to get a note as a `.md` file in Telegram (after `/notes`, `/search` or `/tag`, the number picks from that list). Open it on your phone, or save or share it.

**All notes, always in sync:** keep the `notes` folder inside a cloud folder that syncs to your phone.

1. Stop the bot (tray icon → **Quit**).
2. Move the `notes` folder into your cloud folder, e.g. `C:\Users\<you>\OneDrive\ReelNotes` (OneDrive) or `G:\My Drive\ReelNotes` (Google Drive for desktop).
3. In `.env`, set the full path:
   ```
   NOTES_DIR=C:\Users\<you>\OneDrive\ReelNotes
   ```
4. Start the bot again. New notes are saved there, and `/todo`, `/search` and the rest keep working.
5. On your phone, open the **OneDrive** or **Google Drive** app. Phones often can't preview `.md` files: use **Open in / Open with** and a Markdown app (Android: **Markor**, free; iPhone: any "Markdown viewer" app) to see the headings and checkboxes.

Edit notes on your phone carefully. Ticking a box (`- [ ]` → `- [x]`) is fine, but keep the `## Action items` heading, because the bot uses it to find your actions.

## For an AI reader (for example via Google Drive)

Every note starts with a short header: title, `Date`, `Type` (older notes: `Category`), `Tags`, `Source`. Every action line also says its status in plain words: `[open]`, `[done]` or `[skipped]`. The bot keeps it in sync when you tick, skip or undo.

The bot also keeps three files in the notes folder (or in the pending folder while the notes folder is missing). They never hold transcripts, and the bot never treats them as notes:

- `INDEX.md`: one line per note, newest first: date, title, type, open/done counts.
- `DONE.md`: the same list as `/done`: date, action, note title, learning.
- `WEEKLY.md`: the last weekly review.

Older notes: run `python tools/backfill_notes.py --limit 3` to see the changes (dry run), then `python tools/backfill_notes.py --apply` to write them. Stop the bot first.

## Requirements

- Windows, macOS or Linux
- Python 3.12 (3.14 is too new for some dependencies)
- [ffmpeg](https://ffmpeg.org/)
- [Tesseract OCR](https://github.com/UB-Mannheim/tesseract/wiki)
- [Ollama](https://ollama.com/) with a model, e.g. `qwen3:8b`
- A Telegram bot token from [@BotFather](https://t.me/BotFather)

A GPU helps (Ollama uses it automatically) but is not required.

## Setup (Windows)

```powershell
# 1. Tools
winget install Python.Python.3.12
winget install Gyan.FFmpeg
winget install UB-Mannheim.TesseractOCR
winget install Ollama.Ollama
ollama pull qwen3:8b

# 2. Project
cd "C:\path\to\reel-notes"
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt

# 3. Settings
copy .env.example .env
notepad .env        # add TELEGRAM_BOT_TOKEN and TESSERACT_CMD
```

## Run

```powershell
.venv\Scripts\activate
python bot.py
```

The first time, send `/start` to the bot, put your user ID in `.env` as `ALLOWED_USER_ID`, and restart. After that, only you can use the bot.

### Run in the background with a tray icon (Windows)

`tray.py` runs the bot in the background and shows a coloured **R** icon next to the clock: green = running, yellow = starting, red = stopped. Right-click it to open notes, open the actions board, open the log, restart, stop or quit. It restarts the bot automatically if it crashes, and output goes to `bot.log`.

**Create a shortcut** (works with Windows Smart App Control, unlike `.bat`/`.vbs` launchers):

1. Desktop → right-click → **New → Shortcut**, and use this target:
   ```
   "C:\path\to\reel-notes\.venv\Scripts\pythonw.exe" "C:\path\to\reel-notes\tray.py"
   ```
2. Name it `Reel Notes bot`, then in **Properties → Start in**, enter `"C:\path\to\reel-notes"`.
3. Double-click to test. To start it at login, move the shortcut to the Startup folder (`Win+R` → `shell:startup`).

`pythonw.exe` runs Python without a console window. To stop everything, use the tray icon (**Quit**) or `stop_bot.bat`.

The bot only works while it is running. Messages sent while it's off wait on Telegram for up to 24 hours and are processed when it starts again.

## Actions board

A web page with all your actions in three columns: **Open** (oldest first, with a topic filter), **Pick 3** (the same picks as `/week`) and **Done** (the last 7 days, like `/done week`). Each card has Done, Drop and Pick buttons, a link to the reel and a button that opens the note file.

- Open it from the tray icon: **Open board**. Or go to `http://127.0.0.1:47322` while the bot runs.
- It runs inside the bot, on this PC only. Other devices can't reach it.
- The buttons do the same as the bot: Done = `/done`, Drop = Drop in `/triage` (`/undo` puts it back), Pick = a tap in `/week`. When Pick 3 is full, nothing changes.
- Dark or light: the button at the top right. The browser remembers your choice.

## Settings (`.env`)

| Setting | Default | Notes |
|---|---|---|
| `TELEGRAM_BOT_TOKEN` | — | From BotFather. Keep secret |
| `ALLOWED_USER_ID` | — | Your Telegram ID, so only you can use the bot |
| `OLLAMA_MODEL` | `qwen3:8b` | Best free model for 8 GB graphics cards. `qwen2.5:7b` also works |
| `WHISPER_MODEL` | `small` | `medium` is more accurate but slower |
| `WHISPER_DEVICE` | `auto` | `auto` uses an NVIDIA graphics card when there is one. `cuda` or `cpu` forces one. If the card fails, the bot uses the CPU until it restarts |
| `WHISPER_COMPUTE` | `float16` | Graphics card only. The CPU always uses `int8`. The card also needs `pip install nvidia-cublas-cu12` (free, about 630 MB) |
| `TESSERACT_CMD` | — | Windows: `C:\Program Files\Tesseract-OCR\tesseract.exe` |
| `NOTES_DIR` | `notes` | Where notes are saved |
| `NOTES_PENDING_DIR` | `notes\pending` | Where new notes wait if `NOTES_DIR` is missing (see above) |
| `TIMEZONE` | `UTC` | Your time zone, e.g. `Europe/London`. Used for the nudge and review times |
| `FRAME_EVERY_SECONDS` | `2` | How often a frame is read for on-screen text |
| `MAX_MINUTES` | `10` | Longest video accepted (for YouTube links) |
| `ASK_LEARNING` | `on` | Ask "What did you learn?" after a Done; `off` to disable |
| `ASK_WHY` | `on` | Ask "Why did you save it?" after a new note. Reply with one line; it shows under that note's actions in the daily nudge. `off` to disable |
| `HABIT_TIME` | `20:00` | Evening "did you do your habit?" check (`/habit`); `off` to disable |
| `RESURFACE` | `on` | Weekly "remember this?" message; `off` to disable |
| `NUDGE_TIME` | `08:00` | Time for the daily nudge (24-hour), or `off` |
| `COOKIES_FILE` | — | Only if Instagram/Facebook downloads need a login |
| `YTDLP_COOKIES_BROWSER` | — | Optional. A browser name, e.g. `firefox`. Used only for one retry when a video needs a login |
| `YTDLP_COOKIES_FILE` | — | Optional. Path to a `cookies.txt`. Used only for that same retry |
| `IG_COOKIES_BROWSER` | — | Optional. Instagram only, e.g. `firefox`. One retry when a reel is restricted or needs a login |
| `IG_COOKIES_PROFILE` | — | Optional. The Firefox profile name, if there is more than one |
| `GITHUB_TOKEN` | — | Optional. Higher GitHub API limits for repo lookups |
| `BOARD_PORT` | `47322` | Port of the actions board (this PC only) |

## Known limits

- Telegram bots can only download videos up to 20 MB (links have no limit).
- On-screen text from busy backgrounds or stylised captions can be noisy. The AI usually fixes obvious typos.
- Instagram may sometimes block downloads without a logged-in cookies file.
- Threads: video posts only, and only if the public page shows the video without a login.
- X: video posts only, and no login (so no age-limited or private posts).
- Claims are flagged, not fact-checked: the `⚠️ Claims to check` section tells you what to verify yourself.
- Carousel posts: up to 10 slides. Photo slides are read with OCR only, so text in a photo is captured but the picture itself isn't described.
- For personal use only. Downloading reels may go against Meta's terms of service.

## Troubleshooting

| Problem | Fix |
|---|---|
| `open() got an unexpected keyword argument 'metadata_errors'` | `pip install "av>=12,<14"` |
| Hugging Face symlink warnings | Harmless. Add `HF_HUB_DISABLE_SYMLINKS_WARNING=1` to `.env` |
| `tesseract not found` | Set `TESSERACT_CMD` in `.env` |
| `The system cannot find the path specified: 'G:\'` or "I can't see your notes folder" | Google Drive is not running. See *If Google Drive is missing* above. New notes are kept on the PC until it is back |
| Bot stops right after "Bot is running" | Check `.env` exists and the token is correct |
| `.bat` / `.vbs` file blocked by Windows ("Smart App Control has blocked...") | See below |
| `NetworkError: Bad Gateway` / `TimedOut` in `bot.log` | Telegram's servers had a short outage. Nothing to fix: the bot retries automatically. If a reel got no reply, send the link again |
| Two bots running → Telegram "Conflict" error | Quit the tray icon or run `stop_bot.bat`, then start only one |
| Downloaded `.env.example` / `.gitignore` lost the dot | `Move-Item env.example .env.example -Force` (same for `gitignore`) |

### Windows Smart App Control blocking scripts

When you download a file, Windows attaches a hidden label to it called the **Mark of the Web**, stored in a hidden part of the file named `Zone.Identifier`. Smart App Control blocks downloaded script files such as `.bat`, `.cmd` and `.vbs` that carry this label.

Check whether a file has the label:

```powershell
Get-Content "C:\path\to\reel-notes\stop_bot.bat" -Stream Zone.Identifier
```

`ZoneId=3` means the file came from the internet, and `HostUrl` shows where it was downloaded from.

**Fix for your own, trusted files:** remove the label.

```powershell
Unblock-File "C:\path\to\reel-notes\stop_bot.bat"
```

(This is the same as ticking **Unblock** in the file's Properties.)

- Only unblock files you have read and trust. The label protects you from malware.
- **Don't turn off Smart App Control.** Once it's off, Windows can't turn it back on without a reset.
- Shortcuts you create yourself never get the label, and `pythonw.exe` is a signed program, so the tray shortcut above is never blocked.

## Development

Run the tests (no Whisper, Ollama, Tesseract or internet needed):

```
pip install -r requirements-dev.txt
python -m pytest
```
