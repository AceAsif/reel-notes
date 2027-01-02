# Features: reel-notes

Updated 2 Jan 2027. One list of what is built, what is waiting for review, and what is left.
Sources: merged and open pull requests on GitHub (since 1 Dec 2026), the January 2027 feature plan,
the build tracker and the audits. Plan item numbers refer to the January 2027 feature plan.

## Built and merged (49 since 1 Dec 2026)

| PR | Feature | Plan item | Merged |
|---|---|---|---|
| #60 | Pick up Muse notes and suggest Muse for failed Threads videos | - | 2026-12-01 |
| #61 | Audit fixes: cleanup button, reminders on renamed notes, yt-dlp timeout | - | 2026-12-03 |
| #62 | Add /add and a To-do button for Other ideas | - | 2026-12-04 |
| #63 | Tray fixes, backfill guard, handover up to PR 62 | - | 2026-12-05 |
| #64 | Answer /ask by note with meaning search | - | 2026-12-06 |
| #65 | Answer light commands while a video is processing | - | 2026-12-06 |
| #66 | Quick win, old actions and Keep or drop in the brief and weekly review | - | 2026-12-06 |
| #67 | Add standing rules to CLAUDE.md | - | 2026-12-07 |
| #68 | Tell apart tool, motivation, communication and funny videos | - | 2026-12-07 |
| #69 | Feature/brief long todo | - | 2026-12-07 |
| #70 | Detect the video type and shape the note by type | - | 2026-12-07 |
| #71 | Find YouTube links for videos mentioned in notes | - | 2026-12-08 |
| #72 | Find YouTube videos with their own AI step and drop free-video claims | - | 2026-12-08 |
| #73 | Match YouTube videos by creator and verify with channel and duration | - | 2026-12-09 |
| #74 | Retry login-only videos with browser cookies and explain download failures | - | 2026-12-09 |
| #75 | Keep near-exact YouTube matches as unverified and check every YouTube link | - | 2026-12-10 |
| #76 | Let /relink replace a wrong YouTube link that looked verified | - | 2026-12-10 |
| #77 | Keep more on-screen text, clean up failed temp files, keep ticks during backfill | - | 2026-12-11 |
| #78 | Skip a reel that already has a note | - | 2026-12-11 |
| #79 | Keep a link only when it fits the name, and add three catalog entries | - | 2026-12-12 |
| #80 | Ignore generic words when matching names to links, and add Alpaca and other tools | - | 2026-12-12 |
| #81 | Keep a reel-shown link when one main word of the name fits | - | 2026-12-12 |
| #82 | Run Whisper on the graphics card, with a CPU fallback | - | 2026-12-12 |
| #83 | Resume unfinished reel links after a restart | - | 2026-12-12 |
| #84 | Keep a reel-shown link when the AI writes it a little differently | - | 2026-12-12 |
| #85 | Find a repo when the name has a brand word, and log every repo lookup | - | 2026-12-12 |
| #86 | Show the action next to each learning in /month | - | 2026-12-13 |
| #87 | Say when a new note's topic is already saved | - | 2026-12-13 |
| #88 | Show health in the weekly review | - | 2026-12-13 |
| #89 | Keep a backup copy before /renametag and /retag | - | 2026-12-13 |
| #90 | Say in the README that Threads video may not work | - | 2026-12-13 |
| #91 | Add /weekly, stop repeats in /month, and reply to unknown commands | - | 2026-12-13 |
| #92 | Add /topic cheat sheet for one tag | - | 2026-12-14 |
| #93 | Hide setup lines once set, number weekly focus 1-3, prune old backups, show claims in /topic | - | 2026-12-14 |
| #94 | Pick /topic next step from action items only, show top 5 claims with More claims button | - | 2026-12-14 |
| #95 | Fold engagement-bait claims in /topic, rank claims, fix More claims per tag, ask Keep or drop once | - | 2026-12-14 |
| #96 | Fix charmap error on reels with emoji or non-English titles | - | 2026-12-15 |
| #97 | Add Pick 3 for this week (/week) | - | 2026-12-15 |
| #98 | Audit fixes A: nudge link, nudge repeat, vanished note, overdue vs picks, tray lock, BadRequest | - | 2026-12-15 |
| #114 | All December features together (#99 to #113, conflicts fixed) | - | 2026-12-21 |
| #116 | Use LF line endings in the repo and on disk | - | 2026-12-24 |
| #115 | Fixes from December Telegram testing (12 fixes) | - | 2026-12-24 |
| #117 | Add local actions board (Open, Pick 3, Done) | - | 2026-12-25 |
| #118 | Add finance and world news reel notes | - | 2026-12-26 |
| #119 | Stop board quietly when the browser drops the page | - | 2026-12-26 |
| #120 | Check links in notes and add /checklinks | - | 2026-12-26 |
| #121 | Fix weekly cut-off, restart-safe Undo and /done, redo safety, sample-note leak, command clean-up | - | 2026-12-31 |
| #123 | Add Instagram sign-in fallback for restricted reels | - | 2027-01-01 |
| #122 | Add fitness note type | - | 2027-01-01 |

Plan items that turned out to be built already, or covered by another feature:

- 20 (Export a playbook): skipped: covered by /topic
- 41 (Multiple-choice quiz): already built

## Built, PR open (5)

Built and tested, waiting for review. Nothing here is merged.

| PR | Feature | Plan item | Opened |
|---|---|---|---|
| #124 | Add /creators: whose reels you acted on | 6 | 2027-01-01 |
| #125 | Space out /quiz: 1, 3, 7 and 21 days per note | 5 | 2027-01-01 |
| #126 | Run the link check by itself on the 1st of each month | 10 | 2027-01-01 |
| #127 | Warn when many reels are saved and nothing is done | 7 | 2027-01-01 |
| #128 | Remove phone numbers and emails from saved on-screen text | 49 | 2027-01-01 |

## Remaining planned (43)

| Item | Feature | What it does | Size | Risk or note |
|---|---|---|---|---|
| 1 | Short-link resolver | Follows `vm.tiktok.com` and other share links to the real video ID, so duplicates are found | M | Network call per link (already uses yt-dlp) |
| 2 | Background job queue | Long videos run in a worker, so other messages are never blocked | L | Touches the core pipeline. Needs careful tests |
| 3 | Voice note to action | A Telegram voice note → local Whisper → one new to-do | M | none (local Whisper) |
| 4 | Projects | Group actions under a goal ("Learn Power BI") with /project and a progress line | M | - |
| 8 | Done with proof | Attach a screenshot or link to a Done; shown in /month | S | Stores images in the notes folder |
| 9 | Action to calendar file | A button makes a .ics file for a picked action, opened from Telegram | S | none (no Google scope) |
| 11 | "Why I saved it" prompt | Asks one line at save time, shown with the nudge later | S | - |
| 12 | Archive stale notes | Moves notes older than N months with no open actions to `archive/` (with undo) | M | Moves files. Needs backup and undo |
| 13 | Pick-list paging | "Not this one" shows more than 5 actions, with Next/Back | S | - |
| 14 | Task words from past | Learns your own done phrases ("I sent the card") so chat finds the task | M | - |
| 15 | Note quality check set | 10 sample reels with expected notes, run before each release to catch AI drift | M | none (local) |
| 16 | Bengali reels | Whisper language auto-detect, with Bengali notes summarised in English | M | Accuracy unknown. Needs your check |
| 17 | Board drag order | Drag to reorder Pick 3 on the local actions board | S | - |
| 18 | Weekly "did vs saved" chart | Small PNG in the Sunday review: saved vs done per week | S | Adds matplotlib if not installed |
| 19 | Muse rename guard | Detects when Muse writes to a note's old name and merges it | S | Touches outside-notes code |
| 21 | Time estimate per action | Each action gets "5 / 15 / 60 min"; `/quick 15` lists what fits | S | - |
| 22 | Focus timer | `/focus 25` starts a timer for one action, then asks Done? | S | - |
| 23 | Merge same actions | Two notes with the same action become one to-do | M | Can merge wrongly: show a preview |
| 24 | Blocked actions | "Needs X first" link; blocked ones leave the nudge | M | - |
| 25 | Best reel of the month | The reel whose actions you finished most | S | - |
| 26 | Tag suggestions | A new tag close to an old one ("AI tools" vs "ai") asks to reuse | S | - |
| 27 | Tag merge helper | Finds look-alike tags and offers /renametag | M | Renames files: the backup already exists |
| 28 | Source mix line | "80% from transcript, 20% from AI" on each note | M | - |
| 29 | Favourite creators | Notes from chosen creators come first in nudges | S | - |
| 30 | Daily save cap | Reels over N a day wait until tomorrow | S | Could annoy: make it optional |
| 31 | Language tag | Note shows the language Whisper heard | S | - |
| 32 | Simple words button | Local AI rewrites key points in plain English | S | Local Ollama only |
| 33 | /queue | Links waiting and their step (download, listen, write) | S | - |
| 34 | Retry failed | Lists failed links from the log with a Retry button | S | - |
| 35 | Old tool warning | Tool links over 12 months old are marked "check it is still current" | S | - |
| 36 | Weekly zip backup | Zip of the notes folder kept on the PC | S | Disk space |
| 37 | Board search | A search box on the local actions board | S | - |
| 38 | Done this week column | A board column for this week's Done | S | - |
| 39 | Board keys | Keyboard shortcuts on the board | S | - |
| 40 | Quiz streak | Score and streak for /quiz | S | - |
| 42 | Answer quiz by voice | Voice reply → Whisper → marked right or wrong | M | none (local) |
| 43 | Waiting status | "Waiting on someone" actions skip the nudge | S | - |
| 44 | My version draft | A one-page "how I'd say it" draft from a reel's main lesson | M | Local AI |
| 45 | Same idea, other creator | Finds notes with the same idea from different creators (meaning search) | M | - |
| 46 | Tool trial log | Tools you tried, with Keep / Drop verdicts | S | - |
| 47 | Free or paid mark | Tools marked free or paid from the catalog | S | Manual data |
| 48 | Quiet reminder | If nothing was saved or done in 7 days, one gentle message | S | - |
| 50 | Quiet hours | No nudges between set hours | S | - |

## Nice to have

- /creators counts "Ann" and "Ann (@ann)" as two creators.
- The save-budget warning and the save-one nudge can arrive in the same message.
- /simple is a command, not a button under the note.
- Notes hidden by /archive still show in /ask, /tag and /topic.
- /proof takes links only, not screenshots.
- #130 (/wait) and #151 (/block) change the same lines in pick_nudge: the second to merge must keep both filters.
- #145 and #155 both hold the look-alike tag rule: after both merge, #145's check can call `tags_look_alike`.

## Improvements needed (bugs, audit findings, tech debt)

- Nothing open from the audits.

---
Keep this file up to date: each feature PR also updates its line here.
